"""Report card parent link helpers (FR-PUB-017..FR-PUB-030). Synthetic data only.

Loaded by path from tests/public, tests/messaging and the security suites. Batches and cards are
written the way the generation writes them (tests/academics/report_cards_security_support.py
does the same), so these tests do not need the exam and marks pipeline (covered by
tests/academics/test_report_cards.py).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, text

from app.academics.models import ReportCard, ReportCardBatch
from app.academics.report_card_schemas import (
    CardAttendance,
    CardColumn,
    CardSubject,
    GradeBandOut,
    ReportCardContent,
)
from app.core.db import tenant_session
from app.tenancy import service as tenancy
from app.tenancy.schemas import SectionCreate

SETTINGS = "/api/v1/report-cards/settings/parent-links"
BATCH_LINKS = "/api/v1/report-card-batches/{batch_id}/parent-links"
CARD_LINKS = "/api/v1/report-cards/{card_id}/parent-links"
PREVIEW = "/api/v1/report-card-batches/{batch_id}/parent-messages/preview"
SEND = "/api/v1/report-card-batches/{batch_id}/parent-messages"
ADMISSION_NO = "SYN-RC-0042"
REMARK = "Synthetic remark: reads every day and helps classmates."


def content(*, rank: int | None = None, name: str = "Synthetica Report") -> dict[str, Any]:
    return ReportCardContent(
        template="cce",
        school_name="Synthetic School",
        school_address="",
        school_affiliation="",
        school_place="",
        title="Progress report card",
        period="T1",
        period_name="Term 1",
        year_label="2026-27",
        class_label="Class IX A",
        student_name=name,
        admission_no=ADMISSION_NO,
        roll_no="7",
        scheme_key="bseap-cce",
        scheme_name="AP State Board CCE (FA and SA)",
        scheme_version=1,
        columns=[CardColumn(key="FA1", label="FA 1", kind="exam_type", max="50")],
        subjects=[
            CardSubject(
                code="MAT", name="Mathematics", cells=["41"], percent=Decimal("82.00"), grade="A2"
            )
        ],
        overall_percent=Decimal("82.00"),
        overall_grade="A2",
        rank=rank,
        rank_of=40 if rank is not None else None,
        attendance=CardAttendance(present=48, working_days=50),
        remark=REMARK,
        grades=[GradeBandOut(grade="A2", min=81, max=90, points=9)],
        generated_on=dt.date(2026, 10, 1),
        generation=1,
    ).model_dump(mode="json")


def fresh_section(school: Any) -> uuid.UUID:
    """A new class IX section of the current year (one batch per section and period)."""
    owner = school.people["owner"]
    with tenant_session(school.tenant_id, owner.user_id) as db:
        out = tenancy.create_section(
            db,
            SectionCreate(
                academic_year_id=school.ids["year"],
                class_id=school.ids["class_ix"],
                name=f"R{uuid.uuid4().hex[:6]}",
            ),
        )
    return out.id


def card(
    school: Any,
    student_id: uuid.UUID,
    *,
    section_id: uuid.UUID | None = None,
    period: str = "T1",
    approved: bool = True,
    rank: int | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    """A batch of ``period`` with one card of ``student_id``, in ``section_id`` (default: a
    fresh class IX section, so batches never collide). Returns (batch_id, card_id)."""
    owner = school.people["owner"]
    section_id = section_id or fresh_section(school)
    batch_id, card_id = uuid.uuid4(), uuid.uuid4()
    data = content(rank=rank)
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).digest()
    now = dt.datetime.now(dt.UTC)
    with tenant_session(school.tenant_id, owner.user_id) as db:
        db.add(
            ReportCardBatch(
                id=batch_id,
                tenant_id=school.tenant_id,
                academic_year_id=school.ids["year"],
                section_id=section_id,
                period=period,
                scheme_key="bseap-cce",
                scheme_version=1,
                status="approved" if approved else "pending_approval",
                generation=1,
                print_rank=rank is not None,
                generated_by=owner.user_id,
                approved_by=owner.user_id if approved else None,
                approved_at=now if approved else None,
            )
        )
        db.flush()
        db.add(
            ReportCard(
                id=card_id,
                tenant_id=school.tenant_id,
                batch_id=batch_id,
                student_id=student_id,
                generation=1,
                content=data,
                content_sha256=digest,
                pdf_status="none",
            )
        )
    return batch_id, card_id


def switch(admin: Engine, tenant_id: uuid.UUID, *, on: bool, user_id: uuid.UUID) -> None:
    """The school's report card link switch, written directly (test setup)."""
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO sis.report_card_settings (id, tenant_id, updated_by, "
                "parent_links_enabled) VALUES (gen_random_uuid(), :t, :u, :on) "
                "ON CONFLICT (tenant_id) DO UPDATE SET parent_links_enabled = :on"
            ),
            {"t": tenant_id, "u": user_id, "on": on},
        )


def regenerate(admin: Engine, batch_id: uuid.UUID) -> None:
    """The batch put back to waiting for approval with a new generation (what a regeneration
    does to the rows; the revocation itself is tested through report_card_share)."""
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE sis.report_card_batches SET status = 'pending_approval', "
                "generation = generation + 1, approved_by = NULL, approved_at = NULL "
                "WHERE id = :b"
            ),
            {"b": batch_id},
        )
