"""A small OpenAI-compatible chat-completions client for the xAI API.

Standard library only. The HTTP layer is a function you can replace, so the
tests never touch the network.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List

from librepycalc.agent.config import GrokConfig

# transport(url, headers, body_bytes, timeout) -> (status, response_bytes)
Transport = Callable[[str, Dict[str, str], bytes, float], Any]


class GrokError(Exception):
    """The request failed. The message never contains the API key."""


def urllib_transport(url: str, headers: Dict[str, str], body: bytes, timeout: float) -> Any:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(8 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(64 * 1024)
    except (urllib.error.URLError, OSError) as exc:
        raise GrokError("could not reach the Grok API: {0}".format(type(exc).__name__))


def chat(config: GrokConfig, messages: List[Dict[str, str]], transport: Transport = urllib_transport) -> str:
    """Send one chat-completions request and return the reply text."""
    body = json.dumps({"model": config.model, "messages": messages, "temperature": 0}).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + config.api_key,
        "User-Agent": "LibrePyCalc",
    }
    status, raw = transport(config.base_url + "/chat/completions", headers, body, config.timeout)
    if status in (401, 403):
        raise GrokError("the Grok API rejected the key (HTTP {0}). Check XAI_API_KEY.".format(status))
    if status == 429:
        raise GrokError("the Grok API says too many requests or no credit (HTTP 429). Try again later.")
    if status != 200:
        raise GrokError("the Grok API returned HTTP {0}".format(status))
    try:
        data = json.loads(raw.decode("utf-8"))
        text = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError, UnicodeError):
        raise GrokError("the Grok API reply was not in the expected format")
    if not isinstance(text, str) or not text.strip():
        raise GrokError("the Grok API returned an empty reply")
    return text
