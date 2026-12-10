# LibrePyCalc

**Python in LibreOffice Calc cells. Local, offline, open source.**

LibrePyCalc is a LibreOffice Calc extension that adds a `=PY()` formula. You write Python in a cell (or point at a cell that holds a script), pass it ranges, and get back a value or a table. Everything runs on your own machine. No account, no server, and no network needed.

> **Status: early (stages 1–2 and 3a done, Agent Mode first version in).** `=PY()` and `=PYTHON()` work with the Python standard library, and with NumPy and pandas when you point `python_path` at a virtualenv. A first **Agent Mode** lets Grok propose changes to a selected range for you to approve. Plots, Insert Python, the sandbox, and export are on the roadmap below. Tested on Linux with LibreOffice 24.2.
>
> **Built with Grok.** Agent Mode talks to the xAI Grok API (`grok-4.7` by default, configurable). You bring your own key.

## Who it's for

**Let normal code do the math, and let the AI do the talking.** Number-crunching runs in Python on your own CPU: instant, free, deterministic, and private. AI models do the explaining instead of spending usage on arithmetic they often get wrong.

| | Grok users (online) | Omarchy / offline users |
| --- | --- | --- |
| Toolset | Agent Mode with the xAI API (✅ built) | `=PY()` / `=PYTHON()` in cells (✅ built) |
| Network / key | xAI API, your own key, only the selected range | None |
| Planned | Agent doorway (local CLI / MCP) so online agents delegate calculations to your machine; `=GROK()` | The same doorway in fully offline mode, so small local models (e.g. Qwen via llama.cpp) hand off math; Omarchy / Arch install note |

Details, a full comparison, and what's tested: [docs/USE-CASES.md](docs/USE-CASES.md).

## Quick look

```text
=PY("1 + 1")                    → 2
=PY("sum(data)"; A1:A10)        → the sum of A1:A10
=PY("sorted(data)"; A1:A10)     → the values sorted, as one row (enter as an array formula)
=PY(A1; B1:B10)                 → runs the script stored in A1 against B1:B10
```

- One range becomes `data`: a flat list for a row or column, a list of rows for a table. Several ranges become a list of those.
- A number or text comes back as that value. A flat list comes back as one row, a list of lists as a table (an array formula on LibreOffice 24.2).
- A multi-line script returns the value of its last line.
- `None` is a blank cell. An error shows as `#PY!` plus a short message.
- The argument separator is `;` or `,`, depending on your Calc locale.
- With NumPy and pandas installed in your virtualenv: `np_array(data)`, `df(data)`, and a returned DataFrame or array. See below.

## NumPy and pandas

The add-in itself never loads NumPy, pandas, SciPy, or Matplotlib. Those libraries run in the worker, from a virtualenv you choose. The standard library needs no virtualenv: `=PY("1 + 1")` works either way.

```bash
python3 -m venv ~/.venvs/librepycalc
~/.venvs/librepycalc/bin/python -m pip install numpy pandas
```

Tell LibrePyCalc which interpreter to use. `python_path` is the `python` file, not the `bin` directory. This writes `$UserInstallation/user/librepycalc/settings.json` and does not run pip. On Linux the profile is usually `~/.config/libreoffice/4` (the directory that contains `user/`). Use the profile LibreOffice is actually running with.

```bash
cd src
python3 -m librepycalc.calc.settings \
  --user-installation "$HOME/.config/libreoffice/4" \
  --python-path "$HOME/.venvs/librepycalc/bin/python"
```

The next formula uses that interpreter. You do not have to create the file by hand, and LibrePyCalc does not create it for you.

```text
=PY("np_array(data).sum()"; A1:A10)     → the sum, once NumPy imports
=PY("df(data, header=True)"; A1:B10)    → a DataFrame; the first row of the range is the column names
=PY("no_header(df(data))"; A1:B10)      → values only, no column-name row
```

- One range is `data`. Several ranges are a list, so use `np_array(data[0])` and `df(data[0])`.
- A returned DataFrame is a table whose **first row is the column names**. The index is left out. `no_header(frame)` omits that row. A Series comes back as one row of values.
- `NaN`, pandas `NA` / `NaT`, and `None` are empty cells.
- If the library is missing, the cell shows a `python_error` that names `python_path` and the command `python -m pip install numpy` (or `pandas`, `scipy`, `matplotlib`). LibrePyCalc does not run that command.

## Agent Mode (Grok)

Select a range, ask a question, and Grok proposes what to write into your sheet. **You see every change before anything is written.**

```bash
# 1. Start LibreOffice with a local-only UNO port (once per session)
soffice --calc --accept='socket,host=127.0.0.1,port=2002;urp;'

# 2. From a clone of this repo (needs Python with the `uno` module, e.g. python3-uno)
cd src
python3 -m librepycalc.agent ask --range A1:B10 --prompt "Put the total of column B in C1 and explain it"
python3 -m librepycalc.agent ask --range A1:B10 --prompt "..." --dry-run   # preview only, never writes
python3 -m librepycalc.agent status                                        # is a key configured?
```

You will see Grok's explanation, a list like `C1: None -> 42`, and any Python it suggests. Type `y` to write the cells, or anything else to cancel.

### Key setup

Get an API key from the xAI console, then use **one** of:

```bash
export XAI_API_KEY="your-key"        # simplest
```

or a file **outside this repo**, `~/.config/librepycalc/grok.json` (or the path in `LIBREPYCALC_CONFIG`):

```json
{"api_key": "your-key", "model": "grok-4.7", "timeout": 60}
```

Optional: `XAI_MODEL`, `XAI_BASE_URL` (must be `https://`, or a loopback address for a local server), `XAI_TIMEOUT`. The key is never written to a sheet, log, or error message. **With no key set, nothing is sent anywhere** and you get a plain error.

