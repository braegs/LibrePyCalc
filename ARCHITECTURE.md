# LibrePyCalc architecture

Stage 1 decisions. Later stages implement them. The research behind the choices is in [docs/RESEARCH.md](docs/RESEARCH.md).

## Decisions

| Topic | Choice |
| --- | --- |
| Formula registration | IDL in `idl/org/librepycalc/calc/XPy.idl`, compiled with `unoidl-write` to an `.rdb`, implemented by a Python add-in, described in `CalcAddIn.xcu` |
| Python runtime | LibreOffice's Python for the add-in. User code in a child interpreter. |
| Scientific libraries | Not bundled. Imported from a virtualenv the user points at. The standard library needs no virtualenv. |
| Sandbox | Child process with no UNO bridge, a fresh namespace per call, a timeout, and a macro-security gate. Document the limit: this is not a jail. |
| Membership, donations, share links | A SQLite file in the LibreOffice user profile. No companion service. |
| Share link | `librepycalc://member/<token>`, resolved only in that profile. |
| Payments | The extension opens a link and records a confirmation. It does not process a payment or move money. |
| Agent Mode | One UNO method, `execute(json) -> json`, and a command-line tool that calls it. No second socket. No dialogs. |
| Export | `storeToURL` with the filter names in `librepycalc.calc.export_filters`. |
| Tests | `python3 scripts/run_tests.py` for pure Python. Headless `soffice` from stage 2, in a throwaway profile. |
| License | MIT. Do not copy py4lo or WriterAgent sources; both are GPL-3.0. |

## Modules

```text
src/librepycalc/
  core/       agent envelope; later the ledger, badges, share tokens
  calc/       add-in, range codec, worker client, export filters
  writer/     empty until a Writer package exists
  impress/    empty until an Impress package exists
  draw/       empty until a Draw package exists
  agent/      command-line adapter over the UNO method
idl/org/librepycalc/calc/XPy.idl
extension/    description, manifest, package blurb
scripts/build_oxt.py
scripts/run_tests.py
```

`core` does not import `uno`. That keeps membership math, the JSON envelope, and badge thresholds runnable under `scripts/run_tests.py`. `calc` is the only package that implements a spreadsheet function. `writer`, `impress`, and `draw` may later call `core` and their own UNO services. They do not each grow a ledger or a second agent protocol.

The stage 1 `.oxt` copies `src/librepycalc` to `pythonpath/librepycalc` inside the zip. LibreOffice puts `pythonpath` on `sys.path` for extension scripts. The placeholder manifest does not list a Python component, so office startup does not import the package.

Shipped code under `src/librepycalc` stays importable by the Python that LibreOffice 7.6 embeds. No `match` statements and no runtime use of `X | Y` unions. Stage 2 confirms that interpreter's version before the floor moves.

## How `=PY()` is registered

Calc only calls spreadsheet functions that are add-in services. A macro, a ScriptForge service, or a menu that writes a cell value can all run Python, and none of them is the formula `=PY(...)`. The registration path is the one in the AddIn service and in the LibrePy `XPythonFunction` IDL:

1. The interface in `idl/org/librepycalc/calc/XPy.idl` declares `py` and `python`.
2. Stage 2 compiles it with `unoidl-write`, passing the office type libraries first:

   ```text
   unoidl-write \
     "$LO/program/types.rdb" \
     "$LO/program/types/offapi.rdb" \
     idl/org/librepycalc/calc/XPy.idl \
     XPy.rdb
   ```

   On a typical Linux install `LO` is `/usr/lib/libreoffice` and the tool is `/usr/lib/libreoffice/sdk/bin/unoidl-write`. `LD_LIBRARY_PATH` includes `$LO/program`. The source reader ignores `#include` lines; `XPropertySet` resolves because `offapi.rdb` is on the command line. `idlc` and `regmerge` are not used. The `.rdb` is the new UNOIDL format (LibreOffice 4.1 and newer). `extension/description.xml` already requires LibreOffice 7.6.

3. The manifest gains three entries that the stage 1 placeholder intentionally omits:

   - `XPy.rdb` as `application/vnd.sun.star.uno-typelibrary;type=RDB`
   - the implementation module as `application/vnd.sun.star.uno-component;type=Python`
   - `CalcAddIn.xcu` as `application/vnd.sun.star.configuration-data`

