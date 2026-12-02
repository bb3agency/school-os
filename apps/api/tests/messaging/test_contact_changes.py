"""Contact update requests: change-of-number slips, requests from WhatsApp, staff decisions and
the numbers to check (FP-06; FR-MSG-076..085; ADR-0043 amendment of 2026-11-15; lead decision
D88).

Synthetic data only: schools of the shared world, guardians with synthetic 90xxxxxxxx numbers,
the fake provider and synthetic Meta-shaped webhook fixtures.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import re
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.messaging import repository as mrepo
from app.messaging import service
from app.messaging.contacts import service as contacts
from app.messaging.providers.fake import STATE
from app.students import service as students

pytestmark = pytest.mark.db
M = sys.modules["sos_test_messaging_support"]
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


P = _load("sos_test_public_support", TESTS / "public" / "support.py")
CODE = re.compile(r"JOIN ([A-Z0-9]{8})")


def _switch(school: Any, on: bool) -> None:
    owner = school.people["owner"]
    with tenant_session(school.tenant_id, owner.user_id) as db:
        row = service._ensure_settings(db)
        mrepo.update_settings(db, row.id, {"contact_changes_enabled": on})


def _slip_url(guardian: uuid.UUID) -> str:
    return f"/api/v1/guardians/{guardian}/contact-change-slip?categories=notices&categories=fees"


def _print(api: Any, who: Any, guardian: uuid.UUID) -> str:
    res = api.call(who, "GET", _slip_url(guardian))
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/html")
    assert res.headers["cache-control"] == "no-store"
    return str(CODE.findall(res.text)[0])


def _row(admin: Engine, guardian: uuid.UUID) -> dict[str, Any]:
    rows: list[dict[str, Any]] = M.rows(
        admin,
        "SELECT * FROM msg.contact_changes WHERE guardian_id = :g ORDER BY created_at DESC",
        g=guardian,
    )
    return rows[0]


def _phone(school: Any, guardian: uuid.UUID) -> str | None:
    with tenant_session(school.tenant_id) as db:
        return students.guardian_phone_for_sending(db, guardian)


def _pending(api: Any, who: Any) -> list[dict[str, Any]]:
    res = api.call(who, "GET", "/api/v1/messaging/contact-changes")
    assert res.status_code == 200, res.text
    items: list[dict[str, Any]] = res.json()["items"]
    return items


def _decide(api: Any, who: Any, item: dict[str, Any], verb: str, **kw: Any) -> Any:
    return api.call(
        who,
        "POST",
        f"/api/v1/messaging/contact-changes/{item['id']}:{verb}",
        headers={"If-Match": f'W/"{item["version"]}"'},
        **kw,
    )


@pytest.fixture
def requested(world: Any, api: Any, fake_state: Any) -> dict[str, Any]:
    """A guardian of school A with a pending request from a new number."""
    _, waba = M.connect(world.a)
    _switch(world.a, True)
    student, guardian, old = M.guardian(world.a)
    code = _print(api, world.person("office_admin"), guardian)
    new = M.synthetic_mobile()
    M.deliver_webhook(api, world.a, M.inbound(waba, "91" + new, text_body=f"JOIN {code}"))
    return {"student": student, "guardian": guardian, "old": old, "new": new, "waba": waba}


def test_FR_MSG_076_switch_is_off_by_default_and_set_in_settings(world: Any, api: Any) -> None:
    M.connect(world.a)
    _switch(world.a, False)
    _, guardian, _ = M.guardian(world.a)
    office = world.person("office_admin")
    res = api.call(office, "GET", _slip_url(guardian))
    assert res.status_code == 409, res.text
    assert res.json()["code"] == "contact_changes_off"
    settings = api.call(office, "GET", "/api/v1/messaging/settings")
    assert settings.json()["contact_changes_enabled"] is False


def test_FR_MSG_077_slip_masks_the_number_and_stores_only_the_code_hash(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    M.connect(world.a)
    _switch(world.a, True)
    _, guardian, mobile = M.guardian(world.a)
    assert mobile is not None
    res = api.call(world.person("office_admin"), "GET", _slip_url(guardian))
    assert res.status_code == 200, res.text
    assert mobile not in res.text
    assert f"XXXXXX{mobile[-4:]}" in res.text
    code = CODE.findall(res.text)[0]
    row = _row(admin_engine, guardian)
    assert row["status"] == "issued"
    assert code.encode() not in bytes(row["code_hash"])
    assert row["old_last4"] == mobile[-4:]
    assert sorted(row["categories"]) == ["fees", "notices"]
    assert row["expires_at"] - row["created_at"] == dt.timedelta(days=14)
    # A second slip supersedes the first (one live code per guardian).
    _print(api, world.person("office_admin"), guardian)
    statuses = M.rows(
        admin_engine,
        "SELECT status FROM msg.contact_changes WHERE guardian_id = :g ORDER BY created_at",
        g=guardian,
    )
    assert [r["status"] for r in statuses] == ["superseded", "issued"]
    events = W.audit_events(
        admin_engine, world.a.tenant_id, "messaging.contact_change_slip.printed"
    )
    assert events
    assert mobile not in str(events[-1]["summary"])


def test_FR_MSG_079_join_from_the_new_number_makes_a_pending_request_only(
    world: Any, api: Any, admin_engine: Engine, requested: dict[str, Any]
) -> None:
    guardian, old, new = requested["guardian"], requested["old"], requested["new"]
    row = _row(admin_engine, guardian)
    assert row["status"] == "pending"
    assert row["new_last4"] == new[-4:]
    assert row["new_phone_ciphertext"] is not None
    assert new.encode() not in bytes(row["new_phone_ciphertext"])
    # The guardian record is untouched until a person approves (D88).
    assert _phone(world.a, guardian) == old
    reply = [s for s in STATE.sent if s["to"] == "91" + new]
    assert reply
    assert "school office will check" in str(reply[-1])
    outcomes = M.rows(
        admin_engine,
        "SELECT outcome FROM msg.inbound_events WHERE tenant_id = :t AND outcome LIKE "
        "'contact_change%'",
        t=world.a.tenant_id,
    )
    assert {"outcome": "contact_change_requested"} in outcomes
    items = [
        i for i in _pending(api, world.person("office_admin")) if i["guardian_id"] == str(guardian)
    ]
    assert len(items) == 1
    assert (items[0]["old_last4"], items[0]["new_last4"]) == (old[-4:], new[-4:])
    body = str(items)
    assert old not in body
    assert new not in body


def test_FR_MSG_082_approve_changes_number_revokes_links_and_opts_in_new_number(
    world: Any, api: Any, admin_engine: Engine, requested: dict[str, Any]
) -> None:
    guardian, new = requested["guardian"], requested["new"]
    link = P.issue(world.a, "parent_notice", guardian_id=guardian)
    office = world.person("office_admin")
    item = next(i for i in _pending(api, office) if i["guardian_id"] == str(guardian))
    stale = api.call(
        office,
        "POST",
        f"/api/v1/messaging/contact-changes/{item['id']}:approve",
        headers={"If-Match": f'W/"{item["version"] + 5}"'},
    )
    assert stale.status_code == 412, stale.text
    res = _decide(api, office, item, "approve")
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "approved"
    assert _phone(world.a, guardian) == new
    assert P.handle_row(admin_engine, link.handle_id)["revoked_reason"] == "phone_changed"
    states = api.call(office, "GET", f"/api/v1/guardians/{guardian}/optins").json()["categories"]
    by = {c["category"]: c for c in states}
    assert by["notices"]["status"] == "opted_in"
    assert by["notices"]["for_current_number"] is True
    assert by["fees"]["for_current_number"] is True
    assert by["attendance"]["status"] == "not_asked"
    row = _row(admin_engine, guardian)
    assert row["new_phone_ciphertext"] is None
    assert row["decided_by"] == office.user_id
    for action in ("guardian.updated", "messaging.contact_change.approved"):
        events = W.audit_events(admin_engine, world.a.tenant_id, action)
        assert events
        assert new not in str(events[-1]["summary"])
    # The confirmation goes to the new number after commit (the outbox task's work).
    message = M.rows(
        admin_engine,
        "SELECT id FROM msg.messages WHERE source_type = 'contact_change' AND source_id = :c",
        c=row["id"],
    )[0]
    assert contacts.deliver_confirmation(world.a.tenant_id, message["id"]) == "sent"
    assert any(s["to"] == "91" + new for s in STATE.sent if s.get("name"))
    again = _decide(api, office, res.json(), "approve")
    assert again.status_code == 409
    assert again.json()["code"] == "contact_change_not_pending"


def test_FR_MSG_010_approval_keeps_a_later_stop_under_a_staff_opt_out(
    world: Any, api: Any, admin_engine: Engine, requested: dict[str, Any]
) -> None:
    """The parent's STOP sent after asking for the change binds even when staff recorded an
    opt-out on top of it: approving the change opts nothing in (FR-MSG-010)."""
    guardian, old = requested["guardian"], requested["old"]
    office = world.person("office_admin")
    M.deliver_webhook(api, world.a, M.inbound(requested["waba"], "91" + old, text_body="STOP"))
    staff_stop = M.opt_in(
        api, office, guardian, "notices", status="opted_out", method="staff_recorded_stop"
    )
    assert staff_stop.status_code == 201, staff_stop.text
    item = next(i for i in _pending(api, office) if i["guardian_id"] == str(guardian))
    res = _decide(api, office, item, "approve")
    assert res.status_code == 200, res.text
    states = api.call(office, "GET", f"/api/v1/guardians/{guardian}/optins").json()["categories"]
    assert {c["category"]: c["status"] for c in states}["notices"] == "opted_out"


def test_FR_MSG_120_approval_opts_nothing_in_after_the_new_numbers_stop(
    world: Any, api: Any, requested: dict[str, Any]
) -> None:
    """The new number asked for the change, then sent STOP while it belonged to no guardian: the
    number changes, but nobody is opted in on it (FR-MSG-120)."""
    guardian, new = requested["guardian"], requested["new"]
    office = world.person("office_admin")
    M.deliver_webhook(api, world.a, M.inbound(requested["waba"], "91" + new, text_body="STOP"))
    item = next(i for i in _pending(api, office) if i["guardian_id"] == str(guardian))
    res = _decide(api, office, item, "approve")
    assert res.status_code == 200, res.text
    assert _phone(world.a, guardian) == new
    states = api.call(office, "GET", f"/api/v1/guardians/{guardian}/optins").json()["categories"]
    by = {c["category"]: c for c in states}
    assert by["notices"]["status"] != "opted_in"
    assert by["notices"]["stopped_by_parent"] is True


def test_FR_MSG_082_reject_keeps_the_record_and_erases_the_number(
    world: Any, api: Any, admin_engine: Engine, requested: dict[str, Any]
) -> None:
    guardian, old = requested["guardian"], requested["old"]
    office = world.person("office_admin")
    item = next(i for i in _pending(api, office) if i["guardian_id"] == str(guardian))
    res = _decide(api, office, item, "reject", json={"reason": "not_the_parent"})
    assert res.status_code == 200, res.text
    assert res.json()["reject_reason"] == "not_the_parent"
    assert _phone(world.a, guardian) == old
    row = _row(admin_engine, guardian)
    assert (row["status"], row["new_phone_ciphertext"]) == ("rejected", None)
    assert W.audit_events(admin_engine, world.a.tenant_id, "messaging.contact_change.rejected")


def test_FR_MSG_082_number_changed_since_the_slip_is_stale(
    world: Any, api: Any, admin_engine: Engine, requested: dict[str, Any]
) -> None:
    student, guardian = requested["student"], requested["guardian"]
    office = world.person("office_admin")
    version = P.SW.version(admin_engine, "sis.guardians", guardian)
    patched = api.call(
        office,
        "PATCH",
        f"/api/v1/students/{student}/guardians/{guardian}",
        json={"phone": M.synthetic_mobile()},
        headers={"If-Match": f'W/"{version}"'},
    )
    assert patched.status_code == 200, patched.text
    item = next(i for i in _pending(api, office) if i["guardian_id"] == str(guardian))
    res = _decide(api, office, item, "approve")
    assert res.status_code == 409, res.text
    assert res.json()["code"] == "contact_change_stale"


def test_FR_MSG_082_class_teacher_without_guardian_edit_cannot_approve(
    world: Any, api: Any, requested: dict[str, Any]
) -> None:
    teacher = world.person("class_teacher")
    item = next(i for i in _pending(api, teacher) if i["guardian_id"] == str(requested["guardian"]))
    res = _decide(api, teacher, item, "approve")
    assert res.status_code == 403, res.text
    assert res.json()["code"] == "guardian_update_not_allowed"


def test_FR_MSG_080_codes_are_single_use_expire_and_are_rate_limited(
    world: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    _, waba = M.connect(world.a)
    _switch(world.a, True)
    office = world.person("office_admin")
    _, guardian, _ = M.guardian(world.a)
    code = _print(api, office, guardian)
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE msg.contact_changes SET created_at = now() - interval '20 days', "
                "expires_at = now() - interval '6 days' "
                "WHERE guardian_id = :g"
            ),
            {"g": guardian},
        )
    M.deliver_webhook(
        api, world.a, M.inbound(waba, "91" + M.synthetic_mobile(), text_body=f"JOIN {code}")
    )
    assert _row(admin_engine, guardian)["status"] == "issued"  # expired: answered as any other
    # Rate limit: at most three requests a day from one number.
    sender = M.synthetic_mobile()
    for _ in range(3):
        _, other, _ = M.guardian(world.a)
        M.deliver_webhook(
            api,
            world.a,
            M.inbound(waba, "91" + sender, text_body=f"JOIN {_print(api, office, other)}"),
        )
        assert _row(admin_engine, other)["status"] == "pending"
    _, last, _ = M.guardian(world.a)
    M.deliver_webhook(
        api, world.a, M.inbound(waba, "91" + sender, text_body=f"JOIN {_print(api, office, last)}")
    )
    assert _row(admin_engine, last)["status"] == "issued"


def test_FR_MSG_081_list_needs_the_recording_permission(world: Any, api: Any) -> None:
    res = api.call(world.person("teacher"), "GET", "/api/v1/messaging/contact-changes")
    assert res.status_code == 403


def test_FR_MSG_084_numbers_to_check_from_failed_deliveries(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    M.connect(world.a)
    _, guardian, mobile = M.guardian(world.a)
    assert mobile is not None
    with tenant_session(world.a.tenant_id) as db:
        index = students.guardian_phone_index(db, guardian)
    assert index is not None
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO msg.messages (id, tenant_id, purpose, kind, template_key, "
                "template_version, language, guardian_id, source_type, source_id, dedupe_key, "
                "phone_bidx, phone_key_version, phone_last4, status, error_code, failed_at) "
                "VALUES (:m, :t, 'school_notice', 'template', 'school_notice', 2, 'en', :g, "
                "'parent_notice', :s, 'notice', :b, :v, :l, 'queued', NULL, NULL)"
            ),
            {
                "m": (message := uuid.uuid4()),
                "t": world.a.tenant_id,
                "g": guardian,
                "s": uuid.uuid4(),
                "b": index.digest,
                "v": index.key_version,
                "l": index.last4,
            },
        )
        c.execute(
            text(
                "UPDATE msg.messages SET status = 'failed', error_code = 'meta:131026', "
                "failed_at = now() WHERE id = :m"
            ),
            {"m": message},
        )
    res = api.call(world.person("office_admin"), "GET", "/api/v1/messaging/numbers-to-check")
    assert res.status_code == 200, res.text
    found = [i for i in res.json()["items"] if i["guardian_id"] == str(guardian)]
    assert len(found) == 1
    assert found[0]["reason"] == "number_not_on_whatsapp"
    assert found[0]["phone_last4"] == mobile[-4:]
    assert mobile not in res.text
    denied = api.call(world.person("teacher"), "GET", "/api/v1/messaging/numbers-to-check")
    assert denied.status_code == 403
