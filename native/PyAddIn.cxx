/* Calc calls this library for =PY() and =PYTHON().

   A Python UNO method can return a number or a string as any. A tuple comes
   back as sequence<any>, and Calc only stores a matrix when the any really
   contains sequence<sequence<any>>. This library builds that any. The user's
   source still runs in the Python worker, which does not import uno.
*/

#include "sal/config.h"

#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <stdexcept>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <string>
#include <sys/wait.h>
#include <unistd.h>
#include <utility>
#include <vector>

#include "com/sun/star/beans/XPropertySet.hpp"
#include "com/sun/star/lang/XServiceInfo.hpp"
#include "com/sun/star/lang/XSingleComponentFactory.hpp"
#include "com/sun/star/registry/XRegistryKey.hpp"
#include "com/sun/star/uno/XComponentContext.hpp"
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

std::string runWorker(const std::string& request, std::string& error) {
    std::string root = libraryDirectory();
    std::string pythonPath = root + "/pythonpath";
    std::string python = "/usr/bin/python3";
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

    std::vector<std::string> envStore;
    for (char** item = environ; item && *item; ++item) {
        std::string entry(*item);
        if (entry.compare(0, 13, "URE_BOOTSTRAP=") == 0)
            continue;
        if (entry.compare(0, 9, "UNO_PATH=") == 0 || entry.compare(0, 4, "UNO_") == 0)
            continue;
        if (entry.compare(0, 11, "PYTHONPATH=") == 0)
            continue;
        if (entry.compare(0, 14, "PYTHONSTARTUP=") == 0)
            continue;
        envStore.push_back(entry);
    }
    envStore.push_back("PYTHONPATH=" + pythonPath);
    envStore.push_back("PYTHONDONTWRITEBYTECODE=1");
    envStore.push_back("PYTHONIOENCODING=utf-8");
    envStore.push_back("PYTHONNOUSERSITE=1");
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

css::uno::Any evaluateFormula(const rtl::OUString& code, const css::uno::Sequence<css::uno::Any>& data) {
    std::string request = std::string("{\"code\":") + jsonEscape(ouToUtf8(code)) + ",\"arguments\":" + sequenceToJson(data) + "}";
    std::string failure;
    std::string output = runWorker(request, failure);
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
    explicit PyAddIn(const css::uno::Reference<css::uno::XComponentContext>&) {}

    virtual css::uno::Any SAL_CALL py(
        const css::uno::Reference<css::beans::XPropertySet>&,
        const rtl::OUString& code,
        const css::uno::Sequence<css::uno::Any>& data) override {
        return evaluateFormula(code, data);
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
