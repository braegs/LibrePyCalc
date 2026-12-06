# Research: Python in LibreOffice Calc

Notes for LibrePyCalc, gathered in November 2026 from the project repositories and the LibreOffice and Apache OpenOffice documentation linked below. Context.dev was not usable in this environment (its MCP server requires an OAuth sign-in), so each claim is tied to a primary page rather than to a search snippet.

LibrePyCalc needs a real Calc formula, `=PY(...)`, that runs locally, can see NumPy, pandas, Matplotlib, and SciPy when they are installed, reads ranges, returns values and arrays, accepts a multi-line script, and reports errors in the cell. The projects below already cover pieces of that. The ones that match the formula shape are the ones to copy the *pattern* from. None of them should be vendored: py4lo and WriterAgent are GPL-3.0, and LibrePythonista is Apache-2.0 with a large bundled stack we do not want to ship.

## LibrePythonista

- Repository: <https://github.com/Amourspirit/python_libre_pythonista_ext>
- Extension listing (release noted there as 2025-08-05): <https://extensions.libreoffice.org/en/extensions/show/99231>
- Cell editor, installed as a dependency of the extension: <https://github.com/Amourspirit/python-librepythonista-python-editor>
- Formula return-type bug: <https://github.com/Amourspirit/python_libre_pythonista_ext/issues/60>

LibrePythonista is a Calc extension for interactive Python in a spreadsheet. The user inserts a Python formula from a menu, toolbar button, or shortcut, then edits the source in a separate window. Inside that source, `lp("A1")`, `lp("B1:C5")`, and `lp("MyRange", headers=True)` read cells, ranges, and named ranges. `collapse=True` drops trailing empty rows so a data frame grows when rows are appended. Pandas, Matplotlib, and NumPy are the advertised libraries. Execution is local. The project is built on OOO Development Tools, and the extension bundles those libraries plus its own pip-style package manager, so the user does not install OOO Development Tools, pandas, or NumPy separately. The listing says it is still in beta.

The formula it actually registers is not `=PY(code)`. An issue comment shows the cell formula as `=PY.C(SHEET(),CELL("ADDRESS"))`, with the script stored beside that formula. The IDL method returns `sequence< sequence< any > >` for every result:

```idl
sequence< sequence< any > > pyc( [in] long sheetIdx, [in] string cAddress, [in] any extras);
```

That always-array return makes a one-cell string fail an ordinary comparison such as `=A1="OK"`. The same thread's workarounds (`EXACT`, `TRIM`, concatenation) are symptoms of the return type, not of Python.

It also refuses to run sheet Python until macros are enabled for the document.

Reuse:

- A helper with the `lp()` shape for ranges, headers, and trailing-empty collapse. That is a good user-level API inside the Python cell.
- A separate editor for multi-line code. Calc formula text is a poor editor.
- Local execution, stated plainly, as the privacy story.
- A macro-security gate before untrusted documents run Python.

Leave behind:

- The menu-inserted `PY.C(SHEET(), CELL("ADDRESS"))` formula. LibrePyCalc's public formula is `=PY(...)`.
- Returning every value as a sequence of sequences. Scalars stay scalars.
- Bundling NumPy, pandas, and a pip manager inside the `.oxt`. The download is large, the wheels are per platform, and they have to match whatever Python LibreOffice is using.
- OOO Development Tools as a required layer. The add-in can call UNO directly.
- Running those C extensions inside the LibreOffice process. A native crash takes the whole office down.

## py4lo

- Repository: <https://github.com/jferard/py4lo>
- Quick start: <https://github.com/jferard/py4lo/blob/master/QuickStart.rst>
- Basic-to-Python notes, including the `src/main` and `src/test` split: <https://github.com/jferard/py4lo/blob/master/From_LO_Basic_to_Python.rst>

py4lo (Python For LibreOffice) is a toolkit for writing Python macros and embedding them in a Calc or Writer document. It targets Python 3.8 or newer. The workflow is Maven-like: sources live under `src/main`, tests under `src/test`, and a command line packs the scripts into an ODS, opens it, and can attach a button per entry function. Directives such as `# py4lo: entry` and `# py4lo: embed lib py4lo_helper` tell the packer what to copy. `XSCRIPTCONTEXT` exists only in the entry script, so helpers receive it as an argument. The library covers cells, sheets, filters, dialogs, and an ODS reader that parses the zip without starting LibreOffice. The author notes that on Linux the script provider is the `libreoffice-script-provider-python` package, and that the quickstarter can keep a stale import until `soffice` is killed.

