"""What makes the demo school's year hang together (wave V1; FR-SHW-020..026). NEVER real data.

A presenter shows several screens side by side, so what one says must be true on the next. The
steps here fill what the older seeders left empty, through the owning modules' public functions
as a synthetic member who holds the permission, like the rest of the demo. Idempotent.

1. **Fees paid during the year** (:func:`fee_history`; accountant): the payments of
   :func:`app.devtools.demo.payments`, on the day each was made, and those days closed. They run
   before the receipts of :mod:`app.devtools.finance_seeder`, so receipt numbers follow the dates.
   The fees module dates a receipt with its own clock and takes no date; its clock is set to the
   day with the seam its tests use (``app.fees._common.now``), only here and only in local/ci.
2. **Half-yearly marks** (exam coordinator): the papers of the exam schedule, a week after the
   exam; one paper is left for the subject teacher and two sections are not started.
3. **Who teaches what** (principal): one subject for each subject teacher in the two classes they
   have, so that Marks opens on their own papers.
4. **Correction requests** (office admin, principal; only with documents): two children whose date
   of birth differs between the register and Aadhaar, the birth certificate as evidence. One is
   approved, the school checked again for that child; one waits for the principal.
5. **Tasks** (principal): work for the office, accounts, exams and one class teacher that follows
   from what the other screens show.
"""

from __future__ import annotations

import datetime as dt
import random
import uuid
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from typing import Final
from unittest import mock
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.academics import exam_schedule, subject_catalogue
from app.academics import service as academics
from app.academics.schemas import MarkIn, MarksWrite
from app.academics.subject_schemas import AllocationIn, SectionAllocationsWrite
from app.changes import service as changes
from app.changes.schemas import ApproveIn, ChangeRequestCreate
from app.circulars import service as circulars
from app.circulars.schemas import TaskCreate
from app.core.db import tenant_session
from app.devtools import academics_seeder, demo, demo_modules, finance_seeder, seeder
from app.devtools.fake_ids import invalid_aadhaar_like
from app.devtools.finance_seeder import Actor
from app.devtools.plan import TenantPlan
from app.documents import service as documents
from app.documents.schemas import DocumentCreate, UploadCreate
from app.dq import service as dq
from app.dq.schemas import FindingFilters
from app.fees import _common as fees_common
from app.fees import service as fees
from app.fees.schemas import ReceiptCreate
from app.students import service as students
from app.students.schemas import RevealIn
from app.tenancy import service as tenancy

IST: Final = ZoneInfo("Asia/Kolkata")
TERM_AMOUNT: Final = sum((annual for *_, annual in finance_seeder.HEADS), Decimal(0)) / 2

# Half-yearly marks: the last two sections have none yet; one paper of one section is left for
# its class teacher or subject teacher (teacher6a.demo, subject1.demo) to enter live.
MARKS_NOT_STARTED: Final = 2
PAPER_LEFT: Final = ("VI", "A")
HALF_YEARLY_INDEX: Final = 2  # demo_mark: the same children stay weak

DOB_RULE: Final = "DQ-002"
REGISTER: Final = "admission_register"
AADHAAR_DOB: Final = "aadhaar_dob_as_printed"
EVIDENCE_TITLE: Final = "Birth certificate copy {n} (synthetic, demo)"


@dataclass(frozen=True, slots=True)
class TaskSpec:
    role: str
    title: str
    details: str
    due_in_days: int
    section: tuple[str, str] | None = None


# The first is late: its certificate ran out 15 days ago (demo.CERTIFICATES).
TASKS: Final = (
    TaskSpec(
        "office_admin",
        "Get the drinking water tested again",
        "The water safety certificate has run out. See Compliance certificates.",
        -2,
    ),
    TaskSpec(
        "accountant",
        "Call the family whose promise to pay has passed",
        "See Promises to pay. Write down what they say.",
        2,
    ),
    TaskSpec(
        "exam_coordinator",
        "Ask for the marks that are still missing",
        "Entry progress shows which sections have not started.",
        4,
    ),
    TaskSpec(
        "class_teacher",
        "Collect the signed correction slips",
        "Some parents have a slip for the Aadhaar centre. Ask for the updated copy.",
        5,
        ("VI", "A"),
    ),
)


# --- 1. fees paid during the year ----------------------------------------------------------------


@contextmanager
def _fees_clock(day: dt.date, hour: int) -> Iterator[None]:
    moment = dt.datetime.combine(day, dt.time(hour), IST)
    with mock.patch.object(fees_common, "now", return_value=moment):
        yield


