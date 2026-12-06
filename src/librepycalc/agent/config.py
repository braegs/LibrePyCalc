"""Where the Grok API key comes from.

The key is read from the ``XAI_API_KEY`` environment variable, or from a
local file outside the repository (``~/.config/librepycalc/grok.json``, or
the path in ``LIBREPYCALC_CONFIG``). It is never written to a spreadsheet,
a log, or an error message. With no key there is no network call.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

DEFAULT_BASE_URL = "https://api.x.ai/v1"
DEFAULT_MODEL = "grok-4.7"
DEFAULT_TIMEOUT = 60.0


class ConfigError(Exception):
    """The key or the config file is missing or unusable."""


class GrokConfig(object):
    def __init__(self, api_key: str, model: str, base_url: str, timeout: float) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def __repr__(self) -> str:  # never show the key
        return "GrokConfig(model={0!r}, base_url={1!r}, key=<hidden>)".format(self.model, self.base_url)


def config_path(env: Optional[Dict[str, str]] = None) -> str:
    env = os.environ if env is None else env
    override = env.get("LIBREPYCALC_CONFIG")
    if override:
        return override
    home = env.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(home, "librepycalc", "grok.json")


def _read_file(path: str) -> Dict[str, Any]:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ConfigError("cannot read the config file {0}: {1}".format(path, type(exc).__name__))
    if not isinstance(data, dict):
        raise ConfigError("the config file {0} must hold a JSON object".format(path))
    return data


def load(env: Optional[Dict[str, str]] = None) -> GrokConfig:
    """Return the settings, or raise ConfigError that says how to set a key."""
    env = dict(os.environ) if env is None else env
    data = _read_file(config_path(env))
    key = (env.get("XAI_API_KEY") or str(data.get("api_key") or "")).strip()
    if not key:
        raise ConfigError(
            "No Grok API key. Set the XAI_API_KEY environment variable, or put "
            '{{"api_key": "..."}} in {0}. Nothing was sent.'.format(config_path(env))
        )
    model = (env.get("XAI_MODEL") or str(data.get("model") or "") or DEFAULT_MODEL).strip()
    base = (env.get("XAI_BASE_URL") or str(data.get("base_url") or "") or DEFAULT_BASE_URL).strip()
    if not (base.startswith("https://") or base.startswith("http://127.0.0.1") or base.startswith("http://localhost")):
        raise ConfigError("base_url must be https:// (or a loopback address for a local server)")
    try:
        timeout = float(env.get("XAI_TIMEOUT") or data.get("timeout") or DEFAULT_TIMEOUT)
    except ValueError:
        raise ConfigError("timeout must be a number of seconds")
    if not 1 <= timeout <= 600:
        raise ConfigError("timeout must be between 1 and 600 seconds")
    return GrokConfig(key, model, base, timeout)
