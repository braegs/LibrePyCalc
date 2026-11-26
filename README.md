# LibrePyCalc

LibrePyCalc is a LibreOffice Calc extension. It runs Python on the local machine from a cell formula, `=PY(...)`, and is structured so Writer, Impress, and Draw can share one core later.

`=PY()` and `=PYTHON()` run Python from the standard library in a child interpreter. A number or a string stays that value. A list is a matrix, entered as an array formula. A failure shows `#PY!` and a short message.

## Layout

- `src/librepycalc/core` — agent envelope, and later the membership ledger
- `src/librepycalc/calc` — Calc add-in and export filter names
- `src/librepycalc/writer`, `impress`, `draw` — reserved packages
- `src/librepycalc/agent` — reserved command-line adapter
- `idl/org/librepycalc/calc/XPy.idl` — the `=PY()` type, compiled by the build
- `extension/` — description, manifest, `CalcAddIn.xcu`, and the component bootstrap

## Build

```bash
python3 scripts/build_oxt.py
```

That writes `dist/LibrePyCalc.oxt`. When the LibreOffice SDK is installed, the script compiles the IDL with `unoidl-write` and registers the add-in. `--placeholder` writes the package without `=PY()`. `--release` stops if the SDK is missing.

## Formula

```text
=PY("1 + 1")
=PY("sum(data)"; A1:A10)
=PY(A1; B1:B10)
```

`A1` can hold several lines of Python. The argument separator is `;` or `,` according to the Calc locale. One range becomes `data` (a flat list for a row or a column, a list of rows for a table). Several ranges become a list. `None` is a blank cell. An empty list is blank. A flat list is one row, and a list of lists is a table. On LibreOffice 24.2 the table is shown by entering the formula as an array formula.

## Tests

```bash
python3 scripts/run_tests.py
```

The suite checks the evaluator, the worker, the envelope, the export filter names, and the extension zip. When `soffice` is installed it also installs the `.oxt` into a throwaway profile and reads cell values. A missing `soffice` skips that file.

## Docs

- [docs/RESEARCH.md](docs/RESEARCH.md) — LibrePythonista, py4lo, librepylot, LibrePy / WriterAgent, official add-ins, and ScriptForge
- [ARCHITECTURE.md](ARCHITECTURE.md) — registration, runtime, membership data, Agent Mode, export, and stages 2–7

Released under the MIT license. See [LICENSE](LICENSE).
