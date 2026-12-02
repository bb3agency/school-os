"""QR codes for certificate verification links (ADR-0045 decision 4; FR-CERT-020), drawn by
``app.core.qr``."""

from __future__ import annotations

import re
from typing import Final

from app.core import qr

_SAFE_URL: Final = re.compile(r"^https?://[A-Za-z0-9.:\-\[\]]+/v/[0-9A-Z]{16}$")


def qr_svg(url: str, *, label: str) -> str:
    """An inline SVG of the QR code for ``url`` (a verification link), with an accessible name.
    Only verification links are accepted (``<origin>/v/<code>``): nothing else is ever encoded."""
    if not _SAFE_URL.fullmatch(url):
        raise ValueError("only verification links are encoded")
    return qr.svg(url, label=label)


__all__ = ["qr_svg"]