4. The Python class is published with `unohelper.ImplementationHelper` under the implementation name `org.librepycalc.calc.PyAddIn` and the service name `com.sun.star.sheet.AddIn`.

5. `CalcAddIn.xcu` sets the English display name of `py` to `PY` and of `python` to `PYTHON`, category `Add-In`, with argument display names `Code` and `Data`. The configuration node name is the implementation name. Stage 2 adds this file. It is not in the placeholder, because a configuration entry without a component makes Calc look up a missing service.

`python` exists so a workbook that went through xlsx and came back with a lowercased function name still calculates. That behavior is documented on LibrePy's `=PY()` page.

### Signature

```idl
any py(
    [in] com::sun::star::beans::XPropertySet caller,
    [in] string code,
    [in] sequence< any > data );
```

`python` has the same parameters. `caller` is the spreadsheet document. The AddIn service allows one `XPropertySet` parameter for that document. Calc supplies it; the formula the user types does not. The examples below use `;` as the argument separator. Calc itself picks `;` or `,` from the locale. The add-in does not.

```text
=PY("1 + 1")
=PY("sum(data)"; A1:A10)
=PY(A1; B1:B10)
```

`code` is a string, so a reference to a cell that holds the script works. That is the multi-line path. Formula literals are a bad place for newlines, which is the constraint librepylot already hit. A short expression may still be a literal. An editor, when one exists, writes either the literal or the cell reference. It does not invent a second formula name.

`data` is a trailing `sequence<any>`, which the AddIn service defines as the varargs slot. Zero ranges are an empty sequence. Each range arrives as the value Calc already computed, usually a nested sequence. The worker turns that into lists (and, when pandas is importable, offers a data-frame helper). The worker does not receive live `XCellRange` objects.

The return type is `any` on purpose. A number, a string, or a boolean is returned as that scalar. A table is returned as a nested sequence, which is an `any[][]` inside the `any`. LibrePythonista's `sequence< sequence< any > >` return wraps scalars and breaks ordinary cell comparisons. Do not repeat that.

Errors during evaluation raise a UNO exception whose message is the Python traceback's last line, shortened. Calc shows that as a cell error. The add-in does not open a dialog. `None` becomes an empty string until a headless test shows that a void return stays blank; stage 3 locks the choice with that test.

Plots are not cell values. Stage 4 writes a PNG in the worker's temp directory, the parent anchors it as a graphic on the sheet, and the formula returns a short label such as the image name.

### Alternatives that were not chosen

| Alternative | Why it is not the registration path |
| --- | --- |
| ScriptForge `Calc` service | Macro API. It does not create a formula name. |
| A menu that stores Python next to a hidden formula, as LibrePythonista does with `PY.C` | The product formula is `=PY(code)`. Hiding the script behind `SHEET()` and `CELL("ADDRESS")` also makes the dependency list harder to see. |
| StarBasic user-defined functions that shell out to Python | Extra layer, weak array returns, and the same need for an add-in if the name is going to behave like a built-in. |
| Checking a prebuilt `.rdb` in without the IDL | The IDL is the reviewable source. The `.rdb` is a build output and stays gitignored. |
| Implementing `XAddIn` in Python and skipping `CalcAddIn.xcu` | The configuration file is the current place for display names. Stage 2 adds the Python `XAddIn` methods only if a headless run shows the Function Wizard still empty. |

## Python runtime and libraries

Two interpreters:

| Process | Interpreter | Runs |
| --- | --- | --- |
| LibreOffice | The Python that ships with that install (on some Linux packages, the system interpreter behind `libreoffice-script-provider-python`) | The add-in, the agent UNO service, export, the ledger |
| Worker | A virtualenv `python`, or LibreOffice's `python` when no virtualenv is set | The user's `=PY()` source |

The add-in never imports NumPy, pandas, Matplotlib, or SciPy. Those extensions are ABI-specific, and a fault in them kills `soffice` if they are loaded in-process. LibrePy moved them out of process for that reason. A Linux install that can import the distro's `python3-numpy` into LibreOffice is a special case, not the design.

Interpreter choice for the worker:

1. `python_path` in the user settings file, when it is set. This is the virtualenv interpreter, not the `bin` directory.
2. Otherwise the LibreOffice `python` binary next to `soffice`. Standard-library scripts run. `import numpy` fails with a message that names the settings key and a `pip install` command. The extension does not run `pip`.

