"""Unsaved entry recovery for marks (ADR-0078, lead decision D95; FR-MRK-061..FR-MRK-066).

The marks grid keeps a teacher's typed marks on the device and lets them retry a failed save.
These tests pin what the API guarantees for such a retry: the same ``Idempotency-Key`` replays
the first answer (one save, one ``marks.recorded`` audit event), a replay never overwrites a
newer save (a lost answer would otherwise come back as 412 ``marks_changed``), a changed body
needs a new key, and authorization is unchanged with a key.
"""

from __future__ import annotations

import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

pytestmark = pytest.mark.db

S = sys.modules["sos_test_insights_support"]
W = S.W


@pytest.fixture(scope="module")
def ds(world: Any, admin_engine: Engine) -> Any:
    """A school of its own (a1, a2 in 9A with class teacher ``ct``), an accountant and an exam."""
    s = S.insights_school(admin_engine)
    s.people["accountant"] = W.add_member(admin_engine, s.tenant_id, ["accountant"])
    s.ids["exam"] = S.exam(s, "Unit test 1 (drafts)", S.school_days(1)[0])
    return s


def _path(s: Any) -> str:
    return f"/api/v1/sections/{s.ids['section_9a']}/exams/{s.ids['exam']}/marks"


def _entry(sid: uuid.UUID, subject: str, marks: str, version: int = 0) -> dict[str, Any]:
    return {
        "student_id": str(sid),
        "subject": subject,
        "max_marks": "100",
        "marks": marks,
        "absent": False,
        "expected_version": version,
    }


def _recorded(admin: Engine, s: Any) -> int:
    with admin.connect() as c:
        return int(
            c.execute(
                text(
                    "SELECT count(*) FROM audit.events WHERE tenant_id = :t "
                    "AND action = 'marks.recorded' AND resource_id = :e"
                ),
                {"t": s.tenant_id, "e": s.ids["exam"]},
            ).scalar_one()
        )


def _marks(admin: Engine, s: Any, sid: uuid.UUID, subject: str) -> float | None:
    with admin.connect() as c:
        row = c.execute(
            text(
                "SELECT marks FROM sis.exam_marks WHERE tenant_id = :t AND exam_id = :e "
                "AND student_id = :s AND lower(subject) = lower(:subject)"
            ),
            {"t": s.tenant_id, "e": s.ids["exam"], "s": sid, "subject": subject},
        ).first()
    return None if row is None or row[0] is None else float(row[0])


def _key() -> dict[str, str]:
    return {"Idempotency-Key": f"mrk-{uuid.uuid4()}"}


def test_FR_MRK_063_a_retried_save_is_replayed_once(
    ds: Any, api: Any, admin_engine: Engine
) -> None:
    ct, before = ds.people["ct"], _recorded(admin_engine, ds)
    body = {"entries": [_entry(ds.ids["a1"], "Maths", "71")], "source": "mark"}
    key = _key()
    first = api.call(ct, "POST", _path(ds), json=body, headers=key)
    assert first.status_code == 200, first.text
    again = api.call(ct, "POST", _path(ds), json=body, headers=key)
    assert again.status_code == 200, again.text
    assert again.headers.get("Idempotent-Replayed") == "true"
    assert again.json() == first.json()
    # One save, one audit event (written in the save's transaction).
    assert _recorded(admin_engine, ds) == before + 1
    assert _marks(admin_engine, ds, ds.ids["a1"], "Maths") == 71.0


def test_FR_MRK_064_a_replay_never_overwrites_a_newer_save(
    ds: Any, api: Any, admin_engine: Engine
) -> None:
    """The teacher's save went through but the answer was lost; the principal corrected the
    mark; the teacher's Retry then replays the first answer and writes nothing."""
    ct, principal, sid = ds.people["ct"], ds.people["principal"], ds.ids["a2"]
    body = {"entries": [_entry(sid, "Science", "40")], "source": "mark"}
    key = _key()
    assert api.call(ct, "POST", _path(ds), json=body, headers=key).status_code == 200
    fix = api.call(
        principal,
        "POST",
        _path(ds),
        json={"entries": [_entry(sid, "Science", "45", 1)], "source": "mark"},
    )
    assert fix.status_code == 200, fix.text
    retry = api.call(ct, "POST", _path(ds), json=body, headers=key)
    assert retry.status_code == 200
    assert retry.headers.get("Idempotent-Replayed") == "true"
    assert _marks(admin_engine, ds, sid, "Science") == 45.0


def test_FR_MRK_064_a_stale_save_is_refused_on_every_retry(
    ds: Any, api: Any, admin_engine: Engine
) -> None:
    """A failure is not kept for replay: the retry meets the version check again."""
    ct, principal, sid = ds.people["ct"], ds.people["principal"], ds.ids["a1"]
    saved = api.call(
        principal,
        "POST",
        _path(ds),
        json={"entries": [_entry(sid, "English", "60")], "source": "mark"},
    )
    assert saved.status_code == 200, saved.text
    body = {"entries": [_entry(sid, "English", "62")], "source": "mark"}
    key = _key()
    for _ in range(2):
        stale = api.call(ct, "POST", _path(ds), json=body, headers=key)
        assert stale.status_code == 412, stale.text
        assert stale.json()["code"] == "marks_changed"
        assert stale.headers.get("Idempotent-Replayed") is None
    assert _marks(admin_engine, ds, sid, "English") == 60.0


def test_FR_MRK_065_a_changed_body_needs_a_new_key(ds: Any, api: Any) -> None:
    ct, key = ds.people["ct"], _key()
    first = {"entries": [_entry(ds.ids["a1"], "Telugu", "50")], "source": "mark"}
    assert api.call(ct, "POST", _path(ds), json=first, headers=key).status_code == 200
    changed = {"entries": [_entry(ds.ids["a1"], "Telugu", "55", 1)], "source": "mark"}
    reused = api.call(ct, "POST", _path(ds), json=changed, headers=key)
    assert reused.status_code == 422
    assert reused.json()["code"] == "idempotency_key_reused"
    bad = api.call(ct, "POST", _path(ds), json=changed, headers={"Idempotency-Key": "short"})
    assert bad.status_code == 400
    assert bad.json()["code"] == "invalid_idempotency_key"


def test_FR_MRK_066_authz_with_a_key(ds: Any, api: Any, world: Any) -> None:
    """Allowed role 200 (above); a role without ``marks.record`` 403; a class teacher of another
    section and another school's principal 404 (a replay key changes none of this)."""
    body = {"entries": [_entry(ds.ids["a1"], "Hindi", "30")], "source": "mark"}
    key = _key()
    denied = api.call(ds.people["accountant"], "POST", _path(ds), json=body, headers=key)
    assert denied.status_code == 403
    other_section = api.call(ds.people["ct9c"], "POST", _path(ds), json=body, headers=key)
    assert other_section.status_code == 404
    other_school = api.call(world.a.people["principal"], "POST", _path(ds), json=body, headers=key)
    assert other_school.status_code == 404
