"""Stored bytes count generated files too (FR-PLT-074..079; ADR-0076 amendment of 2026-11-16).

``storage_bytes`` sums, in each school's own ``tenant_session``, the sizes recorded when the
files were written: uploaded document versions, generated documents (certificate, fee receipt
and report card PDFs), export, pre-check and print-job files until their export is purged, and
the full data export archive until it is purged. S3 is never read. The generated part is kept
as ``generated_file_bytes`` and shown, counts only, on the school's Plan and billing page and in
the operator usage view.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.core.config import DeploymentMode, Settings
from app.core.db import platform_session
from app.documents import service as documents
from app.platform import heartbeat_client, meters, usage
from app.platform import repository as repo
from app.platform.schemas import HbUsage

from .conftest import Api, Operator, provision_payload

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


# --- pure ---------------------------------------------------------------------------------------


def test_FR_PLT_075_generated_purposes_match_the_documents_module() -> None:
    """The platform never imports the documents module; the copy of its generated purposes is
    pinned here so a new generated purpose cannot be counted as an upload."""
    assert frozenset(usage.GENERATED_DOCUMENT_PURPOSES) == documents.GENERATED_PURPOSES


def test_FR_PLT_076_stored_bytes_total_and_generated_part() -> None:
    stored = usage.StoredBytes(
        uploaded_documents=1000, generated_documents=200, export_files=30, data_exports=4
    )
    assert (stored.total, stored.generated) == (1234, 234)


def test_FR_PLT_077_breakdown_of_a_usage_row() -> None:
    row = {"storage_bytes": 1234, "generated_file_bytes": 234}
    out = meters.stored_files(row)
    assert out is not None
    assert (out.documents_bytes, out.generated_bytes) == (1000, 234)
    # Unknown breakdown (no row, a day before 0141, an older host): nothing is shown.
    assert meters.stored_files(None) is None
    assert meters.stored_files({"storage_bytes": 5, "generated_file_bytes": None}) is None
    # Never more generated than stored.
    clamped = meters.stored_files({"storage_bytes": 5, "generated_file_bytes": 9})
    assert clamped is not None
    assert (clamped.documents_bytes, clamped.generated_bytes) == (0, 5)


def test_FR_PLT_077_breakdown_carries_byte_counts_only() -> None:
    names = set(meters.StoredFilesBreakdown.model_json_schema()["properties"])
    assert names == {"documents_bytes", "generated_bytes"}


def test_FR_PLT_078_heartbeat_carries_the_breakdown_and_older_hosts_omit_it() -> None:
    base = {
        "date": "2026-11-15",
        "active_users": 1,
        "staff_users": 1,
        "students_active": 1,
        "storage_bytes": 100,
        "documents": 1,
        "ai_queries": 0,
        "ai_input_tokens": 0,
        "ai_output_tokens": 0,
        "ai_cost_usd": "0",
    }
    assert HbUsage.model_validate(base).generated_file_bytes is None
    assert HbUsage.model_validate({**base, "generated_file_bytes": 40}).generated_file_bytes == 40
    with pytest.raises(ValidationError, match="greater_than_equal"):
        HbUsage.model_validate({**base, "generated_file_bytes": -1})


def test_FR_PLT_078_heartbeat_payload_sends_the_generated_part(tmp_path: Path) -> None:
    counts = {
        "usage_date": dt.date(2026, 11, 15),
        "active_users": 1,
        "staff_users": 1,
        "students_active": 1,
        "storage_bytes": 100,
        "generated_file_bytes": 40,
        "documents": 1,
        "ai_queries": 0,
        "ai_answers": 0,
        "ai_input_tokens": 0,
        "ai_output_tokens": 0,
        "ai_cost_usd": Decimal("0"),
    }
    settings = Settings(
        deployment_mode=DeploymentMode.DEDICATED,
        version="2026.11.1",
        control_plane_url="http://testserver",
        deployment_id=str(uuid.uuid4()),
        dedicated_tenant_id=str(uuid.uuid4()),
    )

    def build(c: dict[str, Any]) -> Any:
        return heartbeat_client.build_payload(
            settings, checks={"database": lambda: True}, usage_counts=c, state_dir=tmp_path
        ).usage

    sent = build(counts)
    assert (sent.storage_bytes, sent.generated_file_bytes) == (100, 40)
    assert build({**counts, "generated_file_bytes": None}).generated_file_bytes is None


# --- database -----------------------------------------------------------------------------------


def _school(api: Api, owner: Operator, plan: uuid.UUID) -> uuid.UUID:
    tid = uuid.UUID(
        api.call("POST", "/tenants", owner, json=provision_payload(plan)).json()["tenant_id"]
    )
    api.call("POST", f"/tenants/{tid}/activate", owner)
    return tid


def _document(c: Any, tid: uuid.UUID, user_id: Any, purpose: str, sizes: dict[int, str]) -> None:
    """One document of ``purpose`` with versions ``{size: status}`` (synthetic, admin insert)."""
    doc_type = documents.purpose_rule(purpose).default_doc_type
    doc_id = uuid.uuid4()
    versions = [uuid.uuid4() for _ in sizes]
    c.execute(
        text(
            "INSERT INTO kb.documents (id, tenant_id, purpose, doc_type, title, sensitivity, "
            "status, current_version_id, created_by) VALUES "
            "(:d, :t, :p, :dt, 'Synthetic', 'C1', 'active', :v, :u)"
        ),
        {"d": doc_id, "t": tid, "p": purpose, "dt": doc_type, "v": versions[-1], "u": user_id},
    )
    for n, (vid, (size, status)) in enumerate(zip(versions, sizes.items(), strict=True), 1):
        c.execute(
            text(
                "INSERT INTO kb.document_versions (id, tenant_id, document_id, version_no, "
                "object_key, sha256, mime_type, size_bytes, status, created_by) VALUES "
                "(:v, :t, :d, :n, :k, :h, 'application/pdf', :s, :st, :u)"
            ),
            {
                "v": vid,
                "t": tid,
                "d": doc_id,
                "n": n,
                "k": f"t/{tid}/docs/{doc_id}/v{n}/original.pdf",
                "h": bytes(32),
                "s": size,
                "st": status,
                "u": user_id,
            },
        )


def _export(c: Any, tid: uuid.UUID, member: Any, sizes: dict[str, int], *, purged: bool) -> None:
    """One student-list export with files ``{format: size}``; ``purged``: its files were
    deleted (status ``expired``, ``files_deleted_at`` set)."""
    export_id = uuid.uuid4()
    c.execute(
        text(
            "INSERT INTO ops.exports (id, tenant_id, kind, layout_version, formats, columns, "
            "student_ids, student_count, status, requested_by, requested_by_membership, "
            "started_at, finished_at, expires_at, files_deleted_at) VALUES "
            "(:e, :t, 'student_list', 1, CAST(:f AS text[]), ARRAY['full_name'], "
            "ARRAY[CAST(:s AS uuid)], 1, :st, :u, :m, now() - interval '9 days', "
            "now() - interval '8 days', now() - interval '1 day', :del)"
        ),
        {
            "e": export_id,
            "t": tid,
            "f": list(sizes),
            "s": uuid.uuid4(),
            "st": "expired" if purged else "ready",
            "u": member.user_id,
            "m": member.id,
            "del": dt.datetime.now(dt.UTC) if purged else None,
        },
    )
    for fmt, size in sizes.items():
        c.execute(
            text(
                "INSERT INTO ops.export_files (id, tenant_id, export_id, format, object_key, "
                "content_type, size_bytes, sha256) VALUES "
                "(:i, :t, :e, :f, :k, 'application/octet-stream', :s, :h)"
            ),
            {
                "i": uuid.uuid4(),
                "t": tid,
                "e": export_id,
                "f": fmt,
                "k": f"t/{tid}/exports/{export_id}/students.{fmt}",
                "s": size,
                "h": bytes(32),
            },
        )


def _data_export(c: Any, tid: uuid.UUID, member: Any, size: int, *, purged: bool) -> None:
    export_id = uuid.uuid4()
    c.execute(
        text(
            "INSERT INTO ops.tenant_exports (id, tenant_id, status, requested_by, "
            "requested_by_membership, object_key, size_bytes, sha256, started_at, finished_at, "
            "expires_at, files_deleted_at) VALUES "
            "(:e, :t, :st, :u, :m, :k, :s, :h, now() - interval '2 days', "
            "now() - interval '2 days', now() - interval '1 day', :del)"
        ),
        {
            "e": export_id,
            "t": tid,
            "st": "expired" if purged else "ready",
            "u": member.user_id,
            "m": member.id,
            "k": f"t/{tid}/tenant-export/{export_id}.zip",
            "s": size,
            "h": bytes(32),
            "del": dt.datetime.now(dt.UTC) if purged else None,
        },
    )


def _fill(admin: Engine, tid: uuid.UUID, scale: int) -> None:
    """Synthetic files of every kind for one school, sizes multiplied by ``scale``."""
    with admin.begin() as c:
        member: Any = c.execute(
            text("SELECT id, user_id FROM core.memberships WHERE tenant_id = :t LIMIT 1"),
            {"t": tid},
        ).one()
        # Uploads: 1000 stored, 7 quarantined (discarded, not stored).
        _document(c, tid, member.user_id, "circular", {1000 * scale: "ready", 7: "quarantined"})
        # Generated documents: a certificate (two versions), a receipt, a report card.
        _document(c, tid, member.user_id, "certificate", {100 * scale: "ready", 50: "queued"})
        _document(c, tid, member.user_id, "fee_receipt", {20 * scale: "ready"})
        _document(c, tid, member.user_id, "report_card", {30 * scale: "ready"})
        # Export / print-job files: one ready export (two files), one purged (not counted).
        _export(c, tid, member, {"xlsx": 4 * scale, "pdf": 6 * scale}, purged=False)
        _export(c, tid, member, {"csv": 999_999}, purged=True)
        # The full data export: one kept, one purged (not counted).
        _data_export(c, tid, member, 300 * scale, purged=False)
        _data_export(c, tid, member, 888_888, purged=True)


@pytest.mark.db
def test_FR_PLT_074_stored_bytes_per_kind_and_never_another_schools(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID], admin_engine: Engine
) -> None:
    plan = make_plan()
    first, second = _school(api, owner, plan), _school(api, owner, plan)
    _fill(admin_engine, first, 1)
    _fill(admin_engine, second, 10)

    one = usage.stored_bytes(first)
    assert (one.uploaded_documents, one.generated_documents, one.export_files) == (
        1000,
        100 + 50 + 20 + 30,
        10,
    )
    assert one.data_exports == 300
    assert (one.total, one.generated) == (1510, 510)
    # The other school's files (ten times larger) are never counted in this school's numbers.
    two = usage.stored_bytes(second)
    assert (two.uploaded_documents, two.export_files, two.data_exports) == (10_000, 100, 3000)
    assert two.generated_documents == 1000 + 50 + 200 + 300


@pytest.mark.db
def test_FR_PLT_076_collector_stores_the_total_and_the_generated_part(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID], admin_engine: Engine
) -> None:
    tid = _school(api, owner, make_plan())
    _fill(admin_engine, tid, 1)
    day = dt.datetime.now(dt.UTC).astimezone(IST).date()
    values = usage.collect_tenant(tid, day)
    assert (values["storage_bytes"], values["generated_file_bytes"]) == (1510, 510)
    with platform_session() as s:
        row = repo.latest_usage(s, tid)
    assert row is not None
    assert (row["storage_bytes"], row["generated_file_bytes"]) == (1510, 510)
    shown = usage.school_stored_files(tid, day)
    assert shown is not None
    assert (shown.documents_bytes, shown.generated_bytes) == (1000, 510)
    # The operator usage view carries the generated part.
    rows = usage.usage_for(tid, day, day)
    assert [r.generated_file_bytes for r in rows] == [510]


@pytest.mark.db
def test_FR_PLT_077_school_billing_page_shows_its_own_breakdown(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID], admin_engine: Engine
) -> None:
    from .test_school_side import _live_school, _school_get

    plan = make_plan(limits={"storage_gb": 1})
    tid, subject = _live_school(api, owner, plan, admin_engine)
    other, _ = _live_school(api, owner, make_plan(), admin_engine)
    _fill(admin_engine, uuid.UUID(tid), 1)
    _fill(admin_engine, uuid.UUID(other), 10)
    day = dt.datetime.now(dt.UTC).astimezone(IST).date()
    usage.collect_tenant(uuid.UUID(tid), day)
    usage.collect_tenant(uuid.UUID(other), day)

    res = _school_get(api, subject, "/api/v1/tenant/billing")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["stored_files"] == {"documents_bytes": 1000, "generated_bytes": 510}
    storage = next(u for u in body["usage"] if u["metric"] == "storage_gb")
    assert Decimal(storage["used"]) == Decimal("0.00")


@pytest.mark.db
def test_FR_PLT_078_heartbeat_breakdown_is_stored_and_unknown_for_older_hosts(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    tid = _school(api, owner, make_plan())
    hb = {
        "active_users": 1,
        "staff_users": 1,
        "students_active": 1,
        "storage_bytes": 100,
        "documents": 1,
        "ai_queries": 0,
        "ai_input_tokens": 0,
        "ai_output_tokens": 0,
        "ai_cost_usd": "0",
    }
    today = dt.datetime.now(dt.UTC).astimezone(IST).date()
    with platform_session() as s:
        usage.ingest_heartbeat(
            s,
            tid,
            HbUsage.model_validate({**hb, "date": str(today), "generated_file_bytes": 40}),
        )
        usage.ingest_heartbeat(
            s, tid, HbUsage.model_validate({**hb, "date": str(today - dt.timedelta(days=1))})
        )
    with platform_session() as s:
        rows = {
            r["usage_date"]: r for r in repo.usage_range(s, tid, today - dt.timedelta(1), today)
        }
    assert rows[today]["generated_file_bytes"] == 40
    assert rows[today - dt.timedelta(days=1)]["generated_file_bytes"] is None


@pytest.mark.db
def test_FR_PLT_079_generated_part_never_exceeds_the_total(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    """0141's CHECK: the breakdown is a part of ``storage_bytes``."""
    tid = _school(api, owner, make_plan())
    with pytest.raises(IntegrityError), platform_session() as s:
        repo.upsert_usage(
            s,
            {
                "tenant_id": tid,
                "usage_date": dt.date(2026, 1, 1),
                "source": "shared_collector",
                "active_users": 0,
                "staff_users": 0,
                "students_active": 0,
                "storage_bytes": 10,
                "generated_file_bytes": 11,
                "documents": 0,
            },
        )