The settings file is `$UserInstallation/user/librepycalc/settings.json`. Path substitution `$(user)` is that `user` directory, not the installation root. The extension does not create the file. `python -m librepycalc.calc.settings` is the helper that writes `python_path`; its `--user-installation` argument is the profile root (the parent of `user/`). It does not run pip. A missing file, invalid JSON, a directory, or a path that is not an executable file falls back to LibreOffice's Python.

The worker protocol is one JSON object per line on stdin and one JSON object per line on stdout. The object carries the source (`code`) and the `data` lists (`arguments`). The parent enforces the timeout; it is not a field in the document. The parent kills the process when the timeout fires. Stage 3a keeps one warm process and restarts it when it dies, when `python_path` changes, or when a call exceeds the timeout. If that process cannot be started, the call uses a one-shot process. Each call still gets a new globals dict, so a formula cannot depend on a previous cell's variables. A shared session is a later, explicit setting. It is not the default.

Missing optional libraries are a `python_error` (status code 3) naming the import. They are not an install failure. `=PY("1 + 1")` works with the standard library alone.

## Sandbox and security

The worker has no UNO context and no socket back to LibreOffice. It sees the values the parent put in the JSON document. It cannot walk other documents.

Default policy for the child, enforced by the parent that spawns it (stage 4), not by a configuration flag the child is free to ignore:

- No subprocesses. The child is started without a path to a helper that launches shells, and the source is rejected if it contains an `import` of `subprocess`, `socket`, `ctypes`, or `multiprocessing`. This is a source check plus the process boundary. It is not a kernel sandbox.
- Filesystem writes only under a per-evaluation temp directory that the parent deletes. Reads of the user's files are denied by the same source check on `open` and `pathlib`. A determined author can bypass a source check. Say that in the user docs.
- No network. The same limit applies: the check is honest about what it stops, which is accidental and casual use.
- Wall-clock timeout and a maximum stdout size. The parent kills the child and returns a cell error.

Documents run `=PY()` only when LibreOffice macro security would allow macros from that document. LibrePythonista's gate is the model. A formula that is blocked returns a cell error, not a dialog.

Agent Mode commands that write cells or export files are explicit. They are not folded into formula evaluation. A formula that tries to assign through a sheet object has no sheet object to assign through.

## Membership, donations, and share links

Default store: one SQLite file, `$UserInstallation/user/librepycalc/ledger.sqlite`. The extension creates it on first use in stage 6. There is no account server.

A companion service would be the only way to resolve a link on another computer. This project does not run one. Hosting, mail delivery, and a public member directory are out of scope, and the formula engine must work with the network off. The schema below keeps a stable `share_token` so a later service can register the same token without rewriting members. Until that service exists, the product docs say the link is local.

```text
members
  member_id              TEXT PRIMARY KEY   -- UUID
  email                  TEXT NOT NULL      -- stored lowercase; one row per email
  joined_at              TEXT NOT NULL      -- UTC ISO-8601
  status                 TEXT NOT NULL      -- unverified | active | disabled
  donation_total_cents   INTEGER NOT NULL   -- USD cents, derived from donations
  share_token            TEXT NOT NULL UNIQUE

donations
  donation_id            TEXT PRIMARY KEY
  member_id              TEXT NOT NULL
  amount_cents           INTEGER NOT NULL
  currency               TEXT NOT NULL      -- USD counts toward the badge
  method                 TEXT NOT NULL      -- xmoney | bitcoin | other
  note                   TEXT
  confirmed_at           TEXT NOT NULL
```

The badge is computed from `donation_total_cents`. It is not a stored column. There are four tiers (Bronze, Silver, Gold, Platinum); the thresholds are configuration, not part of the public design, and the badge is cosmetic only.

Joining writes the row immediately with status `unverified`. Nothing in `=PY()`, export, or Agent Mode reads that status to allow or deny the operation. A disabled member is a record the user marked locally. It still does not turn features off. Email is the human-readable key, including for an agent that supplies an address. Stage 6 does not send mail and does not prove the address. Status can move to `active` only through a local action the user takes.

### Payments

The extension does not process payments, hold a balance at a provider, or move money. There is no X Money API client and no Bitcoin node.

