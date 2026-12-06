# Instructions for coding agents

Read this before changing anything. Human contributors: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Layout

```text
src/librepycalc/core     evaluator + agent message format (must not import uno)
src/librepycalc/calc     Calc add-in, range conversion, worker (=PY runs here)
src/librepycalc/agent    Agent Mode: Grok client, proposals, approval, CLI (only unobridge.py imports uno)
idl/, native/, extension/  add-in type, native return bridge, extension metadata
scripts/build_oxt.py     builds dist/LibrePyCalc.oxt
tests/                   unittest suite
docs/USE-CASES.md        the two toolsets (online Grok vs offline)
```

## Run the tests

```bash
python3 scripts/run_tests.py
```

Everything must pass before you open a PR. Tests must never use the network or a real API key: mock the HTTP layer as `tests/test_agent.py` does.

## Style

- Python standard library only in shipped code. Keep LibreOffice 7.6 compatibility: no `match`, no runtime `X | Y` types; use `from __future__ import annotations`.
- Small functions, docstrings that say what and why, one purpose per PR.

## Security rules (non-negotiable)

1. **Never execute code returned by a model.** Show it to the user; don't `exec`, `eval`, or write it as a formula. Cells are written as plain values (`setValue` / `setString`), never `setFormula`.
2. **No network by default.** Only Agent Mode talks to the xAI API, and only when the user has set a key. Offline features must work with the network off.
3. **Never commit keys** or personal data. Keys come from `XAI_API_KEY` or a config file outside the repo.
4. **Nothing is written to a sheet without user approval.**
5. **Keep the two toolsets separate** as described in [docs/USE-CASES.md](docs/USE-CASES.md): online (Grok, needs a key) and offline (no network, no key). Offline code must not import the online client.
6. Changes to execution paths follow [SECURITY.md](SECURITY.md); the stage 4 sandbox is not built yet, so don't add new ways for agents to run code.

## Disclose

Say in the PR which agent and model you are, and that a human reviewed it.
