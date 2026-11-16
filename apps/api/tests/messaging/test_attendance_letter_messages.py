"""The optional WhatsApp message for attendance-shortage parent letters (FT-07; US-4704;
FR-ATT-071..FR-ATT-075; lead defaults, PO to confirm).

Synthetic data only: the separate sending school (``send_school``), guardians with synthetic
90xxxxxxxx numbers, the fake provider (no network). The letters are inserted as the register
would hold them (the issuing rules are tested in tests/academics/test_attendance_letters.py).
"""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.messaging import catalogue as cat
from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends

pytestmark = pytest.mark.db
S = sys.modules["sos_test_messaging_sends_support"]
M = sys.modules["sos_test_messaging_support"]
W = sys.modules["sos_test_api_world"]

AS_OF = dt.date(2026, 11, 13)


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def _letters(
    admin: Engine,
    school: Any,
    student_ids: list[uuid.UUID],
    *,
    delivery: str = "whatsapp",
    as_of: dt.date = AS_OF,
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    """One issue (batch) of letters for the students of 9A."""
    batch = uuid.uuid4()
    ids: list[uuid.UUID] = []
    with admin.begin() as c:
        for i, sid in enumerate(student_ids):
            lid = uuid.uuid4()
            ids.append(lid)
            c.execute(
                text(
                    "INSERT INTO sis.attendance_letters (id, tenant_id, academic_year_id, "
                    "batch_id, student_id, section_id, board, kind, delivery, as_of, percent, "
                    "attended_days, counted_days, threshold_percent, window_starts_on, "
                    "cutoff_on, status, rule_version, text_version, issued_by) VALUES (:i, :t, "
                    ":y, :b, :s, :sec, 'CBSE', 'below_threshold', :d, :a, :p, 61, 90, 75, "
                    "'2026-06-01', '2027-01-01', 'at_risk', 1, 1, :u)"
                ),
                {
                    "i": lid,
                    "t": school.tenant_id,
                    "y": school.ids["year"],
                    "b": batch,
                    "s": sid,
                    "sec": school.ids["section_9a"],
                    "d": delivery,
                    "a": as_of,
                    "p": 67.8 - i,
                    "u": school.people["principal"].user_id,
                },
            )
    return batch, ids


def _paths(batch: uuid.UUID) -> tuple[str, str]:
    base = f"/api/v1/attendance-letter-batches/{batch}/whatsapp"
    return f"{base}/preview", base


def test_FR_ATT_074_template_is_utility_with_school_percent_and_date_only() -> None:
    item = cat.template("attendance_letter")
    assert (item.category, item.optin_category, item.buttons) == ("utility", "attendance", ())
    assert [v.name for v in item.variables] == ["school_name", "attendance_percent", "date"]
    assert "class teacher" in item.en.body
    assert "barred" not in item.en.body.casefold()
    assert item.te is not None
    assert item.te.reviewed is False


def test_FR_ATT_071_to_073_letters_by_whatsapp_reach_opted_in_guardians_once(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    sends.send_due(school.tenant_id, now=S.at(12, days=1))
    student, guardian, mobile = S.opted_guardian(api, school, "attendance")
    batch, ids = _letters(admin_engine, school, [student])
    preview_path, send_path = _paths(batch)
    principal = school.people["principal"]

    res = api.call(principal, "POST", preview_path)
    assert res.status_code == 200, res.text
    assert res.headers["Cache-Control"] == "no-store"
    preview = res.json()
    assert preview["blocked_reason"] is None
    assert (preview["letters"], preview["other_letters"]) == (1, 0)
    assert preview["recipients"] >= 1
    assert "67.8%" in preview["example_text"]
    assert "13 Nov 2026" in preview["example_text"]
    assert mobile not in res.text

    sent = api.call(
        principal,
        "POST",
        send_path,
        json={"preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert sent.status_code == 202, sent.text
    assert sent.json()["queued"] == preview["recipients"]
    rows = S.message_rows(admin_engine, guardian_id=guardian, purpose="attendance_letter")
    assert len(rows) == 1
    assert (rows[0]["student_id"], rows[0]["source_id"]) == (student, ids[0])
    assert rows[0]["source_type"] == "attendance_letter"
    assert rows[0]["dedupe_key"] == "al:2026-11-13"

    sends.send_due(school.tenant_id, now=S.at(12))
    out = [m for m in STATE.sent if m["to"] == "91" + mobile and "attendance_letter" in m["name"]]
    assert len(out) == 1
    assert out[0]["name"].startswith("sos_attendance_letter_v1_")

    # Once per student and date: a second letter of the same date sends nothing again.
    second_batch, _ = _letters(admin_engine, school, [student])
    again = api.call(principal, "POST", _paths(second_batch)[0]).json()
    assert again["recipients"] == 0
    assert again["skipped_guardians"]["already_sent"] >= 1
    repeat = api.call(
        principal,
        "POST",
        _paths(second_batch)[1],
        json={"preview_token": again["preview_token"]},
        headers=_idem(),
    )
    assert repeat.status_code == 202
    assert repeat.json()["queued"] == 0
    assert len(S.message_rows(admin_engine, guardian_id=guardian, purpose="attendance_letter")) == 1

    events = W.audit_events(admin_engine, school.tenant_id, "messaging.attendance_letters.sent")
    assert events[-2]["resource_id"] == batch
    assert events[-2]["summary"]["queued"] == preview["recipients"]
    assert mobile not in str(events[-2]["summary"])


def test_FR_ATT_071_handed_letters_get_no_message(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    school = send_school
    student, guardian, _ = S.opted_guardian(api, school, "attendance")
    batch, _ = _letters(admin_engine, school, [student], delivery="handed")
    preview = api.call(school.people["principal"], "POST", _paths(batch)[0]).json()
    assert (preview["letters"], preview["other_letters"], preview["recipients"]) == (0, 1, 0)
    assert preview["example_text"] is None
    assert S.message_rows(admin_engine, guardian_id=guardian, purpose="attendance_letter") == []


def test_FR_ATT_072_needs_the_attendance_optin_and_honours_stop(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    school = send_school
    student, guardian, _ = S.opted_guardian(api, school, "notices")  # not attendance
    batch, _ = _letters(admin_engine, school, [student], as_of=dt.date(2026, 11, 12))
    preview = api.call(school.people["principal"], "POST", _paths(batch)[0]).json()
    assert preview["skipped_guardians"].get("no_optin", 0) >= 1

    student2, guardian2, _ = S.opted_guardian(api, school, "attendance")
    stop = M.opt_in(
        api,
        school.people["office_staff"],
        guardian2,
        "attendance",
        status="opted_out",
        method="staff_recorded_stop",
    )
    assert stop.status_code == 201, stop.text
    batch2, _ = _letters(admin_engine, school, [student2], as_of=dt.date(2026, 11, 11))
    preview2 = api.call(school.people["principal"], "POST", _paths(batch2)[0]).json()
    assert preview2["skipped_guardians"].get("opted_out", 0) >= 1
    sent = api.call(
        school.people["principal"],
        "POST",
        _paths(batch2)[1],
        json={"preview_token": preview2["preview_token"]},
        headers=_idem(),
    )
    assert sent.status_code == 202, sent.text
    for g in (guardian, guardian2):
        assert S.message_rows(admin_engine, guardian_id=g, purpose="attendance_letter") == []


def test_FR_ATT_075_stale_preview_is_refused(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    school = send_school
    student, guardian, _ = S.opted_guardian(api, school, "attendance")
    batch, _ = _letters(admin_engine, school, [student], as_of=dt.date(2026, 11, 10))
    preview_path, send_path = _paths(batch)
    principal = school.people["principal"]
    preview = api.call(principal, "POST", preview_path).json()
    stop = M.opt_in(
        api,
        school.people["office_staff"],
        guardian,
        "attendance",
        status="opted_out",
        method="staff_recorded_stop",
    )
    assert stop.status_code == 201
    stale = api.call(
        principal,
        "POST",
        send_path,
        json={"preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "preview_stale"


def test_FR_ATT_075_who_may_send(
    send_school: Any, api: Any, admin_engine: Engine, world: Any
) -> None:
    school = send_school
    student, _, _ = S.opted_guardian(api, school, "attendance")
    batch, _ = _letters(admin_engine, school, [student], as_of=dt.date(2026, 11, 9))
    preview_path, _ = _paths(batch)
    # The class teacher reads the letters of their section but does not send messages.
    assert api.call(school.people["class_teacher"], "POST", preview_path).status_code == 403
    other = api.call(world.b.people["owner"], "POST", preview_path)
    assert other.status_code in (403, 404)
    unknown = api.call(school.people["principal"], "POST", _paths(uuid.uuid4())[0])
    assert unknown.status_code == 404
