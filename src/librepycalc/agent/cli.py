"""``python -m librepycalc.agent ask`` : ask Grok about a range in Calc.

    python -m librepycalc.agent ask --range A1:B10 --prompt "Sum column B in C1"
    python -m librepycalc.agent status

Nothing is written until you type ``y`` at the prompt (or pass ``--yes``).
"""

from __future__ import annotations

import argparse
import sys
from typing import Any, Callable, List, Optional

from librepycalc.agent import config as config_mod
from librepycalc.agent import grok, session
from librepycalc.agent.proposal import ProposalError


def _prompt_user(text: str) -> bool:
    print(text)
    return input("\nWrite these changes to the sheet? [y/N] ").strip().lower() in ("y", "yes")


def run(argv: Optional[List[str]] = None, sheet: Any = None, transport: grok.Transport = grok.urllib_transport,
        approve: Callable[[str], bool] = _prompt_user, out: Any = None) -> int:
    out = out or sys.stdout
    parser = argparse.ArgumentParser(prog="librepycalc.agent")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="show whether a Grok key is configured (never prints the key)")
    ask = sub.add_parser("ask", help="ask Grok about a range")
    ask.add_argument("--range", dest="range_name", required=True, help="for example A1:B10")
    ask.add_argument("--prompt", required=True)
    ask.add_argument("--sheet", default="", help="sheet name (default: the active sheet)")
    ask.add_argument("--port", type=int, default=2002)
    ask.add_argument("--yes", action="store_true", help="apply without asking (not recommended)")
    ask.add_argument("--dry-run", action="store_true", help="show the proposal and never write")
    args = parser.parse_args(argv)

    def say(text: str) -> None:
        print(text, file=out)

    try:
        cfg = config_mod.load()
    except config_mod.ConfigError as exc:
        say("Error: {0}".format(exc))
        return 2
    if args.command == "status":
        say("Grok is configured: model {0}, endpoint {1}. The key is hidden.".format(cfg.model, cfg.base_url))
        return 0
    try:
        if sheet is None:
            from librepycalc.agent import unobridge

            sheet = unobridge.CalcSheet(unobridge.connect(port=args.port), args.sheet)
        prop = session.ask(sheet, args.range_name, args.prompt, cfg, transport)
        if args.dry_run:
            chooser = lambda text: (say(text), False)[1]  # noqa: E731
        elif args.yes:
            chooser = lambda text: (say(text), True)[1]  # noqa: E731
        else:
            chooser = approve
        written = session.review_and_apply(sheet, prop, chooser)
    except (grok.GrokError, ProposalError, ValueError, RuntimeError) as exc:
        say("Error: {0}".format(exc))
        return 1
    say("Wrote {0} cell(s).".format(written) if written else "Nothing was written.")
    return 0


def main() -> None:
    sys.exit(run())
