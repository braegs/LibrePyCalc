"""Export property pairs match the filter names chosen in ARCHITECTURE.md."""

from __future__ import annotations

import unittest

from librepycalc.calc.export_filters import (
    CSV_FILTER,
    CSV_FILTER_OPTIONS,
    ODS_FILTER,
    XLSX_FILTER,
    store_properties,
)


class ExportFiltersTest(unittest.TestCase):
    def test_xlsx_and_ods_set_the_filter_and_overwrite(self):
        self.assertEqual(
            store_properties(".xlsx"),
            [("FilterName", XLSX_FILTER), ("Overwrite", True)],
        )
        self.assertEqual(
            store_properties("ods"),
            [("FilterName", ODS_FILTER), ("Overwrite", True)],
        )

    def test_csv_adds_utf8_comma_options(self):
        props = store_properties(".CSV")
        self.assertEqual(
            props,
            [
                ("FilterName", CSV_FILTER),
                ("FilterOptions", CSV_FILTER_OPTIONS),
                ("Overwrite", True),
            ],
        )
        self.assertTrue(CSV_FILTER_OPTIONS.startswith("44,34,76,1,"))

    def test_unknown_suffix_is_rejected(self):
        with self.assertRaises(ValueError):
            store_properties(".pdf")
