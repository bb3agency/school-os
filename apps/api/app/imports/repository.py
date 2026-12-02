"""Database access for imports. Only ``app.imports.service`` calls this module.

Every function takes a ``core.db.tenant_session()``: RLS limits each statement to that school.
Bound parameters only. Student-record tables belong to ``app.students``: the revert of a batch
(FR-IMP-005) goes through ``students.plan_import_revert`` / ``students.revert_import``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from sqlalchemy import ColumnElement, Text, cast, delete, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY, distinct_on
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.errors import Conflict, DomainError
from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.imports.models import ImportBatch, ImportCellEdit, ImportMappingTemplate, ImportRow

# Its records stand: added, also while an undo runs (it may still be refused; FR-IMP-055).
STANDING_STATUSES = ("committed", "reverting")
LIVE_STATUSES = ("parsing", "validating", "committing", "reverting")


def translate_db_error(exc: DBAPIError) -> DomainError | None:
    orig = exc.orig
    state = getattr(orig, "sqlstate", None)
    constraint = getattr(getattr(orig, "diag", None), "constraint_name", None) or ""
    if state == "23505" and constraint == "import_batches_one_live_per_document":
        return Conflict("This file is already being imported.", code="import_exists")
    if state == "23505" and constraint == "import_mapping_templates_name_key":
        return Conflict("A template with this name exists. Choose another name.", code="duplicate")
    if state == "23503":
        return Conflict(
            "Records from this import were changed or are used elsewhere, so it cannot be "
            "reverted. Correct the records instead.",
            code="import_has_dependents",
        )
    return None


def current_tenant_id(session: Session) -> uuid.UUID:
    value: object = session.execute(text("SELECT core.current_tenant()")).scalar_one()
    if value is None:
        raise RuntimeError("tenant context is not set; use core.db.tenant_session()")
    return uuid.UUID(str(value))


def now(session: Session) -> dt.datetime:
    value: dt.datetime = session.execute(select(func.now())).scalar_one()
    return value


# --- batches ------------------------------------------------------------------------------------


def insert_batch(session: Session, **values: Any) -> ImportBatch:
    return session.execute(insert(ImportBatch).values(**values).returning(ImportBatch)).scalar_one()


def get_batch(session: Session, batch_id: uuid.UUID, *, lock: bool = False) -> ImportBatch | None:
    stmt = select(ImportBatch).where(ImportBatch.id == batch_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.execute(stmt).scalar_one_or_none()


def batch_id_taken(session: Session, batch_id: uuid.UUID) -> bool:
    return (
        session.execute(select(ImportBatch.id).where(ImportBatch.id == batch_id)).first()
        is not None
    )


def list_batches(
    session: Session,
    *,
    limit: int,
    before_id: uuid.UUID | None,
    created_by: uuid.UUID | None,
    status: str | None,
) -> list[ImportBatch]:
    stmt = select(ImportBatch).order_by(ImportBatch.id.desc()).limit(limit)
    if before_id is not None:
        stmt = stmt.where(ImportBatch.id < before_id)
    if created_by is not None:
        stmt = stmt.where(ImportBatch.created_by == created_by)
    if status is not None:
        stmt = stmt.where(ImportBatch.status == status)
    return list(session.execute(stmt).scalars())


def update_batch(
    session: Session,
    batch_id: uuid.UUID,
    *,
    expected_version: int | None = None,
    **values: Any,
) -> ImportBatch | None:
    """Update and bump the version (ETag); ``None`` when ``expected_version`` does not match."""
    stmt = update(ImportBatch).where(ImportBatch.id == batch_id)
    if expected_version is not None:
        stmt = stmt.where(ImportBatch.version == expected_version)
    return session.scalars(
        stmt.values(version=ImportBatch.version + 1, **values).returning(ImportBatch),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one_or_none()


def batches_for_document(session: Session, document_id: uuid.UUID) -> list[ImportBatch]:
    return list(
        session.execute(select(ImportBatch).where(ImportBatch.document_id == document_id)).scalars()
    )


def batches_due_for_file_deletion(session: Session, cutoff: dt.datetime) -> list[ImportBatch]:
    """Batches whose raw file has been kept long enough (FR-IMP-007): committed (or reverted)
    batches ``retention`` days after commit; never-committed batches that long after upload."""
    return list(
        session.execute(
            select(ImportBatch)
            .where(
                ImportBatch.document_id.is_not(None),
                ImportBatch.status.not_in(LIVE_STATUSES),
                func.coalesce(ImportBatch.committed_at, ImportBatch.created_at) <= cutoff,
            )
            .order_by(ImportBatch.id)
            .limit(500)
        ).scalars()
    )


def mark_raw_file_deleted(
    session: Session, batch_ids: Sequence[uuid.UUID], at: dt.datetime
) -> None:
    session.execute(
        update(ImportBatch)
        .where(ImportBatch.id.in_(batch_ids))
        .values(raw_file_deleted_at=at, version=ImportBatch.version + 1)
        .execution_options(synchronize_session=False)
    )


# --- rows ---------------------------------------------------------------------------------------


def replace_rows(
    session: Session, tenant_id: uuid.UUID, batch_id: uuid.UUID, rows: Sequence[Mapping[str, Any]]
) -> None:
    session.execute(delete(ImportRow).where(ImportRow.batch_id == batch_id))
    if rows:
        session.execute(
            insert(ImportRow),
            [{"tenant_id": tenant_id, "batch_id": batch_id, **row} for row in rows],
        )


def list_rows(
    session: Session,
    batch_id: uuid.UUID,
    *,
    status: str | None,
    with_warnings: bool,
    after_row_no: int | None,
    limit: int,
) -> list[ImportRow]:
    stmt = (
        select(ImportRow)
        .where(ImportRow.batch_id == batch_id)
        .order_by(ImportRow.row_no)
        .limit(limit)
    )
    if status is not None:
        stmt = stmt.where(ImportRow.status == status)
    if with_warnings:
        stmt = stmt.where(func.jsonb_array_length(ImportRow.warnings) > 0)
    if after_row_no is not None:
        stmt = stmt.where(ImportRow.row_no > after_row_no)
    return list(session.execute(stmt).scalars())


def committed_rows(session: Session, batch_id: uuid.UUID) -> list[ImportRow]:
    return list(
        session.execute(
            select(ImportRow)
            .where(ImportRow.batch_id == batch_id, ImportRow.status == "committed")
            .order_by(ImportRow.row_no)
        ).scalars()
    )


def later_live_rows(
    session: Session, batch: ImportBatch, student_ids: Collection[uuid.UUID]
) -> list[ImportRow]:
    """Committed rows about ``student_ids`` of other imports from the same source that were
    added after ``batch`` and are not reverted (YS-02)."""
    if not student_ids or batch.committed_at is None:
        return []
    stmt = (
        select(ImportRow)
        .join(
            ImportBatch,
            (ImportBatch.tenant_id == ImportRow.tenant_id) & (ImportBatch.id == ImportRow.batch_id),
        )
        .where(
            ImportBatch.status.in_(STANDING_STATUSES),
            ImportBatch.source == batch.source,
            ImportBatch.id != batch.id,
            ImportBatch.committed_at > batch.committed_at,
            ImportRow.status == "committed",
            ImportRow.student_id.in_(list(student_ids)),
        )
    )
    return list(session.execute(stmt).scalars())


def later_rows_naming_guardians(
    session: Session, batch: ImportBatch, guardian_ids: Collection[uuid.UUID]
) -> list[ImportRow]:
    """Rows of later imports that still stand and name one of these parents (added, linked or
    found on record; FR-IMP-051)."""
    if not guardian_ids or batch.committed_at is None:
        return []
    named = func.jsonb_path_query_array(ImportRow.parsed, text("'$.parents[*].guardian_id'"))
    stmt = (
        select(ImportRow)
        .join(
            ImportBatch,
            (ImportBatch.tenant_id == ImportRow.tenant_id) & (ImportBatch.id == ImportRow.batch_id),
        )
        .where(
            ImportBatch.status.in_(STANDING_STATUSES),
            ImportBatch.id != batch.id,
            ImportBatch.committed_at > batch.committed_at,
            ImportRow.status == "committed",
            named.op("?|")(cast([str(g) for g in guardian_ids], ARRAY(Text))),
        )
    )
    return list(session.execute(stmt).scalars())


def batches_for_guardian(
    session: Session, guardian_id: uuid.UUID, *, limit: int
) -> tuple[list[tuple[ImportBatch, int]], int]:
    """The committed or undone batches that added, linked or found this parent (FR-IMP-053)."""
    names = ImportRow.parsed.contains({"parents": [{"guardian_id": str(guardian_id)}]})
    return _batches_where(session, names, limit)


def rows_by_no(session: Session, batch_id: uuid.UUID, row_nos: Sequence[int]) -> list[ImportRow]:
    if not row_nos:
        return []
    return list(
        session.execute(
            select(ImportRow)
            .where(ImportRow.batch_id == batch_id, ImportRow.row_no.in_(list(row_nos)))
            .order_by(ImportRow.row_no)
        ).scalars()
    )


def all_rows(session: Session, batch_id: uuid.UUID) -> list[ImportRow]:
    return list(
        session.execute(
            select(ImportRow).where(ImportRow.batch_id == batch_id).order_by(ImportRow.row_no)
        ).scalars()
    )


def update_row(session: Session, batch_id: uuid.UUID, row_no: int, **values: Any) -> None:
    """Replace one staged row's validation result (FR-IMP-008: an edit re-checks rows)."""
    session.execute(
        update(ImportRow)
        .where(ImportRow.batch_id == batch_id, ImportRow.row_no == row_no)
        .values(**values)
        .execution_options(synchronize_session=False)
    )


