"""A data check that computes for longer than the database lets a transaction sit idle
(FR-DDA-561). Synthetic data only."""

from __future__ import annotations

import sys
import time
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.dq import matching
from app.dq import service as dq
from app.dq.profiles import load_engine_config
from app.students import service as students
from app.students.schemas import StudentCreate

pytestmark = pytest.mark.db
DS = sys.modules["sos_test_dq_support"]
SW = DS.SW

# A date of birth no other test student has, so DQ-008 compares only these records.
SHARED_DOB = "2011-07-19"
IDLE_LIMIT_MS = 1000
CLASSIFY_SECONDS = 0.2


@pytest.fixture(autouse=True)
def _keys(keyring: None) -> None:
    return None


def _same_birthday(school: Any, name: str) -> Any:
    values = SW.identity_values(name, SHARED_DOB, "Kommineni Ramana", "Kommineni Sarada")
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        return students.create_student(
            db,
            SW.admin_ctx(school),
            StudentCreate(values=values, section_id=school.ids["section_9a"]),
        ).id


def test_FR_DDA_561_a_long_duplicate_comparison_still_finishes_the_check(
    world: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Many records that share a date of birth and a word of the name make DQ-008 compare for a
    long time with no database traffic. The run must finish, not lose its connection to
    ``idle_in_transaction_session_timeout`` (30 s for sos_app; 1 s here)."""
    ids = [_same_birthday(world.a, "Pothineni Sravani Devi") for _ in range(4)]
    real = matching.classify

    def slow(*args: Any, **kwargs: Any) -> Any:
        time.sleep(CLASSIFY_SECONDS)  # stands for the thousands of pairs of a large school
        return real(*args, **kwargs)

    config = load_engine_config().model_copy(update={"keepalive_seconds": 0.1})
    monkeypatch.setattr("app.dq.engine.load_engine_config", lambda: config)
    monkeypatch.setattr("app.dq.checks.classify", slow)

    ctx = DS.ctx(world.a)
    with tenant_session(world.a.tenant_id, ctx.user_id) as db:
        db.execute(
            text("SELECT set_config('idle_in_transaction_session_timeout', :t, true)"),
            {"t": str(IDLE_LIMIT_MS)},
        )
        out = dq.run_checks(db, ctx, student_ids=ids)

    assert out.status == "completed"
    for sid in ids:
        # One finding per other record of the pair (DQ-008 is stored in both directions).
        assert len(DS.findings(admin_engine, sid, "DQ-008")) == len(ids) - 1
