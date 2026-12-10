"""Child interpreter for ``=PY()``.

One process can serve many evaluations. Each request is one JSON object on
its own line (``code`` and ``arguments``). Each response is one JSON object
on its own line. A parent that sends a single document and closes stdin still
works: the loop stops at EOF. That is the one-shot fallback.

The process does not import ``uno``. Each evaluation gets a new namespace, so
a formula cannot see the previous cell's variables. NumPy and pandas are
imported only when the user's code uses them.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from typing import Any, Dict, Optional

from librepycalc.calc.scientific import (
    MissingLibrary,
    bindings,
    message_for_import,
    to_calc,
)
from librepycalc.core.evaluate import bind_arguments, execute, normalize, py_error, report

_MAX_REQUEST_BYTES = 8 * 1024 * 1024


class _RequestTooLarge(Exception):
    """One request line was longer than the cap."""


def main(stdin: Any = None, stdout: Any = None) -> int:
    """Read requests until stdin closes. Always exits 0; failures are JSON."""
    if stdin is None:
        stdin = sys.stdin.buffer
    if stdout is None:
        stdout = sys.stdout.buffer
    while True:
        try:
            raw = _read_message(stdin)
        except _RequestTooLarge:
            _write(stdout, _error("the request is too large"))
            continue
        if raw is None:
            return 0
        if not raw.strip():
            continue
        try:
            request = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            _write(stdout, _error("the request is not valid JSON: {0}".format(exc)))
            continue
        try:
            result = handle(request)
        except Exception as exc:
            result = _error("{0}: {1}".format(type(exc).__name__, exc))
        try:
            _write(stdout, result)
        except (TypeError, ValueError):
            _write(stdout, _error("ValueError: result is not JSON-safe"))
    return 0


def handle(request: Any) -> Dict[str, Any]:
    """Bind ``arguments`` and evaluate ``code`` in a fresh namespace."""
    if not isinstance(request, dict):
        return _error("the request must be a JSON object")
    code = request.get("code", "")
    arguments = request.get("arguments", [])
    if not isinstance(code, str):
        return _error("TypeError: code must be a string")
    if not isinstance(arguments, list):
        return _error("TypeError: arguments must be a list")
    captured = io.StringIO()
    previous_stdin = sys.stdin
    # User code must not read the protocol stream. The parent keeps that pipe
    # open for the next formula.
    sys.stdin = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured):
            data = bind_arguments(arguments)
            try:
                value = execute(code, data, bindings())
                value = to_calc(value)
                return normalize(value)
            except MissingLibrary as exc:
                return _error(str(exc))
            except ImportError as exc:
                friendly = message_for_import(exc)
                if friendly:
                    return _error(friendly)
                return report(exc)
            except (Exception, SystemExit) as exc:
                return report(exc)
    finally:
        sys.stdin = previous_stdin


def _read_message(stdin: Any) -> Optional[bytes]:
    chunks = []
    size = 0
    while True:
        piece = stdin.readline()
        if not piece:
            if not chunks:
                return None
            break
        size += len(piece)
        chunks.append(piece)
        if size > _MAX_REQUEST_BYTES:
            if b"\n" not in piece:
                _discard_rest_of_line(stdin)
            raise _RequestTooLarge()
        if piece.endswith(b"\n") or piece.endswith(b"\r"):
            break
    return b"".join(chunks).strip()


def _discard_rest_of_line(stdin: Any) -> None:
    while True:
        extra = stdin.readline()
        if not extra or b"\n" in extra:
            return


def _error(text: str) -> Dict[str, Any]:
    return {"ok": False, "kind": "error", "message": py_error(text)}


def _write(stdout: Any, result: Dict[str, Any]) -> None:
    payload = json.dumps(
        result,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )
    stdout.write(payload.encode("utf-8") + b"\n")
    stdout.flush()


if __name__ == "__main__":
    sys.exit(main())
