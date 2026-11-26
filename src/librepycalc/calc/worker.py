"""Child interpreter for one ``=PY()`` evaluation.

The process reads one JSON document from stdin and writes one JSON document
to stdout. It does not import ``uno`` and it is not given a connection back
to LibreOffice. Each call builds a new namespace, so names from a previous
formula are not visible.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from typing import Any, Dict

from librepycalc.core.evaluate import bind_arguments, evaluate, py_error

_MAX_REQUEST_BYTES = 8 * 1024 * 1024


def main(stdin: Any = None, stdout: Any = None) -> int:
    """Evaluate one request. Always exits 0; failures are JSON."""
    if stdin is None:
        stdin = sys.stdin.buffer
    if stdout is None:
        stdout = sys.stdout.buffer
    raw = stdin.read(_MAX_REQUEST_BYTES + 1)
    if len(raw) > _MAX_REQUEST_BYTES:
        _write(stdout, _error("the request is too large"))
        return 0
    try:
        request = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        _write(stdout, _error("the request is not valid JSON: {0}".format(exc)))
        return 0
    _write(stdout, handle(request))
    return 0


def handle(request: Any) -> Dict[str, Any]:
    """Bind ``arguments`` and evaluate ``code``."""
    if not isinstance(request, dict):
        return _error("the request must be a JSON object")
    code = request.get("code", "")
    arguments = request.get("arguments", [])
    if not isinstance(arguments, list):
        return _error("TypeError: arguments must be a list")
    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured):
            data = bind_arguments(arguments)
            return evaluate(code, data)
    except (Exception, SystemExit) as exc:
        return _error("{0}: {1}".format(type(exc).__name__, exc))


def _error(text: str) -> Dict[str, Any]:
    return {"ok": False, "kind": "error", "message": py_error(text)}


def _write(stdout: Any, result: Dict[str, Any]) -> None:
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
    stdout.write(payload.encode("utf-8"))
    stdout.flush()


if __name__ == "__main__":
    sys.exit(main())
