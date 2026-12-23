"""A long import does not stop the rest of the school from saving (FR-DDA-301): the school's audit
chain is locked only for the last step of a commit and of an undo. Synthetic data only."""

from __future__ import annotations

import dataclasses
import sys
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.audit import service as audit
from app.core.db import tenant_session
from app.imports import service
from app.imports.config import import_config

pytestmark = pytest.mark.db
S = sys.modules["sos_test_imports_support"]
W = S.W


def _somebody_else_saves(school: Any) -> str:
    """Another person's audited write (the fee counter, a teacher's attendance), on its own
    connection, that does not wait more than two seconds."""
    try:
        with tenant_session(
            school.tenant_id, school.people["owner"].user_id, statement_timeout_ms=2000
        ) as s:
            audit.record(s, action="section.created", resource_type="section", summary={})
    except Exception as exc:  # the lock it could not get
        return type(exc).__name__
    return "saved"


def _while(monkeypatch: pytest.MonkeyPatch, name: str, school: Any) -> list[str]:
    """``_somebody_else_saves`` just after the service's ``name`` ran, inside its transaction."""
    seen: list[str] = []
    real: Callable[..., Any] = getattr(service, name)

    def then_save(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        seen.append(_somebody_else_saves(school))
        return result

    monkeypatch.setattr(service, name, then_save)
    return seen


def _actions(admin: Engine, tenant_id: uuid.UUID, ids: list[uuid.UUID]) -> list[str]:
    with admin.connect() as c:
        return list(
            c.execute(
                text(
                    "SELECT action FROM audit.events WHERE tenant_id = :t "
                    "AND resource_id = ANY(:i) ORDER BY seq"
                ),
                {"t": tenant_id, "i": ids},
            ).scalars()
        )


def test_FR_DDA_301_others_can_save_while_an_import_is_added_and_undone(
    world: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows, numbers = S.class_list(3)
    batch_id = S.start(admin_engine, world.a, S.xlsx_bytes(rows))
    S.request_commit(world.a, batch_id)
    with monkeypatch.context() as m:
        during_commit = _while(m, "_apply_parents", world.a)
        assert S.run_commit(world.a, batch_id) == "committed"
    assert during_commit == ["saved"]
    ids = [S.student_by_adm(admin_engine, world.a.tenant_id, n) for n in numbers]
    assert _actions(admin_engine, world.a.tenant_id, ids).count("student.created") == 3

    with monkeypatch.context() as m:
        # A large undo, done by the worker (FR-IMP-055).
        large = dataclasses.replace(import_config(), revert_in_request_rows=0)
        m.setattr(service, "import_config", lambda: large)
        during_undo = _while(m, "_notify_undo", world.a)
        person = world.a.people["office_admin"]
        with tenant_session(world.a.tenant_id, person.user_id) as s:
            service.revert(s, S.ctx(world.a, "office_admin"), batch_id)
        job_id = S.job_of(world.a, batch_id)
        outcome = service.run_revert(
            world.a.tenant_id,
            batch_id,
            job_id=job_id,
            user_id=person.user_id,
            membership_id=person.membership_id,
        )
        assert outcome == "reverted"
    assert during_undo == ["saved"]
    assert _actions(admin_engine, world.a.tenant_id, ids).count("student.removed") == 3
    with tenant_session(world.a.tenant_id) as s:
        assert audit.verify_chain(s, world.a.tenant_id).ok
