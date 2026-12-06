"""``storeToURL`` filter names for spreadsheet export.

Names come from the LibreOffice Calc filter table. CSV options use the
token grammar documented for the text filter: field separator, text
delimiter, character set, first line, column formats, language, quote-all
text cells, numbers as numbers, save cell contents as shown. Character set
76 is UTF-8.
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

XLSX_FILTER = "Calc MS Excel 2007 XML"
CSV_FILTER = "Text - txt - csv (StarCalc)"
ODS_FILTER = "calc8"

# Comma, double quote, UTF-8, start at line 1, no per-column formats,
# language 0, do not quote every text cell, write numbers as numbers,
# save values as shown.
CSV_FILTER_OPTIONS = "44,34,76,1,,0,false,true,true"

FILTER_BY_SUFFIX = {
    ".xlsx": XLSX_FILTER,
    ".csv": CSV_FILTER,
    ".ods": ODS_FILTER,
}

Property = Tuple[str, object]


def store_properties(suffix: str) -> List[Property]:
    """Return ``storeToURL`` properties for ``.xlsx``, ``.csv``, or ``.ods``.

    ``Overwrite`` is its own property. Passing it inside ``FilterOptions``
    does not replace an existing file. The caller turns these pairs into
    UNO ``PropertyValue`` objects.
    """
    key = suffix if suffix.startswith(".") else "." + suffix
    key = key.lower()
    try:
        filter_name = FILTER_BY_SUFFIX[key]
    except KeyError as exc:
        raise ValueError("unsupported export suffix: {0}".format(suffix)) from exc
    props = [("FilterName", filter_name), ("Overwrite", True)]
    if filter_name == CSV_FILTER:
        props.insert(1, ("FilterOptions", CSV_FILTER_OPTIONS))
    return props


def property_names(props: Sequence[Property]) -> List[str]:
    return [name for name, _value in props]
