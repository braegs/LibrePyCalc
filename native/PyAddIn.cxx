/* Calc calls this library for =PY() and =PYTHON().

   A Python UNO method can return a number or a string as any. A tuple comes
   back as sequence<any>, and Calc only stores a matrix when the any really
   contains sequence<sequence<any>>. This library builds that any. The user's
   source still runs in the Python worker, which does not import uno.

   One warm worker is reused. Each evaluation is one JSON line in and one
   JSON line out. The process is replaced when python_path changes, when it
   dies, or when a call exceeds 10 seconds. If it cannot be started, that
   call uses the one-shot worker.
*/

#include "sal/config.h"

#include <cctype>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <dlfcn.h>
#include <stdexcept>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <string>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include <utility>
#include <vector>

#include "com/sun/star/beans/XPropertySet.hpp"
#include "com/sun/star/lang/XServiceInfo.hpp"
#include "com/sun/star/lang/XSingleComponentFactory.hpp"
#include "com/sun/star/registry/XRegistryKey.hpp"
#include "com/sun/star/uno/Exception.hpp"
#include "com/sun/star/uno/XComponentContext.hpp"
#include "com/sun/star/util/XStringSubstitution.hpp"
#include "cppuhelper/factory.hxx"
#include "cppuhelper/implbase2.hxx"
#include "org/librepycalc/calc/XPy.hpp"
#include "rtl/string.hxx"
#include "rtl/ustring.hxx"

extern char** environ;

namespace {

const char* const IMPLEMENTATION = "org.librepycalc.calc.PyAddIn";
const char* const SERVICE = "com.sun.star.sheet.AddIn";
const int TIMEOUT_MS = 10000;
const size_t MAX_OUTPUT = 2 * 1024 * 1024;

struct Json {
    enum Type { NUL, BOOL, NUM, STR, ARR, OBJ };
    Type type;
    bool flag;
    double number;
    std::string text;
    std::vector<Json> items;
    std::vector<std::pair<std::string, Json> > fields;

    Json() : type(NUL), flag(false), number(0) {}

    const Json* field(const std::string& key) const {
        for (size_t i = 0; i < fields.size(); ++i) {
            if (fields[i].first == key)
                return &fields[i].second;
        }
        return 0;
    }
};

class Parse {
public:
    explicit Parse(const std::string& text) : text_(text), at_(0) {}

    Json run() {
        skip();
        Json value = readValue();
        skip();
        if (at_ != text_.size())
            throw std::runtime_error("trailing data in worker response");
        return value;
    }

private:
    const std::string& text_;
    size_t at_;

    void skip() {
        while (at_ < text_.size() && (text_[at_] == ' ' || text_[at_] == '\n' || text_[at_] == '\r' || text_[at_] == '\t'))
            ++at_;
    }

    char peek() {
        skip();
        if (at_ >= text_.size())
            throw std::runtime_error("truncated worker response");
        return text_[at_];
    }

    char get() {
        char ch = peek();
        ++at_;
        return ch;
    }

    Json readValue() {
        char ch = peek();
        if (ch == '{')
            return readObject();
        if (ch == '[')
            return readArray();
        if (ch == '"')
            return readString();
        if (ch == 't' || ch == 'f')
            return readBool();
        if (ch == 'n')
            return readNull();
        return readNumber();
    }

    Json readObject() {
        get();
        Json value;
        value.type = Json::OBJ;
        skip();
        if (peek() == '}') {
            get();
            return value;
        }
        for (;;) {
            Json key = readString();
            if (get() != ':')
                throw std::runtime_error("expected ':' in worker response");
            Json item = readValue();
            value.fields.push_back(std::make_pair(key.text, item));
            char sep = get();
            if (sep == '}')
                return value;
            if (sep != ',')
                throw std::runtime_error("expected ',' in worker response");
        }
    }

    Json readArray() {
        get();
        Json value;
        value.type = Json::ARR;
        skip();
        if (peek() == ']') {
            get();
            return value;
        }
        for (;;) {
            value.items.push_back(readValue());
            char sep = get();
            if (sep == ']')
                return value;
            if (sep != ',')
                throw std::runtime_error("expected ',' in worker response");
        }
    }