`settings.json` may contain a payment link for each method the user wants to offer:

- `xmoney`: a URL the user pasted
- `bitcoin`: an address or a BIP-21 URI
- `other`: any URL

Showing a donation action opens that link with the platform's default opener. The user comes back and confirms an amount and a method. The confirmation inserts a `donations` row and adds USD cents to the total. A non-USD confirmation is stored and does not change the badge; the user can confirm a separate USD amount if they want the badge to move. The docs say this in those words. A confirmed row is a note the user entered, not a receipt from a network.

### Share links

The link text is `librepycalc://member/<share_token>`.

What that means while the ledger is local:

- The scheme does not open a website. There is no host to answer it.
- On the profile that created the member, Agent Mode and a later UI resolve the token to the member row.
- On any other computer the same text is an opaque string. It does not reveal the email, the badge, or the donation total, and it does not create a member.
- Copying a spreadsheet does not copy the ledger. A token typed into a cell is just text.
- Rotating a link changes `share_token` and not `member_id`.

Calling this a public profile would be false. The user-facing docs use "local share link" and describe the limit above.

## Agent Mode

One implementation: a UNO service `org.librepycalc.agent.Agent` with a single method

```text
string execute([in] string json)
```

that returns one JSON object. The command-line tool `librepycalc-agent` (stage 7, package `librepycalc.agent`) connects to a LibreOffice process that was started with a localhost UNO acceptor, calls `execute`, and prints the response. It does not open a window. Menus, when they exist, call the same method.

A private TCP server inside the extension was rejected. LibreOffice already has an acceptor (`--accept='socket,host=127.0.0.1,port=2002;urp;'`). A second listener would need its own authentication story, and anything that can speak UNO to that port can already script the document. The acceptor stays on `127.0.0.1`. The CLI refuses a non-loopback host.

The envelope is `librepycalc.core.protocol`. Requests:

```json
{"id": "1", "command": "calc.insert_python", "args": {"sheet": "Sheet1", "cell": "B2", "code": "1 + 1"}}
```

Responses:

```json
{"id": "1", "ok": true, "status": "ok", "code": 0, "result": {"formula": "=PY(\"1 + 1\")"}}
```

```json
{"id": "1", "ok": false, "status": "python_error", "code": 3, "result": null, "error": {"message": "NameError: name 'foo' is not defined"}}
```

| Code | Status | When |
| --- | --- | --- |
| 0 | `ok` | The command ran |
| 1 | `bad_request` | Missing or invalid arguments |
| 2 | `not_found` | Sheet, cell, member, or file is missing |
| 3 | `python_error` | User source failed |
| 4 | `io_error` | Export or ledger I/O failed |
| 5 | `unsupported` | Unknown command, or a command this app does not implement |
| 6 | `denied` | Macro security or the sandbox policy refused |
| 100 | `internal` | Bug in the extension |

Command names, fixed in `COMMANDS`:

| Command | Args, when implemented |
| --- | --- |
| `calc.insert_python` | `sheet`, `cell`, `code`, optional `data_range` |
| `calc.read_range` | `sheet`, `range` |
| `calc.write_range` | `sheet`, `range`, `values` |
| `calc.export` | `path` ending in `.xlsx`, `.csv`, or `.ods` |
| `membership.status` | optional `email` or `share_token` |
| `membership.badge` | optional `email` or `share_token` |
| `membership.share_link` | optional `email` |

Unknown commands return code 5. They do not raise a dialog. Writer, Impress, and Draw later add names with their own prefix (`writer.`, `impress.`, `draw.`) in the same tuple. They do not add a second transport.

`calc.insert_python` writes a formula. It does not pop the code editor.

## Export

Export is `XStorable.storeToURL` on the spreadsheet document. `storeToURL` writes a copy and leaves the open document's URL alone. `storeAsURL` would retarget the document at the exported file, which is the wrong behavior for "give me an xlsx of this sheet".

