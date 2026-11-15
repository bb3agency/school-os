"""Offline stand-in for report-card remark drafts (``SOS_KB_PROVIDER_MODE=fake``; ADR-0065).

Deterministic, no model: for each student block of the request (schema
``sos:report_card_remarks.v1``) it returns the block's phrase-bank draft, lightly rephrased
("has done" -> "has shown"), so local development, CI and the eval harness exercise the request
builder and the server-side checks (docs/06 §13.16): the numbers measure those, never a model.
"""

from __future__ import annotations

import re
from typing import Any, Final

_REF: Final = re.compile(r"^(S\d{1,3})$", re.MULTILINE)
_DRAFT: Final = re.compile(r'^- phrase-bank draft: "(?P<text>.*)"$', re.MULTILINE)
_SWAPS: Final = (("has done", "has shown"), ("this term", "in this term"))


def _rephrase(text: str) -> str:
    for old, new in _SWAPS:
        if old in text:
            return text.replace(old, new, 1)
    return text


def remark_drafts(request_text: str) -> dict[str, Any]:
    remarks: list[dict[str, str]] = []
    refs = list(_REF.finditer(request_text))
    for i, match in enumerate(refs):
        end = refs[i + 1].start() if i + 1 < len(refs) else len(request_text)
        found = _DRAFT.search(request_text, match.end(), end)
        if found is not None:
            remarks.append({"ref": match.group(1), "text": _rephrase(found.group("text"))})
    return {"remarks": remarks}


__all__ = ["remark_drafts"]
