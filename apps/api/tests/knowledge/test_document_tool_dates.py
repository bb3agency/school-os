"""Dates the document tools show the model are IST school days, never the UTC date (FR-KB-003).

A version uploaded or an answer verified between 00:00 and 05:30 IST falls on the previous UTC
day; the tool text (and the number check that reads it) must carry the school's day."""

from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace
from typing import Any, cast

from app.knowledge.retrieval.verified import VerifiedHit
from app.knowledge.tools.documents import _metadata_block, verified_block

# 01:00 IST on 23/11/2026 is 19:30 UTC on 22/11/2026.
EARLY_IST_AS_UTC = dt.datetime(2026, 11, 22, 19, 30, tzinfo=dt.UTC)


def test_verified_answer_block_dates_in_ist() -> None:
    hit = VerifiedHit(
        id=uuid.uuid4(),
        question="When do exams begin?",
        answer_text="On 01/12/2026.",
        verified_at=EARLY_IST_AS_UTC,
        score=1.0,
    )
    block = verified_block(hit)
    assert "verified 23/11/2026" in block.title
    assert "22/11/2026" not in block.title


def test_list_documents_block_upload_date_in_ist() -> None:
    doc = SimpleNamespace(
        id=uuid.uuid4(), doc_type="circular", title="Exam schedule", issuer=None, issued_on=None
    )
    version = SimpleNamespace(version_no=2, created_at=EARLY_IST_AS_UTC)
    block = _metadata_block(cast(Any, doc), cast(Any, version))
    assert "uploaded on 23/11/2026" in block.text
    assert "22/11/2026" not in block.text
