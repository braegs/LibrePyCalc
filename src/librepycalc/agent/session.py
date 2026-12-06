"""Ask Grok about a range, review the proposal, apply only on approval.

``sheet`` is any object with ``read(range_name) -> rows``,
``read_cell(name) -> value`` and ``write(cell, value)``. The LibreOffice one
is in ``unobridge``; tests use a dict-backed fake.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from librepycalc.agent import config as config_mod
from librepycalc.agent import grok, proposal


def ask(sheet: Any, range_name: str, prompt: str, cfg: Optional[config_mod.GrokConfig] = None,
        transport: grok.Transport = grok.urllib_transport) -> Dict[str, Any]:
    """Read the range, ask Grok, return a validated proposal. Writes nothing."""
    if not prompt or not prompt.strip():
        raise ValueError("write a request for Grok")
    cfg = cfg or config_mod.load()  # raises ConfigError before any network use
    rows = sheet.read(range_name)
    reply = grok.chat(cfg, proposal.build_messages(prompt.strip(), range_name, rows), transport)
    return proposal.parse(reply)


def current_values(sheet: Any, prop: Dict[str, Any]) -> Dict[str, Any]:
    return {w["cell"]: sheet.read_cell(w["cell"]) for w in prop["writes"]}


def apply(sheet: Any, prop: Dict[str, Any]) -> int:
    """Write the approved cells. The caller must have asked the user first."""
    for w in prop["writes"]:
        sheet.write(w["cell"], w["value"])
    return len(prop["writes"])


def review_and_apply(sheet: Any, prop: Dict[str, Any], approve: Callable[[str], bool]) -> int:
    """Show the proposal to ``approve(text)``; write only if it returns True."""
    if not prop["writes"]:
        approve(proposal.render(prop, {}))
        return 0
    if approve(proposal.render(prop, current_values(sheet, prop))):
        return apply(sheet, prop)
    return 0
