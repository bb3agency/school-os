"""The demo school's newer modules (wave F14; FR-DEMO-021..FR-DEMO-034). NEVER real data.

Called by :mod:`app.devtools.seed_demo` after :mod:`app.devtools.demo_seeder` applied the F3/F4
scenario. The demo school predates waves F5..F13, so a fresh ``make demo-reset`` left the newer
screens empty. This module fills them, like the rest of the demo, through the owning modules'
public functions in a ``tenant_session`` as a synthetic member holding the permission (RLS,
validation, maker-checker and the school audit chain apply as for the office). The
``make seed-synthetic`` seeders of wave T1 are reused for the admissions desk, the staff register
with trainings, the committees and the exam schedule with HPC (they are called by
:mod:`app.devtools.seed_demo`); this module adds what they do not:

1. **School settings** (owner; :func:`prepare_school`, run before the T1 seeders): the class ->
   board map says Nursery to X follow the AP State Board and XI and XII CBSE (the subject
   catalogue, the exam schedule and the board attendance rule of FT-07 need each class's board);
   remark drafts from the phrase bank are on (ADR-0065; never AI in the demo). "Ask the school"
   is on for the demo school only (FR-DEMO-044): the school setting ``ai_features_enabled``
   (owner, ``tenancy.update_tenant_settings``) and the per-school override of the platform flag
   ``kb.ask.enabled`` through ``platform.service.set_school_flag_override`` (system actor,
   audited ``flag.override_set`` on the platform chain with source ``demo_seed``; a no-op when
   already on). The model calls still need ``SOS_KB_ENABLED`` (``make dev-host`` turns it on in
   local with the offline fake provider unless ``.env`` sets it).
2. **Daily attendance** (office admin; FR-DEMO-022): every working day of the current year so far
   (school calendar), up to today, for every section; most children present, a few with
   frequent absences (some below 75%, some close to it) and a short recent streak for the
   frequent absentees. Today is left unmarked in :data:`TODAY_LEFT`, so that Home names the
   sections still to come and a class teacher can mark one live (FR-SHW-026).
3. **Report cards** (FR-DEMO-023, FR-DEMO-024): Classes VI-X follow the AP State Board CCE
   scheme; "Unit test 1 (demo)" is tagged FA1 and locked; the class teachers of VI-A and VII-A
   save phrase-bank remark drafts (all of VI-A, half of VII-A); the exam coordinator generates
   both sections' Term 1 cards and the principal approves VI-A only, so VII-A waits for approval
   and VIII-A has nothing yet (remark drafts can be shown live there).
4. **Attendance-shortage letters** (principal; FR-DEMO-025): letters for two Class XII children
   below the board's threshold, handed to the family; the others are left to issue live.
5. **PTM** (office admin; FR-DEMO-026): a Term 1 meeting for the Class X sections on the first
   working Saturday at least a week ahead, with slots for every child.
6. **Safety checks** (office admin; FR-DEMO-027): a fire drill done five months ago (overdue at
   four months), a disaster drill and an electrical check in time, and a fire equipment check
   that found something to fix.
7. **Policy** (principal; FR-DEMO-028, only with documents): "Use of AI tools by staff (demo)"
   as a one-page synthetic PDF, scanned, added to the library and sent for acknowledgement.
8. **Exam seating** (exam coordinator; FR-DEMO-029): a third room and a draft seating plan for
   the first session of the T1 seeder's half-yearly exam (hall tickets and door lists print
   live).
9. **Sponsor payer** (accountant, principal; FR-DEMO-030): a synthetic alumni trust sponsoring
   half of one Class X child's fees, requested by the accountant and approved by the principal.
10. **Sibling concession** (accountant; FR-DEMO-031): the school's sibling rule (10% of tuition
    from the second child) and the request for the demo family's second child, left for the
    principal to approve live.
11. **Fee follow-ups** (accountant; FR-DEMO-032): a promise due in five days, a broken promise
    and a paused account (hardship).
12. **Early-warning evaluation** (system job): the rules run again, now with attendance.
13. **Ask's documents** (system; FR-DEMO-044): while ``SOS_KB_ENABLED`` is on, every ready
    document of the school without passages yet is queued for ingestion through the outbox
    (``knowledge.service.queue_unindexed_documents``); the worker indexes them. Uploads the
    worker scans later are indexed on their own when the worker runs with ``SOS_KB_ENABLED``.

Idempotent like the rest of the demo: each step looks for what it would create and adds only
what is missing; the summary counts only what this run created. No phone numbers, no e-mail
addresses, nothing is sent (WhatsApp is never connected), the wellbeing referral register stays
off and Telugu stays off.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from sqlalchemy.orm import Session

from app.academics import (
    attendance_letters,
    eligibility,
    exam_schedule,
    report_cards,
    subject_catalogue,
)
from app.academics import scheme_service as schemes
from app.academics import service as academics
from app.academics.attendance_letters_schemas import AttendanceLettersIn
from app.academics.exam_schemas import RoomIn, SeatingPlanCreate
from app.academics.report_card_schemas import (
    ClassSchemeWrite,
    ExamAssessmentIn,
    RemarkIn,
    RemarksWrite,
)
from app.academics.schemas import AttendanceEntryIn, AttendanceWrite
from app.academics.subject_schemas import SubjectMappingConfirm, SubjectMappingIn
from app.admissions import service as admissions
from app.compliance import checks, policies
from app.compliance.safety_schemas import CheckCreate, PolicyCreate
from app.core.db import tenant_session
from app.devtools import academics_seeder, demo, seeder
from app.devtools.finance_seeder import Actor
from app.devtools.plan import TenantPlan
from app.documents import service as documents
from app.documents.schemas import DocumentCreate, UploadCreate, UploadOut
from app.fees import service as fees
from app.fees.followup_schemas import FeeFollowupIn
from app.fees.schemas import AccountSearch, DecisionIn
from app.fees.sibling_schemas import SiblingRequestsIn, SiblingRuleIn, SiblingTierIn
from app.fees.sponsor_schemas import SponsorIn, SponsorshipCreate
from app.hpc import service as hpc
from app.insights import service as insights
from app.knowledge import service as knowledge
from app.platform import service as control_plane
from app.ptm import service as ptm
from app.ptm.schemas import PtmEventWrite, PtmSlotsGenerateIn
from app.staff import service as staff
from app.students import service as students
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearOut, TenantSettingsPatch

Uploader = Callable[[UploadOut, bytes, str, str], None]

# 1. settings
# The class -> board map (FR-TEN-020): Nursery to X follow the AP State Board, XI and XII CBSE.
CBSE_CLASSES: Final = frozenset({"XI", "XII"})
STATE_BOARD: Final = "BSEAP"
CBSE: Final = "CBSE"
REMARK_DRAFTS: Final = "phrase_bank"
# "Ask the school" for the demo school (FR-DEMO-044): the flag knowledge.policy reads.
ASK_FLAG: Final = "kb.ask.enabled"
FLAG_SOURCE: Final = "demo_seed"

# 2. daily attendance: a pure function of the school, the child and the day (FR-DEMO-003).
ATTENDANCE_CHUNK: Final = 2000
SHORT_SHARE: Final = 5  # per cent of children below the board's threshold
WATCH_SHARE: Final = 7  # per cent of children close to it
SHORT_ABSENT: Final = 38  # per cent of days absent
WATCH_ABSENT: Final = 21
USUAL_ABSENT: Final = 4
USUAL_LATE: Final = 3
USUAL_LEAVE: Final = 1
STREAK_DAYS: Final = 3
# Today's registers are in, except these: Home says who has not marked yet and the class teacher
# of VI-A takes the register live (FR-SHW-026).
TODAY_LEFT: Final = frozenset({("VI", "A"), ("VII", "B"), ("IX", "C"), ("XII", "D")})

# 3. report cards
SCHEME_KEY: Final = "bseap-cce"
# Marks typed before the subject catalogue are linked to it for these classes (FR-MRK-036); IX
# and X keep their free-text papers so the mapping screen has something to show live.
MAPPED_CLASSES: Final = ("VI", "VII", "VIII")
SCHEME_CLASSES: Final = ("VI", "VII", "VIII", "IX", "X")
CARD_EXAM: Final = demo.EXAMS[0].name
CARD_EXAM_TYPE: Final = "FA1"
CARD_PERIOD: Final = "T1"


@dataclass(frozen=True, slots=True)
class CardSection:
    class_code: str
    section: str
    remarks_share: int
    """Per cent of the children who get a saved remark (from the phrase bank)."""
    approve: bool


CARD_SECTIONS: Final = (
    CardSection("VI", "A", 100, approve=True),
    CardSection("VII", "A", 50, approve=False),
)

# 4. attendance-shortage letters
LETTER_CLASS: Final = "XII"
LETTERS: Final = 2

# 5. PTM
PTM_TITLE: Final = "Term 1 parent-teacher meeting (demo)"
PTM_CLASS: Final = "X"
PTM_DAYS_AHEAD: Final = 7
PTM_STARTS: Final = dt.time(9, 30)
PTM_ENDS: Final = dt.time(12, 30)
PTM_SLOT_MINUTES: Final = 10


# 6. safety checks
@dataclass(frozen=True, slots=True)
class CheckSpec:
    kind: str
    days_ago: int
    result: str
    participants: int | None
    minutes: int | None
    observations: str


CHECKS: Final = (
    CheckSpec("fire_drill", 150, "ok", 380, 6, "Demo: all blocks out in six minutes."),
    CheckSpec("disaster_drill", 45, "ok", 395, 9, "Demo: assembly point reached; roll taken."),
    CheckSpec("electrical_check", 90, "ok", None, None, "Demo: wiring and earthing in order."),
    CheckSpec(
        "fire_equipment_check",
        20,
        "action_needed",
        None,
        None,
        "Demo: one exit sign on the first floor does not light; reported to maintenance.",
    ),
)

# 7. policy
POLICY_TITLE: Final = "Use of AI tools by staff (demo)"
POLICY_FILENAME: Final = "demo-ai-use-policy.pdf"
POLICY_ROLES: Final = ("office_admin", "office_staff", "accountant", "teacher", "class_teacher")

# 8. exam seating
SEATING_ROOM: Final = RoomIn(name="Demo room 14", bench_rows=8, bench_columns=4, seats_per_bench=2)

# 9. sponsor
SPONSOR_NAME: Final = "Synthetic Alumni Trust (demo)"
SPONSOR_ACCOUNT: Final = 12  # Class X fee account by admission number (outside the family)
SPONSOR_PERCENT: Final = Decimal("50")

# 10. sibling concession
SIBLING_PERCENT: Final = Decimal("10")


# 11. fee follow-ups
@dataclass(frozen=True, slots=True)
class FollowupSpec:
    account: int
    """Class X fee account by admission number."""
    days_ago: int
    action: str
    outcome: str
    promise_in_days: int | None
    amount: Decimal | None
    pause_days: int | None


FOLLOWUPS: Final = (
    FollowupSpec(13, 2, "spoke_to_guardian", "promised_to_pay", 5, Decimal("5000"), None),
    FollowupSpec(14, 12, "call_made", "promised_to_pay", -4, Decimal("3000"), None),
    FollowupSpec(15, 1, "visited_office", "hardship", None, None, 21),
)


class DemoModulesError(RuntimeError):
    """A demo step could not be applied (message never contains personal data)."""


@dataclass(frozen=True)
class ModuleActors:
    owner: Actor
    principal: Actor
    office_admin: Actor
    accountant: Actor
    exam_coordinator: Actor


def actors_for(plan: TenantPlan) -> ModuleActors:
    try:
        return ModuleActors(
            owner=seeder.actor(plan, "owner"),
            principal=seeder.actor(plan, "principal"),
            office_admin=seeder.actor(plan, "office_admin"),
            accountant=seeder.actor(plan, "accountant"),
            exam_coordinator=seeder.actor(plan, "exam_coordinator"),
        )
    except seeder.SeedError as exc:
        raise DemoModulesError(str(exc)) from exc


def class_teacher_ordinal(plan: TenantPlan, class_code: str, section: str) -> int:
    """Which class teacher of the plan has this section (``teacher6a.demo``: VI-A)."""
    found = next(
        (
            s.ordinal
            for s in plan.staff
            if s.role == "class_teacher" and s.section == (class_code, section)
        ),
        None,
    )
    if found is None:
        raise DemoModulesError(f"no class teacher for {class_code}-{section}")
    return found


def _year(session: Session) -> AcademicYearOut:
    year = tenancy.get_current_academic_year(session)
    if year is None:
        raise DemoModulesError("the school has no current academic year")
    return year


def _sections(session: Session, year_id: uuid.UUID) -> dict[tuple[str, str], uuid.UUID]:
    classes = {c.id: c.code for c in tenancy.list_classes(session)}
    return {
        (classes[s.class_id], s.name): s.id
        for s in tenancy.list_sections(session, academic_year_id=year_id, include_archived=False)
        if s.class_id in classes
    }


def _class_ids(session: Session, codes: Sequence[str]) -> dict[str, uuid.UUID]:
    return {c.code: c.id for c in tenancy.list_classes(session) if c.code in codes}


def _hash(*parts: object) -> int:
    digest = hashlib.sha256(":".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(digest[:4], "big")


# --- 1. settings ---------------------------------------------------------------------------------


def _ensure_settings(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        current = tenancy.session_settings(session)
        wanted = {
            c.code: CBSE if c.code in CBSE_CLASSES else STATE_BOARD
            for c in tenancy.list_classes(session)
        }
        patch: dict[str, object] = {}
        if dict(current.class_boards) != wanted:
            patch["class_boards"] = wanted
        if current.remark_drafts != REMARK_DRAFTS:
            patch["remark_drafts"] = REMARK_DRAFTS
        if not current.ai_features_enabled:
            patch["ai_features_enabled"] = True
        if not patch:
            return
        tenancy.update_tenant_settings(
            session,
            TenantSettingsPatch.model_validate(patch),
            expected_version=tenancy.get_tenant(session).version,
        )
        created["school_settings"] += 1


def _ensure_ask_flag(plan: TenantPlan, created: Counter[str]) -> None:
    """The demo school's ``kb.ask.enabled`` override (see the module docstring)."""
    if control_plane.set_school_flag_override(
        ASK_FLAG, plan.tenant_id, True, source=FLAG_SOURCE, request_id="seed-demo"
    ):
        created["ask_flags"] += 1


