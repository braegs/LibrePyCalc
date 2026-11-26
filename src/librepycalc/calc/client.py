"""Run one evaluation in a child Python process.

The child is a normal interpreter. ``URE_BOOTSTRAP`` is not passed through,
and the module it runs does not import ``uno``. A warm process is a later
change; each call starts, speaks one JSON document, and exits.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from librepycalc.core.evaluate import py_error

DEFAULT_TIMEOUT_SECONDS = 10
_MAX_OUTPUT_BYTES = 2 * 1024 * 1024


def package_root() -> str:
    """Directory that contains the ``librepycalc`` package."""
    return str(Path(__file__).resolve().parents[2])


def find_python() -> str:
    """Interpreter for the child.

    Inside LibreOffice, ``sys.executable`` is often ``soffice.bin``. That
    binary is not a Python interpreter, so the child uses ``python3`` on
    ``PATH`` unless the current executable is already Python.
    """
    exe = sys.executable or ""
    name = os.path.basename(exe).lower()
    if exe and os.path.isfile(exe) and os.access(exe, os.X_OK) and name.startswith("python"):
        return exe
    for candidate in ("python3", "python"):
        found = shutil.which(candidate)
        if found:
            return found
    raise RuntimeError("no Python interpreter found for the worker")


def evaluate(
    code: str,
    arguments: Optional[Sequence[Any]] = None,
    python: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> Dict[str, Any]:
    """Evaluate ``code`` in a child. ``arguments`` are the formula's data values."""
    interpreter = python or find_python()
    payload = json.dumps(
        {"code": code, "arguments": list(arguments or [])},
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    workdir = tempfile.mkdtemp(prefix="librepycalc-eval-")
    try:
        try:
            completed = subprocess.run(
                [interpreter, "-m", "librepycalc.calc.worker"],
                input=payload,
                capture_output=True,
                timeout=timeout,
                env=_child_env(package_root()),
                cwd=workdir,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return _error(
                "TimeoutError: evaluation exceeded {0} seconds".format(timeout)
            )
        return _interpret(completed.returncode, completed.stdout, completed.stderr)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _child_env(root: str) -> Dict[str, str]:
    """Environment for the child.

    LibreOffice's process carries ``PYTHONPATH`` and UNO bootstrap variables.
    The child keeps a normal process environment and replaces those entries so
    it does not import ``uno`` or attach to the office.
    """
    env = {}
    for key, value in os.environ.items():
        if key in ("URE_BOOTSTRAP", "UNO_PATH", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONHOME"):
            continue
        if key.startswith("UNO_"):
            continue
        env[key] = value
    env["PYTHONPATH"] = root
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONNOUSERSITE"] = "1"
    return env


def _interpret(returncode: int, stdout: bytes, stderr: bytes) -> Dict[str, Any]:
    if len(stdout) > _MAX_OUTPUT_BYTES:
        return _error("the result is too large")
    text = stdout.decode("utf-8", "replace").strip()
    if text:
        try:
            result = json.loads(text)
        except json.JSONDecodeError:
            result = None
        if isinstance(result, dict) and "ok" in result:
            return _normalize_result(result)
    detail = stderr.decode("utf-8", "replace").strip() or "worker exited {0}".format(returncode)
    return _error(detail)


def _normalize_result(result: Dict[str, Any]) -> Dict[str, Any]:
    if not result.get("ok"):
        message = result.get("message") or "Python failed"
        return _error(str(message))
    kind = result.get("kind")
    if kind not in ("scalar", "array"):
        return _error("worker returned an invalid result")
    return result


def _error(text: str) -> Dict[str, Any]:
    return {"ok": False, "kind": "error", "message": py_error(text)}