The license is GPL-3.0. The library modules carry a classpath exception, which is a linking permission, not a reason to copy them into an MIT tree.

Reuse:

- Keep domain code free of UNO so unit tests run without `soffice`. py4lo's three-tier layout (domain, data, presentation) is the right instinct.
- Treat "open the document once and keep editing" as a development loop, not as the product. Headless `soffice` plus a throwaway profile is the test loop.
- Remember that a long-lived office process caches Python imports. Tests need a fresh profile or a restarted process.

Leave behind:

- Embedding macros inside each spreadsheet. LibrePyCalc is one installed extension, not a document-bound script pack.
- The GPL library. Reimplement the small helpers we need.
- Dialog factories. Agent Mode is not a dialog product, and `=PY()` has nowhere to show a message box during recalculation.

## librepylot

- Repository: <https://github.com/jsbueno/librepylot>
- Last release called out by the project, 0.7, tested on LibreOffice 4.2: <https://github.com/jsbueno/librepylot/releases/tag/0.7>

librepylot is a small `.oxt` that registers two Calc formulas. `pyeval` evaluates one Python expression. `pyexec` runs a program. The README is explicit that a formula cell cannot hold a real line break, so a multi-line script lives in another cell and `=pyexec` points at it. Scripts use a global `S` wrapper, where `S[0]["B2"] = "some text"` writes the first sheet. On Linux the code imports whatever the LibreOffice Python can see; on Windows the packages have to be installed into the Python that ships with the office. The README also says to turn off smart-quote autocorrect or the formula is rewritten as the user types. The release is from 2014. The GitHub license field is "Other"; treat the sources as reference only.

Reuse:

- Two lessons that are still true: a formula is the right surface, and multi-line source belongs in a cell the formula references.
- The autocorrect warning. Curly quotes and auto-capitalization still corrupt Python typed into a cell. An editor that writes the formula avoids that.

Leave behind:

- The `S[...] = ...` object. Writing cells as a side effect of calculating a formula fights Calc's dependency model and is hard to explain when a sheet recalculates. LibrePyCalc returns values. Writes go through Agent Mode, which is an explicit command.
- In-process imports of whatever the system Python happens to have. That works on some Linux packages and fails on the Windows and macOS builds, which ship their own interpreter.
- The 2014 code itself. The UNO add-in pattern is still valid; this implementation is not a base to fork.

## LibrePy and WriterAgent

- Repository: <https://github.com/KeithCu/writeragent>
- `=PY()` behavior, the IDL, and the out-of-process worker: <https://github.com/KeithCu/writeragent/blob/master/docs/enabling_numpy_in_libreoffice.md>
- Current IDL: <https://github.com/KeithCu/writeragent/blob/master/extension/idl/XPythonFunction.idl>
- Invariants for anyone editing that tree, including the UNO test harness: <https://github.com/KeithCu/writeragent/blob/master/AGENTS.md>
- Early add-in wiring (`unoidl-write`, `CalcAddIn.xcu`, manifest entries): <https://github.com/KeithCu/writeragent/commit/f70421a5c529682493f12b52ff27b13d95226420>

WriterAgent is a GPL-3.0 LibreOffice extension (Python plus UNO) aimed at LibreOffice 24.8 or newer. It ships as three `.oxt` packages, and the project says to install only one at a time. LibrePy is the Python subset: a runtime, `=PY()`, NumPy, pandas, SymPy, an editor, and Jupyter open support, without the chat agent. WriterAgent adds the sidebar agent, `=PROMPT()`, and an MCP server. LibreHarper is a grammar checker. The split is the useful packaging idea: a shared implementation, more than one installable package, and no stacking of two packages that register the same functions.

The Calc function is a real add-in. The IDL at the time of this note is:

```idl
any python( [in] com::sun::star::beans::XPropertySet caller,
             [in] string code,
             [in] sequence< any > data );
any py( [in] com::sun::star::beans::XPropertySet caller,
         [in] string code,
         [in] sequence< any > data );
```

`=PY()` and `=PYTHON()` are the same function. The doc says some ODS fixtures use `=PYTHON()` because an xlsx import lowercases custom add-in names. The user-facing arguments are the code and an optional data sequence. The `XPropertySet` is the calling document; Calc passes it, and the formula the user types does not include it. A cell reference is legal as the code argument because the parameter type is `string` and Calc coerces the cell's text: `=PY(A1; B1:B10)` runs the script stored in A1. That is the multi-line path that does not depend on newline characters inside a formula literal.