# --- 2. daily attendance -------------------------------------------------------------------------


def _months(first: dt.date, last: dt.date) -> list[str]:
    out: list[str] = []
    y, m = first.year, first.month
    while (y, m) <= (last.year, last.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def attendance_status(
    tenant_id: uuid.UUID, student_id: uuid.UUID, day: dt.date, *, short: bool = False
) -> str:
    """The demo status of one child on one day (pure; the streak is applied by the caller).
    ``short``: the child is a frequent absentee whatever the hash says."""
    band = _hash("band", tenant_id, student_id) % 100
    roll = _hash("day", tenant_id, student_id, day.isoformat()) % 100
    if short or band < SHORT_SHARE:
        return "absent" if roll < SHORT_ABSENT else "present"
    if band < SHORT_SHARE + WATCH_SHARE:
        return "absent" if roll < WATCH_ABSENT else "present"
    if roll < USUAL_ABSENT:
        return "absent"
    if roll < USUAL_ABSENT + USUAL_LATE:
        return "late"
    if roll < USUAL_ABSENT + USUAL_LATE + USUAL_LEAVE:
        return "leave"
    return "present"


def frequent_absentee(tenant_id: uuid.UUID, student_id: uuid.UUID) -> bool:
    return _hash("band", tenant_id, student_id) % 100 < SHORT_SHARE


def section_attendance(  # noqa: PLR0917 - one section of one school
    session: Session,
    plan: TenantPlan,
    actor: Actor,
    section_id: uuid.UUID,
    year: AcademicYearOut,
    yesterday: dt.date,
    *,
    board_class: bool,
    since: dt.date | None = None,
) -> int:
    """Record one section's attendance for every working day from the year start (or from
    ``since``, whichever is later) to ``yesterday``; nothing when the last day is already marked.
    Also used by ``make seed-synthetic`` for its recent school days (FR-SEED-024)."""
    first_day = max(year.starts_on, since) if since is not None else year.starts_on
    days: list[dt.date] = []
    roster = []
    for month in _months(first_day, yesterday):
        view = academics.attendance_month(session, actor.ctx, section_id, month)
        days.extend(d for d in view.working_days if first_day <= d <= yesterday)
        roster = [s.student for s in view.students if s.left_on is None]
    if not days or not roster:
        return 0
    if academics.attendance_day(session, actor.ctx, section_id, days[-1]).marked:
        return 0  # recorded on an earlier run
    ids = [r.student_id for r in roster]
    starts: dict[uuid.UUID, dt.date] = {}
    for sid, rows in students.active_enrolments(session, ids).items():
        for e in rows:
            if e.section_id == section_id and e.started_on_explicit and e.started_on is not None:
                starts[sid] = e.started_on
    streak = set(days[-STREAK_DAYS:])
    # In a CBSE board class the first child of the roster is always a frequent absentee, so the
    # eligibility list and the shortage letters have someone below 75 % in any school size.
    planted = {ids[0]} if board_class else set()
    entries: list[AttendanceEntryIn] = []
    for sid in ids:
        first = starts.get(sid, year.starts_on)
        short = sid in planted or frequent_absentee(plan.tenant_id, sid)
        for day in days:
            if day < first:
                continue
            status = attendance_status(plan.tenant_id, sid, day, short=short)
            if day in streak and short:
                status = "absent"
            entries.append(AttendanceEntryIn(student_id=sid, on_date=day, status=status))
    written = 0
    for i in range(0, len(entries), ATTENDANCE_CHUNK):
        out = academics.record_attendance(
            session,
            actor.ctx,
            section_id,
            AttendanceWrite(entries=entries[i : i + ATTENDANCE_CHUNK]),
        )
        written += out.written
    return written


def _ensure_attendance(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        sections = sorted(_sections(session, year.id).items(), key=lambda kv: str(kv[1]))
    today = min(academics.today_ist(), year.ends_on)
    for (code, name), section_id in sections:
        left = (code, name) in TODAY_LEFT and today == academics.today_ist()
        last_day = today - dt.timedelta(days=1) if left else today
        if last_day < year.starts_on:
            continue
        with tenant_session(plan.tenant_id, actor.user_id) as session:
            created["attendance_marks"] += section_attendance(
                session,
                plan,
                actor,
                section_id,
                year,
                last_day,
                board_class=code == LETTER_CLASS,
            )


# --- 3. report cards and remark drafts ------------------------------------------------------------


def _ensure_schemes(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        wanted = set(_class_ids(session, SCHEME_CLASSES).values())
        for row in schemes.class_schemes(session, actor.ctx, year.id).classes:
            if row.scheme_key or row.class_id not in wanted or SCHEME_KEY not in row.suggested:
                continue
            schemes.set_class_scheme(
                session,
                actor.ctx,
                year.id,
                row.class_id,
                ClassSchemeWrite(scheme_key=SCHEME_KEY),
                expected_version=row.version or None,
            )
            created["class_schemes"] += 1


def _ensure_subject_mapping(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        wanted = set(_class_ids(session, MAPPED_CLASSES).values())
        found = subject_catalogue.mapping_candidates(session, actor.ctx, year.id)
        for item in found.items:
            if item.class_id not in wanted or item.suggestion is None:
                continue
            pick = SubjectMappingIn(
                class_id=item.class_id,
                subject_text=item.subject_text,
                subject_id=item.suggestion.id,
            )
            preview = subject_catalogue.preview_mapping(session, actor.ctx, year.id, pick)
            out = subject_catalogue.apply_mapping(
                session,
                actor.ctx,
                year.id,
                SubjectMappingConfirm(**pick.model_dump(), expected_papers=preview.papers),
            )
            created["subject_mappings"] += 1
            created["papers_linked"] += out.mapped


def _ensure_card_exam(plan: TenantPlan, actor: Actor, created: Counter[str]) -> bool:
    """Tag and lock the exam of the cards; False when it has not been held yet (FR-SHW-020)."""
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        exam = next(
            (e for e in academics.list_exams(session, actor.ctx, year.id) if e.name == CARD_EXAM),
            None,
        )
        if exam is None:
            raise DemoModulesError("the demo's first exam is missing")
        if exam.held_on >= academics.today_ist():
            return False
        if exam.exam_type is None and not exam.locked:
            exam = academics.set_exam_assessment(
                session,
                actor.ctx,
                exam.id,
                ExamAssessmentIn(scheme_key=SCHEME_KEY, exam_type=CARD_EXAM_TYPE),
                expected_version=exam.version,
            )
            created["exam_tags"] += 1
        if not exam.locked:
            academics.lock_exam(session, actor.ctx, exam.id)
            created["exam_locks"] += 1
    return True


def _ensure_remarks(
    plan: TenantPlan, spec: CardSection, section_id: uuid.UUID, created: Counter[str]
) -> None:
    ordinal = class_teacher_ordinal(plan, spec.class_code, spec.section)
    teacher = seeder.actor(plan, "class_teacher", ordinal=ordinal)
    with tenant_session(plan.tenant_id, teacher.user_id) as session:
        held = report_cards.remarks(session, teacher.ctx, section_id, CARD_PERIOD)
        if any(r.remark for r in held.students):
            return
        drafts = academics.remark_draft_input(session, teacher.ctx, section_id, CARD_PERIOD)
        usable = [s for s in drafts.students if s.phrase_draft]
        chosen = usable[: max(1, len(usable) * spec.remarks_share // 100)] if usable else []
        if not chosen:
            return
        out = report_cards.save_remarks(
            session,
            teacher.ctx,
            section_id,
            RemarksWrite(
                period=CARD_PERIOD,
                entries=[
                    RemarkIn(
                        student_id=s.student_id,
                        remark=academics.fill_remark_name(s.phrase_draft or "", s.first_name),
                        from_draft="phrase_bank",
                    )
                    for s in chosen
                ],
            ),
        )
        created["report_card_remarks"] += out.saved


def _ensure_report_cards(plan: TenantPlan, actors: ModuleActors, created: Counter[str]) -> None:
    _ensure_schemes(plan, actors.principal, created)
    _ensure_subject_mapping(plan, actors.exam_coordinator, created)
    if not _ensure_card_exam(plan, actors.exam_coordinator, created):
        return
    coordinator, principal = actors.exam_coordinator, actors.principal
    with tenant_session(plan.tenant_id, coordinator.user_id) as session:
        year = _year(session)
        sections = _sections(session, year.id)
        batches = {
            (b.section.id, b.period): b
            for b in report_cards.list_batches(session, coordinator.ctx, year.id).batches
        }
    for spec in CARD_SECTIONS:
        section_id = sections.get((spec.class_code, spec.section))
        if section_id is None:
            continue
        batch = batches.get((section_id, CARD_PERIOD))
        if batch is None:
            _ensure_remarks(plan, spec, section_id, created)
            with tenant_session(plan.tenant_id, coordinator.user_id) as session:
                detail = report_cards.generate(session, coordinator.ctx, section_id, CARD_PERIOD)
            created["report_card_batches"] += 1
            batch = detail
        if spec.approve and batch.status != "approved":
            with tenant_session(plan.tenant_id, principal.user_id) as session:
                report_cards.approve(
                    session, principal.ctx, batch.id, expected_version=batch.version
                )
            created["report_card_approvals"] += 1


# --- 4. attendance-shortage letters --------------------------------------------------------------


def _ensure_letters(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        if attendance_letters.list_letters(session, actor.ctx, year.id).items:
            return
        sections = sorted(
            (sid for (code, _), sid in _sections(session, year.id).items() if code == LETTER_CLASS),
            key=str,
        )
        for section_id in sections:
            view = eligibility.section_eligibility(session, actor.ctx, section_id)
            if not view.applies:
                return
            below = [
                s.student.student_id for s in view.students if s.status in ("at_risk", "short")
            ][:LETTERS]
            if not below:
                continue
            out = attendance_letters.issue_letters(
                session,
                actor.ctx,
                section_id,
                AttendanceLettersIn(student_ids=below, kind="below_threshold", delivery="handed"),
            )
            created["attendance_letters"] += len(out.letters)
            return


# --- 5. PTM --------------------------------------------------------------------------------------


def _meeting_day(
    session: Session,
    actor: Actor,
    section_id: uuid.UUID,
    year: AcademicYearOut,
    *,
    days_ahead: int,
    weekday: int | None,
) -> dt.date | None:
    earliest = academics.today_ist() + dt.timedelta(days=days_ahead)
    first: dt.date | None = None
    for month in _months(earliest, min(earliest + dt.timedelta(days=62), year.ends_on)):
        view = academics.attendance_month(session, actor.ctx, section_id, month)
        found = [d for d in view.working_days if earliest <= d <= year.ends_on]
        first = first or next(iter(found), None)
        wanted = [d for d in found if weekday is None or d.weekday() == weekday]
        if wanted:
            return wanted[0]
    return first


def ensure_ptm(
    plan: TenantPlan,
    actor: Actor,
    created: Counter[str],
    *,
    title: str = PTM_TITLE,
    class_code: str = PTM_CLASS,
    days_ahead: int = PTM_DAYS_AHEAD,
    weekday: int | None = None,
) -> None:
    """A Term 1 meeting for every section of ``class_code`` on the first working day at least
    ``days_ahead`` days ahead (on ``weekday`` when one comes in time), with a slot for every
    child (once per title). Also used by ``make seed-synthetic`` (FR-SEED-027)."""
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        if any(e.title == title for e in ptm.list_events(session, actor.ctx).items):
            return
        year = _year(session)
        sections = sorted(
            (name, sid)
            for (code, name), sid in _sections(session, year.id).items()
            if code == class_code
        )
        if not sections:
            return
        held_on = _meeting_day(
            session, actor, sections[0][1], year, days_ahead=days_ahead, weekday=weekday
        )
        if held_on is None:
            return
        event = ptm.create_event(
            session,
            actor.ctx,
            PtmEventWrite(
                title=title,
                period=CARD_PERIOD,
                held_on=held_on,
                starts_at=PTM_STARTS,
                ends_at=PTM_ENDS,
                slot_minutes=PTM_SLOT_MINUTES,
                section_ids=[sid for _, sid in sections],
            ),
        )
        created["ptm_events"] += 1
        for _, section_id in sections:
            out = ptm.generate_slots(session, actor.ctx, event.id, section_id, PtmSlotsGenerateIn())
            created["ptm_slots"] += sum(1 for s in out.students if s.slot_id is not None)


# --- 6. safety checks ----------------------------------------------------------------------------


def _ensure_checks(plan: TenantPlan, actor: Actor, lead: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        done = {e.kind for e in checks.entries(session, actor.ctx).items}
        today = checks.today(session)
        for spec in CHECKS:
            if spec.kind in done:
                continue
            checks.record(
                session,
                actor.ctx,
                CheckCreate.model_validate(
                    {
                        "kind": spec.kind,
                        "done_on": demo.weekday_before(today, spec.days_ago),
                        "led_by_membership_id": lead.ctx.membership_id,
                        "participants_count": spec.participants,
                        "duration_minutes": spec.minutes,
                        "result": spec.result,
                        "observations": spec.observations,
                    }
                ),
            )
            created["safety_checks"] += 1


# --- 7. policy -----------------------------------------------------------------------------------


def policy_pdf() -> bytes:
    """A one-page PDF that says what it is (synthetic, generated; no personal data)."""
    return one_page_pdf(
        "Sunrise Synthetic Demo School",
        "Use of AI tools by staff (demo policy)",
        "Synthetic sample for demonstrations. Not a real school policy.",
        "Use the AI features inside SchoolOS for school records.",
        "Never paste personal data into other AI tools.",
    )


def one_page_pdf(*lines: str) -> bytes:
    """Plain ASCII ``lines`` on one A4 page."""
    text = "BT /F1 12 Tf 72 760 Td 16 TL " + " ".join(f"({line}) '" for line in lines) + " ET"
    stream = text.encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for n, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n".encode()
    out += b"%%EOF\n"
    return bytes(out)


def _ensure_policy(
    plan: TenantPlan, actor: Actor, uploader: Uploader, created: Counter[str]
) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        if any(p.title == POLICY_TITLE for p in policies.library(session, actor.ctx).items):
            return
    data = policy_pdf()
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        presigned = documents.create_upload(
            session,
            actor.ctx,
            UploadCreate.model_validate(
                {
                    "filename": POLICY_FILENAME,
                    "content_type": "application/pdf",
                    "size_bytes": len(data),
                    "purpose": "policy",
                }
            ),
        )
        uploader(presigned, data, "application/pdf", POLICY_FILENAME)
        doc = documents.register_document(
            session,
            actor.ctx,
            DocumentCreate.model_validate(
                {"upload_id": presigned.upload_id, "title": POLICY_TITLE, "doc_type": "policy"}
            ),
        )
    if doc.current_version is None:
        raise DemoModulesError("the policy document has no version")
    # The worker scans every upload; the demo runs without one, so the scan runs here (same call).
    documents.scan_version(plan.tenant_id, doc.id, doc.current_version.id)
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        policies.create(
            session,
            actor.ctx,
            PolicyCreate(
                title=POLICY_TITLE,
                document_id=doc.id,
                ack_roles=list(POLICY_ROLES),
                notify=True,
            ),
        )
    created["policies"] += 1


# --- 8. exam seating -----------------------------------------------------------------------------


def _ensure_seating(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        exam = next(
            (
                e
                for e in academics.list_exams(session, actor.ctx)
                if e.name == academics_seeder.EXAM_NAME
            ),
            None,
        )
        if exam is None:
            return
        rooms = {r.name: r.id for r in exam_schedule.list_rooms(session, actor.ctx).items}
        if SEATING_ROOM.name not in rooms:
            rooms[SEATING_ROOM.name] = exam_schedule.create_room(
                session, actor.ctx, SEATING_ROOM
            ).id
            created["exam_rooms"] += 1
        schedule = exam_schedule.get_schedule(session, actor.ctx, exam.id)
        if not schedule.sessions or any(s.plan_id for s in schedule.sessions):
            return
        first = min(schedule.sessions, key=lambda s: (s.sits_on, s.session))
        order = [*(r.name for r in academics_seeder.ROOMS), SEATING_ROOM.name]
        exam_schedule.create_plan(
            session,
            actor.ctx,
            exam.id,
            SeatingPlanCreate(
                sits_on=first.sits_on,
                session=first.session,
                room_ids=[rooms[n] for n in order if n in rooms],
            ),
        )
        created["seating_plans"] += 1


# --- 9..11. fees: sponsor, sibling concession, follow-ups -----------------------------------------


@dataclass(frozen=True, slots=True)
class ClassXAccount:
    student_id: uuid.UUID
    account_id: uuid.UUID


def _class_x_accounts(plan: TenantPlan, actor: Actor) -> list[ClassXAccount]:
    """Current-year Class X fee accounts by admission number (as :mod:`demo_seeder` orders them)."""
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        class_id = _class_ids(session, ("X",)).get("X")
        if class_id is None:
            return []
        found = fees.search_accounts(session, actor.ctx, AccountSearch(class_id=class_id))
    found.sort(key=lambda a: (a.admission_no or "", str(a.account_id)))
    return [ClassXAccount(a.student_id, a.account_id) for a in found]


def _ensure_sponsor(
    plan: TenantPlan,
    actors: ModuleActors,
    accounts: Sequence[ClassXAccount],
    created: Counter[str],
) -> None:
    if len(accounts) <= SPONSOR_ACCOUNT:
        return
    acc, principal = actors.accountant, actors.principal
    with tenant_session(plan.tenant_id, acc.user_id) as session:
        sponsor = next(
            (s for s in fees.list_sponsors(session, acc.ctx) if s.name == SPONSOR_NAME), None
        )
        if sponsor is None:
            sponsor = fees.create_sponsor(
                session, acc.ctx, SponsorIn(name=SPONSOR_NAME, sponsor_type="alumni")
            )
            created["fee_sponsors"] += 1
        if fees.list_sponsorships(session, acc.ctx, sponsor_id=sponsor.id):
            return
        row = fees.request_sponsorship(
            session,
            acc.ctx,
            accounts[SPONSOR_ACCOUNT].account_id,
            SponsorshipCreate(
                sponsor_id=sponsor.id,
                basis="percent",
                value=SPONSOR_PERCENT,
                reason="Demo: merit scholarship from the alumni trust.",
            ),
        )
        created["fee_sponsorships"] += 1
    with tenant_session(plan.tenant_id, principal.user_id) as session:
        fees.approve_sponsorship(
            session, principal.ctx, row.id, DecisionIn(), expected_version=row.version
        )


def _ensure_sibling_concession(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        rule = fees.get_sibling_rule(session, actor.ctx)
        if not rule.configured:
            heads = [h.id for h in fees.list_heads(session, actor.ctx) if h.kind == "tuition"]
            if not heads:
                return
            fees.save_sibling_rule(
                session,
                actor.ctx,
                SiblingRuleIn(
                    enabled=True,
                    order_by="date_of_birth",
                    head_ids=heads,
                    tiers=[SiblingTierIn(from_position=2, basis="percent", value=SIBLING_PERCENT)],
                ),
                expected_version=None,
            )
            created["sibling_rules"] += 1
        found = fees.sibling_suggestions(session, actor.ctx, year.id)
        wanted = [s.account_id for s in found.suggestions if s.status == "suggested"]
        if not wanted:
            return
        out = fees.request_sibling_concessions(
            session,
            actor.ctx,
            SiblingRequestsIn(
                academic_year_id=year.id,
                account_ids=wanted,
                reason="Demo: second child of the family.",
            ),
        )
        created["sibling_concession_requests"] += len(out.requested)


def _ensure_followups(
    plan: TenantPlan, actor: Actor, accounts: Sequence[ClassXAccount], created: Counter[str]
) -> None:
    today = academics.today_ist()
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        for spec in FOLLOWUPS:
            if spec.account >= len(accounts):
                continue
            account_id = accounts[spec.account].account_id
            if fees.followup_log(session, actor.ctx, account_id).total:
                continue
            entry_on = demo.weekday_before(today, spec.days_ago)
            fees.record_followup(
                session,
                actor.ctx,
                account_id,
                FeeFollowupIn.model_validate(
                    {
                        "entry_on": entry_on,
                        "action": spec.action,
                        "outcome": spec.outcome,
                        "promised_by": (
                            None
                            if spec.promise_in_days is None
                            else today + dt.timedelta(days=spec.promise_in_days)
                        ),
                        "promised_amount": spec.amount,
                        "pause_until": (
                            None
                            if spec.pause_days is None
                            else today + dt.timedelta(days=spec.pause_days)
                        ),
                        "pause_reason": "hardship" if spec.pause_days is not None else None,
                    }
                ),
            )
            created["fee_followups"] += 1


# --- 12. early-warning evaluation ----------------------------------------------------------------


def _ensure_flags(plan: TenantPlan, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id) as session:
        created["insight_flags"] += insights.evaluate(session)


# --- entry point ---------------------------------------------------------------------------------


def prepare_school(plan: TenantPlan) -> dict[str, int]:
    """Step 1, before the T1 seeders: the class -> board map (their subject catalogue and exam
    schedule need each class's board), remark drafts from the phrase bank, and Ask on for this
    school (``ai_features_enabled`` and the ``kb.ask.enabled`` override; FR-DEMO-044)."""
    created: Counter[str] = Counter()
    _ensure_settings(plan, actors_for(plan).owner, created)
    _ensure_ask_flag(plan, created)
    return dict(created)


def seed_modules(plan: TenantPlan, *, uploader: Uploader | None) -> dict[str, int]:
    """Fill the newer modules of the seeded demo school ``plan``. ``uploader``: None skips the
    policy (``--no-documents``). Returns what was created (counts only)."""
    created: Counter[str] = Counter()
    actors = actors_for(plan)
    _ensure_attendance(plan, actors.office_admin, created)
    _ensure_report_cards(plan, actors, created)
    _ensure_letters(plan, actors.principal, created)
    ensure_ptm(plan, actors.office_admin, created, weekday=demo.SATURDAY)
    _ensure_checks(plan, actors.office_admin, actors.principal, created)
    if uploader is not None:
        _ensure_policy(plan, actors.principal, uploader, created)
    _ensure_seating(plan, actors.exam_coordinator, created)
    accounts = _class_x_accounts(plan, actors.accountant)
    _ensure_sponsor(plan, actors, accounts, created)
    _ensure_sibling_concession(plan, actors.accountant, created)
    _ensure_followups(plan, actors.accountant, accounts, created)
    _ensure_flags(plan, created)
    created["ask_documents_queued"] += knowledge.queue_unindexed_documents(plan.tenant_id)
    return {k: v for k, v in sorted(created.items()) if v}


def counts(tenant_id: uuid.UUID) -> dict[str, int]:
    """Rows of the newer modules the demo fills (their offboarding counters; counts only)."""
    with tenant_session(tenant_id) as session:
        found = {
            **admissions.tenant_data_counts(session),
            **staff.tenant_data_counts(session),
            **hpc.tenant_data_counts(session),
            **ptm.tenant_data_counts(session),
            **fees.tenant_data_counts(session),
        }
    return {table: n for table, n in sorted(found.items()) if n}


__all__ = [
    "ASK_FLAG",
    "CARD_SECTIONS",
    "CHECKS",
    "FOLLOWUPS",
    "DemoModulesError",
    "attendance_status",
    "class_teacher_ordinal",
    "counts",
    "ensure_ptm",
    "frequent_absentee",
    "one_page_pdf",
    "policy_pdf",
    "prepare_school",
    "section_attendance",
    "seed_modules",
]
