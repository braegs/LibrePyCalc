"""NumPy and pandas conversions. Skipped when the library is not installed.

In-process checks import the library in this interpreter. Checks that go
through the worker use an interpreter that can import the library with
``PYTHONNOUSERSITE`` set, because that is how the child is started. A
virtualenv at ``~/.venvs/librepycalc`` is used for pandas when the system
interpreter does not have it.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import unittest
from pathlib import Path

from librepycalc.calc import client
from librepycalc.calc.scientific import (
    message_for_import,
    missing_library_message,
    no_header,
    to_calc,
)
from librepycalc.core.evaluate import normalize

_VENV = Path.home() / ".venvs" / "librepycalc" / "bin" / "python"


def _installed(name):
    return importlib.util.find_spec(name) is not None


def _worker_python(module):
    """An interpreter that can import ``module`` the way the worker does."""
    candidates = []
    if _VENV.is_file() and os.access(str(_VENV), os.X_OK):
        candidates.append(str(_VENV))
    candidates.append(sys.executable)
    for python in candidates:
        if _imports_without_user_site(python, module):
            return python
    return None


def _imports_without_user_site(python, module):
    env = os.environ.copy()
    env["PYTHONNOUSERSITE"] = "1"
    completed = subprocess.run(
        [python, "-c", "import {0}".format(module)],
        env=env,
        capture_output=True,
        check=False,
    )
    return completed.returncode == 0


class MissingLibraryTest(unittest.TestCase):
    def tearDown(self):
        client.reset_worker()

    def test_message_names_the_settings_key_and_pip(self):
        text = missing_library_message("numpy")
        self.assertIn("python_error", text)
        self.assertIn("python_path", text)
        self.assertIn("python -m pip install numpy", text)
        self.assertIn("settings.json", text)

    def test_other_imports_are_left_alone(self):
        exc = ModuleNotFoundError("No module named 'not_a_library'", name="not_a_library")
        self.assertIsNone(message_for_import(exc))

    def test_worker_rewrites_a_missing_optional_import(self):
        if _imports_without_user_site(sys.executable, "scipy"):
            self.skipTest("scipy is installed in the worker interpreter")
        client.reset_worker()
        result = client.evaluate("import scipy", [], python=sys.executable)
        self.assertFalse(result["ok"])
        self.assertIn("python_error", result["message"])
        self.assertIn("python_path", result["message"])
        self.assertIn("pip install scipy", result["message"])
        self.assertNotIn("Traceback", result["message"])
        client.reset_worker()
        other = client.evaluate("import not_a_real_module_zz", [], python=sys.executable)
        self.assertIn("ModuleNotFoundError", other["message"])
        self.assertNotIn("python_path", other["message"])

    def test_helper_names_the_missing_library(self):
        if _worker_python("pandas") is not None and _imports_without_user_site(
            sys.executable, "pandas"
        ):
            self.skipTest("pandas is installed for the default worker")
        # Force the default interpreter, which has no pandas when user site is off.
        client.reset_worker()
        result = client.evaluate("df([[1, 2]])", [], python=sys.executable)
        if _imports_without_user_site(sys.executable, "pandas"):
            self.skipTest("pandas is installed for the default worker")
        self.assertFalse(result["ok"], result)
        self.assertIn("python_path", result["message"])
        self.assertIn("pip install pandas", result["message"])


class NumpyConversionTest(unittest.TestCase):
    def setUp(self):
        if not _installed("numpy"):
            self.skipTest("NumPy is not installed")
        self.np = __import__("numpy")

    def tearDown(self):
        client.reset_worker()

    def test_arrays_scalars_and_nan_become_cell_values(self):
        np = self.np
        grid = normalize(to_calc(np.array([[1, 2], [3, 4]])))
        self.assertEqual(grid["value"], [[1, 2], [3, 4]])
        row = normalize(to_calc(np.array([10, 20, 30])))
        self.assertEqual(row["kind"], "array")
        self.assertEqual(row["value"], [[10, 20, 30]])
        self.assertEqual(normalize(to_calc(np.int64(7))), {"ok": True, "kind": "scalar", "value": 7})
        self.assertEqual(normalize(to_calc(np.float64(1.5)))["value"], 1.5)
        self.assertIs(normalize(to_calc(np.bool_(True)))["value"], True)
        self.assertEqual(normalize(to_calc(np.float64("nan")))["value"], "")
        blank = normalize(to_calc(np.array([[1.0, np.nan], [None, 3.0]], dtype=object)))
        self.assertEqual(blank["value"][0][1], "")
        self.assertEqual(blank["value"][1][0], "")
        self.assertEqual(blank["value"][1][1], 3.0)
        with self.assertRaises(TypeError):
            to_calc(np.zeros((2, 2, 2)))

    def test_worker_converts_numpy_and_accepts_np_array(self):
        python = _worker_python("numpy")
        if python is None:
            self.skipTest("NumPy is not installed for the worker")
        client.reset_worker()
        grid = client.evaluate(
            "import numpy as np\nnp.array([[1, np.nan], [3, 4]], dtype=float)",
            [],
            python=python,
        )
        self.assertTrue(grid["ok"], grid)
        self.assertEqual(grid["value"][0][0], 1.0)
        self.assertEqual(grid["value"][0][1], "")
        self.assertEqual(grid["value"][1], [3.0, 4.0])
        total = client.evaluate("int(np_array(data).sum())", [[[1], [2], [3]]], python=python)
        self.assertEqual(total["value"], 6)
        scalar = client.evaluate("import numpy as np\nnp.int64(9)", [], python=python)
        self.assertEqual(scalar["kind"], "scalar")
        self.assertEqual(scalar["value"], 9)
        infinite = client.evaluate("float('inf')", [], python=python)
        self.assertFalse(infinite["ok"])
        self.assertIn("finite", infinite["message"])


class PandasConversionTest(unittest.TestCase):
    def setUp(self):
        if not _installed("pandas"):
            self.skipTest("pandas is not installed")
        self.pd = __import__("pandas")

    def tearDown(self):
        client.reset_worker()

    def test_dataframe_includes_column_names_and_no_header_omits_them(self):
        pd = self.pd
        frame = pd.DataFrame([[10, None], [30, 40]], columns=["left", "right"], index=["r1", "r2"])
        rows = normalize(to_calc(frame))
        self.assertEqual(
            rows["value"],
            [["left", "right"], [10, ""], [30, 40]],
        )
        self.assertNotIn("r1", str(rows["value"]))
        bare = normalize(to_calc(no_header(frame)))
        self.assertEqual(bare["value"], [[10, ""], [30, 40]])
        series = normalize(to_calc(pd.Series([10, None, 30])))
        self.assertEqual(series["value"], [[10, "", 30]])
        stamped = normalize(to_calc(pd.Timestamp("2020-01-02")))
        self.assertEqual(stamped["value"], "2020-01-02T00:00:00")

    def test_worker_helpers_build_frames_from_ranges(self):
        python = _worker_python("pandas")
        if python is None:
            self.skipTest("pandas is not installed for the worker")
        client.reset_worker()
        table = [[["name", "n"], ["a", 1], ["b", 2]]]
        columns = client.evaluate(
            "list(df(data, header=True).columns)",
            table,
            python=python,
        )
        self.assertTrue(columns["ok"], columns)
        self.assertEqual(columns["value"], [["name", "n"]])
        summed = client.evaluate("int(df(data)[0].sum())", [[[1, 10], [2, 20]]], python=python)
        self.assertEqual(summed["value"], 3)
        returned = client.evaluate(
            "import pandas as pd\nno_header(pd.DataFrame([[1, 2]], columns=['a', 'b']))",
            [],
            python=python,
        )
        self.assertEqual(returned["value"], [[1, 2]])
        named = client.evaluate(
            "import pandas as pd\npd.DataFrame([[1, 2]], columns=['a', 'b'])",
            [],
            python=python,
        )
        self.assertEqual(named["value"], [["a", "b"], [1, 2]])