def fee_history(
    plan: TenantPlan, actor: Actor, accounts: Sequence[uuid.UUID], created: Counter[str]
) -> None:
    """The payments of the days before this one (``finance_seeder.FeeHistory``)."""
    due = finance_seeder.due_dates(plan.current_year.starts_on.year)
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        planned = demo.payments(due, fees.today(session))
        if accounts and _receipts(session, actor, accounts[0]):
            return  # the receipts of the day are there: an earlier run did all of this
        held = {p.account: 0 for p in planned if p.account < len(accounts)}
        for account in held:
            held[account] = _receipts(session, actor, accounts[account])
    seen: Counter[int] = Counter()
    for spec in planned:
        if spec.account not in held:
            continue  # a smaller school
        seen[spec.account] += 1
        if seen[spec.account] <= held[spec.account]:
            continue
        stream = random.Random(f"demo-utr:{plan.code}:{spec}")  # noqa: S311 - fictional demo data
        with (
            _fees_clock(spec.paid_on, 11),
            tenant_session(plan.tenant_id, actor.user_id) as session,
        ):
            fees.issue_receipt(
                session,
                actor.ctx,
                ReceiptCreate.model_validate(
                    {
                        "account_id": accounts[spec.account],
                        "amount": TERM_AMOUNT,
                        "mode": spec.mode,
                        "utr": invalid_aadhaar_like(stream) if spec.mode == "upi_qr" else None,
                    }
                ),
            )
        created["fee_receipts"] += 1
    for day in sorted({p.paid_on for p in planned if p.account in held}):
        with (
            _fees_clock(day, 17),
            tenant_session(plan.tenant_id, actor.user_id) as session,
        ):
            if fees.daily_report(session, actor.ctx, day).closed is None:
                fees.close_day(session, actor.ctx, day)
                created["fee_day_closes"] += 1


def _receipts(session: Session, actor: Actor, account_id: uuid.UUID) -> int:
    page = fees.list_receipts(
        session,
        actor.ctx,
        receipt_date=None,
        mode=None,
        collected_by=None,
        status=None,
        account_id=account_id,
        limit=finance_seeder.LIST_LIMIT,
        cursor=None,
    )
    return len(page.data)


# --- 2. half-yearly marks ------------------------------------------------------------------------


