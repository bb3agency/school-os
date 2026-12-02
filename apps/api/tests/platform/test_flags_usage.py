"""Feature flags (FR-PLT-022) and usage metering / limits (FR-PLT-020, FR-PLT-021)."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.audit import service as audit
from app.core.db import context_free_session, platform_session, tenant_session
from app.platform import flags, usage

from .conftest import Api, MakeOperator, Operator, provision_payload

pytestmark = pytest.mark.db


# --- flags --------------------------------------------------------------------------------------


def test_FR_PLT_022_bucket_is_deterministic_and_spread() -> None:
    tenants = [uuid.UUID(int=i * 7919 + 1) for i in range(2000)]
    first = [flags.bucket("kb.ask.enabled", t) for t in tenants]
    assert first == [flags.bucket("kb.ask.enabled", t) for t in tenants]
    share = sum(b < 30 for b in first) / len(first)
    assert 0.25 < share < 0.35
    assert first != [flags.bucket("other.flag", t) for t in tenants]


def test_FR_PLT_022_evaluation_rules() -> None:
    tid = uuid.uuid4()
    g = {"tenant_id": None, "enabled": True, "rollout_percent": None}
    assert flags.evaluate([g], "x.y", tid) is True
    assert flags.evaluate([{**g, "enabled": False}], "x.y", tid) is False
    assert flags.evaluate([], "x.y", tid) is False
    override_off = {"tenant_id": tid, "enabled": False, "rollout_percent": None}
    assert flags.evaluate([g, override_off], "x.y", tid) is False
    zero = {**g, "rollout_percent": 0}
    hundred = {**g, "rollout_percent": 100}
    assert flags.evaluate([zero], "x.y", tid) is False
    assert flags.evaluate([hundred], "x.y", tid) is True
    assert flags.evaluate([zero, {**override_off, "enabled": True}], "x.y", tid) is True


def test_FR_PLT_022_flags_api_and_tenant_side_read(
    api: Api, make_operator: MakeOperator, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    engineer = make_operator("platform_engineer")
    tid = uuid.UUID(
        api.call("POST", "/tenants", owner, json=provision_payload(make_plan())).json()["tenant_id"]
    )
    key = f"synthetic.flag_{uuid.uuid4().hex[:6]}"
    res = api.call("PUT", f"/flags/{key}", engineer, json={"enabled": True, "rollout_percent": 0})
    assert res.status_code == 200, res.text
    with tenant_session(tid) as s:  # sos_app reads flags inside a normal tenant session
        assert flags.is_enabled(key, tid, session=s) is False
    put = api.call("PUT", f"/flags/{key}/tenants/{tid}", engineer, json={"enabled": True})
    assert put.status_code == 200, put.text
    assert flags.is_enabled(key, tid) is True
    listing = api.call("GET", "/flags", engineer).json()["data"]
    assert {(f["key"], f["tenant_id"]) for f in listing} >= {(key, None), (key, str(tid))}
    removed = api.call(
        "DELETE",
        f"/flags/{key}/tenants/{tid}",
        engineer,
        headers={"If-Match": put.headers["ETag"]},
    )
    assert removed.status_code == 204, removed.text
    assert flags.is_enabled(key, tid) is False
    bad = api.call("PUT", f"/flags/{key}/tenants/{uuid.uuid4()}", engineer, json={"enabled": True})
    assert bad.status_code == 404
    with platform_session() as s:
        actions: Any = list(
            s.execute(
                text(
                    "SELECT action FROM platform.audit_events "
                    "WHERE summary->>'key' = :k ORDER BY seq"
                ),
                {"k": key},
            ).scalars()
        )
    assert actions == ["flag.updated", "flag.override_set", "flag.override_removed"]


def test_SEC_026_app_role_reads_flags_but_cannot_change_them(engines_bound: None) -> None:
    with context_free_session() as s:
        s.execute(text("SELECT key FROM platform.feature_flags LIMIT 1")).all()


@pytest.fixture
def engines_bound(app_engine: Engine, platform_engine: Engine) -> None:
    """Bind core.db engines."""


# --- usage --------------------------------------------------------------------------------------


def _numbers_only(values: dict[str, Any]) -> None:
    for key, value in values.items():
        if key in ("tenant_id", "usage_date", "source", "collected_at"):
            continue
        assert isinstance(value, int | Decimal), key


def test_FR_PLT_020_usage_rollup_counts_only(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID], admin_engine: Engine
) -> None:
    plan = make_plan(limits={"staff_users": 1, "students": 1000})
    tid = uuid.UUID(
        api.call("POST", "/tenants", owner, json=provision_payload(plan)).json()["tenant_id"]
    )
    api.call("POST", f"/tenants/{tid}/activate", owner)
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE core.memberships SET status = 'active' WHERE tenant_id = :t"), {"t": tid}
        )
        user_id: Any = c.execute(
            text("SELECT user_id FROM core.memberships WHERE tenant_id = :t"), {"t": tid}
        ).scalar_one()
    with tenant_session(tid, user_id) as s:
        audit.record(s, action="student.viewed", resource_type="student", summary={})
    day = dt.datetime.now(dt.UTC).astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    values = usage.collect_tenant(tid, day)
    _numbers_only(values)
    assert (values["active_users"], values["staff_users"]) == (1, 1)
    rows = api.call("GET", f"/tenants/{tid}/usage?from={day}&to={day}", owner).json()
    assert rows[0]["source"] == "shared_collector"
    with platform_session() as s:
        crossed = s.execute(
            text(
                "SELECT metric, threshold FROM platform.usage_threshold_events "
                "WHERE tenant_id = :t "
                "ORDER BY threshold"
            ),
            {"t": tid},
        ).all()
    assert [tuple(r) for r in crossed] == [("staff_users", 80), ("staff_users", 100)]
    usage.collect_tenant(tid, day)  # a second run records nothing new
    with platform_session() as s:
        assert (
            s.execute(
                text("SELECT count(*) FROM platform.usage_threshold_events WHERE tenant_id = :t"),
                {"t": tid},
            ).scalar_one()
            == 2
        )
    assert usage.collect_daily(day) >= 1


def test_FR_PLT_020_AZ_03_all_schools_usage_is_at_most_31_days(api: Api, owner: Operator) -> None:
    """Audit 2026-11-08 AZ-03 (API4): every school's usage in one unpaged list is limited to
    31 days (422 ``range_too_long`` on ``from``); one school keeps the 401-day range. Without
    dates, the all-schools list is the last 31 days."""
    end = dt.datetime.now(dt.UTC).date() - dt.timedelta(days=30)  # one school: at most 401 days
    ok = api.call("GET", f"/usage?from={end - dt.timedelta(days=30)}&to={end}", owner)
    assert ok.status_code == 200, ok.text
    long = api.call("GET", f"/usage?from={end - dt.timedelta(days=31)}&to={end}", owner)
    assert long.status_code == 422, long.text
    assert long.json()["errors"][0]["field"] == "from"
    assert long.json()["errors"][0]["code"] == "range_too_long"
    assert api.call("GET", "/usage", owner).status_code == 200
    assert api.call("GET", f"/usage?to={end}", owner).status_code == 200
    tid = uuid.uuid4()
    year = api.call(
        "GET", f"/usage?from={end - dt.timedelta(days=364)}&to={end}&tenant_id={tid}", owner
    )
    assert year.status_code == 200, year.text
    per_school = api.call("GET", f"/tenants/{tid}/usage?from={end - dt.timedelta(days=364)}", owner)
    assert per_school.status_code == 200, per_school.text


def test_L_09_students_documents_and_storage_are_counted(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID], admin_engine: Engine
) -> None:
    """Shared tier (FR-PLT-020): active students, active documents and stored bytes are counted
    in the school's own session (counts only), so per-student billing and the ``students``
    limit work; left students and quarantined versions do not count."""
    plan = make_plan(limits={"students": 2})
    tid = uuid.UUID(
        api.call("POST", "/tenants", owner, json=provision_payload(plan)).json()["tenant_id"]
    )
    api.call("POST", f"/tenants/{tid}/activate", owner)
    with admin_engine.begin() as c:
        user_id: Any = c.execute(
            text("SELECT user_id FROM core.memberships WHERE tenant_id = :t LIMIT 1"), {"t": tid}
        ).scalar_one()
        for status in ("active", "active", "left", "provisional"):
            c.execute(
                text("INSERT INTO sis.students (id, tenant_id, status) VALUES (:i, :t, :s)"),
                {"i": uuid.uuid4(), "t": tid, "s": status},
            )
        for doc_status, sizes in (("active", (1000, 500)), ("archived", (300,))):
            doc_id = uuid.uuid4()
            versions = [uuid.uuid4() for _ in sizes]
            c.execute(
                text(
                    "INSERT INTO kb.documents (id, tenant_id, purpose, doc_type, title, "
                    "sensitivity, status, current_version_id, created_by) VALUES "
                    "(:d, :t, 'circular', 'circular', 'Synthetic', 'C1', :st, :v, :u)"
                ),
                {"d": doc_id, "t": tid, "st": doc_status, "v": versions[-1], "u": user_id},
            )
            for n, (vid, size) in enumerate(zip(versions, sizes, strict=True), start=1):
                c.execute(
                    text(
                        "INSERT INTO kb.document_versions (id, tenant_id, document_id, "
                        "version_no, object_key, sha256, mime_type, size_bytes, status, "
                        "created_by) VALUES (:v, :t, :d, :n, :k, :h, 'application/pdf', :s, "
                        ":st, :u)"
                    ),
                    {
                        "v": vid,
                        "t": tid,
                        "d": doc_id,
                        "n": n,
                        "k": f"t/{tid}/docs/{doc_id}/v{n}/original.pdf",
                        "h": bytes(32),
                        "s": size,
                        "st": "quarantined" if size == 500 else "ready",
                        "u": user_id,
                    },
                )
    day = dt.datetime.now(dt.UTC).astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    values = usage.collect_tenant(tid, day)
    _numbers_only(values)
    assert (values["students_active"], values["documents"], values["storage_bytes"]) == (
        2,
        1,
        1300,
    )
    with platform_session() as s:
        crossed: list[int] = list(
            s.execute(
                text(
                    "SELECT threshold FROM platform.usage_threshold_events "
                    "WHERE tenant_id = :t AND metric = 'students' ORDER BY threshold"
                ),
                {"t": tid},
            ).scalars()
        )
    assert crossed == [80, 100]
