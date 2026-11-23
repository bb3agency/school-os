"""Synthetic exam schedule, holistic progress cards, certificates and the CBSE disclosure for
``make seed-synthetic`` (T1, FR-SEED-020..023). NEVER real data. Local and CI only
(:mod:`app.devtools.seed_synthetic` checks ``SOS_ENV`` first).

Fills first-school screens that a fresh local stack left empty. Every write goes through the
owning module's public functions (``academics.service``, its subject catalogue and exam schedule,
``hpc.service``, ``certificates.service``, ``disclosure.service``; the switch through
``tenancy.update_tenant_settings``) in a ``tenant_session`` as a synthetic member holding the
permission, so RLS, validation and the school audit chain apply as for the office:

- **Exam schedule** (FR-SEED-020): the principal adds the board's default subjects to Classes
  VI-X (``add_defaults`` never overwrites); the exam coordinator adds :data:`EXAM_NAME`, two exam
  rooms and a schedule of the first :data:`PAPERS_PER_CLASS` catalogue subjects of each of those
  classes, one forenoon paper per working day from the exam date. No seating plan (it needs
  students and is printed live).
- **Holistic progress cards** (FR-SEED-021): the owner turns ``hpc_enabled`` on; the principal
  chooses the suggested format for every class with one (I-VIII). With students, the principal
  keys in the first teacher domain of term 1 for the first Class I-VIII section with students
  and generates its batch, which waits for approval (approving queues PDFs, done live).
- **Certificates** (FR-SEED-022): with students, the office admin issues :data:`CERTIFICATES`
  (bonafide and study certificates: no approval, no withdrawal) for the first students of the
  current year whose record is not blocked by an open data-quality finding.
- **CBSE disclosure** (FR-SEED-023): only when the school's boards include CBSE (the synthetic
  plan's third school since wave F15, FR-SEED-029; skipped in the BSEAP and CISCE schools): the
  principal saves a draft with :data:`DISCLOSURE_INPUTS`; nothing is published.

Since wave F15 ``make seed-synthetic`` runs this for every school, not only the first.

Steps that need students are skipped when the school has none (``--profile none``, as
``make dev-host`` runs it). Dates come from the current academic year (deterministic for the
plan). Idempotent: subjects by code, the exam by name, rooms by name, the schedule when the exam
has none, a class format when the class has none, HPC entries when the domain is empty, the
batch when the section has none for the term, certificates when the school has one of the type,
the disclosure draft when none was saved.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Final

from sqlalchemy.orm import Session

from app.academics import exam_schedule, subject_catalogue
from app.academics import service as academics
from app.academics.exam_schemas import RoomIn, ScheduleEntryIn, ScheduleWrite
from app.academics.schemas import ExamCreate
from app.academics.subject_schemas import SubjectDefaultsIn
from app.certificates import service as certificates
from app.certificates.schemas import CertificateRequest
from app.core.db import tenant_session
from app.core.errors import DomainError
from app.devtools import seeder
from app.devtools.finance_seeder import Actor
from app.devtools.plan import TenantPlan
from app.disclosure import service as disclosure
from app.disclosure.schemas import DisclosureDraftIn
from app.hpc import service as hpc
from app.hpc.schemas import HpcClassFormatWrite, HpcEntriesWrite, HpcEntryIn, HpcGenerateIn
from app.students import service as students
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearOut, TenantSettingsPatch

EXAM_NAME: Final = "Half-yearly exam (synthetic)"
EXAM_DAYS_AFTER_YEAR_START: Final = 190
SCHEDULE_CLASSES: Final = ("VI", "VII", "VIII", "IX", "X")
PAPERS_PER_CLASS: Final = 4
SUNDAY: Final = 6
ROOMS: Final[tuple[RoomIn, ...]] = (
    RoomIn(name="Synthetic hall A", bench_rows=8, bench_columns=4, seats_per_bench=2),
    RoomIn(name="Synthetic room 12", bench_rows=6, bench_columns=3, seats_per_bench=2),
)
HPC_CLASSES: Final = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII")
HPC_TERM: Final = "T1"
HPC_PART: Final = "teacher"


@dataclass(frozen=True)
class CertificateSpec:
    certificate_type: str
    inputs: dict[str, str]


CERTIFICATES: Final[tuple[CertificateSpec, ...]] = (
    CertificateSpec("bonafide", {"purpose": "scholarship"}),
    CertificateSpec("bonafide", {"purpose": "bus_pass"}),
    CertificateSpec("study", {"purpose_note": "Synthetic: for a sports meet."}),
)
DISCLOSURE_INPUTS: Final[dict[str, object]] = {
    "affiliation_no": "SYNTH-000000",
    "school_code": "SYNTH-00000",
    "principal_qualification": "M.Sc., B.Ed. (synthetic)",
    "vice_principal_count": 1,
    "campus_area": 5000,
    "library_area": 100,
}


def _year(session: Session) -> AcademicYearOut:
    year = tenancy.get_current_academic_year(session)
    if year is None:
        raise seeder.SeedError("the school has no current academic year")
    return year


def _classes(session: Session, codes: tuple[str, ...]) -> list[tuple[str, uuid.UUID]]:
    by_code = {c.code: c.id for c in tenancy.list_classes(session, include_archived=False)}
    return [(code, by_code[code]) for code in codes if code in by_code]


def _sections_with_students(
    session: Session, year_id: uuid.UUID, class_codes: tuple[str, ...]
) -> list[tuple[uuid.UUID, list[uuid.UUID]]]:
    """(section id, student ids) of the year's sections of ``class_codes`` that have students,
    in class and section order."""
    order = {class_id: i for i, (_, class_id) in enumerate(_classes(session, class_codes))}
    sections = [
        s
        for s in tenancy.list_sections(session, academic_year_id=year_id, include_archived=False)
        if s.class_id in order
    ]
    sections.sort(key=lambda s: (order[s.class_id], s.name))
    enrolled = students.enrolled_in_sections(
        session, academic_year_id=year_id, section_ids=[s.id for s in sections]
    )
    by_section: dict[uuid.UUID, list[uuid.UUID]] = {}
    for e in enrolled:
        by_section.setdefault(e.section_id, []).append(e.student_id)
    return [(s.id, sorted(by_section[s.id])) for s in sections if by_section.get(s.id)]


def _switch_on_hpc(plan: TenantPlan, created: Counter[str]) -> None:
    owner = seeder.actor(plan, "owner")
    with tenant_session(plan.tenant_id, owner.user_id) as session:
        if tenancy.session_settings(session).hpc_enabled:
            return
        tenancy.update_tenant_settings(
            session,
            TenantSettingsPatch(hpc_enabled=True),
            expected_version=tenancy.get_tenant(session).version,
        )
        created["hpc_settings"] += 1


# --- exam schedule (FR-SEED-020) -----------------------------------------------------------------


def _ensure_subjects(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        class_ids = [class_id for _, class_id in _classes(session, SCHEDULE_CLASSES)]
        if not class_ids:
            return
        out = subject_catalogue.add_defaults(
            session, actor.ctx, year.id, SubjectDefaultsIn(class_ids=class_ids)
        )
        created["catalogue_subjects"] += out.added


def _paper_days(start: dt.date, count: int, last: dt.date) -> list[dt.date]:
    """``count`` days from ``start`` without Sundays, never after ``last``."""
    days: list[dt.date] = []
    day = start
    while len(days) < count and day <= last:
        if day.weekday() != SUNDAY:
            days.append(day)
        day += dt.timedelta(days=1)
    return days


def _ensure_schedule(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        exam = next(
            (e for e in academics.list_exams(session, actor.ctx) if e.name == EXAM_NAME), None
        )
        held_on = min(year.starts_on + dt.timedelta(days=EXAM_DAYS_AFTER_YEAR_START), year.ends_on)
        if exam is None:
            exam = academics.create_exam(
                session, actor.ctx, ExamCreate(name=EXAM_NAME, held_on=held_on)
            )
            created["exams"] += 1
        rooms = {r.name for r in exam_schedule.list_rooms(session, actor.ctx).items}
        for room in ROOMS:
            if room.name not in rooms:
                exam_schedule.create_room(session, actor.ctx, room)
                created["exam_rooms"] += 1
        schedule = exam_schedule.get_schedule(session, actor.ctx, exam.id)
        if schedule.entries:
            return
        wanted = {class_id for _, class_id in _classes(session, SCHEDULE_CLASSES)}
        days = _paper_days(exam.held_on, PAPERS_PER_CLASS, year.ends_on)
        entries = [
            ScheduleEntryIn(class_id=c.class_id, subject_id=subject.id, sits_on=day, session="FN")
            for c in schedule.classes
            if c.class_id in wanted
            for subject, day in zip(c.subjects[:PAPERS_PER_CLASS], days, strict=False)
        ]
        if entries:
            exam_schedule.save_schedule(session, actor.ctx, exam.id, ScheduleWrite(entries=entries))
            created["exam_papers"] += len(entries)


# --- holistic progress cards (FR-SEED-021) -------------------------------------------------------


def _ensure_formats(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        for row in hpc.class_formats(session, actor.ctx, year.id).classes:
            if row.format_key or not row.suggested_format_key or row.class_code not in HPC_CLASSES:
                continue
            hpc.set_class_format(
                session,
                actor.ctx,
                year.id,
                row.class_id,
                HpcClassFormatWrite(format_key=row.suggested_format_key),
                expected_version=row.version,
            )
            created["hpc_class_formats"] += 1


def _level(student_id: uuid.UUID, item: str, levels: list[int]) -> int:
    digest = hashlib.sha256(f"hpc:{student_id}:{item}".encode()).digest()
    return levels[digest[0] % len(levels)]


def _ensure_cards(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        found = _sections_with_students(session, year.id, HPC_CLASSES)
        if not found:
            return  # no students (--profile none)
        section_id, _ = found[0]
        progress = hpc.progress(session, actor.ctx, section_id, HPC_TERM)
        domain = next((d for d in progress.domains if d.part == HPC_PART), None)
        if domain is None:
            return  # the class has no format
        if not domain.filled:
            grid = hpc.entries(
                session,
                actor.ctx,
                section_id,
                HPC_TERM,
                part_key=HPC_PART,
                domain_key=domain.domain,
            )
            levels = [lv.value for lv in grid.levels]
            entries = [
                HpcEntryIn(
                    student_id=row.student.student_id,
                    item_key=item.key,
                    level=_level(row.student.student_id, item.key, levels),
                )
                for row in grid.students
                for item in grid.items
                if item.type == "level"
            ]
            if entries and levels:
                out = hpc.save_entries(
                    session,
                    actor.ctx,
                    section_id,
                    HpcEntriesWrite(
                        term=HPC_TERM, part=HPC_PART, domain=domain.domain, entries=entries
                    ),
                )
                created["hpc_entries"] += out.saved
        if progress.batch_id is None:
            hpc.generate(session, actor.ctx, section_id, HpcGenerateIn(term=HPC_TERM))
            created["hpc_batches"] += 1


# --- certificates (FR-SEED-022) ------------------------------------------------------------------


def _ensure_certificates(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        pupils = [
            student_id
            for _, ids in _sections_with_students(
                session, year.id, tuple(c.code for c in tenancy.list_classes(session))
            )
            for student_id in ids
        ]
        if not pupils:
            return  # no students (--profile none)
        have = {
            t: bool(
                certificates.list_certificates(session, actor.ctx, certificate_type=t, limit=1).data
            )
            for t in {c.certificate_type for c in CERTIFICATES}
        }
    candidates = iter(pupils)
    for spec in CERTIFICATES:
        if have[spec.certificate_type]:
            continue
        for student_id in candidates:
            try:
                # One transaction per attempt: a refusal (open blocker finding) rolls back alone.
                with tenant_session(plan.tenant_id, actor.user_id) as session:
                    certificates.request_certificate(
                        session,
                        actor.ctx,
                        student_id,
                        CertificateRequest(
                            certificate_type=spec.certificate_type, inputs=dict(spec.inputs)
                        ),
                    )
            except DomainError:
                continue  # blocked or missing a printed value: try the next student
            created["certificates"] += 1
            break


# --- CBSE disclosure (FR-SEED-023) ---------------------------------------------------------------


def _ensure_disclosure(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        try:
            draft = disclosure.get_draft(session, actor.ctx)
        except disclosure.ModuleHidden:
            return  # the school's boards do not include CBSE
        if draft.version:
            return
        disclosure.put_draft(
            session,
            actor.ctx,
            DisclosureDraftIn(inputs=dict(DISCLOSURE_INPUTS)),
            expected_version=0,
        )
        created["disclosure_drafts"] += 1


# --- entry points --------------------------------------------------------------------------------


def seed_academics(plan: TenantPlan, *, seed: int) -> dict[str, int]:
    """Seed the exam schedule, HPC, certificates and disclosure. Returns what was created."""
    del seed  # every value is fixed or derived from the plan
    created: Counter[str] = Counter()
    principal = seeder.actor(plan, "principal")
    coordinator = seeder.actor(plan, "exam_coordinator")
    _ensure_subjects(plan, principal, created)
    _ensure_schedule(plan, coordinator, created)
    _switch_on_hpc(plan, created)
    _ensure_formats(plan, principal, created)
    _ensure_cards(plan, principal, created)
    _ensure_certificates(plan, seeder.actor(plan, "office_admin"), created)
    _ensure_disclosure(plan, principal, created)
    return {k: v for k, v in sorted(created.items()) if v}


def counts(plan: TenantPlan) -> dict[str, int]:
    """Rows of the modules this seed writes (their offboarding counters; counts only)."""
    with tenant_session(plan.tenant_id) as session:
        found: dict[str, int] = {
            **academics.tenant_data_counts(session),
            **hpc.tenant_data_counts(session),
            **certificates.tenant_data_counts(session),
            **disclosure.tenant_data_counts(session),
        }
    return {table: n for table, n in sorted(found.items()) if n}
