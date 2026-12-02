"""``audit.append_events`` (0144_b1_sends, NFR-PERF-038): many events in one statement keep the one
chain, and the function gives nobody more than single statements do (SEC-007). Synthetic only."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from app.audit import service
from app.audit.schemas import AuditEventInput
from app.core.db import tenant_session

pytestmark = pytest.mark.db
DB = "schoolos_b1_sends_migration"
REVISION = "0144_b1_sends"


def _items(n: int) -> list[AuditEventInput]:
    return [
        AuditEventInput(
            action="messaging.message.queued",
            resource_type="message",
            resource_id=uuid.uuid4(),
            summary={"purpose": "school_notice", "position": i, "guardian_id": uuid.uuid4()},
            actor_type="system",
            ip_hash=b"\x01" * 32 if i % 2 else None,
        )
        for i in range(n)
    ]


@pytest.mark.parametrize("count", [1, 3, 4, 7])
def test_NFR_PERF_038_several_statements_keep_one_chain(
    app_engine: Engine, monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    monkeypatch.setattr(service, "APPEND_BATCH", 3)
    tenant, items = uuid.uuid4(), _items(count)
    with tenant_session(tenant) as s:
        service.record(
            s, action="user.login", resource_type="user", summary={}, actor_type="system"
        )
        service.record_many(s, items)
        service.record(
            s, action="user.login", resource_type="user", summary={}, actor_type="system"
        )
    with tenant_session(tenant) as s:
        assert service.verify_chain(s, tenant).ok
        stored: list[uuid.UUID] = list(
            s.execute(text("SELECT resource_id FROM audit.events ORDER BY seq")).scalars()
        )
    assert stored[1:-1] == [i.resource_id for i in items]


def _event(tenant: uuid.UUID, **values: Any) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "tenant_id": str(tenant),
        "seq": 1,
        "occurred_at": "now",
        "actor_type": "system",
        "actor_id": None,
        "action": "user.login",
        "resource_type": "user",
        "resource_id": None,
        "summary": {},
        "request_id": None,
        "ip_hash": None,
        "prev_hash": "00" * 32,
        "hash": "11" * 32,
        **values,
    }


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"seq": 2}, "not the next link"),
        ({"prev_hash": "22" * 32}, "not the next link"),
        ({"minutes_ago": 10}, "not dated now"),
    ],
)
def test_SEC_007_the_guards_check_every_event_of_the_function(
    app_engine: Engine, values: dict[str, Any], message: str
) -> None:
    tenant = uuid.uuid4()
    with tenant_session(tenant) as s:
        service.record(
            s, action="user.login", resource_type="user", summary={}, actor_type="system"
        )
        seq, head = s.execute(text("SELECT last_seq, last_hash FROM audit.chain_heads")).one()
    event = {"seq": int(seq) + 1, "prev_hash": bytes(head).hex(), **values}
    if minutes := event.pop("minutes_ago", None):
        written = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=minutes)
        event["occurred_at"] = written.isoformat()
    if "seq" in values:
        event["seq"] = int(seq) + 2
    with pytest.raises(DBAPIError, match=message), tenant_session(tenant) as s:
        s.execute(
            text("SELECT audit.append_events(CAST(:e AS jsonb))"),
            {"e": json.dumps([_event(tenant, **event)])},
        )


def test_SEC_001_the_function_writes_only_for_the_school_of_the_session(app_engine: Engine) -> None:
    other = uuid.uuid4()
    with (
        pytest.raises(DBAPIError, match=r"row-level security|not the next link"),
        tenant_session(uuid.uuid4()) as s,
    ):
        s.execute(
            text("SELECT audit.append_events(CAST(:e AS jsonb))"),
            {"e": json.dumps([_event(other)])},
        )


def test_NFR_PERF_038_upgrade_downgrade_upgrade(
    test_database: Any, make_alembic_config: Callable[[str], Config]
) -> None:
    cfg = make_alembic_config(test_database.create_at_head(DB))
    admin = create_engine(
        make_url(test_database.admin_url).set(database=DB).render_as_string(hide_password=False)
    )

    def function() -> tuple[Any, ...] | None:
        with admin.connect() as c:
            row = c.execute(
                text(
                    "SELECT p.prosecdef, has_function_privilege('sos_app', p.oid, 'EXECUTE'), "
                    "has_function_privilege('sos_readonly', p.oid, 'EXECUTE'), "
                    "has_function_privilege('sos_platform', p.oid, 'EXECUTE') FROM pg_proc p "
                    "JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'audit' AND p.proname = 'append_events'"
                )
            ).one_or_none()
        return None if row is None else tuple(row)

    try:
        before = str(ScriptDirectory.from_config(cfg).get_revision(REVISION).down_revision)
        assert function() == (False, True, False, False)  # runs with the caller's own rights
        command.downgrade(cfg, before)
        assert function() is None
        command.upgrade(cfg, "head")
        assert function() == (False, True, False, False)
    finally:
        admin.dispose()