NumPy and similar stacks run in a child process started from a user-supplied virtualenv (`venv_worker.py`), not inside LibreOffice's interpreter. The stated reason is crash isolation. Sandbox switches for network, filesystem, subprocess, and extra modules default to off. The same document says the external compute service does not honor those flags yet, which is a gap to avoid copying: a flag that the worker ignores is worse than no flag.

The build compiles each interface with `unoidl-write`, passing LibreOffice's `types.rdb` and `offapi.rdb`, and lists the `.rdb` in `META-INF/manifest.xml` as `application/vnd.sun.star.uno-typelibrary;type=RDB`. The Python file is listed as `application/vnd.sun.star.uno-component;type=Python`. Display names live in `CalcAddIn.xcu`.

Their agent is a chat sidebar with tool calls. That is a different product from LibrePyCalc's Agent Mode, which is a JSON command API with status codes and no dialogs. Reuse the packaging and the formula lessons, not the chat stack.

Reuse:

- IDL compiled with `unoidl-write`, a Python implementation of `com.sun.star.sheet.AddIn`, and `CalcAddIn.xcu` for the Function Wizard strings.
- A `string` code parameter plus a trailing `sequence<any>` so both a literal and a cell reference work, and so several ranges can follow.
- A second programmatic name (`python` beside `py`) so a lowercased xlsx round trip still finds the function.
- An out-of-process interpreter for numeric libraries, with a fresh namespace per evaluation unless the user later asks for a session.
- Return type `any`, so a number stays a number and a table is a nested sequence.
- One `.oxt` for this product. A later Writer package can be a second build that shares `src/librepycalc/core` and does not register `=PY()`.

Leave behind:

- The GPL sources. Read them, do not copy them.
- Bundled editors, Jupyter import, OCR, grammar checking, and the sidebar chat.
- A sandbox configuration that the worker does not enforce.
- Installing beside WriterAgent or LibrePy. Both want the `=PY()` name. LibrePyCalc should document that conflict once `=PY()` exists.

## Official Calc add-ins (IDL, the type library, XAddIn)

- AddIn service, including the legal parameter and return types: <https://api.libreoffice.org/docs/idl/ref/servicecom_1_1sun_1_1star_1_1sheet_1_1AddIn.html>
- `XAddIn`, the localization methods and the category names: <https://api.libreoffice.org/docs/idl/ref/interfacecom_1_1sun_1_1star_1_1sheet_1_1XAddIn.html>
- Python add-in walkthrough (DoobieDoo), including `unohelper.ImplementationHelper` and the `com.sun.star.sheet.AddIn` service name: <https://wiki.openoffice.org/wiki/Calc/Add-In/Python_How-To>
- A complete add-in, including the service that exports the function interface plus `XAddIn`: <https://wiki.openoffice.org/wiki/Calc/Add-In/CompleteAddIn>
- `unoidl-write`, which replaces `idlc` and `regmerge`, and `uno-skeletonmaker calc-add-in`: <https://api.libreoffice.org/docs/tools.html>
- Why the new `.rdb` needs LibreOffice 4.1 or newer, and how registries are passed: <https://docs.libreoffice.org/unoidl.html> and <https://lists.freedesktop.org/archives/libreoffice/2022-December/089704.html>
- Minimal Python extension layout (`description.xml`, `META-INF/manifest.xml`, `pkg-description/`, `registration/license.txt`): <https://dev.blog.documentfoundation.org/2023/11/25/libreoffice-extensions-with-python-part-1/>

A spreadsheet function that Calc parses, recalculates, and lists in the Function Wizard is an add-in service. The service implements one or more interfaces of functions and is published as `com.sun.star.sheet.AddIn`. The AddIn service page is the contract for types. Parameters may be `long`, `double`, `string`, two-dimensional sequences of those, `any`, `any[][]`, a trailing `any[]` for varargs, one `XPropertySet` for the calling document, or an `XCellRange`. Return types are the same scalars and sequences, `any`, or `XVolatileResult`. An omitted optional `any` arrives as void. That is why optional arguments in the DoobieDoo example are declared `any`.

`XAddIn` is the older way to supply the display name, argument names, description, and category (`Add-In`, `Mathematical`, and so on). Current extensions put those strings in `CalcAddIn.xcu` instead of hand-coding `getDisplayFunctionName`. `uno-skeletonmaker calc-add-in` can generate a skeleton; its `--backward-compatible` mode also implements the old `XAddIn` methods. Stage 2 should start with the configuration file. If a headless run shows an empty Function Wizard, implement `XAddIn` as well. Do not guess that both are required before that run.

