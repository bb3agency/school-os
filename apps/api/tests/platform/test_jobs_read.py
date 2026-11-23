"""One platform job, as the operator console's job page reads it (FR-PLT-118; docs/16 §8.1
``GET /platform/jobs/{job_id}``): visible to the operator who started it and to holders of
``platform.audit.read``; anyone else, and an unknown id, get 404. Control-plane data only
(task names, counts and times)."""

from __future__ import annotations

import random
import uuid

from tests.platform.conftest import Api, MakeOperator


def test_FR_PLT_118_job_is_read_by_its_creator_and_audit_readers_only(
    api: Api, make_operator: MakeOperator
) -> None:
    creator = make_operator("billing_admin")
    # Idempotent per month across the session: a month no other test runs.
    month = f"{random.randint(2400, 9999)}-0{random.randint(1, 9)}"
    run = api.call("POST", "/invoice-runs", creator, json={"month": month})
    assert run.status_code == 202, run.text
    job_id = run.json()["id"]
    assert run.headers["Location"] == f"/api/v1/platform/jobs/{job_id}"

    own = api.call("GET", f"/jobs/{job_id}", creator)
    assert own.status_code == 200, own.text
    body = own.json()
    assert body["task_name"] == "billing.generate_invoices"
    assert body["status"] in {"running", "succeeded", "failed"}
    assert set(body) == {
        "id",
        "task_name",
        "idempotency_key",
        "status",
        "progress",
        "error",
        "started_at",
        "finished_at",
    }

    # Another billing operator (no platform.audit.read) does not learn the job exists.
    assert api.call("GET", f"/jobs/{job_id}", make_operator("billing_admin")).status_code == 404
    # platform.audit.read sees every job.
    assert api.call("GET", f"/jobs/{job_id}", make_operator("platform_viewer")).status_code == 200
    # An unknown id is 404 for everyone.
    assert api.call("GET", f"/jobs/{uuid.uuid4()}", creator).status_code == 404
    # No operator token: 401.
    assert api.call("GET", f"/jobs/{job_id}", None).status_code == 401
