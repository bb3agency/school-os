"""What the document tools show the model (FR-KB-003): IST dates and which files are listed.

Dates are IST school days, never the UTC date.

A version uploaded or an answer verified between 00:00 and 05:30 IST falls on the previous UTC
day; the tool text (and the number check that reads it) must carry the school's day."""

from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace
from typing import Any, cast

import pytest

from app.documents import service as documents
from app.knowledge.config.chunking import load_chunking_config
from app.knowledge.config.tools import load_tools_config
from app.knowledge.retrieval.verified import VerifiedHit
from app.knowledge.tools.documents import (
    LIST_NAME,
    LIST_PAGE,
    ListDocumentsTool,
    _metadata_block,
    verified_block,
)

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


def test_FR_KB_132_list_documents_passes_over_student_record_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A2-2: certificate PDFs (one student's record, YK-02) are never listed, and a run of newer
    receipts and certificates does not leave the list empty."""

    def doc(purpose: str, title: str) -> Any:
        return SimpleNamespace(
            id=uuid.uuid4(),
            purpose=purpose,
            sensitivity="C2",
            doc_type="circular",
            title=title,
            issuer=None,
            issued_on=None,
            current_version=SimpleNamespace(version_no=1, created_at=EARLY_IST_AS_UTC),
        )

    excluded = load_chunking_config().extraction.excluded_purposes
    assert "certificate" in excluded
    newest = [doc(p, "Student file") for p in excluded for _ in range(LIST_PAGE)]
    store = [*newest, doc("circular", "Exam schedule")]

    def page(
        _session: Any, _ctx: Any, *, limit: int, before_id: uuid.UUID | None = None, **_: Any
    ) -> tuple[list[Any], uuid.UUID | None]:
        start = 0 if before_id is None else [d.id for d in store].index(before_id) + 1
        found = store[start : start + limit]
        return found, found[-1].id if start + limit < len(store) else None

    monkeypatch.setattr(documents, "list_documents", page)
    tool = ListDocumentsTool(load_tools_config().tools[LIST_NAME])
    ctx = SimpleNamespace(has=lambda _permission: True)
    outcome = tool.run(cast(Any, None), cast(Any, ctx), "call-1", {})
    assert [b.title for b in outcome.blocks] == ["Circular · Exam schedule"]
