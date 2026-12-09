"""A platform job that stops never stays "running" (FR-QA5-138; FR-PLT-118).

The job page polls a running job and says "This job is still running"; a check of the platform
audit chain that ended with an error left its row ``running`` for ever, so the page said so for
ever. Control-plane data only.
"""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text
from tests.platform.conftest import MakeOperator

from app.audit import service as audit
from app.platform import audit_view


def test_FR_QA5_138_a_chain_check_that_fails_is_recorded_as_failed(
    make_operator: MakeOperator, platform_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    viewer = make_operator("platform_viewer")

    def broken(*_: object, **__: object) -> object:
        raise RuntimeError("synthetic: the database went away")

    monkeypatch.setattr(audit, "verify_platform_chain", broken)
    with pytest.raises(RuntimeError):
        audit_view.verify(viewer.actor)
    with platform_engine.connect() as c:
        job = (
            c.execute(
                text(
                    "SELECT status, error, finished_at FROM platform.job_runs "
                    "WHERE created_by = :o AND task_name = 'platform.audit_verify'"
                ),
                {"o": viewer.id},
            )
            .mappings()
            .one()
        )
    assert job["status"] == "failed"
    assert job["finished_at"] is not None
    assert job["error"]
    assert "database" not in job["error"]  # no internal detail on the operator's page
