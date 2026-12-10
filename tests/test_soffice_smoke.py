"""Headless Calc checks for ``=PY()``.

The extension is installed into a throwaway UserInstallation. Computed cell
values are what the test asserts. The argument separator is detected because
Calc picks comma or semicolon from the locale.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _soffice():
    found = shutil.which("soffice") or shutil.which("libreoffice")
    return found


class SofficeSmokeTest(unittest.TestCase):
    def test_py_formula_values(self):
        if os.environ.get("LIBREPYCALC_UNO") != "1":
            self._reexec()
            return
        self._run()

    def _reexec(self):
        office = _load_build().find_office()
        if _soffice() is None or office is None:
            self.skipTest(
                "soffice or the LibreOffice SDK is not installed. "
                "Install both to run this test."
            )
        program = office / "program"
        env = os.environ.copy()
        env["LIBREPYCALC_UNO"] = "1"
        env["URE_BOOTSTRAP"] = "vnd.sun.star.pathname:{0}".format(program / "fundamentalrc")
        env["LD_LIBRARY_PATH"] = str(program) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        env["PYTHONPATH"] = os.pathsep.join(
            [str(ROOT / "src"), str(program), env.get("PYTHONPATH", "")]
        )
        env["PYTHONNOUSERSITE"] = "1"
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "unittest",
                "tests.test_soffice_smoke.SofficeSmokeTest.test_py_formula_values",
            ],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            self.fail(
                "headless soffice test failed\n{0}\n{1}".format(completed.stdout, completed.stderr)
            )
        sys.stdout.write(completed.stdout)

    def _run(self):
        import uno
        from com.sun.star.beans import PropertyValue
        from com.sun.star.connection import NoConnectException

        build = _load_build()
        profile = tempfile.mkdtemp(prefix="librepycalc-profile-")
        work = tempfile.mkdtemp(prefix="librepycalc-soffice-")
        oxt = Path(work) / "LibrePyCalc.oxt"
        log_path = Path(work) / "soffice.log"
        proc = None
        doc = None
        desktop = None
        log_handle = None
        try:
            build.build(oxt, release=True)
            installation = Path(profile).resolve().as_uri()
            _checked(
                [
                    "unopkg",
                    "add",
                    "-f",
                    "--suppress-license",
                    "-env:UserInstallation={0}".format(installation),
                    str(oxt),
                ],
                env=_office_env(),
            )
            port = _free_port()
            log_handle = open(log_path, "w", encoding="utf-8")
            proc = subprocess.Popen(
                [
                    _soffice(),
                    "--headless",
                    "--nologo",
                    "--nofirststartwizard",
                    "--norestore",
                    "--nolockcheck",
                    "-env:UserInstallation={0}".format(installation),
                    "--accept=socket,host=127.0.0.1,port={0};urp;".format(port),
                ],
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                env=_office_env(),
                start_new_session=True,
            )
            ctx = _connect(uno, NoConnectException, port)
            desktop = ctx.ServiceManager.createInstanceWithContext(
                "com.sun.star.frame.Desktop", ctx
            )
            hidden = PropertyValue()
            hidden.Name = "Hidden"
            hidden.Value = True
            doc = desktop.loadComponentFromURL("private:factory/scalc", "_blank", 0, (hidden,))
            sheet = doc.getSheets().getByIndex(0)
            separator = _argument_separator(sheet)
            print("argument separator: {0}".format(repr(separator)))

            with self.subTest("formula name and scalar"):
                cell = sheet.getCellByPosition(0, 0)
                cell.setFormula('=PY("1 + 1")')
                doc.calculateAll()
                self.assertEqual(_snap(cell)["error"], 0, _snap(cell))
                self.assertAlmostEqual(_snap(cell)["value"], 2.0, places=6, msg=_snap(cell))
                formula = cell.getFormula().upper()
                self.assertIn("PY(", formula)
                self.assertNotIn("PYTHON(", formula)

            with self.subTest("scalar compares as a number"):
                cell = sheet.getCellByPosition(0, 1)
                cell.setFormula('=PY("2")=2')
                doc.calculateAll()
                self.assertEqual(_snap(cell)["error"], 0, _snap(cell))
                self.assertAlmostEqual(_snap(cell)["value"], 1.0, places=6, msg=_snap(cell))
                kind = sheet.getCellByPosition(1, 1)
                kind.setFormula('=TYPE(PY("2"))')
                number = sheet.getCellByPosition(2, 1)
                number.setFormula("=TYPE(1)")
                doc.calculateAll()
                self.assertEqual(_snap(kind)["error"], 0, _snap(kind))
                self.assertAlmostEqual(kind.getValue(), number.getValue(), places=6, msg=_snap(kind))

            with self.subTest("string scalar"):
                cell = sheet.getCellByPosition(0, 2)
                cell.setFormula('=PY("\'ok\'")="ok"')
                doc.calculateAll()
                self.assertEqual(_snap(cell)["error"], 0, _snap(cell))
                self.assertAlmostEqual(cell.getValue(), 1.0, places=6, msg=_snap(cell))

            with self.subTest("neighbor of a scalar stays empty"):
                anchor = sheet.getCellByPosition(0, 3)
                anchor.setFormula('=PY("2")')
                doc.calculateAll()
                neighbor = sheet.getCellByPosition(1, 3)
                self.assertEqual(neighbor.getFormula(), "")
                self.assertEqual(neighbor.getError(), 0)
                self.assertEqual(neighbor.getString(), "")

            with self.subTest("range input"):
                for index, number in enumerate((1, 2, 3, 4)):
                    sheet.getCellByPosition(4, index).setValue(number)
                cell = sheet.getCellByPosition(5, 0)
                cell.setFormula(
                    '=PY("sum(data)"{0}E1:E4)'.format(separator)
                )
                doc.calculateAll()
                self.assertEqual(_snap(cell)["error"], 0, _snap(cell))
                self.assertAlmostEqual(cell.getValue(), 10.0, places=6, msg=_snap(cell))

            with self.subTest("array output"):
                target = sheet.getCellRangeByName("A6:B7")
                target.setArrayFormula('=PY("[[10, 20], [30, 40]]")')
                doc.calculateAll()
                values = [
                    sheet.getCellByPosition(0, 5).getValue(),
                    sheet.getCellByPosition(1, 5).getValue(),
                    sheet.getCellByPosition(0, 6).getValue(),
                    sheet.getCellByPosition(1, 6).getValue(),
                ]
                self.assertEqual(
                    [round(item, 6) for item in values],
                    [10, 20, 30, 40],
                    [_snap(sheet.getCellByPosition(col, row)) for col, row in ((0, 5), (1, 5), (0, 6), (1, 6))],
                )

            with self.subTest("multi-line script in a cell"):
                sheet.getCellByPosition(0, 8).setString("x = 6\ny = 7\nx * y")
                cell = sheet.getCellByPosition(1, 8)
                cell.setFormula("=PY(A9)")
                doc.calculateAll()
                self.assertEqual(_snap(cell)["error"], 0, _snap(cell))
                self.assertAlmostEqual(cell.getValue(), 42.0, places=6, msg=_snap(cell))

            with self.subTest("python alias"):
                cell = sheet.getCellByPosition(0, 9)
                cell.setFormula('=PYTHON("4")')
                doc.calculateAll()
                self.assertEqual(_snap(cell)["error"], 0, _snap(cell))
                self.assertAlmostEqual(cell.getValue(), 4.0, places=6, msg=_snap(cell))
                self.assertIn("PYTHON(", cell.getFormula().upper())

            with self.subTest("readable #PY! error"):
                cell = sheet.getCellByPosition(0, 10)
                cell.setFormula('=PY("no_such_name")')
                doc.calculateAll()
                shown = cell.getString()
                self.assertIn("#PY!", shown, _snap(cell))
                self.assertIn("NameError", shown, _snap(cell))

            with self.subTest("worker has no uno module"):
                sheet.getCellByPosition(1, 11).setString(
                    "import sys\n'uno' not in sys.modules"
                )
                cell = sheet.getCellByPosition(0, 11)
                cell.setFormula("=PY(B12)")
                doc.calculateAll()
                self.assertEqual(_snap(cell)["error"], 0, _snap(cell))
                self.assertAlmostEqual(cell.getValue(), 1.0, places=6, msg=_snap(cell))

            with self.subTest("interpreter version"):
                cell = sheet.getCellByPosition(0, 12)
                cell.setFormula('=PY("import sys; sys.version.split()[0]")')
                doc.calculateAll()
                version = cell.getString()
                print("worker python: {0}".format(version))
                parts = [int(item) for item in version.split(".")[:2]]
                self.assertGreaterEqual(tuple(parts), (3, 8), _snap(cell))

            with self.subTest("display names"):
                found = _function_descriptions(ctx)
                print("function descriptions: {0}".format(found))
                self.assertIn("PY", found)
                self.assertIn("PYTHON", found)
                self.assertIn("Code", found["PY"])
                self.assertIn("Data", found["PY"])

            venv = Path.home() / ".venvs" / "librepycalc" / "bin" / "python"
            if venv.is_file() and os.access(str(venv), os.X_OK):
                with self.subTest("python_path selects the virtualenv"):
                    from librepycalc.calc.settings import write_settings

                    write_settings(profile, str(venv))
                    cell = sheet.getCellByPosition(0, 13)
                    cell.setFormula('=PY("import sys; sys.executable")')
                    doc.calculateAll()
                    shown = cell.getString()
                    print("worker executable: {0}".format(shown))
                    self.assertEqual(shown, str(venv), _snap(cell))
                    pandas = sheet.getCellByPosition(1, 13)
                    pandas.setFormula('=PY("import pandas; pandas.__name__")')
                    doc.calculateAll()
                    self.assertEqual(pandas.getString(), "pandas", _snap(pandas))
        finally:
            failed = sys.exc_info()[0] is not None
            if doc is not None:
                try:
                    doc.close(True)
                except Exception:
                    pass
            if desktop is not None:
                try:
                    desktop.terminate()
                except Exception:
                    pass
            if proc is not None:
                _stop(proc)
            if log_handle is not None:
                log_handle.close()
            if failed and log_path.is_file():
                text = log_path.read_text(encoding="utf-8", errors="replace")
                print(text[-5000:])
            shutil.rmtree(profile, ignore_errors=True)
            shutil.rmtree(work, ignore_errors=True)


def _load_build():
    import importlib.util

    path = ROOT / "scripts" / "build_oxt.py"
    spec = importlib.util.spec_from_file_location("build_oxt_smoke", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _office_env():
    env = os.environ.copy()
    env["LANG"] = "en_US.UTF-8"
    env["LC_ALL"] = "en_US.UTF-8"
    env["SAL_USE_VCLPLUGIN"] = "svp"
    return env


def _checked(cmd, env):
    completed = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=180)
    if completed.returncode != 0:
        raise AssertionError(
            "{0} failed ({1})\n{2}\n{3}".format(
                cmd[0], completed.returncode, completed.stdout, completed.stderr
            )
        )


def _free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _connect(uno, no_connect, port):
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext(
        "com.sun.star.bridge.UnoUrlResolver", local
    )
    url = "uno:socket,host=127.0.0.1,port={0};urp;StarOffice.ComponentContext".format(port)
    deadline = time.time() + 60
    last = None
    while time.time() < deadline:
        try:
            return resolver.resolve(url)
        except no_connect as exc:
            last = exc
            time.sleep(0.4)
        except Exception as exc:
            last = exc
            time.sleep(0.4)
    raise AssertionError("soffice did not accept a connection: {0}".format(last))


def _argument_separator(sheet):
    cell = sheet.getCellByPosition(20, 20)
    try:
        for separator in (",", ";"):
            cell.setFormula("=SUM(1{0}2)".format(separator))
            if cell.getError() == 0 and abs(cell.getValue() - 3.0) < 1e-9:
                return separator
        raise AssertionError("could not detect the formula argument separator")
    finally:
        cell.setString("")


def _snap(cell):
    return {
        "formula": cell.getFormula(),
        "error": cell.getError(),
        "value": cell.getValue(),
        "string": cell.getString(),
    }


def _function_descriptions(ctx):
    descs = ctx.ServiceManager.createInstanceWithContext(
        "com.sun.star.sheet.FunctionDescriptions", ctx
    )
    found = {}
    for index in range(descs.getCount()):
        strings = []
        _collect(descs.getByIndex(index), strings)
        upper = [item.upper() for item in strings]
        for name in ("PY", "PYTHON"):
            if name in upper:
                found[name] = strings
    return found


def _collect(value, out):
    if isinstance(value, str):
        out.append(value)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _collect(item, out)
        return
    name = getattr(value, "Name", None)
    inner = getattr(value, "Value", None)
    if name is not None:
        out.append(str(name))
        _collect(inner, out)


def _stop(proc):
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, 15)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, 9)
        except ProcessLookupError:
            pass
        proc.wait(timeout=10)
