"""Python view of the ``PY`` / ``PYTHON`` boundary.

Calc calls ``native/PyAddIn.cxx`` for the formula, because a value returned
from Python arrives as ``sequence<any>`` and Calc will not store that as a
matrix. This class is still loaded, under ``org.librepycalc.calc.PyRuntime``,
and it calls the same child interpreter.
"""

from __future__ import annotations

from typing import Any, Optional

import uno
import unohelper
from org.librepycalc.calc import XPy

from librepycalc.calc import client, ranges
from librepycalc.calc.settings import installation_from_office_user
from librepycalc.core.evaluate import py_error


class PyAddIn(unohelper.Base, XPy):
    """Same ``py`` / ``python`` methods as the native service, for the Python loader."""

    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx

    def py(self, caller: Any, code: Any, data: Any) -> Any:
        return self._call(caller, code, data)

    def python(self, caller: Any, code: Any, data: Any) -> Any:
        return self._call(caller, code, data)

    def _call(self, caller: Any, code: Any, data: Any) -> Any:
        # ``caller`` is the spreadsheet document. Calc supplies it. The worker
        # does not receive it, so a formula cannot walk the document.
        del caller
        try:
            text = "" if code is None else code if isinstance(code, str) else str(code)
            arguments = [ranges.plain(_unwrap(item)) for item in _as_args(data)]
            result = client.evaluate(
                text,
                arguments,
                user_installation=_user_installation(self.ctx),
            )
            return _to_calc(result)
        except Exception as exc:
            return py_error("{0}: {1}".format(type(exc).__name__, exc))


def _user_installation(ctx: Any) -> Optional[str]:
    """``$(user)`` as a filesystem path, or None when the profile cannot be resolved.

    The settings file is ``$UserInstallation/user/librepycalc/settings.json``.
    A failure here falls back to LibreOffice's Python; it does not create the file.
    """
    if ctx is None:
        return None
    try:
        factory = ctx.getServiceManager() if hasattr(ctx, "getServiceManager") else ctx.ServiceManager
        substitution = factory.createInstanceWithContext(
            "com.sun.star.util.PathSubstitution",
            ctx,
        )
        url = substitution.substituteVariables("$(user)", True)
        if not url:
            return None
        # ``$(user)`` is ``$UserInstallation/user``, not the profile root.
        return installation_from_office_user(uno.fileUrlToSystemPath(url))
    except Exception:
        return None


def _as_args(data: Any) -> list:
    if data is None:
        return []
    if isinstance(data, uno.Any):
        data = _unwrap(data)
    if isinstance(data, (list, tuple)):
        return list(data)
    return [data]


def _unwrap(value: Any) -> Any:
    if isinstance(value, uno.Any):
        if value.type.typeName == "void":
            return None
        return _unwrap(value.value)
    if isinstance(value, uno.ByteSequence):
        return value.value
    if isinstance(value, uno.Char):
        return value.value
    if isinstance(value, tuple):
        return [_unwrap(item) for item in value]
    return value


def _to_calc(result: dict) -> Any:
    if not result.get("ok"):
        message = result.get("message") or "Python failed"
        text = str(message)
        if not text.startswith("#PY!"):
            text = py_error(text)
        return text
    if result.get("kind") == "array":
        return _matrix(result.get("value") or [])
    return _scalar(result.get("value"))


def _scalar(value: Any) -> Any:
    if value is None or value == "":
        return ""
    # PyUNO turns a Python bool returned as ``any`` into 0. Return 1 or 0.
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int) and not isinstance(value, bool):
        if -2147483648 <= value <= 2147483647:
            return value
        as_float = float(value)
        if abs(value) <= 2 ** 53 and int(as_float) == value:
            return as_float
        return str(value)
    if isinstance(value, float):
        return value
    if isinstance(value, str):
        return value
    return str(value)


def _matrix(rows: Any) -> Any:
    """A rectangular array inside a ``FormattedResult``.

    A Python tuple returns to Calc as ``sequence<any>``. Calc only stores
    ``sequence<sequence<double>>``, ``sequence<sequence<string>>``, or
    ``sequence<sequence<any>>``. Assigning a typed ``uno.Any`` on a struct
    field keeps that sequence type, and ``FormattedResult.Value`` is what
    Calc reads for an add-in array. A scalar does not use this path.
    """
    if not rows:
        return ""
    flat = [cell for row in rows for cell in row]
    if flat and all(_is_number(cell) for cell in flat):
        return tuple(tuple(_number(cell) for cell in row) for row in rows)
    if flat and all(cell is None or isinstance(cell, str) for cell in flat):
        return tuple(tuple("" if cell is None else str(cell) for cell in row) for row in rows)
    return tuple(tuple(_cell_any(cell) for cell in row) for row in rows)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float))


def _number(value: Any) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    return float(value)


def _cell_any(value: Any) -> Any:
    if isinstance(value, bool):
        return uno.Any("double", 1.0 if value else 0.0)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return uno.Any("double", float(value))
    if value is None:
        return uno.Any("string", "")
    return uno.Any("string", value if isinstance(value, str) else str(value))


# Calc calls the native library (native/PyAddIn.cxx), which is registered as
# org.librepycalc.calc.PyAddIn. This Python class stays loadable for the same
# boundary, under a different name, so the two services do not both publish PY.
g_ImplementationHelper = unohelper.ImplementationHelper()
g_ImplementationHelper.addImplementation(
    PyAddIn,
    "org.librepycalc.calc.PyRuntime",
    ("org.librepycalc.calc.PyRuntime",),
)
