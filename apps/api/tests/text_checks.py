"""Helpers for "this value must not appear" checks on audit rows, logs and summaries.

Ids are random hex, so a short value such as "2012" or "042" can turn up inside one by
chance; checks strip the ids first, then look for the value (it must appear nowhere else).
"""

from __future__ import annotations

import re
from typing import Any

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def without_ids(value: Any) -> str:
    """``str(value)`` with every UUID removed."""
    return _UUID.sub("", str(value))
