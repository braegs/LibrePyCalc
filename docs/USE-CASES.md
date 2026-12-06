# Who LibrePyCalc is for

## The core idea

**Let normal code do the math, and let the AI do the talking.**

Spreadsheet math and data crunching run in Python on your own CPU. That is instant, free, deterministic (the same input always gives the same answer), and private. AI models are good at explaining, summarizing, and deciding what to do, but they are slow, cost money or usage, and often get arithmetic wrong. So LibrePyCalc keeps the numbers in Python and uses the model only for the conversation.

There are two kinds of users and two toolsets. Both share the same Python engine.

## Use case 1: Grok users (online)

You use Grok and have an xAI API key. You want Grok to look at a range in your sheet, explain it, and suggest changes, without handing it your whole document.

**Toolset: Agent Mode with the xAI API**

| Tool | Status |
| --- | --- |
| `python -m librepycalc.agent ask --range A1:B10 --prompt "..."`: Grok reads only the selected range and proposes changes. Nothing is written until you approve. | ✅ Built |
| Your own key from `XAI_API_KEY` or `~/.config/librepycalc/grok.json`. No key means nothing is sent. | ✅ Built |
| Grok's suggested Python is shown, never run. Cells are written as plain values, never formulas. | ✅ Built |
| **Agent doorway**: a local command-line / MCP server so Grok Bot or other online agents can hand calculation jobs to your machine. That saves model usage and keeps the spreadsheet data local. | 🕓 Planned |
| `=GROK()` cell function and a menu entry (roadmap 7b) | 🕓 Planned |

See the README's [Agent Mode section](../README.md#agent-mode-grok) for setup.

## Use case 2: Omarchy and other offline / local-agent users

You run without internet, or with small local models (under 1B parameters, for example Qwen through llama.cpp). Small models are weak at math, so they should hand calculations off instead of guessing.

**Toolset: local Python in cells, with no network**

| Tool | Status |
| --- | --- |
| `=PY()` / `=PYTHON()` in cells: Python's standard library, evaluated in a separate local process with a 10-second limit. No network, no key. | ✅ Built |
| The same **agent doorway** (local command-line / MCP server) in fully offline mode: no network, no API key. A small local model sends a calculation and gets back an exact answer. | 🕓 Planned |
| Install note for Omarchy / Arch Linux | 🕓 Planned |

**What's tested today:** the test suite runs on Linux (54 tests, including Agent Mode with a mocked API). The `=PY()` smoke test runs headless LibreOffice when the LibreOffice SDK is installed. Agent Mode has not yet been tried against a live LibreOffice session, and nothing has been tested on Omarchy specifically yet.

## The two toolsets side by side

| | Grok users (online) | Omarchy / offline users |
| --- | --- | --- |
| Main tool | Agent Mode: `python -m librepycalc.agent ask` | `=PY()` / `=PYTHON()` in cells |
| Status | ✅ Built (first version) | ✅ Built |
| Who does the math | Python on your CPU; Grok explains and proposes | Python on your CPU |
| Network | Yes, to the xAI API, only the range you select | None |
| API key | Your own xAI key | None |
| Writes to your sheet | Only after you approve | Only the formula's own cell |
| Agent doorway (CLI / MCP) | 🕓 Planned: online agents delegate calculations to your machine | 🕓 Planned: offline mode, no network, no key |
| Cell function for the model | 🕓 Planned: `=GROK()` | (not needed) |

## Shared requirement: the sandbox (stage 4, planned)

Before any agent, online or offline, is allowed to send code to run, LibrePyCalc needs a locked-down sandbox: no network, no file access outside the sheet's data, and time and memory limits.

> ⚠️ **Until stage 4 ships, agent-delegated code is not safe.** `=PY()` runs Python with your user's permissions. Only run code you have read, and don't open spreadsheets from people you don't trust while LibrePyCalc is installed. See [SECURITY.md](../SECURITY.md).