Filter names, from the current Calc filter table (<https://help.libreoffice.org/latest/en-US/text/shared/guide/convertfilters.html>):

| Suffix | `FilterName` |
| --- | --- |
| `.xlsx` | `Calc MS Excel 2007 XML` |
| `.csv` | `Text - txt - csv (StarCalc)` |
| `.ods` | `calc8` |

`Calc Office Open XML` is the newer xlsx filter name on that same table. Stage 5 uses `Calc MS Excel 2007 XML` first, because that is the name with years of macro use behind it, and switches only if a file produced by the installed LibreOffice fails to open in current Excel. The property pairs are `librepycalc.calc.export_filters.store_properties`. `Overwrite` is its own property, set true.

CSV `FilterOptions` is `44,34,76,1,,0,false,true,true`:

| Token | Value | Meaning |
| --- | --- | --- |
| 1 | `44` | comma |
| 2 | `34` | double quote |
| 3 | `76` | UTF-8 (character-set index on the filter-options page) |
| 4 | `1` | first line |
| 5 | empty | no per-column format overrides |
| 6 | `0` | UI language |
| 7 | `false` | do not quote every text cell |
| 8 | `true` | numbers stored as numbers |
| 9 | `true` | save cell contents as shown |

The token grammar is the one on <https://wiki.openoffice.org/wiki/Documentation/DevGuide/Spreadsheets/Filter_Options>. That page warns that its *name* list is stale; the names in the table above come from the LibreOffice help page, and the token grammar is what stage 5 must re-check against the installed office. CSV export writes the active sheet, which is a property of this filter.

The exported file is the calculated values. It does not contain the LibrePyCalc extension. A person who opens the xlsx or csv in another spreadsheet gets numbers, text, and dates. They do not get a live `=PY()`.

## Tests

`python3 scripts/run_tests.py` discovers `tests/test_*.py` with the standard library's `unittest`. Stage 1 covers the JSON envelope, the export property pairs, the package imports, and the contents of the placeholder `.oxt`.

`tests/test_soffice_skeleton.py` is skipped. It records where the headless tests go. From stage 2, a test that needs office does this and nothing global:

```text
soffice --headless --nologo --nofirststartwizard --norestore \
  -env:UserInstallation=file:///tmp/librepycalc-profile \
  --accept='socket,host=127.0.0.1,port=2002;urp;'
```

Install the `.oxt` into that same profile with `unopkg add -f` while no other office process is using it. Drive the document with the LibreOffice `python` and `uno`, on `127.0.0.1` only. Delete the profile at the end. Do not point `UserInstallation` at the developer's real profile.

Pure tests stay the default. A missing `soffice` skips the UNO file; it does not fail `scripts/run_tests.py`. CI can install LibreOffice later without a new harness.

Formula tests in stage 2 set a known locale or accept both comma and semicolon separators. They assert the cell's computed value, not the localized formula string, except for one test that the formula name is `PY`.

## Build

`python3 scripts/build_oxt.py` writes `dist/LibrePyCalc.oxt`. The zip root contains `description.xml`, `META-INF/manifest.xml`, `pkg-description/pkg-description.en`, `registration/license.txt` (copied from `LICENSE`), and `pythonpath/librepycalc/`. The identifier inside the description is `org.librepycalc.extension`, version `0.1.0`.

Stage 2 extends this script: run `unoidl-write` when the SDK is present, fail the build when it is absent and the task is a release build, and add the three manifest lines listed above. A developer machine without the SDK can still build the placeholder, which is the stage 1 behavior.

The `.oxt` and the `.rdb` are gitignored.

## Stage plan

Each stage stays as small as stage 1. Do not pull the next stage's work forward.

### Stage 2 — register `=PY()` and evaluate the standard library

Done. `unoidl-write` compiles `XPy.idl` against both office registries. The `.oxt` registers `CalcAddIn.xcu`, `PyAddIn.py`, and `libpyaddin.so`. `=PY("1 + 1")` is the number 2. A row or column becomes a flat list named `data`; a table stays a list of rows. A scalar stays a scalar. A list is `sequence<sequence<any>>` inside the returned `any`, shown by an array formula on LibreOffice 24.2. A script can live in a cell. A failure is the cell text `#PY!` plus the exception summary. The child is one process per call and does not import `uno`. There is no editor and no ledger.

Headless run on LibreOffice 24.2.7, worker Python 3.12.3:

- The wizard names are `PY` and `PYTHON`. Calc stores the formula as `ORG.LIBREPYCALC.CALC.PYADDIN.PY`. Typing `=PY()` still calculates.
- A Python `bool` returned through the Python bridge becomes 0. The native entry returns 1 or 0.
- Calc drops the text of an add-in exception (`IllegalArgumentException` is Err:502, other exceptions are `#VALUE!`). `#PY!` is therefore the cell string. `ISERROR` does not see it.
- A void return is `#N/A`, so `None` is an empty string.
- The formula argument separator followed `;` even with `LANG=en_US.UTF-8`. Tests detect `,` or `;` and assert the computed value.
- The child is started with `PYTHONPATH` set to the extension `pythonpath` only. `URE_BOOTSTRAP` is not passed through. Each call is a new process; there is no warm worker and `settings.json` is not read.
- Shipped Python still avoids `match` and runtime `X | Y` unions. The 7.6 floor can move only after an older embedded interpreter is checked.

### Stage 3 — NumPy, pandas, plots, Insert Python

#### Stage 3a — `python_path`, warm worker, NumPy and pandas

Done. The worker reads `$UserInstallation/user/librepycalc/settings.json`. When `python_path` is an executable file, that interpreter runs the formula. Otherwise the worker uses the same default as stage 2 (the native add-in uses `/usr/bin/python3` when that file is executable; the Python client uses `find_python()`). The file is created only by `python -m librepycalc.calc.settings`. That helper does not run pip.

One warm process serves later calls. Each evaluation is one JSON line in (`code`, `arguments`) and one JSON line out. The parent kills the process when a call exceeds 10 seconds, when the process dies, or when `python_path` changes. The next call starts a new process. Each call still has a new namespace. If the warm process cannot be started, that call uses the stage 2 one-shot process.

NumPy arrays and scalar NumPy types, and pandas DataFrames and Series, become Calc values inside the worker. A DataFrame's first row is the column names. The index is not written. `no_header(frame)` omits the names. A Series is one row of values. NaN, pandas NA, NaT, and None are empty cells. `np_array(data)` and `df(data)` build those objects from a range; with several ranges the call is `np_array(data[0])` or `df(data[0])`. `df(data, header=True)` takes column names from the first row of that range. If NumPy, pandas, SciPy, or Matplotlib cannot be imported, the cell is a `python_error` naming the `python_path` key and `python -m pip install <package>`. The add-in process does not import those libraries. `=PY("1 + 1")` still needs only the standard library.

#### Stage 3b — plots and Insert Python

Still ahead: Matplotlib figures anchored on the sheet as images, not cell values, and `calc.insert_python`, which writes a formula and does not open an editor. Verify whether this Calc spills a matrix from a normal formula or still needs an array formula.

### Stage 4 — sandbox

The source checks and the macro-security gate from the sandbox section. The parent already kills the child after 10 seconds. A formula from a document whose macros are disabled does not run. The worker's working directory is still the office process's directory.

### Stage 5 — export

`calc.export` and a small API that calls `storeToURL` with `store_properties`. Headless tests open the xlsx, csv, and ods in a fresh office profile and read a known cell. Confirm the CSV token string against that LibreOffice version.

### Stage 6 — local membership

The SQLite ledger, badge thresholds, donation links, manual confirmation, and `librepycalc://member/<token>` resolution on this profile. Docs state, in the repository and in the extension description, that the extension does not process payments. No feature checks the badge.

### Stage 7 — Agent Mode

The UNO `execute` method and `librepycalc-agent`, covering every name in `COMMANDS`. The tool prints JSON and does not create a frame. Tests pipe a request and assert the status code. `writer`, `impress`, and `draw` stay empty.

## Notes that stage 2 needs

- The IDL file and the implementation name `org.librepycalc.calc.PyAddIn` are already chosen. Display names are `PY` and `PYTHON`.
- Do not add a `uno-component` or `CalcAddIn.xcu` manifest line until the Python class constructs.
- Pass both `types.rdb` and `types/offapi.rdb` to `unoidl-write`. A bare `unoidl-write XPy.idl XPy.rdb` writes the wrong registry.
- Return scalars as scalars.
- Keep `core` free of `uno`. The add-in class lives under `librepycalc.calc`.
- The placeholder tests assert that the manifest has no `uno-component` entry. Updating that assertion is part of registering the add-in.
- Argument separators are locale-dependent. Assert computed values in the headless test.
- Do not vendor LibrePy, WriterAgent, py4lo, or LibrePythonista. The GPL trees in particular cannot be copied into this MIT tree.

