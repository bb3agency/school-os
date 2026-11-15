"""Report card parent links end to end with real generation, approval and PDFs (FR-PUB-018..
FR-PUB-021; ADR-0046 amendment of 2026-11-15). Synthetic data only (invariant 11).

A school of its own from ``tests/insights/support.py`` (9A with a1, a2 and its class teacher
``ct``). Marks are recorded and locked, the cards generated and approved, their PDFs rendered
with a fake renderer and marked scanned; then a link is made, the parent page offers the PDF and
the document route answers a presigned link (audited ``via: parent_link``), and generating the
cards again revokes the link in the same transaction (FR-PUB-020).
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.academics import report_card_share as share
from app.academics import report_cards
from app.academics import scheme_service as schemes
from app.academics import service as academics
from app.academics import subject_catalogue as catalogue
from app.academics.report_card_schemas import ClassSchemeWrite
from app.academics.schemas import ExamCreate, MarkIn, MarksWrite
from app.academics.subject_schemas import SubjectDefaultsIn
from app.authz.kv import InMemoryKV, set_kv_store
from app.core.db import tenant_session
from app.identity.service_token import SERVICE_TOKEN_HEADER, issue_service_token
from app.public.guards import PUBLIC_TOKEN_HEADER

pytestmark = pytest.mark.db

S = sys.modules["sos_test_insights_support"]
D = sys.modules.get("sos_test_documents_support") or S.D
CURRENT = "/api/v1/public/links/current"
DOCUMENT = "/api/v1/public/links/current/document"


class _Renderer:
    def render(self, html: str) -> bytes:
        del html
        return bytes(D.pdf())


def _run(school: Any, actor: Any, fn: Any, *args: Any, **kw: Any) -> Any:
    with tenant_session(school.tenant_id, actor.user_id) as db:
        return fn(db, actor, *args, **kw)


@pytest.fixture(scope="module")
def rc(world: Any, admin_engine: Engine) -> Any:
    school = S.insights_school(admin_engine)
    principal = S.principal_ctx(school)
    exam_ctx = S.ctx(school, "exam_coordinator", school.people["exam"])
    with tenant_session(school.tenant_id, principal.user_id) as db:
        catalogue.add_defaults(
            db,
            principal,
            school.ids["year"],
            SubjectDefaultsIn(class_ids=[school.ids["class_ix"]], board="BSEAP"),
        )
        subjects = catalogue.catalogue(db, principal, school.ids["year"], school.ids["class_ix"])
    maths = next(s.id for s in subjects.classes[0].subjects if s.code == "MAT")
    _run(
        school,
        exam_ctx,
        schemes.set_class_scheme,
        school.ids["year"],
        school.ids["class_ix"],
        ClassSchemeWrite(scheme_key="bseap-cce"),
        expected_version=None,
    )
    days = S.school_days(2)
    for i, key in enumerate(("FA1", "SA1")):
        exam = _run(
            school,
            exam_ctx,
            academics.create_exam,
            ExamCreate(
                name=f"Synthetic share {key} {uuid.uuid4().hex[:4]}",
                held_on=days[i],
                scheme_key="bseap-cce",
                exam_type=key,
            ),
        )
        entries = [
            MarkIn(
                student_id=school.ids[student],
                subject="Mathematics",
                subject_id=maths,
                max_marks=Decimal("50"),
                marks=Decimal("40"),
                absent=False,
            )
            for student in ("a1", "a2")
        ]
        _run(
            school,
            principal,
            academics.record_marks,
            school.ids["section_9a"],
            exam.id,
            MarksWrite(entries=entries),
        )
        _run(school, exam_ctx, academics.lock_exam, exam.id)
    school.ids["guardian"] = S.SW.add_guardian(
        school, school.ids["a1"], full_name="Synthetic Share Parent"
    )
    return school


@pytest.fixture
def public_client(app_engine: Engine, platform_engine: Engine) -> Iterator[TestClient]:
    set_kv_store(InMemoryKV())
    from app.main import create_app

    with TestClient(create_app()) as client:
        yield client
    set_kv_store(None)


def _public(client: TestClient, path: str, key: str) -> Any:
    return client.get(
        path, headers={SERVICE_TOKEN_HEADER: issue_service_token(), PUBLIC_TOKEN_HEADER: key}
    )


def test_FR_PUB_021_real_card_pdf_and_FR_PUB_020_regeneration_revokes(
    rc: Any, admin_engine: Engine, public_client: TestClient
) -> None:
    school = rc
    exam_ctx = S.ctx(school, "exam_coordinator", school.people["exam"])
    principal = S.principal_ctx(school)
    batch = _run(school, exam_ctx, report_cards.generate, school.ids["section_9a"], "T1")
    approved = _run(school, principal, report_cards.approve, batch.id, expected_version=None)
    S.install()
    card_id = next(c.id for c in approved.items if c.student.student_id == school.ids["a1"])
    assert (
        report_cards.render_pdf(
            school.tenant_id, card_id, school.people["exam"].user_id, renderer=_Renderer()
        )
        == "ready"
    )
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE kb.document_versions SET status = 'ready' WHERE document_id = "
                "(SELECT document_id FROM sis.report_cards WHERE id = :i)"
            ),
            {"i": card_id},
        )
    # Links are off by default: refused until the principal turns them on.
    with pytest.raises(share.ShareBlocked) as err:
        _run(school, principal, share.issue_card_link, card_id, school.ids["guardian"])
    assert err.value.code == "links_off"
    _run(school, principal, share.set_link_settings, enabled=True, expected_version=None)
    link = _run(school, principal, share.issue_card_link, card_id, school.ids["guardian"])
    key = link.url.rsplit("/p/", 1)[1]

    page = _public(public_client, CURRENT, key)
    assert page.status_code == 200, page.text
    assert page.json()["report_card"]["has_pdf"] is True
    assert page.json()["report_card"]["subjects"][0]["name"] == "Mathematics"
    pdf = _public(public_client, DOCUMENT, key)
    assert pdf.status_code == 200, pdf.text
    assert pdf.json()["url"].startswith("http")
    with admin_engine.connect() as c:
        summary: Any = c.execute(
            text(
                "SELECT summary FROM audit.events WHERE tenant_id = :t "
                "AND action = 'report_card.parent_downloaded' ORDER BY seq DESC LIMIT 1"
            ),
            {"t": school.tenant_id},
        ).scalar_one()
    assert summary["via"] == "parent_link"

    # Generating again withdraws the approved cards: the link is revoked in that transaction.
    again = _run(school, exam_ctx, report_cards.generate, school.ids["section_9a"], "T1")
    assert again.status == "pending_approval"
    with admin_engine.connect() as c:
        reason: Any = c.execute(
            text(
                "SELECT revoked_reason FROM core.public_handles WHERE target_id = :c "
                "AND kind = 'parent_report_card'"
            ),
            {"c": card_id},
        ).scalar_one()
    assert reason == "report_card_regenerated"
    assert _public(public_client, CURRENT, key).status_code == 404
