"""The child interpreter speaks JSON lines and does not import uno."""

from __future__ import annotations

import ast
import io
import json
import os
import shlex
import sys
import tempfile
import time
import unittest
from pathlib import Path

from librepycalc.calc import client, worker
from librepycalc.core.evaluate import PY_ERROR

ROOT = Path(__file__).resolve().parents[1]
_OPTIONAL = ("numpy", "pandas", "scipy", "matplotlib")


class WorkerTest(unittest.TestCase):
    def tearDown(self):
        client.reset_worker()

    def test_child_evaluates_and_hides_print(self):
        result = client.evaluate("print('noise')\n7", [], python=sys.executable)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["value"], 7)

    def test_child_binds_a_column_and_keeps_a_table(self):
        column = client.evaluate("sum(data)", [[[1], [2], [3]]], python=sys.executable)
        self.assertEqual(column["value"], 6)
        table = client.evaluate("data[0][1]", [[[1, 2], [3, 4]]], python=sys.executable)
        self.assertEqual(table["value"], 2)

    def test_child_reports_a_short_error(self):
        result = client.evaluate("no_such_name", [], python=sys.executable)
        self.assertFalse(result["ok"])
        self.assertTrue(result["message"].startswith(PY_ERROR))
        self.assertIn("NameError", result["message"])
        self.assertNotIn("Traceback", result["message"])

    def test_child_has_no_uno_module(self):
        result = client.evaluate(
            "import sys\n'uno' in sys.modules",
            [],
            python=sys.executable,
        )
        self.assertTrue(result["ok"], result)
        self.assertIs(result["value"], False)

    def test_timeout_kills_the_worker_and_the_next_call_runs(self):
        client.reset_worker()
        first = client.evaluate("import os; os.getpid()", [], python=sys.executable)
        self.assertTrue(first["ok"], first)
        result = client.evaluate("while True:\n    pass", [], python=sys.executable, timeout=1)
        self.assertFalse(result["ok"])
        self.assertIn("TimeoutError", result["message"])
        second = client.evaluate("import os; os.getpid()", [], python=sys.executable)
        self.assertTrue(second["ok"], second)
        self.assertNotEqual(first["value"], second["value"])

    def test_core_and_worker_do_not_import_uno(self):
        paths = list((ROOT / "src" / "librepycalc" / "core").rglob("*.py"))
        paths.extend(
            [
                ROOT / "src" / "librepycalc" / "calc" / "ranges.py",
                ROOT / "src" / "librepycalc" / "calc" / "worker.py",
                ROOT / "src" / "librepycalc" / "calc" / "client.py",
                ROOT / "src" / "librepycalc" / "calc" / "settings.py",
                ROOT / "src" / "librepycalc" / "calc" / "scientific.py",
                ROOT / "extension" / "PyAddIn.py",
            ]
        )
        for path in paths:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [(node.module or "").split(".")[0]]
                else:
                    continue
                self.assertFalse(
                    any(name in ("uno", "unohelper", "pyuno") for name in names),
                    "{0} imports uno".format(path),
                )

    def test_addin_is_the_uno_boundary(self):
        source = (ROOT / "src" / "librepycalc" / "calc" / "addin.py").read_text(encoding="utf-8")
        self.assertIn("import uno", source)
        self.assertIn("unohelper", source)
        self.assertIn("substituteVariables", source)
        self.assertIn("$(user)", source)
        self.assertIn("user_installation", source)

    def test_addin_process_does_not_import_optional_libraries(self):
        banned_roots = [
            ROOT / "src" / "librepycalc" / "core",
            ROOT / "src" / "librepycalc" / "calc" / "addin.py",
            ROOT / "src" / "librepycalc" / "calc" / "client.py",
            ROOT / "src" / "librepycalc" / "calc" / "settings.py",
            ROOT / "src" / "librepycalc" / "calc" / "ranges.py",
            ROOT / "extension" / "PyAddIn.py",
        ]
        paths = []
        for item in banned_roots:
            if item.is_dir():
                paths.extend(item.rglob("*.py"))
            else:
                paths.append(item)
        for path in paths:
            self.assertFalse(
                _imports_any(path, _OPTIONAL, top_level_only=False),
                "{0} imports an optional scientific library".format(path.name),
            )
        for name in ("scientific.py", "worker.py"):
            path = ROOT / "src" / "librepycalc" / "calc" / name
            self.assertFalse(
                _imports_any(path, _OPTIONAL, top_level_only=True),
                "{0} imports an optional library at import time".format(name),
            )

    def test_worker_speaks_one_json_line_per_evaluation(self):
        first = json.dumps({"code": "x = 4\nx", "arguments": []})
        second = json.dumps({"code": "x", "arguments": []})
        stdin = io.BytesIO((first + "\n" + second + "\n").encode("utf-8"))
        stdout = io.BytesIO()
        self.assertEqual(worker.main(stdin, stdout), 0)
        lines = stdout.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["value"], 4)
        self.assertFalse(json.loads(lines[1])["ok"])
        self.assertIn("NameError", json.loads(lines[1])["message"])

    def test_oneshot_request_without_a_newline_still_answers(self):
        payload = json.dumps({"code": "6 * 7", "arguments": []}).encode("utf-8")
        stdout = io.BytesIO()
        self.assertEqual(worker.main(io.BytesIO(payload), stdout), 0)
        self.assertEqual(json.loads(stdout.getvalue())["value"], 42)