    Json readString() {
        if (get() != '"')
            throw std::runtime_error("expected a string in worker response");
        std::string out;
        while (at_ < text_.size()) {
            char ch = text_[at_++];
            if (ch == '"') {
                Json value;
                value.type = Json::STR;
                value.text = out;
                return value;
            }
            if (ch != '\\') {
                out.push_back(ch);
                continue;
            }
            if (at_ >= text_.size())
                throw std::runtime_error("truncated escape");
            char esc = text_[at_++];
            if (esc == '"' || esc == '\\' || esc == '/')
                out.push_back(esc);
            else if (esc == 'b')
                out.push_back('\b');
            else if (esc == 'f')
                out.push_back('\f');
            else if (esc == 'n')
                out.push_back('\n');
            else if (esc == 'r')
                out.push_back('\r');
            else if (esc == 't')
                out.push_back('\t');
            else if (esc == 'u') {
                if (at_ + 4 > text_.size())
                    throw std::runtime_error("truncated unicode escape");
                int code = 0;
                for (int i = 0; i < 4; ++i) {
                    char hex = text_[at_++];
                    code <<= 4;
                    if (hex >= '0' && hex <= '9')
                        code += hex - '0';
                    else if (hex >= 'a' && hex <= 'f')
                        code += hex - 'a' + 10;
                    else if (hex >= 'A' && hex <= 'F')
                        code += hex - 'A' + 10;
                    else
                        throw std::runtime_error("bad unicode escape");
                }
                appendUtf8(out, code);
            } else {
                throw std::runtime_error("bad escape");
            }
        }
        throw std::runtime_error("unterminated string");
    }

