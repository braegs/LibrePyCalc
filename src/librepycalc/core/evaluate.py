"""Evaluate ``=PY()`` source in a fresh namespace.

This module is the standard-library engine. It does not import ``uno`` and it
does not start a process. The Calc add-in runs it in a child interpreter.
"""

from __future__ import annotations

import ast
import math
import traceback
from typing import Any, Dict, List, Mapping, Optional, Sequence

PY_ERROR = "#PY!"
_MAX_MESSAGE = 200
_SOURCE = "<py>"


def py_error(text: Any) -> str:
    """One short ``#PY!`` message, collapsed to a single line."""
    compact = " ".join(str(text).split())
    if not compact:
        compact = "Python failed"
    if not compact.startswith(PY_ERROR):
        compact = PY_ERROR + " " + compact
    if len(compact) > _MAX_MESSAGE:
        compact = compact[: _MAX_MESSAGE - 3] + "..."
    return compact


def bind_arguments(arguments: Sequence[Any]) -> Any:
    """Turn formula arguments into the object named ``data``.

    No arguments bind ``data`` to an empty list. One argument is that value:
    a single cell stays a scalar, a one-row or one-column range becomes a
    flat list, and a wider range stays a list of rows. Several arguments bind
    ``data`` to a list of those values, each range shaped the same way.
    """
    values = [squeeze(item) for item in arguments]
    if len(values) == 1:
        return values[0]
    return values


def squeeze(value: Any) -> Any:
    """Flatten a vector. Leave a scalar or a rectangular table alone."""
    if not isinstance(value, (list, tuple)):
        return value
    rows = list(value)
    if not rows or not all(isinstance(row, (list, tuple)) for row in rows):
        return rows
    if all(len(row) == 1 for row in rows):
        return [row[0] for row in rows]
    if len(rows) == 1:
        return list(rows[0])
    return rows


def evaluate(
    code: Any,
    data: Any,
    bindings: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Run ``code`` with ``data`` bound. User failures return a ``#PY!`` message."""
    try:
        if not isinstance(code, str):
            return _failure("TypeError: code must be a string")
        return normalize(execute(code, data, bindings))
    except (Exception, SystemExit) as exc:
        return report(exc)


def execute(
    code: str,
    data: Any,
    bindings: Optional[Mapping[str, Any]] = None,
) -> Any:
    """Run ``code``. Exceptions propagate so the worker can explain them.

    ``bindings`` adds helper names such as ``np_array``. A binding called
    ``data`` is ignored: the formula argument always wins. Each call builds
    a new namespace, so names from a previous formula are not visible.
    """
    module, expression = _split(code)
    namespace: Dict[str, Any] = {}
    if bindings:
        for key, item in bindings.items():
            if key != "data":
                namespace[key] = item
    namespace["data"] = data
    if module is not None:
        exec(compile(module, _SOURCE, "exec"), namespace)
    if expression is None:
        return None
    return eval(compile(expression, _SOURCE, "eval"), namespace)


def normalize(value: Any) -> Dict[str, Any]:
    """Shape a Python value as a Calc scalar or a rectangular array."""
    return _normalize(value)


def report(exc: BaseException) -> Dict[str, Any]:
    """The ``#PY!`` result for an exception raised by user code."""
    return _failure_from_exception(exc)


def _split(code: str):
    tree = ast.parse(code, filename=_SOURCE)
    if not tree.body:
        return None, None
    last = tree.body[-1]
    if isinstance(last, ast.Expr):
        head = ast.Module(body=tree.body[:-1], type_ignores=[])
        expression = ast.Expression(body=last.value)
        ast.fix_missing_locations(head)
        ast.fix_missing_locations(expression)
        return head, expression
    module = ast.Module(body=tree.body, type_ignores=[])
    ast.fix_missing_locations(module)
    return module, None


def _normalize(value: Any) -> Dict[str, Any]:
    if isinstance(value, (list, tuple)):
        return _normalize_array(value)
    try:
        scalar = _scalar(value)
    except ValueError as exc:
        return _failure("ValueError: {0}".format(exc))
    if scalar is None:
        return _failure(
            "TypeError: cannot return {0} to a cell".format(type(value).__name__)
        )
    return _ok_scalar(scalar)


def _scalar(value: Any) -> Optional[Any]:
    """Return a cell scalar, or None when ``value`` is not a scalar."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("result is not a finite number")
        return value
    if isinstance(value, str):
        return value
    return None


def _normalize_array(value: Sequence[Any]) -> Dict[str, Any]:
    rows = list(value)
    if not rows:
        return _ok_scalar("")
    nested = any(isinstance(item, (list, tuple)) for item in rows)
    if not nested:
        cells = [_array_cell(item) for item in rows]
        return _ok_array([cells])
    table = []
    width = None
    for item in rows:
        if not isinstance(item, (list, tuple)):
            return _failure("TypeError: array rows must all be sequences")
        cells = [_array_cell(cell) for cell in item]
        if width is None:
            width = len(cells)
        elif len(cells) != width:
            return _failure("TypeError: array rows must be the same length")
        table.append(cells)
    if width == 0:
        return _ok_scalar("")
    return _ok_array(table)


def _array_cell(value: Any) -> Any:
    if isinstance(value, (list, tuple)):
        raise TypeError("result arrays must be two-dimensional")
    try:
        scalar = _scalar(value)
    except ValueError as exc:
        raise TypeError(str(exc)) from exc
    if scalar is None and value is not None:
        raise TypeError(
            "cannot return {0} inside an array".format(type(value).__name__)
        )
    return "" if scalar is None else scalar


def _ok_scalar(value: Any) -> Dict[str, Any]:
    return {"ok": True, "kind": "scalar", "value": value}


def _ok_array(rows: List[List[Any]]) -> Dict[str, Any]:
    return {"ok": True, "kind": "array", "value": rows}


def _failure(text: str) -> Dict[str, Any]:
    return {"ok": False, "kind": "error", "message": py_error(text)}


def _failure_from_exception(exc: BaseException) -> Dict[str, Any]:
    lines = traceback.format_exception_only(type(exc), exc)
    summary = lines[-1].strip() if lines else str(exc)
    line_no = _line_number(exc)
    if line_no is not None:
        summary = "{0} (line {1})".format(summary, line_no)
    return _failure(summary)


def _line_number(exc: BaseException) -> Optional[int]:
    lineno = getattr(exc, "lineno", None)
    if isinstance(lineno, int):
        return lineno
    found = None
    tb = exc.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == _SOURCE:
            found = tb.tb_lineno
        tb = tb.tb_next
    return found
