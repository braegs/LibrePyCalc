"""The child interpreter speaks one JSON document and does not import uno."""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

from librepycalc.calc import client
from librepycalc.core.evaluate import PY_ERROR

ROOT = Path(__file__).resolve().parents[1]


class WorkerTest(unittest.TestCase):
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

    def test_timeout_is_a_py_error(self):
        result = client.evaluate("while True:\n    pass", [], python=sys.executable, timeout=1)
        self.assertFalse(result["ok"])
        self.assertIn("TimeoutError", result["message"])

    def test_core_and_worker_do_not_import_uno(self):
        paths = list((ROOT / "src" / "librepycalc" / "core").rglob("*.py"))
        paths.extend(
            [
                ROOT / "src" / "librepycalc" / "calc" / "ranges.py",
                ROOT / "src" / "librepycalc" / "calc" / "worker.py",
                ROOT / "src" / "librepycalc" / "calc" / "client.py",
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