def mark_rows_reverted(session: Session, batch_id: uuid.UUID) -> None:
    session.execute(
        update(ImportRow)
        .where(ImportRow.batch_id == batch_id, ImportRow.status == "committed")
        .values(status="reverted")
        .execution_options(synchronize_session=False)
    )


def batches_for_student(
    session: Session, student_id: uuid.UUID, *, limit: int
) -> tuple[list[tuple[ImportBatch, int]], int]:
    """The batches whose rows name ``student_id`` (newest first, at most ``limit``) with the
    number of such rows in each, and the total number of such batches (FR-DPDP-009)."""
    return _batches_where(session, ImportRow.student_id == student_id, limit)


def _batches_where(
    session: Session, names: ColumnElement[bool], limit: int
) -> tuple[list[tuple[ImportBatch, int]], int]:
    per_batch = (
        select(ImportRow.batch_id, func.count().label("n"))
        .where(names)
        .group_by(ImportRow.batch_id)
        .subquery()
    )
    total = int(session.execute(select(func.count()).select_from(per_batch)).scalar_one())
    result = session.execute(
        select(ImportBatch, per_batch.c.n)
        .join(per_batch, per_batch.c.batch_id == ImportBatch.id)
        .order_by(ImportBatch.created_at.desc(), ImportBatch.id.desc())
        .limit(limit)
    )
    return [(b, int(n)) for b, n in result], total


