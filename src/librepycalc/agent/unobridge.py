"""Talk to a running LibreOffice over a loopback UNO socket.

Start LibreOffice with ``--accept='socket,host=127.0.0.1,port=2002;urp;'``.
``import uno`` happens only here, so the rest of the package runs without it.
Cells are written with ``setValue`` / ``setString`` only, so a value that
starts with ``=`` is stored as text and is never evaluated.
"""

from __future__ import annotations

from typing import Any, List

from librepycalc.agent.proposal import normalize_cell


def connect(host: str = "127.0.0.1", port: int = 2002) -> Any:
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("Agent Mode only connects to the local machine")
    import uno  # noqa: WPS433 (only available inside LibreOffice's Python)

    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
    ctx = resolver.resolve("uno:socket,host={0},port={1};urp;StarOffice.ComponentContext".format(host, port))
    desktop = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
    return desktop


class CalcSheet(object):
    """One sheet of the active Calc document."""

    def __init__(self, desktop: Any, sheet_name: str = "") -> None:
        doc = desktop.getCurrentComponent()
        if doc is None or not hasattr(doc, "Sheets"):
            raise RuntimeError("no Calc document is open")
        self.sheet = doc.Sheets.getByName(sheet_name) if sheet_name else doc.CurrentController.ActiveSheet

    def read(self, range_name: str) -> List[List[Any]]:
        rng = self.sheet.getCellRangeByName(range_name)
        return [[(None if v == "" else v) for v in row] for row in rng.getDataArray()]

    def read_cell(self, name: str) -> Any:
        cell = self.sheet.getCellRangeByName(normalize_cell(name))
        text = cell.getString()
        return None if text == "" else (cell.getValue() if cell.getType().value == "VALUE" else text)

    def write(self, name: str, value: Any) -> None:
        cell = self.sheet.getCellRangeByName(normalize_cell(name))
        if value is None:
            cell.setString("")
        elif isinstance(value, (int, float)):
            cell.setValue(float(value))
        else:
            cell.setString(str(value))