class WarmWorkerTest(unittest.TestCase):
    def tearDown(self):
        client.reset_worker()
        os.environ.pop("PYTHONHOME", None)
        os.environ.pop("URE_BOOTSTRAP", None)
        os.environ.pop("LIBREPYCALC_USER_INSTALLATION", None)

    def test_warm_worker_reuses_one_process_and_hides_names(self):
        client.reset_worker()
        python = _mark_wrapper(self, "same")
        first = client.evaluate("import os; os.getpid()", [], python=python)
        second = client.evaluate("import os; os.getpid()", [], python=python)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["value"], second["value"])
        assigned = client.evaluate("x = 5\nx", [], python=python)
        self.assertEqual(assigned["value"], 5)
        missing = client.evaluate("x", [], python=python)
        self.assertFalse(missing["ok"])
        self.assertIn("NameError", missing["message"])

    def test_changing_interpreter_restarts_the_worker(self):
        client.reset_worker()
        first_python = _mark_wrapper(self, "one")
        second_python = _mark_wrapper(self, "two")
        code = "import os\n(os.getpid(), os.environ.get('LIBREPYCALC_INTERPRETER_MARK', ''))"
        first = client.evaluate(code, [], python=first_python)
        second = client.evaluate(code, [], python=second_python)
        self.assertTrue(first["ok"], first)
        self.assertTrue(second["ok"], second)
        self.assertEqual(first["value"][0][1], "one")
        self.assertEqual(second["value"][0][1], "two")
        self.assertNotEqual(first["value"][0][0], second["value"][0][0])

    def test_dead_worker_is_restarted(self):
        client.reset_worker()
        python = sys.executable
        first = client.evaluate("import os; os.getpid()", [], python=python)
        self.assertTrue(first["ok"], first)
        os.kill(int(first["value"]), 9)
        _wait_until_dead(int(first["value"]))
        second = client.evaluate("1 + 1", [], python=python)
        self.assertTrue(second["ok"], second)
        self.assertEqual(second["value"], 2)
        third = client.evaluate("import os; os.getpid()", [], python=python)
        self.assertTrue(third["ok"], third)
        self.assertNotEqual(int(first["value"]), int(third["value"]))

    def test_warm_start_failure_uses_the_oneshot_path(self):
        class _Dead(object):
            def evaluate(self, code, arguments, python, timeout):
                raise client.WarmStartError("worker failed to start")

        result = client.evaluate("1 + 1", [], python=sys.executable, session=_Dead())
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["value"], 2)

    def test_stdlib_call_does_not_import_optional_libraries(self):
        client.reset_worker()
        code = (
            "import sys\n"
            "','.join(name for name in ('numpy', 'pandas', 'scipy', 'matplotlib') "
            "if name in sys.modules)"
        )
        result = client.evaluate(code, [], python=sys.executable)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["value"], "")

    def test_child_drops_pythonhome_and_uno_bootstrap(self):
        os.environ["PYTHONHOME"] = "/tmp/not-a-python-home"
        os.environ["URE_BOOTSTRAP"] = "vnd.sun.star.pathname:/tmp/nope"
        client.reset_worker()
        result = client.evaluate(
            "import os\n"
            "[os.environ.get('PYTHONHOME'), os.environ.get('URE_BOOTSTRAP'), "
            "os.environ.get('PYTHONNOUSERSITE')]",
            [],
            python=sys.executable,
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["value"], [["", "", "1"]])


def _wait_until_dead(pid):
    """Wait until ``pid`` is a zombie or gone, without reaping it."""
    for _ in range(100):
        state = _proc_state(pid)
        if state in ("", "Z"):
            return
        time.sleep(0.01)


def _proc_state(pid):
    try:
        text = Path("/proc/{0}/stat".format(pid)).read_text(encoding="utf-8")
    except OSError:
        return ""
    end = text.rfind(")")
    if end < 0 or end + 2 >= len(text):
        return ""
    return text[end + 2]


def _mark_wrapper(test, mark):
    directory = tempfile.mkdtemp(prefix="librepycalc-wrap-")
    test.addCleanup(lambda: __import__("shutil").rmtree(directory, ignore_errors=True))
    path = Path(directory) / "python-{0}".format(mark)
    path.write_text(
        "#!/bin/sh\nexport LIBREPYCALC_INTERPRETER_MARK={0}\nexec {1} \"$@\"\n".format(
            shlex.quote(mark),
            shlex.quote(sys.executable),
        ),
        encoding="utf-8",
    )
    path.chmod(0o755)
    return str(path)


def _imports_any(path, names, top_level_only):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    nodes = tree.body if top_level_only else list(ast.walk(tree))
    for node in nodes:
        if isinstance(node, ast.Import):
            imported = [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported = [(node.module or "").split(".")[0]]
        else:
            continue
        if any(name in names for name in imported):
            return True
    return False
