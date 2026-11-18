"""HPC save retries (ADR-0078, docs/03 §3.68; FR-HPC-041..FR-HPC-046).

The holistic progress card entry grid autosaves; when an answer is lost it retries the same
typed content with the same ``Idempotency-Key``. These tests pin what the API guarantees: the
same key and body replay the first answer (one save, one ``hpc.entries_saved`` audit event), a
replay never overwrites a newer save, a failed save is not kept for replay, a changed body needs
a new key, a malformed key is refused, the kept answer holds no cell text, and authorization is
unchanged with a key. Synthetic data only (invariant 11).
"""

from __future__ import annotations

import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.hpc import service
from app.hpc.schemas import HpcClassFormatWrite

pytestmark = pytest.mark.db

H = sys.modules["sos_test_hpc_support"]
S = H.insights_support()


def _ready(school: Any) -> Any:
    actor = S.ctx(school, "exam_coordinator", school.people["exam"])
    with tenant_session(school.tenant_id, actor.user_id) as db:
        service.set_class_format(
            db,
            actor,
            school.ids["year"],
            school.ids["class_ix"],
            HpcClassFormatWrite(format_key=H.FORMAT),
            expected_version=None,
        )
    return school


def _path(school: Any, section: str = "section_9a") -> str:
    return f"/api/v1/sections/{school.ids[section]}/hpc/entries"


def _body(
    sid: uuid.UUID, level: int | None, version: int | None = None, **kw: Any
) -> dict[str, Any]:
    cell: dict[str, Any] = {"student_id": str(sid), "item_key": kw.get("item", "numbers")}
    if level is not None:
        cell["level"] = level
    if "text" in kw:
        cell["text"] = kw["text"]
    if version is not None:
        cell["expected_version"] = version
    return {
        "term": "T1",
        "part": kw.get("part", "teacher"),
        "domain": kw.get("domain", "mathematics"),
        "entries": [cell],
    }


def _saved_events(admin: Engine, school: Any) -> int:
    with admin.connect() as c:
        return int(
            c.execute(
                text(
                    "SELECT count(*) FROM audit.events WHERE tenant_id = :t "
                    "AND action = 'hpc.entries_saved'"
                ),
                {"t": school.tenant_id},
            ).scalar_one()
        )


def _level(admin: Engine, school: Any, sid: uuid.UUID) -> int | None:
    with admin.connect() as c:
        row = c.execute(
            text(
                "SELECT level FROM sis.hpc_entries WHERE tenant_id = :t AND student_id = :s "
                "AND item_key = 'numbers' AND term = 'T1'"
            ),
            {"t": school.tenant_id, "s": sid},
        ).first()
    return None if row is None else row[0]


def _key() -> dict[str, str]:
    return {"Idempotency-Key": f"hpc-{uuid.uuid4()}"}


def test_FR_HPC_041_a_retried_save_is_replayed_once(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    _ready(school)
    ct, before = school.people["ct"], _saved_events(admin_engine, school)
    body, key = _body(school.ids["a1"], 3, 0), _key()
    first = api.call(ct, "PUT", _path(school), json=body, headers=key)
    assert first.status_code == 200, first.text
    assert first.headers.get("Idempotent-Replayed") is None
    again = api.call(ct, "PUT", _path(school), json=body, headers=key)
    assert again.status_code == 200, again.text
    assert again.headers.get("Idempotent-Replayed") == "true"
    assert again.json() == first.json()
    # One save, one audit event (written in the save's transaction).
    assert _saved_events(admin_engine, school) == before + 1
    assert _level(admin_engine, school, school.ids["a1"]) == 3


def test_FR_HPC_042_a_replay_never_overwrites_a_newer_save(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    """The teacher's save went through but the answer was lost; the exam coordinator changed
    the cell; the teacher's Retry replays the first answer and writes nothing."""
    _ready(school)
    sid, key = school.ids["a2"], _key()
    body = _body(sid, 2, 0)
    first = api.call(school.people["ct"], "PUT", _path(school), json=body, headers=key)
    assert first.status_code == 200, first.text
    fix = api.call(school.people["exam"], "PUT", _path(school), json=_body(sid, 4, 1))
    assert fix.status_code == 200, fix.text
    retry = api.call(school.people["ct"], "PUT", _path(school), json=body, headers=key)
    assert retry.status_code == 200
    assert retry.headers.get("Idempotent-Replayed") == "true"
    assert _level(admin_engine, school, sid) == 4


def test_FR_HPC_042_a_stale_save_is_refused_on_every_retry(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    """A failure is not kept for replay: the retry meets the version check again (412)."""
    _ready(school)
    sid = school.ids["a1"]
    seed = api.call(school.people["exam"], "PUT", _path(school), json=_body(sid, 1))
    assert seed.status_code == 200, seed.text
    body, key = _body(sid, 2, 0), _key()
    for _ in range(2):
        stale = api.call(school.people["ct"], "PUT", _path(school), json=body, headers=key)
        assert stale.status_code == 412, stale.text
        assert stale.json()["code"] == "hpc_entries_changed"
        assert stale.headers.get("Idempotent-Replayed") is None
    assert _level(admin_engine, school, sid) == 1


def test_FR_HPC_043_a_changed_body_needs_a_new_key_and_a_bad_key_is_refused(
    school: Any, api: Any
) -> None:
    _ready(school)
    ct, key, sid = school.people["ct"], _key(), school.ids["a1"]
    assert api.call(ct, "PUT", _path(school), json=_body(sid, 2, 0), headers=key).status_code == 200
    changed = _body(sid, 3, 1)
    reused = api.call(ct, "PUT", _path(school), json=changed, headers=key)
    assert reused.status_code == 422
    assert reused.json()["code"] == "idempotency_key_reused"
    for bad in ("short", "has space in it", "x" * 129):
        out = api.call(ct, "PUT", _path(school), json=changed, headers={"Idempotency-Key": bad})
        assert out.status_code == 400, bad
        assert out.json()["code"] == "invalid_idempotency_key"
    assert api.call(ct, "PUT", _path(school), json=changed, headers=_key()).status_code == 200


def test_FR_HPC_044_the_kept_answer_holds_no_cell_text(school: Any, api: Any) -> None:
    """A text cell (about me) may describe the child: the replayed answer carries counts and
    versions only, so no such text sits in the idempotency store."""
    _ready(school)
    body = _body(
        school.ids["a1"], None, part="about_me", domain="about_me", item="likes", text="Kites"
    )
    key = _key()
    first = api.call(school.people["ct"], "PUT", _path(school), json=body, headers=key)
    assert first.status_code == 200, first.text
    again = api.call(school.people["ct"], "PUT", _path(school), json=body, headers=key)
    assert again.headers.get("Idempotent-Replayed") == "true"
    assert "Kites" not in again.text
    assert set(again.json()) == {"saved", "removed", "unchanged", "cells"}


def test_FR_HPC_045_authz_with_a_key(school: Any, api: Any, world: Any) -> None:
    """Allowed role 200 (above); a role without ``hpc.record`` 403; the class teacher of another
    section and another school's principal 404 (a replay key changes none of this)."""
    _ready(school)
    body, key = _body(school.ids["a1"], 2), _key()
    for role in ("teacher", "office_admin"):
        denied = api.call(school.people[role], "PUT", _path(school), json=body, headers=key)
        assert denied.status_code == 403, role
    other_section = api.call(school.people["ct9c"], "PUT", _path(school), json=body, headers=key)
    assert other_section.status_code == 404
    other_school = api.call(
        world.a.people["principal"], "PUT", _path(school), json=body, headers=key
    )
    assert other_school.status_code == 404
