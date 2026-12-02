"""Queued work whose message was lost is sent again (FR-OPS-030; lead decision D110).

The queue is a copy, ``ops.outbox`` is the record. Each test really loses the message: the
dispatcher relays the event to a queue that forgets it (Valkey was restarted), or the worker dies
or fails in the middle. Synthetic data only.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from celery import Celery
from celery.exceptions import Retry
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.ops import service
from app.ops.config import TASK_LIMIT_MINUTES, load_config, parse_config
from app.ops.service import RUN_WHILE_SUSPENDED, TenantTask
from app.ops.tasks import beat_schedule

EVENT, TASK = "test.redelivered", "tests.redelivered"
Message = tuple[str, dict[str, Any]]


def _tenant(admin: Engine) -> uuid.UUID:
    tid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.tenants (id, code, name, status) VALUES (:i, :c, 'S', 'active')"
            ),
            {"i": tid, "c": f"t-{uuid.uuid4().hex[:12]}"},
        )
    return tid


def _status(admin: Engine, tid: uuid.UUID, status: str) -> None:
    with admin.begin() as c:
        c.execute(
            text("UPDATE core.tenants SET status = :s WHERE id = :i"), {"s": status, "i": tid}
        )


def _row(admin: Engine, event_id: uuid.UUID) -> dict[str, Any]:
    with admin.connect() as c:
        row = c.execute(
            text("SELECT *, seen_at > now() AS planned FROM ops.outbox WHERE id = :i"),
            {"i": event_id},
        )
        return dict(row.mappings().one())


def _age(admin: Engine, event_id: uuid.UUID, minutes: int) -> None:
    """``minutes`` have passed since anybody had the event in hand."""
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE ops.outbox SET dispatched_at = dispatched_at - make_interval(mins => :m), "
                "seen_at = seen_at - make_interval(mins => :m) WHERE id = :i"
            ),
            {"i": event_id, "m": minutes},
        )


def _relay(event_id: uuid.UUID) -> Message:
    """Relay everything pending; returns the message of this event (the caller may lose it)."""
    sent: list[Message] = []
    while service.dispatch_outbox(lambda t, k: sent.append((t, k)), batch=500).claimed:
        pass
    (message,) = [m for m in sent if m[1]["event_id"] == str(event_id)]
    return message


def _sweep(tid: uuid.UUID) -> list[Message]:
    sent: list[Message] = []
    service.redeliver_unfinished(lambda t, k: sent.append((t, k)))
    return [m for m in sent if m[1]["tenant_id"] == str(tid)]


@pytest.fixture
def engines(app_engine: Engine, platform_engine: Engine) -> None:
    """Bind core.db engines."""


@pytest.fixture
def event(
    admin_engine: Engine, engines: None, monkeypatch: pytest.MonkeyPatch
) -> tuple[uuid.UUID, uuid.UUID]:
    monkeypatch.setitem(service.OUTBOX_ROUTES, EVENT, TASK)
    tid = _tenant(admin_engine)
    with tenant_session(tid) as s:
        return tid, service.enqueue_event(s, EVENT, {"resource_id": str(uuid.uuid4())})


class _Consumer:
    """A consumer with the base class of every outbox consumer."""

    def __init__(self) -> None:
        self.ran = 0
        self.error: BaseException | None = None
        app = Celery("redelivery-test", set_as_current=False)
        outer = self

        @app.task(name=TASK, base=TenantTask, shared=False)
        def consumer(tenant_id: str, event_id: str, payload: dict[str, Any]) -> str:
            outer.ran += 1
            if outer.error is not None:
                raise outer.error
            return "done"

        del consumer
        self.task: Any = app.tasks[TASK]


@pytest.fixture
def consumer() -> _Consumer:
    return _Consumer()


@pytest.mark.db
def test_FR_OPS_030_a_lost_message_is_sent_again_after_the_first_wait(
    admin_engine: Engine, event: tuple[uuid.UUID, uuid.UUID], consumer: _Consumer
) -> None:
    tid, event_id = event
    lost = _relay(event_id)  # the queue took it and forgot it
    assert _sweep(tid) == []  # it may still be waiting: nobody needs to look yet
    wait = load_config().redelivery_first_wait_minutes
    _age(admin_engine, event_id, wait - 1)
    assert _sweep(tid) == []
    _age(admin_engine, event_id, 2)

    (again,) = _sweep(tid)
    assert again == lost  # the same event: the leases and the consumers know it
    assert _sweep(tid) == []  # counted: not again at the next run
    assert consumer.task(**again[1]) == "done"
    row = _row(admin_engine, event_id)
    assert (row["redeliveries"], row["consumed_at"] is not None) == (1, True)
    # Finished work is never sent again, and the late first copy changes nothing.
    _age(admin_engine, event_id, 60 * 24 * 10)
    assert _sweep(tid) == []
    assert consumer.task(**lost[1]) is None
    assert consumer.ran == 1


@pytest.mark.db
def test_FR_OPS_030_a_run_that_ended_with_an_error_is_tried_again(
    admin_engine: Engine, event: tuple[uuid.UUID, uuid.UUID], consumer: _Consumer
) -> None:
    """The database was away, or the worker was killed: nothing says the work is done."""
    tid, event_id = event
    message = _relay(event_id)
    consumer.error = RuntimeError("the connection was closed")
    with pytest.raises(RuntimeError):
        consumer.task(**message[1])
    assert _row(admin_engine, event_id)["consumed_at"] is None
    _age(admin_engine, event_id, 31)
    consumer.error = None
    (again,) = _sweep(tid)
    assert consumer.task(**again[1]) == "done"
    assert _row(admin_engine, event_id)["consumed_at"] is not None


@pytest.mark.db
def test_FR_OPS_030_a_planned_retry_and_a_running_task_are_left_alone(
    admin_engine: Engine, event: tuple[uuid.UUID, uuid.UUID], consumer: _Consumer
) -> None:
    tid, event_id = event
    message = _relay(event_id)
    _age(admin_engine, event_id, 29)
    consumer.error = Retry(when=3600)  # type: ignore[arg-type]  # the provider is away: the next attempt is in an hour
    with pytest.raises(Retry):
        consumer.task(**message[1])
    assert _row(admin_engine, event_id)["planned"] is True
    _age(admin_engine, event_id, 60)
    assert _sweep(tid) == []
    _age(admin_engine, event_id, 31)  # half an hour after it should have come
    assert len(_sweep(tid)) == 1


@pytest.mark.db
def test_FR_OPS_030_the_waits_grow_and_the_sweep_gives_up_once(
    admin_engine: Engine,
    event: tuple[uuid.UUID, uuid.UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tid, event_id = event
    _relay(event_id)
    for minutes in (30, 120, 480, 1920):
        _age(admin_engine, event_id, minutes - 1)
        assert _sweep(tid) == []
        _age(admin_engine, event_id, 2)
        assert len(_sweep(tid)) == 1
    errors: list[str] = []
    monkeypatch.setattr(service.log, "error", lambda name, **_: errors.append(name))
    _age(admin_engine, event_id, 60 * 24 * 20)
    assert _sweep(tid) == []
    _age(admin_engine, event_id, 60 * 24 * 5)
    assert _sweep(tid) == []
    assert errors.count("ops.outbox.undelivered") == 1


@pytest.mark.db
def test_FR_OPS_030_a_broker_that_refuses_costs_no_attempt(
    admin_engine: Engine, event: tuple[uuid.UUID, uuid.UUID]
) -> None:
    tid, event_id = event
    _relay(event_id)
    _age(admin_engine, event_id, 31)

    def down(task: str, kwargs: dict[str, Any]) -> None:
        raise ConnectionError("broker unavailable")

    assert service.redeliver_unfinished(down).failed >= 1
    assert _row(admin_engine, event_id)["redeliveries"] == 0
    assert len(_sweep(tid)) == 1


@pytest.mark.db
def test_FR_OPS_030_held_work_of_a_suspended_school_is_not_lost_work(
    admin_engine: Engine,
    event: tuple[uuid.UUID, uuid.UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tid, event_id = event
    allowed = sorted(RUN_WHILE_SUSPENDED)[0]
    monkeypatch.setitem(service.OUTBOX_ROUTES, "test.allowed", allowed)
    with tenant_session(tid) as s:
        always = service.enqueue_event(s, "test.allowed", {"resource_id": str(uuid.uuid4())})
    _relay(event_id)
    _status(admin_engine, tid, "suspended")
    for row in (event_id, always):
        _age(admin_engine, row, 60 * 24)
    assert [task for task, _ in _sweep(tid)] == [allowed]
    _status(admin_engine, tid, "active")
    assert [task for task, _ in _sweep(tid)] == [TASK]


@pytest.mark.db
def test_FR_OPS_030_events_from_before_the_release_are_left_alone(
    admin_engine: Engine, event: tuple[uuid.UUID, uuid.UUID]
) -> None:
    """Their consumers never recorded that they were done: sending two days of them again would
    repeat finished work."""
    tid, event_id = event
    _relay(event_id)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE ops.outbox SET redeliveries = NULL WHERE id = :i"), {"i": event_id})
    _age(admin_engine, event_id, 60 * 24)
    assert _sweep(tid) == []


def test_FR_OPS_030_the_first_wait_is_longer_than_a_task_may_run() -> None:
    from sos_worker.celery_app import celery_app

    celery_app.loader.import_default_modules()
    assert celery_app.conf.task_time_limit == TASK_LIMIT_MINUTES * 60
    for name in set(service.OUTBOX_ROUTES.values()):
        # A longer task is sent again while it runs: its event lease must turn the copy away.
        limit = celery_app.tasks[name].time_limit or 0
        assert limit <= TASK_LIMIT_MINUTES * 60 or name in service.DEDUPE_BY_EVENT, name
        assert limit < service.EVENT_LEASE_SECONDS, name
    again = {
        "first_wait_minutes": TASK_LIMIT_MINUTES,
        "wait_factor": 4,
        "max_redeliveries": 4,
        "sweep_seconds": 300,
        "batch": 200,
    }
    with pytest.raises(ValueError, match="longer than a task may run"):
        parse_config({"outbox": {"delivered_retention_days": 30, "redelivery": again}})
    assert beat_schedule()["ops-redeliver-unfinished"]["task"] in celery_app.tasks


def test_FR_OPS_030_every_consumer_records_that_it_is_finished() -> None:
    """The record is written by the base class, so a consumer without it would run for ever."""
    from sos_worker.celery_app import celery_app

    celery_app.loader.import_default_modules()
    for name in set(service.OUTBOX_ROUTES.values()):
        assert isinstance(celery_app.tasks[name], TenantTask), name
