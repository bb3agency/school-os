"""QR codes as inline SVG (the only module that imports ``segno``: BSD-3-Clause, no dependencies;
CLAUDE.md §11 licence check in apps/api/pyproject.toml).

An inline SVG path: no image file, no ``img`` element and no network, so a page's CSP
(``img-src 'none'``) and the PDF renderer need nothing new. Error correction ``M`` (15 %) survives a
fold or a stamp across the corner of the paper. The caller decides what may be encoded:
``app.certificates.qr`` only verification links, ``app.identity.two_step`` only an authenticator
set-up.
"""

from __future__ import annotations

import re
from typing import Final

import segno

_SVG_OPEN: Final = re.compile(r"^<svg\b")


def svg(data: str, *, label: str) -> str:
    """An inline SVG of the QR code for ``data``, with an accessible name."""
    code = segno.make(data, error="m", micro=False)
    inline = code.svg_inline(scale=3, border=2, dark="#000", light="#fff", svgclass="qr")
    name = label.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    return _SVG_OPEN.sub(f'<svg role="img" aria-label="{name}"', inline, count=1)


__all__ = ["svg"]