### What it will and won't do

- Sends **only the range you select** and your request to the xAI API. Nothing else from your document leaves the machine.
- Cells are written as **plain numbers or text only**. A reply like `=PY("...")` is stored as text, not as a formula, so it cannot run.
- Python that Grok suggests is **shown for you to read and never run** by Agent Mode.
- Limits: 500 cells per proposal, a request timeout (60 s default), and a loopback-only connection to LibreOffice.
- Not yet: a `=GROK()` cell function and a menu entry (see the roadmap). Chat Completions is used because it is the widely compatible format; xAI recommends its newer Responses API, which is a possible future switch.

Tests use a mocked HTTP layer, so no key is needed to run them.

## How it works

- `=PY()` is a real Calc add-in, declared in `idl/org/librepycalc/calc/XPy.idl` and listed in the Function Wizard as `PY` and `PYTHON`.
- Your code runs in a **separate Python process**, reused across formulas. Each call still starts with a fresh set of names. The process is stopped and replaced if a call runs longer than 10 seconds, if it dies, or if `python_path` changes. It has no connection back to LibreOffice. If that process cannot be started, the formula runs in a one-shot process instead.
- A small native library (`native/PyAddIn.cxx`) hands tables back to Calc in the shape Calc expects.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the design and [docs/RESEARCH.md](docs/RESEARCH.md) for prior art (LibrePythonista, py4lo, librepylot, WriterAgent, ScriptForge).

## ⚠️ Security

A `=PY()` formula runs Python code with your user's permissions. The sandbox (stage 4) is **not built yet**. Until it is:

- **Do not open spreadsheets from people you don't trust** while LibrePyCalc is installed.
- Treat a spreadsheet that uses `=PY()` like a script you are about to run.

See [SECURITY.md](SECURITY.md) to report a problem.

## Build and install

Requirements: LibreOffice 7.6 or newer, Python 3, and for the full build the LibreOffice SDK (`unoidl-write`) and `g++`.

```bash
python3 scripts/build_oxt.py              # writes dist/LibrePyCalc.oxt
python3 scripts/build_oxt.py --release    # fails if the SDK or g++ is missing
python3 scripts/build_oxt.py --placeholder  # package without =PY(), no SDK needed
```

If LibreOffice is not on the default path, set `LIBREOFFICE_PREFIX`.

Install: **Tools → Extension Manager → Add…** and pick `dist/LibrePyCalc.oxt`, then restart LibreOffice.

## Tests

```bash
python3 scripts/run_tests.py
```

81 tests cover the evaluator, settings and interpreter selection, the warm worker, NumPy/pandas conversion, the agent message format, export filter names, the package, and Agent Mode (with a mocked Grok API). NumPy and pandas tests are skipped when those libraries are not installed. When `soffice` and the SDK are installed, a smoke test installs the extension into a throwaway profile, runs LibreOffice headless, and checks real cell values. Otherwise that test, and the compiled-package test, are skipped.

## Roadmap

| Stage | What | Status |
| --- | --- | --- |
| 1 | Research, architecture, package skeleton | ✅ Done |
| 2 | `=PY()` with the standard library | ✅ Done |
| 3a | Virtualenv `python_path`, warm worker, NumPy and pandas values | ✅ Done |
| 3b | Matplotlib plots as images, Insert Python | Planned |
| 4 | Sandbox: source checks, macro-security gate, temp-only writes | Planned |
| 5 | Export to xlsx, csv, ods | Planned |
| 6 | Optional local supporter badges (never gate a feature) | Planned |
| 7a | **Agent Mode with Grok**: read a range, get a proposal, approve, write (command line) | ✅ First version |
| 7b | `=GROK()` cell function, a menu entry, and the `execute(json) → json` interface for other agents | Planned |
| 8 | **Local calculator for agents (CLI / MCP doorway)**: online agents (Grok Bot and others) and offline local models delegate calculations to the local machine; offline mode needs no network or key. Requires the stage 4 sandbox first. | Planned |

The longer-term plan for Agent Mode is one small, documented JSON protocol (`src/librepycalc/core/protocol.py`) that any local or hosted AI agent can use, with no dialogs and loopback-only connections.

## Layout

```text
src/librepycalc/core     evaluator and agent message format (no LibreOffice imports)
src/librepycalc/calc     Calc add-in, range conversion, worker, export filter names
src/librepycalc/agent    Agent Mode: Grok client, proposals, approval, command line
src/librepycalc/writer|impress|draw   reserved for later
idl/                     the =PY() type definition
native/                  native return-value bridge
extension/               description, manifest, CalcAddIn.xcu
scripts/                 build and test runners
```

## Contributing

Issues and pull requests are welcome. Please keep each change small and include a test. Do not copy code from GPL projects (py4lo, WriterAgent) into this tree. Read them for ideas, then write your own.

## Contributing and community

- [CONTRIBUTING.md](CONTRIBUTING.md): how to send a change, including **pull requests made with AI agents** (Grok, Grok Build, or local models)
- [AGENTS.md](AGENTS.md): instructions for coding agents
- Want to connect your own agent or local AI? Open an **Agent integration proposal** issue.
- Questions and show-and-tell: [Discussions](https://github.com/braegs/LibrePyCalc/discussions)
- Support the project: [GitHub Sponsors](https://github.com/sponsors/braegs). It's donation-only, and no feature is ever locked.
- [Code of Conduct](CODE_OF_CONDUCT.md)

## License

[MIT](LICENSE). LibreOffice is a trademark of The Document Foundation. This project is not affiliated with or endorsed by The Document Foundation.
