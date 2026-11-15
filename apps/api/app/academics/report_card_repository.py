"""Database access for assessment schemes, derived subject results and report cards
(0114_report_cards; FT-03, FT-04).

Callers inside ``app.academics`` only. Every function runs in a ``core.db.tenant_session``: RLS
limits each statement to that school and ``tenant_id`` is taken from the session's context.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping, Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.academics.models import (
    ClassScheme,
    Exam,
    ExamMark,
    ReportCard,
    ReportCardBatch,
    ReportCardRemark,
    ReportCardSettings,
    SubjectResult,
)
from app.academics.repository import current_tenant_id
from app.core.ids import new_id
from app.core.record_tables import dump_table
from app.core.records import RecordTable

_NOW = dt.datetime.now

# --- class schemes --------------------------------------------------------------------------------


def class_schemes(session: Session, academic_year_id: uuid.UUID) -> list[ClassScheme]:
    return list(
        session.scalars(
            select(ClassScheme)
            .where(ClassScheme.academic_year_id == academic_year_id)
            .order_by(ClassScheme.class_id)
        )
    )


def class_scheme(
    session: Session, academic_year_id: uuid.UUID, class_id: uuid.UUID, *, lock: bool = False
) -> ClassScheme | None:
    stmt = select(ClassScheme).where(
        ClassScheme.academic_year_id == academic_year_id, ClassScheme.class_id == class_id
    )
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def insert_class_scheme(session: Session, values: Mapping[str, Any]) -> ClassScheme:
    row = ClassScheme(tenant_id=current_tenant_id(session), id=new_id(), **values)
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


def update_class_scheme(
    session: Session, row_id: uuid.UUID, values: Mapping[str, Any]
) -> ClassScheme:
    return session.scalars(
        update(ClassScheme)
        .where(ClassScheme.id == row_id)
        .values(**values, version=ClassScheme.version + 1)
        .returning(ClassScheme),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one()


# --- exam tags ------------------------------------------------------------------------------------


def exam_with_type(
    session: Session, academic_year_id: uuid.UUID, scheme_key: str, exam_type: str
) -> Exam | None:
    return session.scalars(
        select(Exam).where(
            Exam.academic_year_id == academic_year_id,
            Exam.scheme_key == scheme_key,
            Exam.exam_type == exam_type,
        )
    ).first()


def set_exam_type(
    session: Session, exam_id: uuid.UUID, scheme_key: str | None, exam_type: str | None
) -> Exam:
    return session.scalars(
        update(Exam)
        .where(Exam.id == exam_id)
        .values(
            scheme_key=scheme_key,
            exam_type=exam_type,
            updated_at=_NOW(dt.UTC),
            version=Exam.version + 1,
        )
        .returning(Exam),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one()


def scheme_exams(session: Session, academic_year_id: uuid.UUID, scheme_key: str) -> list[Exam]:
    return list(
        session.scalars(
            select(Exam)
            .where(Exam.academic_year_id == academic_year_id, Exam.scheme_key == scheme_key)
            .order_by(Exam.held_on, Exam.id)
        )
    )


def papers_of(
    session: Session,
    exam_ids: Collection[uuid.UUID],
    student_ids: Collection[uuid.UUID],
    subject_ids: Collection[uuid.UUID],
) -> list[ExamMark]:
    """Stored papers of these students in these exams and catalogue subjects."""
    if not exam_ids or not student_ids or not subject_ids:
        return []
    return list(
        session.scalars(
            select(ExamMark).where(
                ExamMark.exam_id.in_(list(exam_ids)),
                ExamMark.student_id.in_(list(student_ids)),
                ExamMark.subject_id.in_(list(subject_ids)),
            ),
            # The marks write that triggers a recompute upserts with Core in this session;
            # papers it loaded before must be re-read, not served from the identity map.
            execution_options={"populate_existing": True},
        )
    )


def unlinked_papers(
    session: Session, exam_ids: Collection[uuid.UUID], student_ids: Collection[uuid.UUID]
) -> int:
    """Papers of these students in these exams with no catalogue subject (not in results)."""
    if not exam_ids or not student_ids:
        return 0
    return len(
        session.scalars(
            select(ExamMark.id).where(
                ExamMark.exam_id.in_(list(exam_ids)),
                ExamMark.student_id.in_(list(student_ids)),
                ExamMark.subject_id.is_(None),
            )
        ).all()
    )


# --- subject results (derived) --------------------------------------------------------------------


def results_for(
    session: Session,
    academic_year_id: uuid.UUID,
    student_ids: Collection[uuid.UUID],
    period: str | None = None,
) -> list[SubjectResult]:
    if not student_ids:
        return []
    stmt = select(SubjectResult).where(
        SubjectResult.academic_year_id == academic_year_id,
        SubjectResult.student_id.in_(list(student_ids)),
    )
    if period is not None:
        stmt = stmt.where(SubjectResult.period == period)
    return list(session.scalars(stmt))


def result_students(
    session: Session, academic_year_id: uuid.UUID, class_id: uuid.UUID
) -> set[uuid.UUID]:
    return set(
        session.scalars(
            select(SubjectResult.student_id)
            .where(
                SubjectResult.academic_year_id == academic_year_id,
                SubjectResult.class_id == class_id,
            )
            .distinct()
        )
    )


_RESULT_CHUNK = 500


def replace_results(
    session: Session,
    academic_year_id: uuid.UUID,
    class_id: uuid.UUID,
    student_ids: Collection[uuid.UUID],
    rows: Sequence[Mapping[str, Any]],
) -> tuple[int, int]:
    """Make the stored results of these students in this class and year exactly ``rows`` (bulk
    upsert, then delete the ones no longer computed). Returns (written, removed)."""
    if not student_ids:
        return 0, 0
    tenant_id = current_tenant_id(session)
    now = _NOW(dt.UTC)
    kept: set[tuple[uuid.UUID, uuid.UUID, str]] = set()
    values = []
    for r in rows:
        kept.add((r["student_id"], r["subject_id"], r["period"]))
        values.append(
            {
                "id": new_id(),
                "tenant_id": tenant_id,
                "academic_year_id": academic_year_id,
                "computed_at": now,
                **r,
            }
        )
    for i in range(0, len(values), _RESULT_CHUNK):
        stmt = pg_insert(SubjectResult).values(values[i : i + _RESULT_CHUNK])
        session.execute(
            stmt.on_conflict_do_update(
                constraint="subject_results_one",
                set_={
                    "class_id": stmt.excluded.class_id,
                    "scheme_key": stmt.excluded.scheme_key,
                    "scheme_version": stmt.excluded.scheme_version,
                    "percent": stmt.excluded.percent,
                    "grade": stmt.excluded.grade,
                    "points": stmt.excluded.points,
                    "components": stmt.excluded.components,
                    "exam_ids": stmt.excluded.exam_ids,
                    "computed_at": stmt.excluded.computed_at,
                },
            )
        )
    existing = session.execute(
        select(
            SubjectResult.id,
            SubjectResult.student_id,
            SubjectResult.subject_id,
            SubjectResult.period,
        ).where(
            SubjectResult.academic_year_id == academic_year_id,
            SubjectResult.class_id == class_id,
            SubjectResult.student_id.in_(list(student_ids)),
        )
    ).all()
    stale = [r.id for r in existing if (r.student_id, r.subject_id, r.period) not in kept]
    if stale:
        session.execute(
            delete(SubjectResult)
            .where(SubjectResult.id.in_(stale))
            .execution_options(synchronize_session=False)
        )
    return len(rows), len(stale)


# --- settings -------------------------------------------------------------------------------------


def settings(session: Session, *, lock: bool = False) -> ReportCardSettings | None:
    stmt = select(ReportCardSettings)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def save_settings(
    session: Session, row: ReportCardSettings | None, values: Mapping[str, Any]
) -> ReportCardSettings:
    if row is None:
        new = ReportCardSettings(tenant_id=current_tenant_id(session), id=new_id(), **values)
        session.add(new)
        session.flush()
        session.refresh(new)
        return new
    return session.scalars(
        update(ReportCardSettings)
        .where(ReportCardSettings.id == row.id)
        .values(**values, version=ReportCardSettings.version + 1)
        .returning(ReportCardSettings),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one()


# --- remarks --------------------------------------------------------------------------------------


def remarks_for(
    session: Session, academic_year_id: uuid.UUID, student_ids: Collection[uuid.UUID], period: str
) -> list[ReportCardRemark]:
    if not student_ids:
        return []
    return list(
        session.scalars(
            select(ReportCardRemark).where(
                ReportCardRemark.academic_year_id == academic_year_id,
                ReportCardRemark.student_id.in_(list(student_ids)),
                ReportCardRemark.period == period,
            )
        )
    )


def lock_remarks(
    session: Session, academic_year_id: uuid.UUID, student_ids: Collection[uuid.UUID], period: str
) -> dict[uuid.UUID, ReportCardRemark]:
    if not student_ids:
        return {}
    rows = session.scalars(
        select(ReportCardRemark)
        .where(
            ReportCardRemark.academic_year_id == academic_year_id,
            ReportCardRemark.student_id.in_(list(student_ids)),
            ReportCardRemark.period == period,
        )
        .with_for_update(),
        execution_options={"populate_existing": True},
    ).all()
    return {r.student_id: r for r in rows}


def insert_remark(session: Session, values: Mapping[str, Any]) -> None:
    session.add(ReportCardRemark(tenant_id=current_tenant_id(session), id=new_id(), **values))
    session.flush()


def update_remark(session: Session, remark_id: uuid.UUID, values: Mapping[str, Any]) -> None:
    session.execute(
        update(ReportCardRemark)
        .where(ReportCardRemark.id == remark_id)
        .values(**values, version=ReportCardRemark.version + 1)
        .execution_options(synchronize_session=False)
    )


def delete_remark(session: Session, remark_id: uuid.UUID) -> None:
    session.execute(
        delete(ReportCardRemark)
        .where(ReportCardRemark.id == remark_id)
        .execution_options(synchronize_session=False)
    )


# --- batches and cards ----------------------------------------------------------------------------


def get_batch(
    session: Session, batch_id: uuid.UUID, *, lock: bool = False
) -> ReportCardBatch | None:
    stmt = select(ReportCardBatch).where(ReportCardBatch.id == batch_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def batch_for(
    session: Session,
    academic_year_id: uuid.UUID,
    section_id: uuid.UUID,
    period: str,
    *,
    lock: bool = False,
) -> ReportCardBatch | None:
    stmt = select(ReportCardBatch).where(
        ReportCardBatch.academic_year_id == academic_year_id,
        ReportCardBatch.section_id == section_id,
        ReportCardBatch.period == period,
    )
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def batches_of_year(
    session: Session, academic_year_id: uuid.UUID, section_ids: Collection[uuid.UUID] | None
) -> list[ReportCardBatch]:
    stmt = select(ReportCardBatch).where(ReportCardBatch.academic_year_id == academic_year_id)
    if section_ids is not None:
        if not section_ids:
            return []
        stmt = stmt.where(ReportCardBatch.section_id.in_(list(section_ids)))
    return list(session.scalars(stmt.order_by(ReportCardBatch.section_id, ReportCardBatch.period)))


def insert_batch(session: Session, values: Mapping[str, Any]) -> ReportCardBatch:
    row = ReportCardBatch(tenant_id=current_tenant_id(session), id=new_id(), **values)
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


def update_batch(
    session: Session, batch_id: uuid.UUID, values: Mapping[str, Any]
) -> ReportCardBatch:
    return session.scalars(
        update(ReportCardBatch)
        .where(ReportCardBatch.id == batch_id)
        .values(**values, version=ReportCardBatch.version + 1)
        .returning(ReportCardBatch),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one()


def cards_of(session: Session, batch_id: uuid.UUID, *, lock: bool = False) -> list[ReportCard]:
    stmt = select(ReportCard).where(ReportCard.batch_id == batch_id)
    if lock:
        stmt = stmt.with_for_update()
    return list(session.scalars(stmt, execution_options={"populate_existing": True}))


def get_card(session: Session, card_id: uuid.UUID, *, lock: bool = False) -> ReportCard | None:
    stmt = select(ReportCard).where(ReportCard.id == card_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def insert_card(session: Session, values: Mapping[str, Any]) -> ReportCard:
    row = ReportCard(tenant_id=current_tenant_id(session), id=new_id(), **values)
    session.add(row)
    session.flush()
    return row


def update_card(session: Session, card_id: uuid.UUID, values: Mapping[str, Any]) -> ReportCard:
    return session.scalars(
        update(ReportCard)
        .where(ReportCard.id == card_id)
        .values(**values, version=ReportCard.version + 1)
        .returning(ReportCard),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one()


def cards_of_student(session: Session, student_id: uuid.UUID) -> list[ReportCard]:
    return list(session.scalars(select(ReportCard).where(ReportCard.student_id == student_id)))


# --- subject report (R3-1A) ----------------------------------------------------------------------


def results_of_student(session: Session, student_id: uuid.UUID) -> list[SubjectResult]:
    return list(
        session.scalars(
            select(SubjectResult)
            .where(SubjectResult.student_id == student_id)
            .order_by(
                SubjectResult.academic_year_id.desc(),
                SubjectResult.period,
                SubjectResult.subject_id,
            )
        )
    )


def remarks_of_student(session: Session, student_id: uuid.UUID) -> list[ReportCardRemark]:
    return list(
        session.scalars(
            select(ReportCardRemark)
            .where(ReportCardRemark.student_id == student_id)
            .order_by(ReportCardRemark.updated_at.desc())
        )
    )


def cards_with_batches_of_student(
    session: Session, student_id: uuid.UUID
) -> list[tuple[ReportCard, ReportCardBatch]]:
    rows = session.execute(
        select(ReportCard, ReportCardBatch)
        .join(ReportCardBatch, ReportCardBatch.id == ReportCard.batch_id)
        .where(ReportCard.student_id == student_id)
        .order_by(ReportCardBatch.generated_at.desc())
    ).all()
    return [(r[0], r[1]) for r in rows]


# --- export ---------------------------------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    return [
        dump_table(
            session,
            ClassScheme.__table__,
            name="class_schemes",
            order_by=("academic_year_id", "class_id"),
        ),
        dump_table(
            session,
            SubjectResult.__table__,
            name="subject_results",
            order_by=("academic_year_id", "student_id", "subject_id", "period"),
        ),
        dump_table(
            session, ReportCardSettings.__table__, name="report_card_settings", order_by=("id",)
        ),
        dump_table(
            session,
            ReportCardRemark.__table__,
            name="report_card_remarks",
            order_by=("academic_year_id", "student_id", "period"),
        ),
        dump_table(
            session,
            ReportCardBatch.__table__,
            name="report_card_batches",
            order_by=("academic_year_id", "section_id", "period"),
        ),
        dump_table(
            session,
            ReportCard.__table__,
            name="report_cards",
            order_by=("batch_id", "student_id"),
        ),
    ]


def as_decimal(value: object) -> Decimal | None:
    return None if value is None else Decimal(str(value))
