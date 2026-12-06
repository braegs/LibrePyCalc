"""JSON command envelope for Agent Mode.

Stage 1 defines the shape. Nothing in this module opens a socket, talks to
LibreOffice, or runs a command.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

OK = 0
BAD_REQUEST = 1
NOT_FOUND = 2
PYTHON_ERROR = 3
IO_ERROR = 4
UNSUPPORTED = 5
DENIED = 6
INTERNAL = 100

STATUS_BY_CODE = {
    OK: "ok",
    BAD_REQUEST: "bad_request",
    NOT_FOUND: "not_found",
    PYTHON_ERROR: "python_error",
    IO_ERROR: "io_error",
    UNSUPPORTED: "unsupported",
    DENIED: "denied",
    INTERNAL: "internal",
}

# Normative command names. Later stages implement them; they do not rename them.
COMMANDS = (
    "calc.insert_python",
    "calc.read_range",
    "calc.write_range",
    "calc.export",
    "membership.status",
    "membership.badge",
    "membership.share_link",
)


def response(
    command_id: Optional[str],
    code: int,
    result: Any = None,
    message: Optional[str] = None,
) -> Dict[str, Any]:
    """Build one response object.

    ``code`` must be a value in ``STATUS_BY_CODE``. ``message`` is included
    only when the caller has an error string to report.
    """
    try:
        status = STATUS_BY_CODE[code]
    except KeyError as exc:
        raise ValueError("unknown status code: {0}".format(code)) from exc
    body = {
        "id": command_id,
        "ok": code == OK,
        "status": status,
        "code": code,
        "result": result,
    }
    if message is not None:
        body["error"] = {"message": message}
    return body


def request(command: str, args: Optional[Mapping[str, Any]] = None, command_id: Optional[str] = None) -> Dict[str, Any]:
    """Build one request object. The command must be one of ``COMMANDS``."""
    if command not in COMMANDS:
        raise ValueError("unknown command: {0}".format(command))
    return {
        "id": command_id,
        "command": command,
        "args": dict(args or {}),
    }
