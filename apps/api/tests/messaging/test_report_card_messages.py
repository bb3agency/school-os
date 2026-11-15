""" "The report card is ready" WhatsApp messages (FR-PUB-024; ADR-0046 amendment of 2026-11-15,
lead; PO to confirm).

Synthetic data only: the separate sending school (``send_school``), guardians with synthetic
90xxxxxxxx numbers, the fake provider (no network). Covers: preview counts and blocks (switch
off, not approved), the send (opted-in guardians only, once per card generation, the URL button
carries a parent_report_card link of the card), who may send (403, another section 404), and
that the sender skips a message whose card was generated again (no link issued).
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.identity.service_token import SERVICE_TOKEN_HEADER, issue_service_token
from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends
from app.public.guards import PUBLIC_TOKEN_HEADER

pytestmark = pytest.mark.db
S = sys.modules["sos_test_messaging_sends_support"]
SW = sys.modules["sos_test_student_world"]
W = sys.modules["sos_test_api_world"]
TESTS = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


R = _load("sos_test_report_card_link_support", TESTS / "public" / "report_card_support.py")


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def _on(school: Any, admin: Engine, on: bool = True) -> None:
    R.switch(admin, school.tenant_id, on=on, user_id=school.people["owner"].user_id)


def _preview(api: Any, who: Any, batch_id: uuid.UUID) -> Any:
    return api.call(who, "POST", R.PREVIEW.format(batch_id=batch_id))


def _send(api: Any, who: Any, batch_id: uuid.UUID, token: str) -> Any:
    return api.call(
        who,
        "POST",
        R.SEND.format(batch_id=batch_id),
        json={"preview_token": token},
        headers=_idem(),
    )


def test_FR_PUB_024_preview_send_and_the_link(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    sends.send_due(school.tenant_id, now=S.at(12, days=1))
    student, guardian, mobile = S.opted_guardian(api, school, "notices")
    SW.add_guardian(school, student, full_name="Synthetic Other Parent")  # not opted in
    batch_id, card_id = R.card(school, student)
    office = school.people["office_admin"]

    _on(school, admin_engine, on=False)
    off = _preview(api, office, batch_id)
    assert off.status_code == 200, off.text
    assert off.json()["blocked_reason"] == "links_off"
    assert off.json()["recipients"] == 0
    _on(school, admin_engine)

    res = _preview(api, office, batch_id)
    assert res.status_code == 200, res.text
    assert res.headers["Cache-Control"] == "no-store"
    preview = res.json()
    assert preview["blocked_reason"] is None
    assert (preview["cards"], preview["students"], preview["recipients"]) == (1, 1, 1)
    assert preview["skipped_guardians"] == {"no_optin": 1}
    assert mobile not in res.text
    assert "Synthetic" not in res.text

    sent = _send(api, office, batch_id, preview["preview_token"])
    assert sent.status_code == 202, sent.text
    assert sent.json()["queued"] == 1
    rows = S.message_rows(admin_engine, guardian_id=guardian, purpose="report_card")
    assert [(r["source_id"], r["dedupe_key"]) for r in rows] == [(card_id, "rc:g1")]
    assert rows[0]["created_by"] == office.user_id
    again = _preview(api, office, batch_id).json()
    assert again["recipients"] == 0
    assert again["skipped_guardians"]["already_sent"] == 1

    sends.send_due(school.tenant_id, now=S.at(12))
    out = [m for m in STATE.sent if m["to"] == "91" + mobile]
    assert len(out) == 1
    assert out[0]["name"].startswith("sos_report_card_v1_")
    assert out[0]["values"][2] == "Term 1"  # school, child's first name, term; no marks
    row = S.message_rows(admin_engine, guardian_id=guardian, purpose="report_card")[0]
    h = S.handle(admin_engine, row["public_handle_id"])
    assert (h["kind"], h["target_type"], h["target_id"]) == (
        "parent_report_card",
        "report_card",
        card_id,
    )
    assert h["guardian_id"] == guardian
    events = W.audit_events(admin_engine, school.tenant_id, "messaging.report_cards.sent")
    assert events[-1]["summary"]["queued"] == 1
    assert events[-1]["resource_id"] == batch_id
    assert mobile not in str(events[-1]["summary"])

    from app.main import create_app

    with TestClient(create_app()) as client:
        page = client.get(
            "/api/v1/public/links/current",
            headers={
                SERVICE_TOKEN_HEADER: issue_service_token(),
                PUBLIC_TOKEN_HEADER: out[0]["url_suffix"],
            },
        )
    assert page.status_code == 200, page.text
    assert page.json()["kind"] == "parent_report_card"


def test_FR_PUB_024_not_approved_roles_and_reach(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    school = send_school
    _on(school, admin_engine)
    student, _, _ = S.opted_guardian(api, school, "notices")
    pending, _ = R.card(school, student, approved=False)
    res = _preview(api, school.people["principal"], pending)
    assert res.json()["blocked_reason"] == "not_approved"
    refused = _send(api, school.people["principal"], pending, res.json()["preview_token"])
    assert refused.status_code == 409
    assert refused.json()["code"] == "not_approved"

    batch_id, _ = R.card(school, student)
    # Office staff and the accountant do not hold report_card.share.
    for role in ("office_staff", "accountant"):
        assert _preview(api, school.people[role], batch_id).status_code == 403
    # The class teacher of 9A does not reach a batch of another section.
    assert _preview(api, school.people["class_teacher"], batch_id).status_code == 404
    stale = _send(api, school.people["principal"], batch_id, "rc_" + "0" * 40)
    assert stale.status_code == 409
    assert stale.json()["code"] == "preview_stale"


def test_FR_PUB_020_sender_skips_a_regenerated_card(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    _on(school, admin_engine)
    sends.send_due(school.tenant_id, now=S.at(12, days=1))
    student, guardian, mobile = S.opted_guardian(api, school, "notices")
    batch_id, _ = R.card(school, student)
    preview = _preview(api, school.people["principal"], batch_id).json()
    assert (
        _send(api, school.people["principal"], batch_id, preview["preview_token"]).status_code
        == 202
    )
    R.regenerate(admin_engine, batch_id)
    sends.send_due(school.tenant_id, now=S.at(12))
    assert not [m for m in STATE.sent if m["to"] == "91" + mobile]
    row = S.message_rows(admin_engine, guardian_id=guardian, purpose="report_card")[0]
    assert (row["status"], row["skip_reason"]) == ("skipped", "report_card_withdrawn")
    assert row["public_handle_id"] is None