The type library is produced by `unoidl-write`, not by `idlc`. A working invocation passes the office registries first and the output file last:

```text
unoidl-write types.rdb types/offapi.rdb XPy.idl XPy.rdb
```

The source reader ignores `#include` lines. The base types resolve because `offapi.rdb` is on the command line. The output format is the one LibreOffice has used since 4.1. `description.xml` should keep a `LibreOffice-minimal-version` at or above that floor. This project uses 7.6.

The manifest media types that matter later are:

- `application/vnd.sun.star.uno-typelibrary;type=RDB` for `XPy.rdb`
- `application/vnd.sun.star.uno-component;type=Python` for the implementation file
- `application/vnd.sun.star.configuration-data` for `CalcAddIn.xcu`

The stage 1 placeholder deliberately has none of those entries. An extension that points at a missing implementation fails during office startup.

Reuse this path for `=PY()`. It is the mechanism Calc already calls during recalculation, so dependency tracking comes from the formula arguments (the cell that holds the script, and the ranges passed as `data`) instead of from a listener we would have to maintain.

## ScriptForge

- Creating Python scripts with ScriptForge: <https://help.libreoffice.org/latest/en-US/text/sbasic/shared/03/sf_intro.html>
- Service list (Calc, UI, FileSystem, Dialog, and others): <https://help.libreoffice.org/latest/en-US/text/sbasic/shared/03/lib_ScriptForge.html>
- In-process scripts versus an external process on a pipe or socket: <https://help.libreoffice.org/latest/en-US/text/sbasic/python/running_scripts.html>
- Python module map: <https://docs.libreoffice.org/wizards/html/scriptforge_8py.html>

ScriptForge is the macro library shipped with LibreOffice. Python calls `CreateScriptService("Calc")` (or `UI`, `FileSystem`, and the rest). Names are case-insensitive. Dates become `datetime.datetime`. Arrays become tuples. An external interpreter can attach with `ScriptForge(hostname="localhost", port=2021)` after `soffice` is started with `--accept`. APSO (Alternative Script Organizer for Python) is the recommended interactive shell for that style of work. It is a developer tool, not a runtime dependency.

ScriptForge does not register spreadsheet functions. A `=PY()` implementation that called `CreateScriptService` on every cell would pull the Basic bridge into recalculation for no gain. Range reads in the add-in should use the values Calc already passed into the `any` sequence, plus direct UNO when the add-in must inspect the document. The external-process chapter is still the right test setup: `soffice --headless --accept='socket,host=127.0.0.1,port=...;urp;'`, then a Python that imports `uno`.

Leave ScriptForge off the formula path and out of Agent Mode. Agent Mode speaks the JSON envelope in `librepycalc.core.protocol`. It does not go through `MsgBox` or the Dialog service.

## Patterns to carry forward

| Need | Pattern | Source |
| --- | --- | --- |
| `=PY()` is a real formula | IDL add-in, `unoidl-write`, Python component, `CalcAddIn.xcu` | AddIn service, DoobieDoo, LibrePy |
| Multi-line scripts | Store the script in a cell and pass that cell as the `string` argument | librepylot, LibrePy |
| Ranges into Python | A small in-script helper, plus a `sequence<any>` of values Calc already evaluated | LibrePythonista's `lp()`, LibrePy's `data` argument |
| Scalars vs tables | Return `any`. A scalar is a scalar. A table is `any[][]`. | LibrePy IDL; the opposite of LibrePythonista issue 60 |
| NumPy, pandas, SciPy, Matplotlib | Child process, user virtualenv, missing imports reported as a cell error | LibrePy worker |
| Untrusted documents | Do not run until macro security allows it | LibrePythonista |
| Tests without a GUI | Pure tests for the core; `soffice` only for the UNO boundary, throwaway `UserInstallation` | py4lo's split; ScriptForge's socket chapter |
| Several apps later | One Python core, app packages beside it, one `.oxt` per app | LibrePy vs WriterAgent packaging |

## Patterns to leave behind

- GPL or Apache code dropped into this MIT tree. Write the small amount of UNO glue this project needs.
- A second listener that reimplements Calc's dependency graph.
- Cell writes performed while a formula is calculating.
- Wheels inside the `.oxt`, and a package manager that runs `pip` on install.
- Dialogs, sidebars, and chat as the way an agent drives the sheet.
- ScriptForge as the formula runtime.
- `idlc` / `regmerge`. Current SDKs ship `unoidl-write`.
