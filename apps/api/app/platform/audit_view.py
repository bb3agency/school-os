"""Platform audit log viewer and chain verification (FR-PLT-029; docs/16 §5.17)."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import uuid
from collections.abc import Iterator
from typing import Any, Final

from sqlalchemy import func, select

from app.audit import export as audit_export
from app.audit import service as audit
from app.core.db import platform_session
from app.core.errors import NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.spreadsheet import safe_cell
from app.platform import models as m
from app.platform import repository as repo
from app.platform.common import Actor, audit_platform, clamp_limit, now
from app.platform.schemas import AuditVerifyOut, JobOut, PlatformAuditEventOut

log = get_logger(__name__)

# Shown on the job page (``JobOut.error``): what happened and what to do, no internal detail.
JOB_STOPPED: Final = "The check stopped with an error before it finished. Start it again."

CSV_COLUMNS = (
    "seq",
    "occurred_at",
    "actor_type",
    "actor_id",
    "action",
    "resource_type",
    "resource_id",
    "subject_tenant_id",
    "summary",
)

# D56: the reopen-told record keeps the channel, never free text. Rows written before D56 hold a
# ``note``; the chain keeps them as written (append-only), but the viewer and the CSV show the
# channel only (null for those rows).
_REOPEN_TOLD: Final = "incident.school_reopen_told"


def _shown(row: dict[str, Any]) -> dict[str, Any]:
    if row["action"] != _REOPEN_TOLD:
        return row
    summary = {k: v for k, v in (row["summary"] or {}).items() if k != "note"}
    summary["channel"] = summary.get("channel")
    return row | {"summary": summary}


def _filtered(
    *,
    actor_id: uuid.UUID | None,
    action: str | None,
    tenant_id: uuid.UUID | None,
    start: dt.datetime | None,
    end: dt.datetime | None,
) -> Any:
    t = m.audit_events
    stmt = select(t)
    if actor_id:
        stmt = stmt.where(t.c.actor_id == actor_id)
    if action:
        stmt = stmt.where(t.c.action == action)
    if tenant_id:
        stmt = stmt.where(t.c.subject_tenant_id == tenant_id)
    if start:
        stmt = stmt.where(t.c.occurred_at >= start)
    if end:
        stmt = stmt.where(t.c.occurred_at < end)
    return stmt


def list_events(
    *,
    actor_id: uuid.UUID | None = None,
    action: str | None = None,
    tenant_id: uuid.UUID | None = None,
    start: dt.datetime | None = None,
    end: dt.datetime | None = None,
    limit: int = 50,
    cursor: int | None = None,
) -> tuple[list[PlatformAuditEventOut], str | None]:
    limit = clamp_limit(limit)
    t = m.audit_events
    stmt = _filtered(actor_id=actor_id, action=action, tenant_id=tenant_id, start=start, end=end)
    if cursor is not None:
        stmt = stmt.where(t.c.seq < cursor)
    with platform_session() as s:
        rows = list(s.execute(stmt.order_by(t.c.seq.desc()).limit(limit + 1)).mappings())
    items = [PlatformAuditEventOut.model_validate(_shown(dict(r))) for r in rows[:limit]]
    return items, (str(rows[limit - 1]["seq"]) if len(rows) > limit else None)


def to_csv(events: list[PlatformAuditEventOut]) -> str:
    return _csv_rows(events, header=True)


def _csv_rows(events: list[PlatformAuditEventOut], *, header: bool) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    if header:
        writer.writerow(CSV_COLUMNS)
    for e in events:
        row = e.model_dump(mode="json")
        row["summary"] = json.dumps(row["summary"], sort_keys=True)
        # Every cell through safe_cell: formulas neutralised, also behind leading whitespace or
        # a full-width sign (SEC-017, CSV injection).
        writer.writerow([safe_cell(row[c]) for c in CSV_COLUMNS])
    return buf.getvalue()


def _too_many(maximum: int) -> ValidationFailed:
    return ValidationFailed(
        [
            {
                "field": "from",
                "code": "too_many_events",
                "message_key": "errors.audit.too_many_events",
            }
        ],
        detail=f"More than {maximum} events match. Choose a shorter date range and try again.",
    )


def export_csv(
    actor: Actor,
    *,
    actor_id: uuid.UUID | None = None,
    action: str | None = None,
    tenant_id: uuid.UUID | None = None,
    start: dt.datetime | None = None,
    end: dt.datetime | None = None,
) -> tuple[Iterator[str], int]:
    """Every event matching the filters as CSV, newest first (FR-PLT-029; D98).

    The viewer's ``limit`` and ``cursor`` do not apply: the file holds the whole selection, as
    the school export does (FR-AUD-005). The selection is bounded by the newest ``seq`` when the
    export starts (a fixed snapshot of an append-only chain) and refused above the school
    export's ``max_rows`` (``app/audit/export.yaml``) with 422 ``too_many_events``, never cut
    short. The export is recorded on the chain (``audit.exported``, filters and count) before
    the first byte is sent (invariant 7); the file never contains its own event."""
    lim = audit_export.limits()
    t = m.audit_events
    base = _filtered(actor_id=actor_id, action=action, tenant_id=tenant_id, start=start, end=end)
    with platform_session() as s:
        up_to = int(s.execute(select(func.max(t.c.seq))).scalar_one_or_none() or 0)
        bounded = base.where(t.c.seq <= up_to)
        rows = int(
            s.execute(
                select(func.count()).select_from(bounded.limit(lim.max_rows + 1).subquery())
            ).scalar_one()
        )
        if rows > lim.max_rows:
            raise _too_many(lim.max_rows)
        audit_platform(
            s,
            actor,
            "audit.exported",
            "audit_chain",
            None,
            {
                "rows": rows,
                "actor": str(actor_id) if actor_id else None,
                "action": action,
                "from": start.isoformat() if start else None,
                "to": end.isoformat() if end else None,
            },
            tenant_id=tenant_id,
        )

    def stream() -> Iterator[str]:
        yield _csv_rows([], header=True)
        cursor = up_to + 1
        while True:
            with platform_session() as s:
                batch = list(
                    s.execute(
                        bounded.where(t.c.seq < cursor)
                        .order_by(t.c.seq.desc())
                        .limit(lim.page_size)
                    ).mappings()
                )
            if not batch:
                return
            events = [PlatformAuditEventOut.model_validate(_shown(dict(r))) for r in batch]
            yield _csv_rows(events, header=False)
            cursor = int(batch[-1]["seq"])

    return stream(), rows


def verify(actor: Actor) -> AuditVerifyOut:
    """Verify the platform chain now; the result is kept as a platform job."""
    with platform_session() as s:
        job, _ = repo.start_job(
            s,
            task_name="platform.audit_verify",
            idempotency_key=f"audit.verify:{uuid.uuid4()}",
            created_by=actor.operator_id,
        )
    try:
        with platform_session() as s:
            result = audit.verify_platform_chain(s)
    except Exception as exc:
        # The job page says "still running" while the row says so (FR-QA5-138): end it.
        log.error("platform.audit_verify.failed", error_type=type(exc).__name__)
        with platform_session() as s:
            repo.update_row(
                s,
                m.job_runs,
                job["id"],
                {"status": "failed", "finished_at": now(), "error": JOB_STOPPED},
                bump_version=False,
            )
        raise
    with platform_session() as s:
        repo.update_row(
            s,
            m.job_runs,
            job["id"],
            {
                "status": "succeeded",
                "finished_at": now(),
                "progress": {
                    "ok": result.ok,
                    "checked": result.checked,
                    "first_bad_seq": result.first_bad_seq,
                    "reason": result.reason,
                },
            },
            bump_version=False,
        )
        audit_platform(
            s,
            actor,
            "audit.verify_run",
            "job",
            job["id"],
            {"ok": result.ok, "checked": result.checked},
        )
    return AuditVerifyOut(
        job_id=job["id"],
        ok=result.ok,
        checked=result.checked,
        first_bad_seq=result.first_bad_seq,
        reason=result.reason,
    )


def get_job(job_id: uuid.UUID, *, operator_id: uuid.UUID, can_read_all: bool) -> JobOut:
    with platform_session() as s:
        row = repo.get(s, m.job_runs, job_id)
    if row is None or not (can_read_all or row["created_by"] == operator_id):
        raise NotFound("Job not found")
    return JobOut.model_validate(dict(row))