    static void appendUtf8(std::string& out, int code) {
        if (code < 0x80) {
            out.push_back(static_cast<char>(code));
        } else if (code < 0x800) {
            out.push_back(static_cast<char>(0xC0 | (code >> 6)));
            out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
        } else {
            out.push_back(static_cast<char>(0xE0 | (code >> 12)));
            out.push_back(static_cast<char>(0x80 | ((code >> 6) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
        }
    }

    Json readBool() {
        Json value;
        value.type = Json::BOOL;
        if (text_.compare(at_, 4, "true") == 0) {
            at_ += 4;
            value.flag = true;
            return value;
        }
        if (text_.compare(at_, 5, "false") == 0) {
            at_ += 5;
            value.flag = false;
            return value;
        }
        throw std::runtime_error("expected a boolean");
    }

    Json readNull() {
        if (text_.compare(at_, 4, "null") != 0)
            throw std::runtime_error("expected null");
        at_ += 4;
        Json value;
        value.type = Json::NUL;
        return value;
    }

    Json readNumber() {
        size_t start = at_;
        if (at_ < text_.size() && text_[at_] == '-')
            ++at_;
        if (at_ >= text_.size() || text_[at_] < '0' || text_[at_] > '9')
            throw std::runtime_error("expected a number");
        while (at_ < text_.size() && text_[at_] >= '0' && text_[at_] <= '9')
            ++at_;
        if (at_ < text_.size() && text_[at_] == '.') {
            ++at_;
            while (at_ < text_.size() && text_[at_] >= '0' && text_[at_] <= '9')
                ++at_;
        }
        if (at_ < text_.size() && (text_[at_] == 'e' || text_[at_] == 'E')) {
            ++at_;
            if (at_ < text_.size() && (text_[at_] == '+' || text_[at_] == '-'))
                ++at_;
            while (at_ < text_.size() && text_[at_] >= '0' && text_[at_] <= '9')
                ++at_;
        }
        Json value;
        value.type = Json::NUM;
        value.number = std::strtod(text_.c_str() + start, 0);
        return value;
    }
};

std::string jsonEscape(const std::string& text) {
    std::string out;
    out.push_back('"');
    for (size_t i = 0; i < text.size(); ++i) {
        unsigned char ch = static_cast<unsigned char>(text[i]);
        if (ch == '"' || ch == '\\') {
            out.push_back('\\');
            out.push_back(static_cast<char>(ch));
        } else if (ch == '\n') {
            out += "\\n";
        } else if (ch == '\r') {
            out += "\\r";
        } else if (ch == '\t') {
            out += "\\t";
        } else if (ch < 0x20) {
            char buf[8];
            std::snprintf(buf, sizeof(buf), "\\u%04x", ch);
            out += buf;
        } else {
            out.push_back(static_cast<char>(ch));
        }
    }
    out.push_back('"');
    return out;
}

std::string ouToUtf8(const rtl::OUString& text) {
    rtl::OString utf8 = rtl::OUStringToOString(text, RTL_TEXTENCODING_UTF8);
    return std::string(utf8.getStr(), static_cast<size_t>(utf8.getLength()));
}

rtl::OUString utf8ToOu(const std::string& text) {
    return rtl::OStringToOUString(rtl::OString(text.c_str(), static_cast<sal_Int32>(text.size())), RTL_TEXTENCODING_UTF8);
}

std::string anyToJson(const css::uno::Any& any);

std::string sequenceToJson(const css::uno::Sequence<css::uno::Any>& items) {
    std::string out = "[";
    for (sal_Int32 i = 0; i < items.getLength(); ++i) {
        if (i)
            out += ",";
        out += anyToJson(items[i]);
    }
    out += "]";
    return out;
}

std::string anyToJson(const css::uno::Any& any) {
    using namespace css::uno;
    rtl::OUString name = any.getValueType().getTypeName();
    if (!any.hasValue() || name == "void")
        return "null";
    if (name == "boolean") {
        bool flag = false;
        any >>= flag;
        return flag ? "true" : "false";
    }
    if (name == "string") {
        rtl::OUString text;
        any >>= text;
        return jsonEscape(ouToUtf8(text));
    }
    if (name == "double" || name == "float") {
        double number = 0;
        any >>= number;
        char buf[64];
        std::snprintf(buf, sizeof(buf), "%.17g", number);
        return buf;
    }
    if (name == "byte" || name == "short" || name == "long" || name == "hyper" ||
        name == "unsigned short" || name == "unsigned long" || name == "unsigned hyper") {
        sal_Int64 number = 0;
        any >>= number;
        char buf[64];
        std::snprintf(buf, sizeof(buf), "%" SAL_PRIdINT64, number);
        return buf;
    }
    if (name == "[]any" || name == "[][]any" || name == "[][]double" || name == "[][]string" || name == "[][]long") {
        Sequence<Any> flat;
        if (any >>= flat)
            return sequenceToJson(flat);
        Sequence<Sequence<Any> > rowsAny;
        if (any >>= rowsAny) {
            std::string out = "[";
            for (sal_Int32 r = 0; r < rowsAny.getLength(); ++r) {
                if (r)
                    out += ",";
                out += sequenceToJson(rowsAny[r]);
            }
            out += "]";
            return out;
        }
        Sequence<Sequence<double> > rowsDouble;
        if (any >>= rowsDouble) {
            std::string out = "[";
            for (sal_Int32 r = 0; r < rowsDouble.getLength(); ++r) {
                if (r)
                    out += ",";
                out += "[";
                for (sal_Int32 c = 0; c < rowsDouble[r].getLength(); ++c) {
                    if (c)
                        out += ",";
                    char buf[64];
                    std::snprintf(buf, sizeof(buf), "%.17g", rowsDouble[r][c]);
                    out += buf;
                }
                out += "]";
            }
            out += "]";
            return out;
        }
        Sequence<Sequence<rtl::OUString> > rowsText;
        if (any >>= rowsText) {
            std::string out = "[";
            for (sal_Int32 r = 0; r < rowsText.getLength(); ++r) {
                if (r)
                    out += ",";
                out += "[";
                for (sal_Int32 c = 0; c < rowsText[r].getLength(); ++c) {
                    if (c)
                        out += ",";
                    out += jsonEscape(ouToUtf8(rowsText[r][c]));
                }
                out += "]";
            }
            out += "]";
            return out;
        }
    }
    return jsonEscape(ouToUtf8(name));
}

std::string libraryDirectory() {
    Dl_info info;
    std::memset(&info, 0, sizeof(info));
    if (dladdr(reinterpret_cast<void*>(&libraryDirectory), &info) == 0 || !info.dli_fname)
        return std::string();
    std::string path(info.dli_fname);
    std::string::size_type slash = path.rfind('/');
    if (slash == std::string::npos)
        return std::string();
    return path.substr(0, slash);
}

std::string shorten(const std::string& text) {
    std::string compact;
    bool space = false;
    for (size_t i = 0; i < text.size(); ++i) {
        char ch = text[i];
        if (ch == ' ' || ch == '\n' || ch == '\r' || ch == '\t') {
            space = !compact.empty();
            continue;
        }
        if (space) {
            compact.push_back(' ');
            space = false;
        }
        compact.push_back(ch);
        if (compact.size() >= 180)
            break;
    }
    if (compact.compare(0, 4, "#PY!") != 0)
        compact = "#PY! " + compact;
    return compact;
}

css::uno::Any errorAny(const std::string& text) {
    return css::uno::Any(utf8ToOu(shorten(text)));
}

css::uno::Any jsonToAny(const Json& value, bool scalar);

css::uno::Any jsonScalar(const Json& value) {
    if (value.type == Json::NUL)
        return css::uno::Any(rtl::OUString());
    if (value.type == Json::BOOL)
        return css::uno::Any(static_cast<sal_Int32>(value.flag ? 1 : 0));
    if (value.type == Json::NUM)
        return css::uno::Any(value.number);
    if (value.type == Json::STR)
        return css::uno::Any(utf8ToOu(value.text));
    return errorAny("TypeError: cannot return a nested value as a scalar");
}

css::uno::Any jsonToAny(const Json& value, bool scalar) {
    if (scalar)
        return jsonScalar(value);
    if (value.type != Json::ARR)
        return jsonScalar(value);
    css::uno::Sequence<css::uno::Sequence<css::uno::Any> > rows(static_cast<sal_Int32>(value.items.size()));
    for (size_t r = 0; r < value.items.size(); ++r) {
        const Json& row = value.items[r];
        if (row.type != Json::ARR)
            return errorAny("TypeError: array rows must all be sequences");
        css::uno::Sequence<css::uno::Any> cells(static_cast<sal_Int32>(row.items.size()));
        for (size_t c = 0; c < row.items.size(); ++c)
            cells[static_cast<sal_Int32>(c)] = jsonScalar(row.items[c]);
        rows[static_cast<sal_Int32>(r)] = cells;
    }
    css::uno::Any result;
    result <<= rows;
    return result;
}

int hexValue(char ch) {
    if (ch >= '0' && ch <= '9')
        return ch - '0';
    if (ch >= 'a' && ch <= 'f')
        return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F')
        return ch - 'A' + 10;
    return -1;
}

std::string urlToPath(const std::string& url) {
    std::string text = url;
    const std::string prefix = "file://";
    if (text.compare(0, prefix.size(), prefix) == 0) {
        text = text.substr(prefix.size());
        if (text.compare(0, 10, "localhost/") == 0)
            text = text.substr(9);
    }
    std::string out;
    for (size_t i = 0; i < text.size(); ++i) {
        if (text[i] == '%' && i + 2 < text.size()) {
            int hi = hexValue(text[i + 1]);
            int lo = hexValue(text[i + 2]);
            if (hi >= 0 && lo >= 0) {
                out.push_back(static_cast<char>(hi * 16 + lo));
                i += 2;
                continue;
            }
        }
        out.push_back(text[i]);
    }
    return out;
}

std::string parseJsonString(const std::string& text, size_t& at) {
    if (at >= text.size() || text[at] != '"')
        return std::string();
    ++at;
    std::string out;
    while (at < text.size()) {
        char ch = text[at++];
        if (ch == '"')
            return out;
        if (ch != '\\' || at >= text.size()) {
            out.push_back(ch);
            continue;
        }
        char esc = text[at++];
        if (esc == '"' || esc == '\\' || esc == '/')
            out.push_back(esc);
        else if (esc == 'n')
            out.push_back('\n');
        else if (esc == 't')
            out.push_back('\t');
        else
            out.push_back(esc);
    }
    return std::string();
}

void skipSpace(const std::string& text, size_t& at) {
    while (at < text.size() && std::isspace(static_cast<unsigned char>(text[at])))
        ++at;
}

std::string pythonPathFromSettings(const std::string& json) {
    const std::string key = "\"python_path\"";
    size_t from = 0;
    while (from < json.size()) {
        size_t at = json.find(key, from);
        if (at == std::string::npos)
            return std::string();
        size_t cursor = at + key.size();
        skipSpace(json, cursor);
        if (cursor >= json.size() || json[cursor] != ':') {
            from = at + key.size();
            continue;
        }
        ++cursor;
        skipSpace(json, cursor);
        return parseJsonString(json, cursor);
    }
    return std::string();
}

std::string readFileLimited(const std::string& path, size_t limit) {
    FILE* file = std::fopen(path.c_str(), "rb");
    if (!file)
        return std::string();
    std::string out;
    char buf[1024];
    while (out.size() < limit) {
        size_t count = std::fread(buf, 1, sizeof(buf), file);
        if (count == 0)
            break;
        out.append(buf, count);
    }
    std::fclose(file);
    if (out.size() >= limit)
        return std::string();
    return out;
}

bool executableFile(const std::string& path) {
    if (path.empty())
        return false;
    struct stat st;
    if (stat(path.c_str(), &st) != 0)
        return false;
    if (!S_ISREG(st.st_mode))
        return false;
    return access(path.c_str(), X_OK) == 0;
}

std::string userInstallationDir(
    const css::uno::Reference<css::uno::XComponentContext>& context) {
    // Resolved once. The settings file itself is read on every call so a
    // change to python_path is picked up without restarting LibreOffice.
    static std::string cached;
    if (!cached.empty())
        return cached;
    if (!context.is())
        return std::string();
    try {
        css::uno::Reference<css::util::XStringSubstitution> subst(
            context->getServiceManager()->createInstanceWithContext(
                rtl::OUString::createFromAscii("com.sun.star.util.PathSubstitution"),
                context),
            css::uno::UNO_QUERY);
        if (!subst.is())
            return std::string();
        rtl::OUString url = subst->substituteVariables(
            rtl::OUString::createFromAscii("$(user)"),
            true);
        // $(user) is $UserInstallation/user, not the profile root.
        std::string path = urlToPath(ouToUtf8(url));
        if (!path.empty() && path[0] == '/')
            cached = path;
        return path;
    } catch (const css::uno::Exception&) {
        return std::string();
    } catch (const std::exception&) {
        return std::string();
    }
}

std::string choosePython(const css::uno::Reference<css::uno::XComponentContext>& context) {
    std::string root = userInstallationDir(context);
    if (!root.empty()) {
        std::string json = readFileLimited(root + "/librepycalc/settings.json", 65536);
        std::string configured = pythonPathFromSettings(json);
        if (executableFile(configured))
            return configured;
    }
    return "/usr/bin/python3";
}

std::vector<std::string> childEnv(const std::string& pythonPath) {
    std::vector<std::string> envStore;
    for (char** item = environ; item && *item; ++item) {
        std::string entry(*item);
        if (entry.compare(0, 13, "URE_BOOTSTRAP=") == 0)
            continue;
        if (entry.compare(0, 4, "UNO_") == 0)
            continue;
        if (entry.compare(0, 11, "PYTHONPATH=") == 0)
            continue;
        if (entry.compare(0, 14, "PYTHONSTARTUP=") == 0)
            continue;
        if (entry.compare(0, 11, "PYTHONHOME=") == 0)
            continue;
        envStore.push_back(entry);
    }
    envStore.push_back("PYTHONPATH=" + pythonPath);
    envStore.push_back("PYTHONDONTWRITEBYTECODE=1");
    envStore.push_back("PYTHONIOENCODING=utf-8");
    envStore.push_back("PYTHONNOUSERSITE=1");
    return envStore;
}

std::string runWorker(const std::string& python, const std::string& request, std::string& error) {
    error.clear();
    std::string root = libraryDirectory();
    std::string pythonPath = root + "/pythonpath";
    if (access(python.c_str(), X_OK) != 0) {
        error = "Python interpreter was not found";
        return std::string();
    }

    int inputPipe[2] = {-1, -1};
    int outputPipe[2] = {-1, -1};
    int errorPipe[2] = {-1, -1};
    if (pipe(inputPipe) != 0 || pipe(outputPipe) != 0 || pipe(errorPipe) != 0) {
        error = "could not start the worker";
        return std::string();
    }

    std::vector<std::string> envStore = childEnv(pythonPath);
    std::vector<char*> envp;
    for (size_t i = 0; i < envStore.size(); ++i)
        envp.push_back(&envStore[i][0]);
    envp.push_back(0);

    std::string arg0 = python;
    std::string arg1 = "-m";
    std::string arg2 = "librepycalc.calc.worker";
    char* argv[] = {&arg0[0], &arg1[0], &arg2[0], 0};

    posix_spawn_file_actions_t actions;
    posix_spawn_file_actions_init(&actions);
    posix_spawn_file_actions_adddup2(&actions, inputPipe[0], STDIN_FILENO);
    posix_spawn_file_actions_adddup2(&actions, outputPipe[1], STDOUT_FILENO);
    posix_spawn_file_actions_adddup2(&actions, errorPipe[1], STDERR_FILENO);
    posix_spawn_file_actions_addclose(&actions, inputPipe[1]);
    posix_spawn_file_actions_addclose(&actions, outputPipe[0]);
    posix_spawn_file_actions_addclose(&actions, errorPipe[0]);

    pid_t pid = 0;
    int spawned = posix_spawn(&pid, python.c_str(), &actions, 0, argv, &envp[0]);
    posix_spawn_file_actions_destroy(&actions);
    close(inputPipe[0]);
    close(outputPipe[1]);
    close(errorPipe[1]);
    if (spawned != 0) {
        close(inputPipe[1]);
        close(outputPipe[0]);
        close(errorPipe[0]);
        error = "could not start the worker";
        return std::string();
    }

    size_t written = 0;
    while (written < request.size()) {
        ssize_t count = write(inputPipe[1], request.data() + written, request.size() - written);
        if (count < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        written += static_cast<size_t>(count);
    }
    close(inputPipe[1]);

    std::string output;
    std::string errors;
    bool timedOut = false;
    int elapsed = 0;
    while (output.size() < MAX_OUTPUT) {
        pollfd fds[2];
        fds[0].fd = outputPipe[0];
        fds[0].events = POLLIN;
        fds[1].fd = errorPipe[0];
        fds[1].events = POLLIN;
        int ready = poll(fds, 2, 200);
        if (ready < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        elapsed += 200;
        if (ready == 0 && elapsed >= TIMEOUT_MS) {
            timedOut = true;
            break;
        }
        bool progressed = false;
        if (fds[0].revents & (POLLIN | POLLHUP)) {
            char buf[4096];
            ssize_t count = read(outputPipe[0], buf, sizeof(buf));
            if (count > 0) {
                output.append(buf, static_cast<size_t>(count));
                progressed = true;
            }
        }
        if (fds[1].revents & (POLLIN | POLLHUP)) {
            char buf[1024];
            ssize_t count = read(errorPipe[0], buf, sizeof(buf));
            if (count > 0) {
                errors.append(buf, static_cast<size_t>(count));
                progressed = true;
            }
        }
        int status = 0;
        pid_t done = waitpid(pid, &status, WNOHANG);
        if (done == pid && !progressed)
            break;
        if (elapsed >= TIMEOUT_MS && done != pid) {
            timedOut = true;
            break;
        }
    }
    close(outputPipe[0]);
    close(errorPipe[0]);
    if (timedOut) {
        kill(pid, SIGKILL);
        waitpid(pid, 0, 0);
        error = "TimeoutError: evaluation exceeded 10 seconds";
        return std::string();
    }
    int status = 0;
    waitpid(pid, &status, 0);
    if (output.size() >= MAX_OUTPUT) {
        error = "the result is too large";
        return std::string();
    }
    if (output.empty()) {
        error = errors.empty() ? "worker returned no result" : errors;
        return std::string();
    }
    return output;
}

enum WarmStatus { WARM_OK, WARM_START_FAILED, WARM_FAILED };

struct WarmProc {
    pid_t pid;
    int inFd;
    int outFd;
    int errFd;
    std::string python;
    std::string pending;
    bool answered;

    WarmProc() : pid(0), inFd(-1), outFd(-1), errFd(-1), answered(false) {}
};

WarmProc gWarm;
pthread_mutex_t gWarmLock = PTHREAD_MUTEX_INITIALIZER;

struct Lock {
    pthread_mutex_t* mutex;
    explicit Lock(pthread_mutex_t* value) : mutex(value) { pthread_mutex_lock(mutex); }
    ~Lock() { pthread_mutex_unlock(mutex); }
};

void closeFd(int& fd) {
    if (fd >= 0) {
        close(fd);
        fd = -1;
    }
}

void stopWarm() {
    if (gWarm.pid > 0) {
        kill(gWarm.pid, SIGKILL);
        waitpid(gWarm.pid, 0, 0);
        gWarm.pid = 0;
    }
    closeFd(gWarm.inFd);
    closeFd(gWarm.outFd);
    closeFd(gWarm.errFd);
    gWarm.pending.clear();
    gWarm.python.clear();
    gWarm.answered = false;
}

struct StopWarmAtExit {
    ~StopWarmAtExit() { stopWarm(); }
};

StopWarmAtExit gStopWarmAtExit;

long long nowMs() {
    timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        return 0;
    return static_cast<long long>(ts.tv_sec) * 1000LL +
        static_cast<long long>(ts.tv_nsec / 1000000L);
}

std::string lastLine(const std::string& text) {
    std::string current;
    std::string kept;
    for (size_t i = 0; i < text.size(); ++i) {
        if (text[i] == '\n' || text[i] == '\r') {
            if (!current.empty())
                kept = current;
            current.clear();
            continue;
        }
        current.push_back(text[i]);
    }
    if (!current.empty())
        kept = current;
    if (kept.size() > 180)
        kept.resize(180);
    return kept.empty() ? std::string("worker exited") : kept;
}

bool writeAll(int fd, const std::string& data) {
    void (*previous)(int) = signal(SIGPIPE, SIG_IGN);
    size_t written = 0;
    bool ok = true;
    while (written < data.size()) {
        ssize_t count = write(fd, data.data() + written, data.size() - written);
        if (count < 0) {
            if (errno == EINTR)
                continue;
            ok = false;
            break;
        }
        if (count == 0) {
            ok = false;
            break;
        }
        written += static_cast<size_t>(count);
    }
    if (previous != SIG_ERR)
        signal(SIGPIPE, previous);
    return ok;
}

bool openPipe(int fds[2]) {
    if (pipe2(fds, O_CLOEXEC) != 0) {
        fds[0] = -1;
        fds[1] = -1;
        return false;
    }
    return true;
}

void closePipe(int fds[2]) {
    if (fds[0] >= 0)
        close(fds[0]);
    if (fds[1] >= 0)
        close(fds[1]);
    fds[0] = -1;
    fds[1] = -1;
}

bool startWarm(const std::string& python, std::string& error) {
    stopWarm();
    if (access(python.c_str(), X_OK) != 0) {
        error = "Python interpreter was not found";
        return false;
    }
    int inputPipe[2] = {-1, -1};
    int outputPipe[2] = {-1, -1};
    int errorPipe[2] = {-1, -1};
    if (!openPipe(inputPipe) || !openPipe(outputPipe) || !openPipe(errorPipe)) {
        closePipe(inputPipe);
        closePipe(outputPipe);
        closePipe(errorPipe);
        error = "could not start the worker";
        return false;
    }
    std::string pythonPath = libraryDirectory() + "/pythonpath";
    std::vector<std::string> envStore = childEnv(pythonPath);
    std::vector<char*> envp;
    for (size_t i = 0; i < envStore.size(); ++i)
        envp.push_back(&envStore[i][0]);
    envp.push_back(0);
    std::string arg0 = python;
    std::string arg1 = "-m";
    std::string arg2 = "librepycalc.calc.worker";
    char* argv[] = {&arg0[0], &arg1[0], &arg2[0], 0};

    posix_spawn_file_actions_t actions;
    posix_spawn_file_actions_init(&actions);
    posix_spawn_file_actions_adddup2(&actions, inputPipe[0], STDIN_FILENO);
    posix_spawn_file_actions_adddup2(&actions, outputPipe[1], STDOUT_FILENO);
    posix_spawn_file_actions_adddup2(&actions, errorPipe[1], STDERR_FILENO);
    if (inputPipe[0] > 2)
        posix_spawn_file_actions_addclose(&actions, inputPipe[0]);
    if (inputPipe[1] > 2)
        posix_spawn_file_actions_addclose(&actions, inputPipe[1]);
    if (outputPipe[0] > 2)
        posix_spawn_file_actions_addclose(&actions, outputPipe[0]);
    if (outputPipe[1] > 2)
        posix_spawn_file_actions_addclose(&actions, outputPipe[1]);
    if (errorPipe[0] > 2)
        posix_spawn_file_actions_addclose(&actions, errorPipe[0]);
    if (errorPipe[1] > 2)
        posix_spawn_file_actions_addclose(&actions, errorPipe[1]);

    pid_t pid = 0;
    int spawned = posix_spawn(&pid, python.c_str(), &actions, 0, argv, &envp[0]);
    posix_spawn_file_actions_destroy(&actions);
    close(inputPipe[0]);
    close(outputPipe[1]);
    close(errorPipe[1]);
    if (spawned != 0) {
        close(inputPipe[1]);
        close(outputPipe[0]);
        close(errorPipe[0]);
        error = "could not start the worker";
        return false;
    }
    gWarm.pid = pid;
    gWarm.inFd = inputPipe[1];
    gWarm.outFd = outputPipe[0];
    gWarm.errFd = errorPipe[0];
    gWarm.python = python;
    gWarm.pending.clear();
    gWarm.answered = false;
    int status = 0;
    if (waitpid(pid, &status, WNOHANG) == pid) {
        gWarm.pid = 0;
        error = "worker exited during start";
        stopWarm();
        return false;
    }
    return true;
}

WarmStatus warmTransact(
    const std::string& python,
    const std::string& request,
    std::string& output,
    std::string& error) {
    error.clear();
    output.clear();
    if (gWarm.pid <= 0 || gWarm.python != python) {
        if (!startWarm(python, error))
            return WARM_START_FAILED;
    } else {
        int status = 0;
        pid_t done = waitpid(gWarm.pid, &status, WNOHANG);
        if (done == gWarm.pid) {
            gWarm.pid = 0;
            if (!startWarm(python, error))
                return WARM_START_FAILED;
        }
    }
    std::string line = request;
    if (line.empty() || line[line.size() - 1] != '\n')
        line.push_back('\n');
    if (!writeAll(gWarm.inFd, line)) {
        bool first = !gWarm.answered;
        stopWarm();
        if (first || !startWarm(python, error) || !writeAll(gWarm.inFd, line)) {
            error = "worker exited";
            stopWarm();
            return WARM_START_FAILED;
        }
    }
    std::string acc = gWarm.pending;
    std::string errors;
    long long deadline = nowMs() + TIMEOUT_MS;
    bool dead = false;
    while (acc.find('\n') == std::string::npos && acc.size() < MAX_OUTPUT) {
        long long remain = deadline - nowMs();
        if (remain <= 0) {
            stopWarm();
            error = "TimeoutError: evaluation exceeded 10 seconds";
            return WARM_FAILED;
        }
        int waitMs = remain > 200 ? 200 : static_cast<int>(remain);
        pollfd fds[2];
        fds[0].fd = gWarm.outFd;
        fds[0].events = POLLIN;
        fds[1].fd = gWarm.errFd;
        fds[1].events = POLLIN;
        int ready = poll(fds, 2, waitMs);
        if (ready < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        if (ready > 0 && (fds[1].revents & (POLLIN | POLLHUP))) {
            char buf[1024];
            ssize_t count = read(gWarm.errFd, buf, sizeof(buf));
            if (count > 0) {
                errors.append(buf, static_cast<size_t>(count));
                if (errors.size() > 4096)
                    errors.erase(0, errors.size() - 4096);
            }
        }
        if (ready > 0 && (fds[0].revents & (POLLIN | POLLHUP))) {
            char buf[4096];
            ssize_t count = read(gWarm.outFd, buf, sizeof(buf));
            if (count > 0)
                acc.append(buf, static_cast<size_t>(count));
            else if (count == 0)
                dead = true;
        }
        if (gWarm.pid > 0) {
            int status = 0;
            pid_t done = waitpid(gWarm.pid, &status, WNOHANG);
            if (done == gWarm.pid) {
                gWarm.pid = 0;
                dead = true;
            }
        }
        if (dead && acc.find('\n') == std::string::npos)
            break;
    }
    size_t nl = acc.find('\n');
    if (nl == std::string::npos) {
        bool first = !gWarm.answered;
        stopWarm();
        if (acc.size() >= MAX_OUTPUT) {
            error = "the result is too large";
            return WARM_FAILED;
        }
        error = lastLine(errors);
        return first ? WARM_START_FAILED : WARM_FAILED;
    }
    output = acc.substr(0, nl);
    gWarm.pending = acc.substr(nl + 1);
    gWarm.answered = true;
    return WARM_OK;
}

css::uno::Any evaluateFormula(
    const css::uno::Reference<css::uno::XComponentContext>& context,
    const rtl::OUString& code,
    const css::uno::Sequence<css::uno::Any>& data) {
    std::string request = std::string("{\"code\":") + jsonEscape(ouToUtf8(code)) + ",\"arguments\":" + sequenceToJson(data) + "}";
    std::string failure;
    std::string output;
    {
        Lock lock(&gWarmLock);
        std::string python = choosePython(context);
        WarmStatus status = warmTransact(python, request, output, failure);
        if (status == WARM_START_FAILED) {
            failure.clear();
            output = runWorker(python, request, failure);
        }
    }
    if (!failure.empty())
        return errorAny(failure);
    try {
        Json body = Parse(output).run();
        const Json* ok = body.field("ok");
        if (!ok || ok->type != Json::BOOL)
            return errorAny("worker returned an invalid result");
        if (!ok->flag) {
            const Json* message = body.field("message");
            if (message && message->type == Json::STR)
                return errorAny(message->text);
            return errorAny("Python failed");
        }
        const Json* kind = body.field("kind");
        const Json* value = body.field("value");
        if (!kind || kind->type != Json::STR || !value)
            return errorAny("worker returned an invalid result");
        if (kind->text == "array")
            return jsonToAny(*value, false);
        return jsonToAny(*value, true);
    } catch (const std::exception& exc) {
        return errorAny(exc.what());
    }
}

typedef cppu::WeakImplHelper2<org::librepycalc::calc::XPy, css::lang::XServiceInfo> AddInBase;

class PyAddIn : public AddInBase {
public:
    explicit PyAddIn(const css::uno::Reference<css::uno::XComponentContext>& context)
        : context_(context) {}

    virtual css::uno::Any SAL_CALL py(
        const css::uno::Reference<css::beans::XPropertySet>&,
        const rtl::OUString& code,
        const css::uno::Sequence<css::uno::Any>& data) override {
        return evaluateFormula(context_, code, data);
    }

    virtual css::uno::Any SAL_CALL python(
        const css::uno::Reference<css::beans::XPropertySet>& caller,
        const rtl::OUString& code,
        const css::uno::Sequence<css::uno::Any>& data) override {
        return py(caller, code, data);
    }

    virtual rtl::OUString SAL_CALL getImplementationName() override {
        return utf8ToOu(IMPLEMENTATION);
    }

    virtual sal_Bool SAL_CALL supportsService(const rtl::OUString& name) override {
        return name == utf8ToOu(SERVICE);
    }

    virtual css::uno::Sequence<rtl::OUString> SAL_CALL getSupportedServiceNames() override {
        css::uno::Sequence<rtl::OUString> names(1);
        names[0] = utf8ToOu(SERVICE);
        return names;
    }

private:
    css::uno::Reference<css::uno::XComponentContext> context_;
};

css::uno::Reference<css::uno::XInterface> SAL_CALL createInstance(
    const css::uno::Reference<css::uno::XComponentContext>& context) {
    return static_cast<cppu::OWeakObject*>(new PyAddIn(context));
}

}

extern "C" SAL_DLLPUBLIC_EXPORT void* component_getFactory(
    const char* implementation, void*, void*) {
    if (!implementation || std::strcmp(implementation, IMPLEMENTATION) != 0)
        return 0;
    css::uno::Sequence<rtl::OUString> services(1);
    services[0] = utf8ToOu(SERVICE);
    css::uno::Reference<css::lang::XSingleComponentFactory> factory =
        cppu::createSingleComponentFactory(&createInstance, utf8ToOu(IMPLEMENTATION), services);
    factory->acquire();
    return factory.get();
}

extern "C" SAL_DLLPUBLIC_EXPORT sal_Bool component_writeInfo(void*, void* registryKey) {
    if (!registryKey)
        return true;
    try {
        css::uno::Reference<css::registry::XRegistryKey> root(
            static_cast<css::registry::XRegistryKey*>(registryKey));
        rtl::OUString path = rtl::OUString::createFromAscii("/") + utf8ToOu(IMPLEMENTATION) + rtl::OUString::createFromAscii("/UNO/SERVICES");
        css::uno::Reference<css::registry::XRegistryKey> key = root->createKey(path);
        key->createKey(utf8ToOu(SERVICE));
        return true;
    } catch (const css::uno::Exception&) {
        return false;
    }
}

extern "C" SAL_DLLPUBLIC_EXPORT void component_getImplementationEnvironment(
    char const** environment, void**) {
    *environment = "gcc3";
}
