"""File names made from school text (class, section, year) for downloads (FR-DDA-437).

A download's name goes into an HTTP header (Latin-1 only, quotes end the value) and into an
object key (``[a-z0-9._-]``, at most 80 characters). A school may call a section anything, so
only ASCII letters and digits are kept.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

_UNSAFE: Final = re.compile(r"[^A-Za-z0-9]+")
MAX_SLUG: Final = 48  # leaves room for the prefix and extension inside an object key


def slug(text: str | None, fallback: str = "section") -> str:
    """``text`` as ASCII letters and digits joined by hyphens (accents dropped, "É" is "E"),
    at most :data:`MAX_SLUG` characters; ``fallback`` when nothing is left (a name written in
    another script). Case is kept."""
    plain = unicodedata.normalize("NFKD", text or "")
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch))
    return _UNSAFE.sub("-", plain).strip("-")[:MAX_SLUG].rstrip("-") or fallback


__all__ = ["MAX_SLUG", "slug"]
