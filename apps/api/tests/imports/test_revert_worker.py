"""A large undo runs in a worker (FR-IMP-055; lead decision D109). Synthetic data only.

The pipeline runs synchronously; ``large`` lowers the limit so that every undo counts as large.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.core.errors import Conflict
from app.imports import repository, service
from app.imports import tasks as import_tasks
from app.imports.config import import_config
from app.ops import service as ops
from app.students import service as students

pytestmark = pytest.mark.db
S = sys.modules["sos_test_imports_support"]


def _limits(monkeypatch: pytest.MonkeyPatch, **changes: Any) -> None:
    changed = dataclasses.replace(import_config(), **changes)
    monkeypatch.setattr(service, "import_config", lambda: changed)


@pytest.fixture
def large(monkeypatch: pytest.MonkeyPatch) -> None:
    _limits(monkeypatch, revert_in_request_rows=0)


def _ask(school: Any, batch_id: uuid.UUID, role: str = "office_admin") -> Any:
    with tenant_session(school.tenant_id, school.people[role].user_id) as s:
        return service.revert(s, S.ctx(school, role), batch_id)


def _run(school: Any, batch_id: uuid.UUID, role: str = "office_admin") -> str:
    """The task as the outbox delivers it."""
    person = school.people[role]
    out: str = import_tasks.revert.run(
        tenant_id=str(school.tenant_id),
        event_id=str(uuid.uuid4()),
        payload={
            "batch_id": str(batch_id),
            "job_id": str(S.job_of(school, batch_id)),
            "user_id": str(person.user_id),
            "membership_id": str(person.membership_id),
        },
    )
    return out


def _added(admin: Engine, school: Any, n: int = 2) -> tuple[uuid.UUID, list[uuid.UUID]]:
    rows, numbers = S.class_list(n)
    batch_id = S.imported(admin, school, S.xlsx_bytes(rows))
    return batch_id, [S.student_by_adm(admin, school.tenant_id, a) for a in numbers]


def _left(admin: Engine, ids: list[uuid.UUID]) -> int:
    out: int = S.count(admin, "SELECT count(*) FROM sis.students WHERE id = ANY(:i)", i=ids)
    return out


def _notices(admin: Engine, batch_id: uuid.UUID) -> list[str]:
    with admin.connect() as c:
        sql = (
            "SELECT template_key FROM ops.notifications WHERE resource_id = :b ORDER BY created_at"
        )
        keys: list[str] = list(c.execute(text(sql), {"b": batch_id}).scalars())
    return keys


def _events(admin: Engine, batch_id: uuid.UUID) -> int:
    out: int = S.count(
        admin,
        "SELECT count(*) FROM ops.outbox WHERE event_type = 'import.revert_requested' "
        "AND payload->>'batch_id' = :b",
        b=str(batch_id),
    )
    return out


def test_FR_IMP_055_a_small_undo_is_done_at_once(world: Any, admin_engine: Engine) -> None:
    batch_id, ids = _added(admin_engine, world.a)
    assert _ask(world.a, batch_id).status == "reverted"
    assert (_left(admin_engine, ids), _events(admin_engine, batch_id)) == (0, 0)


def test_FR_IMP_055_a_large_undo_is_queued_and_done_by_the_worker(
    world: Any, admin_engine: Engine, large: None
) -> None:
    batch_id, ids = _added(admin_engine, world.a)
    queued = _ask(world.a, batch_id)
    assert (queued.status, queued.can_revert) == ("reverting", False)
    assert _left(admin_engine, ids) == 2  # nothing is gone before the worker did it
    again = _ask(world.a, batch_id)  # a lost answer or a second click
    assert (again.status, again.version) == ("reverting", queued.version)
    assert _events(admin_engine, batch_id) == 1

    assert _run(world.a, batch_id) == "reverted"
    batch = S.batch(admin_engine, batch_id)
    assert (batch["status"], batch["error_code"]) == ("reverted", None)
    assert batch["reverted_by"] == world.a.people["office_admin"].user_id
    assert _left(admin_engine, ids) == 0
    assert _notices(admin_engine, batch_id)[-1] == "import.undo_finished"
    assert _run(world.a, batch_id) == "skipped"  # delivered twice


def test_FR_IMP_055_what_can_be_known_is_refused_at_once(
    world: Any, admin_engine: Engine, large: None
) -> None:
    batch_id, ids = _added(admin_engine, world.a)
    with tenant_session(world.a.tenant_id, world.a.people["owner"].user_id) as s:
        students.record_value(
            s, S.SW.admin_ctx(world.a), ids[0], "mother_tongue", "manual_entry", "Telugu"
        )
    with pytest.raises(Conflict) as err:
        _ask(world.a, batch_id)
    assert err.value.code == "import_has_dependents"
    assert S.batch(admin_engine, batch_id)["status"] == "committed"


def test_FR_IMP_055_the_worker_checks_again_and_the_import_says_why(
    world: Any, admin_engine: Engine, large: None
) -> None:
    batch_id, ids = _added(admin_engine, world.a)
    _ask(world.a, batch_id)
    with tenant_session(world.a.tenant_id, world.a.people["owner"].user_id) as s:
        students.record_value(
            s, S.SW.admin_ctx(world.a), ids[0], "mother_tongue", "manual_entry", "Telugu"
        )
    assert _run(world.a, batch_id) == "refused"
    batch = S.batch(admin_engine, batch_id)
    assert (batch["status"], batch["error_code"]) == ("committed", "import_has_dependents")
    assert batch["reverted_at"] is None
    assert _left(admin_engine, ids) == 2
    assert _notices(admin_engine, batch_id)[-1] == "import.undo_refused"


def test_FR_IMP_055_a_revoked_permission_stops_a_queued_undo(
    world: Any, admin_engine: Engine, large: None
) -> None:
    batch_id, ids = _added(admin_engine, world.a)
    _ask(world.a, batch_id)
    assert _run(world.a, batch_id, role="office_staff") == "refused"  # no import.commit
    assert S.batch(admin_engine, batch_id)["error_code"] == "permission_revoked"
    assert _left(admin_engine, ids) == 2


def test_FR_IMP_055_a_failure_rolls_back_and_can_be_tried_again(
    world: Any, admin_engine: Engine, large: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    batch_id, ids = _added(admin_engine, world.a)
    _ask(world.a, batch_id)
    with monkeypatch.context() as m:

        def broken(*_: Any, **__: Any) -> None:
            raise RuntimeError("synthetic")

        m.setattr(repository, "mark_rows_reverted", broken)  # after the students were deleted
        assert _run(world.a, batch_id) == "refused"
    batch = S.batch(admin_engine, batch_id)
    assert (batch["status"], batch["error_code"]) == ("committed", "revert_failed")
    assert _left(admin_engine, ids) == 2
    assert _ask(world.a, batch_id).error_code is None
    assert _run(world.a, batch_id) == "reverted"


def test_FR_IMP_055_an_undo_whose_worker_is_gone_can_be_asked_for_again(
    world: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _limits(monkeypatch, revert_in_request_rows=0)
    batch_id, ids = _added(admin_engine, world.a)
    _ask(world.a, batch_id)
    # The 24 hours ended meanwhile: the undo was asked for in time.
    S.age_batch(admin_engine, batch_id, revert_deadline=dt.timedelta(hours=25))
    _limits(monkeypatch, revert_in_request_rows=0, revert_stuck_minutes=-1)
    again = _ask(world.a, batch_id)
    assert (again.status, again.can_revert) == ("reverting", True)
    assert _events(admin_engine, batch_id) == 2
    assert _run(world.a, batch_id) == "reverted"
    assert _run(world.a, batch_id) == "skipped"
    assert _left(admin_engine, ids) == 0


def test_FR_IMP_055_the_route_answers_200_with_the_batch_as_before(
    world: Any, api: Any, admin_engine: Engine, large: None
) -> None:
    """The web screen of the previous release calls the same route and then reads the batch."""
    batch_id, _ = _added(admin_engine, world.a)
    admin = world.person("office_admin")
    res = api.call(admin, "POST", f"/api/v1/imports/{batch_id}/revert")
    assert (res.status_code, res.json()["status"]) == (200, "reverting")
    assert api.call(admin, "GET", f"/api/v1/imports/{batch_id}").json()["status"] == "reverting"
    _run(world.a, batch_id)
    assert api.call(admin, "GET", f"/api/v1/imports/{batch_id}").json()["status"] == "reverted"


def test_FR_OPS_030_an_import_whose_message_was_lost_is_added_without_anyone_asking(
    world: Any, admin_engine: Engine
) -> None:
    """The queue lost the message of "Add students": the import said "adding" for ever, with no
    button. The sweep relays the same event again and the import finishes once."""
    from sos_worker.celery_app import celery_app

    school = world.a
    rows, numbers = S.class_list(2)
    batch_id = S.start(admin_engine, school, S.xlsx_bytes(rows))
    S.request_commit(school, batch_id)
    lost: list[str] = []
    while ops.dispatch_outbox(lambda _, kwargs: lost.append(kwargs["event_id"]), batch=500).claimed:
        pass
    assert S.batch(admin_engine, batch_id)["status"] == "committing"
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE ops.outbox SET dispatched_at = dispatched_at - interval '31 minutes' "
                "WHERE event_type = 'import.commit_requested' AND payload->>'batch_id' = :b"
            ),
            {"b": str(batch_id)},
        )
    sent: list[tuple[str, dict[str, Any]]] = []
    ops.redeliver_unfinished(lambda task, kwargs: sent.append((task, kwargs)))
    ((task, kwargs),) = [m for m in sent if m[1]["payload"].get("batch_id") == str(batch_id)]
    assert kwargs["event_id"] in lost
    assert celery_app.tasks[task](**kwargs) == "committed"
    assert celery_app.tasks[task](**kwargs) is None  # the lost copy turns up after all
    assert S.batch(admin_engine, batch_id)["status"] == "committed"
    ids = [S.student_by_adm(admin_engine, school.tenant_id, a) for a in numbers]
    assert _left(admin_engine, ids) == 2
