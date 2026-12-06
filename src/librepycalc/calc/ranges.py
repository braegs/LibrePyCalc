"""Convert Calc values into JSON-safe lists.

The worker never sees UNO objects. The add-in unwraps those first and then
calls ``plain`` so the child receives numbers, strings, booleans, and lists.
"""

from __future__ import annotations

import math
from typing import Any


def plain(value: Any) -> Any:
    """Return a JSON-safe copy of a nested tuple or list of cell values."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return value
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return str(value)
