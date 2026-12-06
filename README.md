# LibrePyCalc

**Python in LibreOffice Calc cells. Local, offline, open source.**

LibrePyCalc is a LibreOffice Calc extension that adds a `=PY()` formula. You write Python in a cell (or point at a cell that holds a script), pass it ranges, and get back a value or a table. Everything runs on your own machine. No account, no server, and no network needed.

> **Status: early (stage 2 of 7).** `=PY()` and `=PYTHON()` work with the Python standard library. NumPy/pandas, the sandbox, export, and Agent Mode are on the roadmap below. Tested on Linux with LibreOffice 24.2.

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

## How it works

- `=PY()` is a real Calc add-in, declared in `idl/org/librepycalc/calc/XPy.idl` and listed in the Function Wizard as `PY` and `PYTHON`.
- Your code runs in a **separate, short-lived Python process**. It gets the cell values as JSON, has no connection back to LibreOffice, and is stopped after 10 seconds.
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

28 tests cover the evaluator, the worker process, the agent message format, export filter names, and the package. When `soffice` and the SDK are installed, a smoke test installs the extension into a throwaway profile, runs LibreOffice headless, and checks real cell values. Otherwise that test is skipped.

## Roadmap

| Stage | What | Status |
| --- | --- | --- |
| 1 | Research, architecture, package skeleton | ✅ Done |
| 2 | `=PY()` with the standard library | ✅ Done |
| 3 | NumPy, pandas, SciPy, Matplotlib (from your own virtualenv), plots, Insert Python | Planned |
| 4 | Sandbox: source checks, macro-security gate, temp-only writes | Planned |
| 5 | Export to xlsx, csv, ods | Planned |
| 6 | Optional local supporter badges (never gate a feature) | Planned |
| 7 | **Agent Mode**: one JSON command interface (`execute(json) → json`) plus a CLI, so an AI agent can read ranges, write cells, insert Python, and export | Planned |

Agent Mode is designed so any local or hosted AI agent can drive Calc through one small, documented JSON protocol (`src/librepycalc/core/protocol.py`), with no dialogs and loopback-only connections.

## Layout

```text
src/librepycalc/core     evaluator and agent message format (no LibreOffice imports)
src/librepycalc/calc     Calc add-in, range conversion, worker, export filter names
src/librepycalc/agent    command-line adapter (stage 7)
src/librepycalc/writer|impress|draw   reserved for later
idl/                     the =PY() type definition
native/                  native return-value bridge
extension/               description, manifest, CalcAddIn.xcu
scripts/                 build and test runners
```

## Contributing

Issues and pull requests are welcome. Please keep each change small and include a test. Do not copy code from GPL projects (py4lo, WriterAgent) into this tree. Read them for ideas, then write your own.

## License

[MIT](LICENSE). LibreOffice is a trademark of The Document Foundation. This project is not affiliated with or endorsed by The Document Foundation.
