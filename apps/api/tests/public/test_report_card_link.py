"""Read-only parent link for an approved report card (FR-PUB-017..FR-PUB-030; ADR-0046 and
ADR-0047 amendments of 2026-11-15, lead; PO to confirm). Synthetic data only.

A school of its own (principal, office admin, office staff, class teacher of 9A) so the school's
switch and links stay out of the shared world. Covers: the switch (off by default, only the
principal, off revokes every link), copying a link (allowed roles, 403, another school's card
404, a section outside the class teacher's reach 404, not approved, not a guardian), the parent
page's allowlist (no rank, admission number, guardian or ids), the PDF route, the uniform 404 for
expired, revoked, wrong-kind and wrong-target links and for a guardian no longer linked, the
batch screen's counts, and that a regeneration revokes the links and closes the page.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.academics import report_card_share as share
from app.core import ratelimit as rl
from app.core.db import tenant_session
from app.public import service, tokens

pytestmark = pytest.mark.db
P = sys.modules["sos_test_public_support"]
W = sys.modules["sos_test_api_world"]
DOCUMENT = "/api/v1/public/links/current/document"
PAY = "/api/v1/public/links/current/pay"
OPTIN = "/api/v1/public/links/current/optin"
FORBIDDEN_KEYS = {
    "rank", "rank_of", "admission_no", "guardian_id", "guardian_name", "student_id", "card_id",
    "tenant_id", "handle_id", "phone", "mobile", "address", "date_of_birth", "aadhaar_last4",
    "father_name", "mother_name",
}  # fmt: skip


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


R = _load("sos_test_report_card_link_support", Path(__file__).with_name("report_card_support.py"))


@pytest.fixture(scope="module")
def rc_school(world: Any, admin_engine: Engine) -> Any:
    s = W.School(W.provision_school())
    s.people["owner"] = W.add_member(admin_engine, s.tenant_id, ["owner"])
    W.build_structure(s, s.people["owner"])
    for role in ("principal", "office_admin", "office_staff", "exam_coordinator"):
        s.people[role] = W.add_member(admin_engine, s.tenant_id, [role])
    s.people["class_teacher"] = W.add_member(
        admin_engine, s.tenant_id, ["class_teacher"], scopes=[("section", s.ids["section_9a"])]
    )
    return s


@pytest.fixture
def links_on(rc_school: Any, admin_engine: Engine) -> Any:
    R.switch(admin_engine, rc_school.tenant_id, on=True, user_id=rc_school.people["owner"].user_id)
    return rc_school


def _student(school: Any) -> tuple[uuid.UUID, uuid.UUID]:
    student, guardian = P.student_with_guardian(school)
    return student, guardian


def _copy(api: Any, school: Any, role: str, card_id: uuid.UUID, guardian_id: uuid.UUID) -> Any:
    return api.call(
        school.people[role],
        "POST",
        R.CARD_LINKS.format(card_id=card_id),
        json={"guardian_id": str(guardian_id)},
    )


def _key(url: str) -> str:
    return url.rsplit("/p/", 1)[1]


def _unknown_404(client: TestClient) -> dict[str, Any]:
    res = P.current(client, tokens.new_parent_token())
    assert res.status_code == 404
    body: dict[str, Any] = P.comparable(res)
    body.pop("instance", None)
    return body


def _same_404(client: TestClient, res: Any) -> None:
    assert res.status_code == 404, res.text
    rl.get_rate_limiter().store.reset()  # type: ignore[attr-defined]  # many dead keys per test
    got = P.comparable(res)
    got.pop("instance", None)
    assert got == _unknown_404(client)


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


# --- the switch (FR-PUB-023) ----------------------------------------------------------------------


def test_FR_PUB_023_switch_is_off_by_default_and_only_the_principal_turns_it(
    rc_school: Any, api: Any, admin_engine: Engine
) -> None:
    fresh = W.School(W.provision_school())
    fresh.people["principal"] = W.add_member(admin_engine, fresh.tenant_id, ["principal"])
    res = api.call(fresh.people["principal"], "GET", R.SETTINGS)
    assert res.status_code == 200, res.text
    assert res.json() == {"enabled": False, "link_days": 30, "version": 0}

    denied = api.call(rc_school.people["office_admin"], "PUT", R.SETTINGS, json={"enabled": True})
    assert denied.status_code == 403
    assert api.call(rc_school.people["office_staff"], "GET", R.SETTINGS).status_code == 403
    on = api.call(rc_school.people["principal"], "PUT", R.SETTINGS, json={"enabled": True})
    assert on.status_code == 200, on.text
    assert on.json()["enabled"] is True
    stale = api.call(
        rc_school.people["principal"],
        "PUT",
        R.SETTINGS,
        json={"enabled": True},
        headers={"If-Match": 'W/"999"'},
    )
    assert stale.status_code == 412
    events = W.audit_events(admin_engine, rc_school.tenant_id, "report_card.parent_links_switched")
    assert events[-1]["summary"] == {"enabled": True, "links_revoked": 0}


def test_FR_PUB_023_switching_off_revokes_every_link_and_blocks_new_ones(
    links_on: Any, api: Any, public_client: TestClient, admin_engine: Engine
) -> None:
    school = links_on
    student, guardian = _student(school)
    _, card_id = R.card(school, student)
    res = _copy(api, school, "office_admin", card_id, guardian)
    assert res.status_code == 201, res.text
    key = _key(res.json()["url"])
    assert P.current(public_client, key).status_code == 200

    off = api.call(school.people["principal"], "PUT", R.SETTINGS, json={"enabled": False})
    assert off.status_code == 200, off.text
    _same_404(public_client, P.current(public_client, key))
    events = W.audit_events(admin_engine, school.tenant_id, "report_card.parent_links_switched")
    assert events[-1]["summary"]["enabled"] is False
    assert events[-1]["summary"]["links_revoked"] >= 1
    blocked = _copy(api, school, "office_admin", card_id, guardian)
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "links_off"
    R.switch(admin_engine, school.tenant_id, on=True, user_id=school.people["owner"].user_id)


# --- copying a link (FR-PUB-025) ------------------------------------------------------------------


def test_FR_PUB_025_copy_link_roles_and_the_parent_page(
    links_on: Any, api: Any, public_client: TestClient, admin_engine: Engine
) -> None:
    school = links_on
    student, guardian = _student(school)
    batch_id, card_id = R.card(school, student, section_id=school.ids["section_9a"], period="T2")

    seen = api.call(school.people["class_teacher"], "GET", R.CARD_LINKS.format(card_id=card_id))
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["shareable"] is True
    assert body["has_link"] is False
    assert [g["guardian_id"] for g in body["guardians"]] == [str(guardian)]

    assert _copy(api, school, "office_staff", card_id, guardian).status_code == 403
    assert _copy(api, school, "exam_coordinator", card_id, guardian).status_code == 403
    res = _copy(api, school, "class_teacher", card_id, guardian)
    assert res.status_code == 201, res.text
    assert res.headers["Cache-Control"] == "no-store"
    out = res.json()
    key = _key(out["url"])
    expires = dt.datetime.fromisoformat(out["expires_at"])
    assert dt.timedelta(days=29) < expires - dt.datetime.now(dt.UTC) <= dt.timedelta(days=30)

    page = P.current(public_client, key)
    assert page.status_code == 200, page.text
    envelope = page.json()
    assert envelope["kind"] == "parent_report_card"
    card = envelope["report_card"]
    assert card["student_name"] == "Synthetica Report"
    assert card["period_name"] == "Term 1"
    assert card["subjects"][0]["name"] == "Mathematics"
    assert card["attendance"] == {"present": 48, "working_days": 50}
    assert card["remark"] == R.REMARK
    assert card["has_pdf"] is False
    assert not _keys(envelope) & FORBIDDEN_KEYS
    assert R.ADMISSION_NO not in page.text
    for other in ("notice", "receipt", "dues", "optin", "closure", "autopay"):
        assert envelope[other] is None

    issued = W.audit_events(admin_engine, school.tenant_id, "report_card.parent_link.issued")
    assert issued[-1]["resource_id"] == card_id
    assert issued[-1]["summary"]["channel"] == "copy"
    assert issued[-1]["actor_id"] == school.people["class_teacher"].user_id
    viewed = W.audit_events(admin_engine, school.tenant_id, "public.link.viewed")
    assert viewed[-1]["summary"] == {"kind": "parent_report_card", "target_type": "report_card"}

    stats = api.call(school.people["principal"], "GET", R.BATCH_LINKS.format(batch_id=batch_id))
    assert stats.status_code == 200, stats.text
    assert stats.json()["cards_with_link"] == 1
    assert stats.json()["cards_viewed"] == 1
    assert "Synthetica" not in stats.text


def test_FR_PUB_025_reach_other_school_and_wrong_guardian(
    links_on: Any, api: Any, world: Any
) -> None:
    school = links_on
    student, guardian = _student(school)
    _, card_9c = R.card(school, student, section_id=school.ids["section_9c"], period="T3")
    # The class teacher of 9A does not reach a 9C card: 404 (not revealed).
    assert _copy(api, school, "class_teacher", card_9c, guardian).status_code == 404
    path = R.CARD_LINKS.format(card_id=card_9c)
    assert api.call(school.people["class_teacher"], "GET", path).status_code == 404
    # Another school's card: 404 for the principal of this one.
    b_student, b_guardian = _student(world.b)
    _, b_card = R.card(world.b, b_student)
    assert _copy(api, school, "principal", b_card, b_guardian).status_code == 404
    # A guardian of another child.
    _, stranger = _student(school)
    wrong = _copy(api, school, "principal", card_9c, stranger)
    assert wrong.status_code == 422
    assert wrong.json()["errors"][0]["code"] == "not_a_guardian"


def test_FR_PUB_019_only_approved_cards_get_a_link(links_on: Any, api: Any) -> None:
    school = links_on
    student, guardian = _student(school)
    batch_id, card_id = R.card(school, student, approved=False)
    res = _copy(api, school, "principal", card_id, guardian)
    assert res.status_code == 409
    assert res.json()["code"] == "not_approved"
    stats = api.call(school.people["principal"], "GET", R.BATCH_LINKS.format(batch_id=batch_id))
    assert stats.json()["blocked_reason"] == "not_approved"
    assert stats.json()["shareable"] is False


# --- withdrawal and dead links (FR-PUB-020, FR-PUB-022) -------------------------------------------


def test_FR_PUB_020_regeneration_revokes_the_links_and_closes_the_page(
    links_on: Any, api: Any, public_client: TestClient, admin_engine: Engine
) -> None:
    school = links_on
    student, guardian = _student(school)
    batch_id, card_id = R.card(school, student)
    key = _key(_copy(api, school, "principal", card_id, guardian).json()["url"])
    second = _key(_copy(api, school, "principal", card_id, guardian).json()["url"])
    assert P.current(public_client, key).status_code == 200
    # The page refuses a card that is no longer approved, even before the revocation.
    R.regenerate(admin_engine, batch_id)
    _same_404(public_client, P.current(public_client, second))
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        revoked = share.revoke_batch_links(db, batch_id, reason="report_card_regenerated")
    assert revoked == 2
    with admin_engine.connect() as c:
        reasons: list[str] = list(
            c.execute(
                text(
                    "SELECT revoked_reason FROM core.public_handles WHERE target_id = :c "
                    "AND kind = 'parent_report_card'"
                ),
                {"c": card_id},
            )
            .scalars()
            .all()
        )
        assert set(reasons) == {"report_card_regenerated"}
    _same_404(public_client, P.current(public_client, key))


def test_FR_PUB_022_expired_revoked_wrong_kind_and_unlinked_guardian_are_the_uniform_404(
    links_on: Any, api: Any, public_client: TestClient, admin_engine: Engine
) -> None:
    school = links_on
    student, guardian = _student(school)
    _, card_id = R.card(school, student)
    good = _key(_copy(api, school, "principal", card_id, guardian).json()["url"])
    assert P.current(public_client, good).status_code == 200
    # A report card link on the pay and opt-in routes: refused at the guard.
    calls: tuple[tuple[str, str, dict[str, Any] | None], ...] = (
        ("POST", PAY, {"instalments": [1]}),
        ("POST", OPTIN, None),
    )
    for method, path, body in calls:
        res = P.public_call(
            public_client, method, path, token=good, body=body or {"language": "en"}
        )
        _same_404(public_client, res)
    # The right kind pointing at another type of thing.
    owner = school.people["owner"]
    with tenant_session(school.tenant_id, owner.user_id) as db:
        odd = service.issue_handle(
            db,
            kind="parent_report_card",
            target_type="fee_receipt",
            target_id=card_id,
            guardian_id=guardian,
        )
    assert odd.key is not None
    _same_404(public_client, P.current(public_client, odd.key))
    # A notice link of this guardian does not open the card.
    notice = P.issue(school, "parent_notice", guardian_id=guardian)
    assert notice.key is not None
    assert P.current(public_client, notice.key).json()["kind"] == "parent_notice"
    # Expired (written directly: identity columns are fixed once issued).
    expired = tokens.new_parent_token()
    now = dt.datetime.now(dt.UTC)
    P.insert_raw(
        admin_engine,
        school.tenant_id,
        kind="parent_report_card",
        key=expired,
        created_at=now - dt.timedelta(days=31),
        expires_at=now - dt.timedelta(minutes=1),
        target_type="report_card",
    )
    _same_404(public_client, P.current(public_client, expired))
    # Revoked.
    revoked = _key(_copy(api, school, "principal", card_id, guardian).json()["url"])
    with tenant_session(school.tenant_id, owner.user_id) as db:
        assert service.revoke_for_target(db, "report_card", card_id, reason="manual") >= 1
    _same_404(public_client, P.current(public_client, revoked))
    # The guardian is unlinked from the child: the remaining link opens nothing.
    other_student, other_guardian = _student(school)
    _, other_card = R.card(school, other_student)
    still = _key(_copy(api, school, "principal", other_card, other_guardian).json()["url"])
    with admin_engine.begin() as c:
        c.execute(
            text("DELETE FROM sis.student_guardians WHERE guardian_id = :g AND student_id = :s"),
            {"g": other_guardian, "s": other_student},
        )
    _same_404(public_client, P.current(public_client, still))


# --- the PDF (FR-PUB-021) -------------------------------------------------------------------------


def test_FR_PUB_021_pdf_only_when_stored_and_without_a_rank(
    links_on: Any, api: Any, public_client: TestClient, admin_engine: Engine
) -> None:
    school = links_on
    student, guardian = _student(school)
    _, card_id = R.card(school, student)
    key = _key(_copy(api, school, "principal", card_id, guardian).json()["url"])
    # No PDF stored yet: the page says so and the document route is the uniform 404.
    assert P.current(public_client, key).json()["report_card"]["has_pdf"] is False
    _same_404(public_client, P.public_call(public_client, "GET", DOCUMENT, token=key))
    # A card that prints a rank never offers its PDF, and the page never shows the rank.
    ranked_student, ranked_guardian = _student(school)
    _, ranked = R.card(school, ranked_student, rank=3)
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE sis.report_cards SET pdf_status = 'ready', pdf_generation = 1, "
                "document_id = (SELECT id FROM kb.documents WHERE tenant_id = :t LIMIT 1) "
                "WHERE id = :c AND EXISTS (SELECT 1 FROM kb.documents WHERE tenant_id = :t)"
            ),
            {"t": school.tenant_id, "c": ranked},
        )
    rkey = _key(_copy(api, school, "principal", ranked, ranked_guardian).json()["url"])
    page = P.current(public_client, rkey)
    assert page.status_code == 200
    assert page.json()["report_card"]["has_pdf"] is False
    assert "rank" not in json.dumps(page.json())
    _same_404(public_client, P.public_call(public_client, "GET", DOCUMENT, token=rkey))


# --- the office reaches the share panel (FR-PUB-028; owner decision 2026-11-18, D97) -------------


def test_FR_PUB_028_office_admin_reads_the_batch_it_shares_links_for(
    links_on: Any, api: Any
) -> None:
    school = links_on
    student, _ = _student(school)
    batch_id, _ = R.card(school, student)
    office = api.call(
        school.people["office_admin"], "GET", f"/api/v1/report-card-batches/{batch_id}"
    )
    assert office.status_code == 200, office.text
    staff = api.call(
        school.people["office_staff"], "GET", f"/api/v1/report-card-batches/{batch_id}"
    )
    assert staff.status_code == 403