def _ensure_half_yearly(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    if not demo.half_yearly_marked(plan.current_year.starts_on, academics.today_ist()):
        return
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
        schedule = exam_schedule.get_schedule(session, actor.ctx, exam.id)
        papers: dict[uuid.UUID, set[uuid.UUID]] = {}
        for entry in schedule.entries:
            papers.setdefault(entry.class_id, set()).add(entry.subject_id)
        subjects = {c.class_id: c.subjects for c in schedule.classes}
        sections = _sections(session, demo.MARKS_CLASSES)
        for (code, name), class_id, section_id in sections[:-MARKS_NOT_STARTED]:
            grid = academics.section_marks(session, actor.ctx, section_id, exam.id)
            if grid.subjects or not grid.students:
                continue  # entered on an earlier run
            wanted = [s for s in subjects.get(class_id, []) if s.id in papers.get(class_id, set())]
            if (code, name) == PAPER_LEFT:
                wanted = wanted[1:]
            entries = []
            for row in grid.students:
                pupil = row.student
                key = f"{plan.tenant_id}:{pupil.admission_no or pupil.student_id}"
                for subject in wanted:
                    mark = demo.demo_mark(key, HALF_YEARLY_INDEX, subject.name)
                    entries.append(
                        MarkIn(
                            student_id=pupil.student_id,
                            subject=subject.name,
                            subject_id=subject.id,
                            max_marks=demo.MARKS_MAX,
                            marks=mark.marks,
                            absent=mark.absent,
                        )
                    )
            if entries:
                out = academics.record_marks(
                    session, actor.ctx, section_id, exam.id, MarksWrite(entries=entries)
                )
                created["marks"] += out.written


def _sections(
    session: Session, codes: Sequence[str]
) -> list[tuple[tuple[str, str], uuid.UUID, uuid.UUID]]:
    """``((class code, section), class id, section id)`` of the current year, in order."""
    year = tenancy.get_current_academic_year(session)
    if year is None:
        raise demo_modules.DemoModulesError("the school has no current academic year")
    classes = {c.id: c.code for c in tenancy.list_classes(session) if c.code in codes}
    found = [
        ((classes[s.class_id], s.name), s.class_id, s.id)
        for s in tenancy.list_sections(session, academic_year_id=year.id, include_archived=False)
        if s.class_id in classes
    ]
    return sorted(found, key=lambda row: (codes.index(row[0][0]), row[0][1]))


# --- 3. who teaches what -------------------------------------------------------------------------


def _ensure_allocations(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    teachers = [s for s in plan.staff if s.role == "teacher"]
    members = {
        s.ordinal: seeder.actor(plan, "teacher", ordinal=s.ordinal).ctx.membership_id
        for s in teachers
    }
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        for (code, _name), _class_id, section_id in _sections(session, demo.MARKS_CLASSES):
            held = subject_catalogue.section_allocations(session, actor.ctx, section_id)
            active = [s for s in held.subjects if not s.retired]
            if held.allocations or not active:
                continue
            wanted = [
                AllocationIn(
                    subject_id=active[(t.ordinal - 1) % len(active)].id,
                    membership_id=member,
                )
                for t in teachers
                if code in t.classes and (member := members[t.ordinal]) is not None
            ]
            if wanted:
                subject_catalogue.set_section_allocations(
                    session, actor.ctx, section_id, SectionAllocationsWrite(allocations=wanted)
                )
                created["subject_allocations"] += len(wanted)


# --- 4. correction requests ----------------------------------------------------------------------


def _evidence(plan: TenantPlan, actor: Actor, uploader: demo_modules.Uploader, n: int) -> uuid.UUID:
    data = demo_modules.one_page_pdf(
        demo.DEMO_SCHOOL_NAME,
        "Copy of a birth certificate (synthetic sample for demonstrations)",
        # The number also keeps two copies apart: the same file twice is refused.
        f"Copy {n}. Not a real certificate. It names no child.",
    )
    title = EVIDENCE_TITLE.format(n=n)
    filename = f"demo-birth-certificate-{n}.pdf"
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        presigned = documents.create_upload(
            session,
            actor.ctx,
            UploadCreate.model_validate(
                {
                    "filename": filename,
                    "content_type": "application/pdf",
                    "size_bytes": len(data),
                    "purpose": "evidence",
                }
            ),
        )
        uploader(presigned, data, "application/pdf", filename)
        doc = documents.register_document(
            session,
            actor.ctx,
            DocumentCreate.model_validate(
                {"upload_id": presigned.upload_id, "title": title, "doc_type": "evidence"}
            ),
        )
    if doc.current_version is None:
        raise demo_modules.DemoModulesError("the evidence document has no version")
    documents.scan_version(plan.tenant_id, doc.id, doc.current_version.id)
    return doc.id


def _ensure_corrections(
    plan: TenantPlan, office: Actor, uploader: demo_modules.Uploader, created: Counter[str]
) -> None:
    with tenant_session(plan.tenant_id, office.user_id) as session:
        if changes.list_requests(session, office.ctx, limit=1).data:
            return
        page = dq.list_findings(session, office.ctx, FindingFilters(rule_id=[DOB_RULE]))
    for n, finding in enumerate(page.data[:2], start=1):
        evidence_id = _evidence(plan, office, uploader, n)
        with tenant_session(plan.tenant_id, office.user_id) as session:
            printed = students.reveal_sensitive(  # audited, as when the office opens it
                session, office.ctx, finding.student.id, RevealIn(attribute_key=AADHAAR_DOB)
            )
            request = changes.submit(
                session,
                office.ctx,
                ChangeRequestCreate.model_validate(
                    {
                        "student_id": finding.student.id,
                        "attribute_key": "dob",
                        "target_source": REGISTER,
                        "new_value_date": printed.value,
                        "reason": "Demo: copied wrongly into the register. The birth "
                        "certificate and Aadhaar agree.",
                        "evidence_document_id": evidence_id,
                    }
                ),
            )
        created["change_requests"] += 1
        if n > 1:
            return  # this one waits for the principal
        principal = seeder.actor(plan, "principal")  # approving needs a recent sign-in
        with tenant_session(plan.tenant_id, principal.user_id) as session:
            changes.approve(
                session,
                principal.ctx,
                request.id,
                ApproveIn(note="Demo: checked against the birth certificate."),
                expected_version=request.version,
            )
        with tenant_session(plan.tenant_id, office.user_id) as session:
            dq.run_checks(session, office.ctx, student_ids=[finding.student.id])
        created["change_request_approvals"] += 1


# --- 5. tasks ------------------------------------------------------------------------------------


def _ensure_tasks(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    today = academics.today_ist()
    owners: list[tuple[TaskSpec, uuid.UUID | None]] = []
    for spec in TASKS:
        ordinal = demo_modules.class_teacher_ordinal(plan, *spec.section) if spec.section else 1
        owners.append((spec, seeder.actor(plan, spec.role, ordinal=ordinal).ctx.membership_id))
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        given = circulars.list_tasks(
            session,
            actor.ctx,
            view="all",
            status=None,
            due=None,
            owner=None,
            document_id=None,
            limit=finance_seeder.LIST_LIMIT,
            cursor=None,
        )
        held = {t.title for t in given.data}
        for spec, owner in owners:
            if spec.title in held or owner is None:
                continue
            circulars.create_task(
                session,
                actor.ctx,
                TaskCreate(
                    title=spec.title,
                    details=spec.details,
                    owner_membership_id=owner,
                    due_on=today + dt.timedelta(days=spec.due_in_days),
                ),
            )
            created["tasks"] += 1


# --- entry point ---------------------------------------------------------------------------------


def seed_story(plan: TenantPlan, *, uploader: demo_modules.Uploader | None) -> dict[str, int]:
    """Steps 2 to 5, after the exam schedule exists and before the early-warning rules run.
    ``uploader``: None skips the correction requests (``--no-documents``: a correction needs
    evidence). Returns what was created (counts only)."""
    created: Counter[str] = Counter()
    principal = seeder.actor(plan, "principal")
    _ensure_half_yearly(plan, seeder.actor(plan, "exam_coordinator"), created)
    _ensure_allocations(plan, principal, created)
    if uploader is not None:
        _ensure_corrections(plan, seeder.actor(plan, "office_admin"), uploader, created)
    _ensure_tasks(plan, principal, created)
    return {k: v for k, v in sorted(created.items()) if v}


__all__ = ["TASKS", "fee_history", "seed_story"]
