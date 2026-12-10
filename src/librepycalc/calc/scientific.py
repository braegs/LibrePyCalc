"""Optional NumPy and pandas conversions for the worker process.

The add-in never imports this module. Importing it does not import NumPy,
pandas, SciPy, or Matplotlib; those imports happen inside functions, and
only after user code has already asked for them. Missing libraries become a
``python_error`` that names the ``python_path`` settings key and a pip
command. This module does not run pip.

A returned DataFrame includes its column names as the first row. The index
is not written. ``no_header(frame)`` omits the column-name row. A Series
becomes one row of values. NaN, pandas NA, NaT, and None become empty cells.
"""

from __future__ import annotations

import importlib
import math
from typing import Any, Dict, List

_PIP = {
    "numpy": "numpy",
    "pandas": "pandas",
    "scipy": "scipy",
    "matplotlib": "matplotlib",
}


class MissingLibrary(Exception):
    """A helper was called for a library that is not installed."""


class PlainFrame:
    """A DataFrame that should be written without its column-name row."""

    def __init__(self, frame: Any) -> None:
        self.frame = frame


def missing_library_message(package: str) -> str:
    """Cell text for a missing optional library. Names ``python_path``."""
    pip_name = _PIP.get(package, package)
    return (
        "python_error: {0} is not installed. "
        "Set python_path in settings.json, then run: python -m pip install {1}"
    ).format(package, pip_name)


def message_for_import(exc: BaseException) -> Any:
    """Friendly text when ``exc`` is a missing NumPy/pandas/SciPy/Matplotlib.

    Other import errors return None so a typo in user code stays a normal
    Python error.
    """
    name = getattr(exc, "name", None)
    if not isinstance(name, str) or not name:
        name = _module_name_from_text(str(exc))
    if not name:
        return None
    root = name.split(".")[0]
    if root not in _PIP:
        return None
    return missing_library_message(root)


def bindings() -> Dict[str, Any]:
    """Names placed in each formula's namespace."""
    return {
        "np_array": np_array,
        "df": df,
        "no_header": no_header,
    }


def np_array(value: Any) -> Any:
    """Return ``value`` as a NumPy array.

    One range is ``data``, so the call is ``np_array(data)``. Several ranges
    bind ``data`` to a list, so the call is ``np_array(data[0])``. A missing
    NumPy raises ``MissingLibrary`` instead of importing anything in the
    add-in process.
    """
    numpy = _require("numpy")
    return numpy.asarray(value)


def df(value: Any, header: bool = False) -> Any:
    """Return ``value`` as a pandas DataFrame.

    ``header=False`` (the default) treats every row as data. ``header=True``
    uses the first row as the column names. A flat list becomes one column.
    Same ``data`` / ``data[0]`` rule as ``np_array``.
    """
    pandas = _require("pandas")
    if not header:
        return pandas.DataFrame(value)
    if isinstance(value, (list, tuple)):
        if value and not isinstance(value[0], (list, tuple)):
            raise TypeError("df(header=True) expects a list of rows")
        rows = list(value)
    else:
        rows = list(value)
    if not rows:
        return pandas.DataFrame()
    columns = list(rows[0])
    return pandas.DataFrame(list(rows[1:]), columns=columns)


def no_header(frame: Any) -> PlainFrame:
    """Omit the column-name row when this DataFrame is returned to Calc.

    Returning a DataFrame writes the column names as the first row. Pass the
    frame through ``no_header`` to write only the values. The index is never
    written either way.
    """
    return PlainFrame(frame)


def to_calc(value: Any) -> Any:
    """Convert NumPy and pandas values into lists and Python scalars.

    Plain lists are walked so a NumPy scalar inside a list is converted too.
    Values this function does not recognize are returned unchanged.
    """
    if isinstance(value, PlainFrame):
        return _frame_rows(value.frame, False)
    if isinstance(value, (list, tuple)):
        return [to_calc(item) for item in value]
    if _is_missing(value):
        return None
    if _is_module(value, "numpy"):
        return _from_numpy(value)
    if _is_module(value, "pandas"):
        return _from_pandas(value)
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float):
        if math.isnan(value):
            return None
        if type(value) is not float:
            return float(value)
        return value
    if isinstance(value, str):
        if type(value) is not str:
            return str(value)
        return value
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def _require(package: str) -> Any:
    try:
        return importlib.import_module(package)
    except ImportError as exc:
        raise MissingLibrary(missing_library_message(package)) from exc


def _module_name_from_text(text: str) -> str:
    marker = "No module named "
    if marker not in text:
        return ""
    rest = text.split(marker, 1)[1].strip()
    if len(rest) < 2 or rest[0] not in ("'", '"'):
        return ""
    quote = rest[0]
    end = rest.find(quote, 1)
    if end <= 1:
        return ""
    return rest[1:end]


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if type(value).__name__ in ("NAType", "NaTType"):
        return True
    if isinstance(value, float):
        try:
            return bool(math.isnan(value))
        except (TypeError, ValueError):
            return False
    return False


def _is_module(value: Any, name: str) -> bool:
    module = getattr(type(value), "__module__", "") or ""
    return module == name or module.startswith(name + ".")


def _from_numpy(value: Any) -> Any:
    numpy = importlib.import_module("numpy")
    if isinstance(value, numpy.ndarray):
        if value.ndim == 0:
            return to_calc(value.item())
        if value.ndim == 1:
            return [to_calc(value[index]) for index in range(int(value.shape[0]))]
        if value.ndim == 2:
            rows = []
            for row_index in range(int(value.shape[0])):
                rows.append(
                    [
                        to_calc(value[row_index, column])
                        for column in range(int(value.shape[1]))
                    ]
                )
            return rows
        raise TypeError(
            "cannot return a {0}-dimensional NumPy array; use one or two dimensions".format(
                value.ndim
            )
        )
    if isinstance(value, numpy.generic):
        return to_calc(value.item())
    return value


def _from_pandas(value: Any) -> Any:
    pandas = importlib.import_module("pandas")
    if isinstance(value, pandas.DataFrame):
        return _frame_rows(value, True)
    if isinstance(value, pandas.Series):
        return [to_calc(value.iloc[index]) for index in range(len(value))]
    if _is_missing(value):
        return None
    if type(value).__name__ in ("Timestamp", "Timedelta"):
        iso = getattr(value, "isoformat", None)
        if callable(iso):
            try:
                text = iso()
            except Exception:
                text = None
            if isinstance(text, str):
                return text
    item = getattr(value, "item", None)
    if callable(item):
        try:
            converted = item()
        except Exception:
            converted = None
        if converted is not None and converted is not value:
            return to_calc(converted)
    return str(value)


def _frame_rows(frame: Any, header: bool) -> List[Any]:
    try:
        pandas = importlib.import_module("pandas")
    except ImportError as exc:
        raise MissingLibrary(missing_library_message("pandas")) from exc
    if not isinstance(frame, pandas.DataFrame):
        raise TypeError("no_header() expects a pandas DataFrame")
    width = len(frame.columns)
    body: List[Any] = []
    for index in range(len(frame)):
        row = frame.iloc[index]
        body.append([to_calc(row.iloc[column]) for column in range(width)])
    if not header:
        return body
    names = [_header_cell(label) for label in list(frame.columns)]
    if not names and not body:
        return []
    return [names] + body


def _header_cell(label: Any) -> Any:
    if isinstance(label, tuple):
        parts = []
        for part in label:
            if part is None:
                parts.append("")
            else:
                parts.append(str(part))
        return " ".join(parts)
    return to_calc(label)
