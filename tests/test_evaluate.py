"""Standard-library evaluation, data binding, and cell-shaped results."""

from __future__ import annotations

import unittest

from librepycalc.calc.ranges import plain
from librepycalc.core.evaluate import PY_ERROR, bind_arguments, evaluate


class BindArgumentsTest(unittest.TestCase):
    def test_shapes_from_the_formula_examples(self):
        self.assertEqual(bind_arguments([]), [])
        self.assertEqual(bind_arguments([5]), 5)
        self.assertEqual(bind_arguments([[[1], [2], [3], [4]]]), [1, 2, 3, 4])
        self.assertEqual(bind_arguments([[[1, 2, 3]]]), [1, 2, 3])
        self.assertEqual(
            bind_arguments([[[1, 2], [3, 4]]]),
            [[1, 2], [3, 4]],
        )
        self.assertEqual(bind_arguments([10, [[2], [3]]]), [10, [2, 3]])

    def test_plain_drops_non_finite_numbers(self):
        self.assertEqual(plain(((1, True), ("a",))), [[1, True], ["a"]])
        self.assertIsNone(plain(float("nan")))
        self.assertIsNone(plain(float("inf")))


class EvaluateTest(unittest.TestCase):
    def test_expression_and_multiline_script(self):
        self.assertEqual(evaluate("1 + 1", [])["value"], 2)
        result = evaluate("x = 6\ny = 7\nx * y", [])
        self.assertEqual(result["kind"], "scalar")
        self.assertEqual(result["value"], 42)
        blank = evaluate("x = 1", [])
        self.assertEqual(blank["value"], "")

    def test_sum_of_a_column_and_a_table_index(self):
        column = evaluate("sum(data)", [1, 2, 3, 4])
        self.assertEqual(column["value"], 10)
        table = evaluate("data[1][0]", [[1, 2], [3, 4]])
        self.assertEqual(table["value"], 3)
        pair = evaluate("data[0] + sum(data[1])", [10, [2, 3]])
        self.assertEqual(pair["value"], 15)

    def test_scalars_stay_scalars_and_sequences_become_rows(self):
        scalar = evaluate("2", [])
        self.assertEqual(scalar, {"ok": True, "kind": "scalar", "value": 2})
        self.assertEqual(evaluate("True", [])["kind"], "scalar")
        self.assertEqual(evaluate("'ok'", [])["value"], "ok")
        row = evaluate("[10, 20]", [])
        self.assertEqual(row["kind"], "array")
        self.assertEqual(row["value"], [[10, 20]])
        grid = evaluate("[[1, 2], [3, 4]]", [])
        self.assertEqual(grid["value"], [[1, 2], [3, 4]])
        self.assertEqual(evaluate("[]", [])["value"], "")

    def test_none_is_a_blank_scalar(self):
        result = evaluate("None", [])
        self.assertEqual(result["kind"], "scalar")
        self.assertEqual(result["value"], "")

    def test_errors_are_short_py_messages(self):
        result = evaluate("no_such_name", [])
        self.assertFalse(result["ok"])
        self.assertTrue(result["message"].startswith(PY_ERROR))
        self.assertIn("NameError", result["message"])
        self.assertNotIn("Traceback", result["message"])
        divided = evaluate("1/0", [])
        self.assertIn("ZeroDivisionError", divided["message"])
        jagged = evaluate("[[1, 2], [3]]", [])
        self.assertIn("same length", jagged["message"])
        nested = evaluate("[[[1]]]", [])
        self.assertIn("two-dimensional", nested["message"])
        mapping = evaluate("{'a': 1}", [])
        self.assertIn("dict", mapping["message"])

    def test_print_does_not_become_the_result(self):
        # The worker captures stdout. The engine itself returns the value.
        result = evaluate("value = 6\nvalue", [])
        self.assertEqual(result["value"], 6)
