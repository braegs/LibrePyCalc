# LibrePyCalc

LibrePyCalc is a LibreOffice Calc extension. It runs Python on the local machine from a cell formula, `=PY(...)`, and is structured so Writer, Impress, and Draw can share one core later.

The current tree is stage 1 of that work: research, architecture, and a package that builds. Installing the result does not add `=PY()` yet.

## Layout

- `src/librepycalc/core` — agent envelope, and later the membership ledger
- `src/librepycalc/calc` — Calc add-in and export filter names
- `src/librepycalc/writer`, `impress`, `draw` — reserved packages
- `src/librepycalc/agent` — reserved command-line adapter
- `idl/org/librepycalc/calc/XPy.idl` — the `=PY()` type, compiled in stage 2
- `extension/` — files that go into the `.oxt` as they are

## Build

```bash
python3 scripts/build_oxt.py
```

That writes `dist/LibrePyCalc.oxt`. The file is a normal extension zip. It has a description, a license, and the Python package. It does not register a UNO component.

## Tests

```bash
python3 scripts/run_tests.py
```

The suite checks the envelope, the export filter names, and the placeholder package. It does not start LibreOffice.

## Docs

- [docs/RESEARCH.md](docs/RESEARCH.md) — LibrePythonista, py4lo, librepylot, LibrePy / WriterAgent, official add-ins, and ScriptForge
- [ARCHITECTURE.md](ARCHITECTURE.md) — registration, runtime, membership data, Agent Mode, export, and stages 2–7

Released under the MIT license. See [LICENSE](LICENSE).
