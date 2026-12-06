"""Turn Grok's reply into a proposal the user can review.

A proposal is data: an explanation, some cell writes, and optional Python
source to read. Nothing here runs the Python, and cell writes are plain
values (text or numbers), never formulas.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List

MAX_WRITES = 500
MAX_TEXT = 32000
_CELL = re.compile(r"^[A-Za-z]{1,3}[0-9]{1,7}$")

SYSTEM_PROMPT = (
    "You help with a LibreOffice Calc spreadsheet. You are given the user's request "
    "and the values of a selected range as rows of cells. Reply with ONE JSON object "
    'and nothing else: {"explanation": "short plain text", "writes": [{"cell": "C2", '
    '"value": 42}], "python": "optional code for the user to read"}. '
    "Use A1-style cell names that match the range you were given or cells next to it. "
    "Values are numbers or text. Do not write formulas. Never include anything but the JSON."
)


class ProposalError(Exception):
    """Grok's reply could not be turned into a safe proposal."""


def build_messages(prompt: str, range_name: str, rows: List[List[Any]]) -> List[Dict[str, str]]:
    table = json.dumps(rows, ensure_ascii=False)
    user = "Request: {0}\n\nRange {1} (rows of cells, null is empty):\n{2}".format(prompt, range_name, table)
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def _json_text(reply: str) -> str:
    text = reply.strip()
    fence = re.match(r"^```[a-zA-Z]*\s*(.*?)\s*```$", text, re.S)
    if fence:
        text = fence.group(1)
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            text = text[start:end + 1]
    return text


def normalize_cell(name: str) -> str:
    return name.strip().replace("$", "").upper()


def parse(reply: str) -> Dict[str, Any]:
    """Validate a reply. Returns {"explanation", "writes", "python"}."""
    try:
        data = json.loads(_json_text(reply))
    except ValueError:
        raise ProposalError("Grok did not return valid JSON, so nothing was proposed")
    if not isinstance(data, dict):
        raise ProposalError("Grok's reply was not a JSON object")
    explanation = data.get("explanation", "")
    python = data.get("python")
    if not isinstance(explanation, str):
        raise ProposalError("the explanation must be text")
    if python is not None and not isinstance(python, str):
        raise ProposalError("the python field must be text")
    raw = data.get("writes", [])
    if not isinstance(raw, list):
        raise ProposalError("writes must be a list")
    if len(raw) > MAX_WRITES:
        raise ProposalError("Grok proposed {0} writes; the limit is {1}".format(len(raw), MAX_WRITES))
    writes = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("cell"), str):
            raise ProposalError("each write needs a cell name")
        cell = normalize_cell(item["cell"])
        if not _CELL.match(cell):
            raise ProposalError("not a cell name: {0!r}".format(item["cell"][:20]))
        if cell in seen:
            raise ProposalError("cell {0} appears twice".format(cell))
        seen.add(cell)
        value = item.get("value")
        if isinstance(value, bool) or not (value is None or isinstance(value, (int, float, str))):
            raise ProposalError("cell {0}: the value must be a number or text".format(cell))
        if isinstance(value, str) and len(value) > MAX_TEXT:
            raise ProposalError("cell {0}: the text is too long".format(cell))
        writes.append({"cell": cell, "value": value})
    return {"explanation": explanation[:MAX_TEXT], "writes": writes, "python": python[:MAX_TEXT] if python else None}


def render(proposal: Dict[str, Any], current: Dict[str, Any]) -> str:
    """Plain-text preview: what would change, and the code (not run)."""
    lines = ["Grok says: " + (proposal["explanation"] or "(no explanation)"), ""]
    if proposal["writes"]:
        lines.append("Proposed changes ({0}):".format(len(proposal["writes"])))
        for w in proposal["writes"]:
            old = current.get(w["cell"])
            lines.append("  {0}: {1!r} -> {2!r}".format(w["cell"], old, w["value"]))
    else:
        lines.append("No cell changes proposed.")
    if proposal["python"]:
        lines += ["", "Python Grok suggests (shown for you to read; it is NOT run):", proposal["python"]]
    return "\n".join(lines)
