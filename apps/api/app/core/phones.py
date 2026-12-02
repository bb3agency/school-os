"""Indian mobile numbers (FR-STU-008). Pure: one rule for numbers typed by hand and from files."""

from __future__ import annotations

import re
import unicodedata
from typing import Final

_SEPARATORS: Final = re.compile(r"[\s().-]")
_MOBILE: Final = re.compile(r"(?:\+?91|0)?([6-9][0-9]{9})")


def mobile_digits(raw: str) -> str | None:
    """The 10 digits of an Indian mobile number (``+91``/``0`` prefixes and separators removed),
    or ``None``. The caller refuses Aadhaar-like values first (invariant 4)."""
    match = _MOBILE.fullmatch(_SEPARATORS.sub("", unicodedata.normalize("NFC", raw)))
    return match.group(1) if match is not None else None