# --- staged cell edits (FR-IMP-008) ---------------------------------------------------------------


def insert_cell_edits(session: Session, rows: Sequence[Mapping[str, Any]]) -> None:
    if rows:
        session.execute(insert(ImportCellEdit), list(rows))


def current_cell_edits(session: Session, batch_id: uuid.UUID) -> list[ImportCellEdit]:
    """The newest edit of every edited cell of a batch (the values that replace the file's)."""
    stmt = (
        select(ImportCellEdit)
        .where(ImportCellEdit.batch_id == batch_id)
        .ext(distinct_on(ImportCellEdit.row_no, ImportCellEdit.column_index))
        .order_by(
            ImportCellEdit.row_no,
            ImportCellEdit.column_index,
            ImportCellEdit.batch_version.desc(),
        )
    )
    return list(session.execute(stmt).scalars())


def stale_cell_edits(session: Session, key_version: int, limit: int) -> list[ImportCellEdit]:
    """Edits with ciphertext under another key version (DEK rotation, SEC-012), locked."""
    stmt = (
        select(ImportCellEdit)
        .where(
            ImportCellEdit.key_version.is_not(None),
            ImportCellEdit.key_version != key_version,
        )
        .order_by(ImportCellEdit.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(session.execute(stmt).scalars())


def set_cell_edit_ciphertext(
    session: Session, edit_id: uuid.UUID, *, old: bytes | None, new: bytes | None, key_version: int
) -> None:
    session.execute(
        update(ImportCellEdit)
        .where(ImportCellEdit.id == edit_id)
        .values(old_value_ciphertext=old, new_value_ciphertext=new, key_version=key_version)
        .execution_options(synchronize_session=False)
    )


def erase_cell_edit_values(session: Session, batch_ids: Sequence[uuid.UUID]) -> int:
    """Drop the values of the batches' edits (retention, FR-IMP-007): the ciphertext columns
    become NULL; who edited which cell and when stays. Returns the rows changed."""
    if not batch_ids:
        return 0
    result = session.execute(
        update(ImportCellEdit)
        .where(
            ImportCellEdit.batch_id.in_(list(batch_ids)),
            ImportCellEdit.key_version.is_not(None),
        )
        .values(old_value_ciphertext=None, new_value_ciphertext=None, key_version=None)
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)


# --- templates ------------------------------------------------------------------------------------


def insert_template(session: Session, **values: Any) -> ImportMappingTemplate:
    return session.execute(
        insert(ImportMappingTemplate).values(**values).returning(ImportMappingTemplate)
    ).scalar_one()


def list_templates(session: Session) -> list[ImportMappingTemplate]:
    return list(
        session.execute(
            select(ImportMappingTemplate).order_by(ImportMappingTemplate.name).limit(200)
        ).scalars()
    )


def find_template(session: Session, signature: str, source: str) -> ImportMappingTemplate | None:
    """The school's template for this header layout: same source first, most recently used."""
    return session.execute(
        select(ImportMappingTemplate)
        .where(ImportMappingTemplate.header_signature == signature)
        .order_by(
            (ImportMappingTemplate.source == source).desc(),
            ImportMappingTemplate.last_used_at.desc().nulls_last(),
            ImportMappingTemplate.id.desc(),
        )
        .limit(1)
    ).scalar_one_or_none()


def touch_template(session: Session, template_id: uuid.UUID) -> None:
    session.execute(
        update(ImportMappingTemplate)
        .where(ImportMappingTemplate.id == template_id)
        .values(last_used_at=func.now())
        .execution_options(synchronize_session=False)
    )


def export_record_tables(session: Session) -> list[RecordTable]:
    """Import batches and mapping templates of the current school (metadata only; the values
    a batch recorded are in the student values, FR-ADM-001)."""
    return [
        dump_table(
            session, ImportBatch.__table__, name="import_batches", order_by=("created_at", "id")
        ),
        dump_table(
            session,
            ImportMappingTemplate.__table__,
            name="import_mapping_templates",
            order_by=("created_at", "id"),
        ),
    ]
