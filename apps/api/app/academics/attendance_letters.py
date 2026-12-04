"""Attendance-shortage parent letters (FT-07; FR-ATT-061..FR-ATT-080; US-4701..US-4705; lead
defaults, PO to confirm).

**What.** From the board attendance eligibility list (``app.academics.eligibility``) the school
issues a printable letter per chosen student and keeps the **append-only letter register**
(``sis.attendance_letters``): one row per letter with the figures printed on it as of a date
(attendance %, days attended of days counted, the threshold, the counting window and its cut-off,
the eligibility status), the letter kind, how it was delivered, who issued it and when. Nothing is
sent automatically: a person issues every letter (FR-ATT-061).

**Kinds (FR-ATT-062).** ``watch`` for a student close to the threshold (status ``watch``),
``below_threshold`` for one below it (``at_risk`` or ``short``) and ``final_notice`` for one
below it before the cut-off (refused after the window's end, 422 ``after_cutoff``). A student of
another status, without counted days or outside the section answers 422
``letter_not_applicable`` / ``student_not_found``; a section outside the rule 422
``eligibility_not_applied``.

**Text (FR-ATT-064, FR-ATT-066).** ``attendance_letters.yaml`` (versioned; ``text_version`` is
kept on each letter): plain and factual, the % and the board's rule as the school understands it,
an invitation to meet the class teacher; never a threat (the loader refuses words such as
"barred"). The A4 pages (:mod:`app.academics.attendance_letters_page`) print the school
letterhead fields that are filled in.

**Scope (SEC-015, invariant 3).** Issuing needs ``attendance_eligibility.manage`` (school-wide).
Reading and printing need ``attendance_eligibility.read`` (class teachers: their sections; 404
for any other). The WhatsApp message (FR-ATT-071) is sent by ``app.messaging.sends`` through
:func:`letter_message_audience`.

**Audit and logs.** ``attendance_letter.issued`` per letter (ids and codes), and each print
(``attendance_letter.printed``, ``attendance_letters.batch_printed``) in the same transaction.
Logs carry ids and counts only (invariant 5). Information only: nothing here blocks an admit
card or an exam (owner decision D16) and nothing feeds the early-warning scores (invariant 14).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from sqlalchemy.orm import Session

from app.academics import attendance_letters_page as page
from app.academics import attendance_letters_repository as lrepo
from app.academics import eligibility
from app.academics.attendance_letters_config import LetterTexts, fill, load_letters
from app.academics.attendance_letters_schemas import (
    AttendanceLetterBatchOut,
    AttendanceLetterDeliveryOut,
    AttendanceLetterKindOut,
    AttendanceLetterOut,
    AttendanceLettersIn,
    AttendanceLettersOut,
)
from app.academics.eligibility_schemas import EligibilitySectionOut
from app.academics.models import AttendanceLetterRow
from app.academics.schemas import RecordSectionOut, RosterStudentOut
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.scope import ensure_section_visible, visible_sections
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.identity import service as identity
from app.students import service as students
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearOut
from app.tenancy.schemas import SectionOut as TenancySection

log = get_logger(__name__)

READ: Final = eligibility.READ
MANAGE: Final = eligibility.MANAGE
RESOURCE: Final = "attendance_letter"
BATCH_RESOURCE: Final = "attendance_letter_batch"


def texts() -> LetterTexts:
    return load_letters()


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _audit(
    session: Session,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    summary: Mapping[str, Any],
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=summary,
        actor_type="user",
        request_id=_request_id(),
    )


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _fmt(day: dt.date) -> str:
    return day.strftime("%d %b %Y")


def _pct(value: float | Decimal) -> str:
    return f"{float(value):.1f}"


def _kinds_out() -> list[AttendanceLetterKindOut]:
    return [
        AttendanceLetterKindOut(
            code=code,
            label=kind.label,
            statuses=list(kind.statuses),
            before_cutoff_only=kind.before_cutoff_only,
        )
        for code, kind in texts().kinds.items()
    ]


def _deliveries_out() -> list[AttendanceLetterDeliveryOut]:
    return [AttendanceLetterDeliveryOut(code=d.key, label=d.label) for d in texts().deliveries]


# --- sections and students ------------------------------------------------------------------------


def _labels(session: Session) -> tuple[dict[uuid.UUID, TenancySection], dict[uuid.UUID, str]]:
    sections = {s.id: s for s in tenancy.list_sections(session, include_archived=True)}
    codes = {c.id: c.code for c in tenancy.list_classes(session, include_archived=True)}
    return sections, codes


def _section_out(
    section_id: uuid.UUID,
    year_id: uuid.UUID,
    sections: Mapping[uuid.UUID, TenancySection],
    codes: Mapping[uuid.UUID, str],
) -> RecordSectionOut:
    section = sections.get(section_id)
    if section is None:  # pragma: no cover - composite FK
        return RecordSectionOut(
            id=section_id, class_id=section_id, academic_year_id=year_id, label="?"
        )
    return RecordSectionOut(
        id=section.id,
        class_id=section.class_id,
        academic_year_id=section.academic_year_id,
        label=f"{codes.get(section.class_id, '?')}-{section.name}",
    )


def _students(
    session: Session, rows: Sequence[AttendanceLetterRow]
) -> dict[uuid.UUID, RosterStudentOut]:
    """Names, admission and roll numbers of the letters' students (the caller already reached
    their sections)."""
    ids = list(dict.fromkeys(r.student_id for r in rows))
    if not ids:
        return {}
    section_of = {r.student_id: r.section_id for r in rows}
    values = students.canonical_values(session, ids, ["full_name", "admission_no"])
    # The number in the section of the letter, also after the student moved on (FR-QA5-068).
    enrolments = students.enrolment_histories(session, ids)
    out: dict[uuid.UUID, RosterStudentOut] = {}
    for sid in ids:
        vals = values.get(sid, {})
        name, adm = vals.get("full_name"), vals.get("admission_no")
        roll = next(
            (
                e.roll_no
                for e in reversed(enrolments.get(sid, []))
                if e.section_id == section_of.get(sid)
            ),
            None,
        )
        out[sid] = RosterStudentOut(
            student_id=sid,
            full_name=name.value if name else None,
            admission_no=adm.value if adm else None,
            roll_no=roll,
        )
    return out


def _roll_key(student: RosterStudentOut) -> tuple[int, int, str, str]:
    folded = (student.full_name or "").casefold()
    roll = (student.roll_no or "").strip()
    if not roll:
        return (2, 0, "", folded)
    if roll.isdecimal():
        return (0, int(roll), roll, folded)
    return (1, 0, roll.casefold(), folded)


def _out(session: Session, rows: Sequence[AttendanceLetterRow]) -> list[AttendanceLetterOut]:
    if not rows:
        return []
    sections, codes = _labels(session)
    roster = _students(session, rows)
    names = {
        u: ref[1]
        for u, ref in identity.members_for_users(session, {r.issued_by for r in rows}).items()
    }
    kinds = texts().kinds
    return [
        AttendanceLetterOut(
            id=r.id,
            batch_id=r.batch_id,
            academic_year_id=r.academic_year_id,
            student=roster[r.student_id],
            section=_section_out(r.section_id, r.academic_year_id, sections, codes),
            board=r.board,
            kind=r.kind,
            kind_label=kinds[r.kind].label if r.kind in kinds else r.kind,
            delivery=r.delivery,
            as_of=r.as_of,
            percent=float(r.percent),
            attended_days=r.attended_days,
            counted_days=r.counted_days,
            threshold_percent=r.threshold_percent,
            window_starts_on=r.window_starts_on,
            cutoff_on=r.cutoff_on,
            status=r.status,
            rule_version=r.rule_version,
            text_version=r.text_version,
            issued_by_name=names.get(r.issued_by),
            issued_at=r.issued_at,
        )
        for r in rows
    ]


def _visible(session: Session, ctx: UserContext, rows: Sequence[AttendanceLetterRow]) -> None:
    """404 unless the caller reaches the section of every row (SEC-015)."""
    sections, _ = _labels(session)
    for section_id in {r.section_id for r in rows}:
        section = sections.get(section_id)
        if section is None:  # pragma: no cover - composite FK
            raise NotFound("Letter not found")
        try:
            ensure_section_visible(ctx, READ, section)
        except NotFound:
            raise NotFound("Letter not found") from None


# --- issuing (FR-ATT-061..FR-ATT-063) -------------------------------------------------------------


def _check_issue(
    view: EligibilitySectionOut, data: AttendanceLettersIn, today: Any
) -> list[dict[str, str]]:
    kind = texts().kinds[data.kind]
    errors: list[dict[str, str]] = []
    if not view.applies:
        return [_error("section_id", "eligibility_not_applied")]
    if kind.before_cutoff_only and today > view.ends_on:
        errors.append(_error("kind", "after_cutoff"))
    found = {s.student.student_id: s for s in view.students}
    for i, sid in enumerate(data.student_ids):
        row = found.get(sid)
        if row is None:
            errors.append(_error(f"student_ids.{i}", "student_not_found"))
        elif row.status not in kind.statuses or row.percent is None or row.counted_days <= 0:
            errors.append(_error(f"student_ids.{i}", "letter_not_applicable"))
    return errors


def issue_letters(
    session: Session, ctx: UserContext, section_id: uuid.UUID, data: AttendanceLettersIn
) -> AttendanceLetterBatchOut:
    """Issue one letter per chosen student of the section, with today's figures
    (``attendance_eligibility.manage``; FR-ATT-061..FR-ATT-063). 404 for a section the caller does
    not reach; 422 ``eligibility_not_applied``, ``student_not_found``, ``letter_not_applicable``,
    ``after_cutoff``, ``duplicate_student``. Audit ``attendance_letter.issued`` per letter."""
    if len(set(data.student_ids)) != len(data.student_ids):
        raise ValidationFailed([_error("student_ids", "duplicate_student")])
    view = eligibility.section_eligibility(session, ctx, section_id)
    today = eligibility.today_ist()
    errors = _check_issue(view, data, today)
    if errors:
        raise ValidationFailed(errors[:20])
    rule, all_rules, letters = eligibility.board_rule(), eligibility.rules(), texts()
    found = {s.student.student_id: s for s in view.students}
    batch_id = new_id()
    values: list[dict[str, Any]] = []
    for sid in data.student_ids:
        s = found[sid]
        assert s.percent is not None  # noqa: S101 - checked by _check_issue
        values.append(
            {
                "id": new_id(),
                "academic_year_id": view.section.academic_year_id,
                "batch_id": batch_id,
                "student_id": sid,
                "section_id": view.section.id,
                "board": eligibility.BOARD,
                "kind": data.kind,
                "delivery": data.delivery,
                "as_of": view.counted_to,
                "percent": Decimal(_pct(s.percent)),
                "attended_days": min(s.attended, 366),
                "counted_days": min(s.counted_days, 366),
                "threshold_percent": rule.threshold_percent,
                "window_starts_on": view.starts_on,
                "cutoff_on": view.ends_on,
                "status": s.status,
                "rule_version": all_rules.rule_version,
                "text_version": letters.text_version,
                "issued_by": ctx.user_id,
            }
        )
    rows = lrepo.insert_letters(session, values)
    for row in rows:
        _audit(
            session,
            "attendance_letter.issued",
            RESOURCE,
            row.id,
            {
                "batch_id": str(batch_id),
                "student_id": str(row.student_id),
                "section_id": str(row.section_id),
                "kind": row.kind,
                "delivery": row.delivery,
                "status": row.status,
                "as_of": row.as_of.isoformat(),
                "text_version": row.text_version,
            },
        )
    log.info("academics.attendance_letters_issued", resource_id=batch_id, count=len(rows))
    return AttendanceLetterBatchOut(
        batch_id=batch_id,
        section=view.section,
        kind=data.kind,
        delivery=data.delivery,
        as_of=view.counted_to,
        letters=sorted(_out(session, rows), key=lambda r: _roll_key(r.student)),
    )


# --- the register (FR-ATT-067, FR-ATT-068) --------------------------------------------------------


def _year(session: Session, year_id: uuid.UUID | None) -> AcademicYearOut:
    if year_id is not None:
        try:
            return tenancy.get_academic_year(session, year_id)
        except NotFound:
            raise NotFound("Academic year not found") from None
    year = tenancy.get_current_academic_year(session)
    if year is None:
        raise Conflict("Set the current academic year first.", code="no_current_year")
    return year


def list_letters(
    session: Session,
    ctx: UserContext,
    year_id: uuid.UUID | None = None,
    *,
    section_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
) -> AttendanceLettersOut:
    """The year's letter register, newest first (``attendance_eligibility.read``; class
    teachers: their sections; FR-ATT-067). Filters by section, student or issue. 409
    ``no_current_year``; 404 for a section the caller does not reach."""
    year = _year(session, year_id)
    reach: set[uuid.UUID] | None = None
    if not ctx.scope_for(READ).school_wide:
        sections = tenancy.list_sections(session, academic_year_id=year.id, include_archived=True)
        reach = {s.id for s in visible_sections(ctx, READ, sections)}
    if section_id is not None and reach is not None and section_id not in reach:
        raise NotFound("Section not found")
    rows, total = lrepo.letters(
        session,
        year.id,
        section_ids=reach,
        section_id=section_id,
        student_id=student_id,
        batch_id=batch_id,
        limit=texts().limits.max_letters_listed,
    )
    return AttendanceLettersOut(
        academic_year_id=year.id,
        items=_out(session, rows),
        total=total,
        truncated=total > len(rows),
        kinds=_kinds_out(),
        deliveries=_deliveries_out(),
    )


def _letter(session: Session, ctx: UserContext, letter_id: uuid.UUID) -> AttendanceLetterRow:
    row = lrepo.get_letter(session, letter_id)
    if row is None:
        raise NotFound("Letter not found")
    _visible(session, ctx, [row])
    return row


def get_letter(session: Session, ctx: UserContext, letter_id: uuid.UUID) -> AttendanceLetterOut:
    """One letter of the register (``attendance_eligibility.read``). 404 for another school's
    letter or a section the caller does not reach."""
    return _out(session, [_letter(session, ctx, letter_id)])[0]


def _batch(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> list[AttendanceLetterRow]:
    rows = lrepo.batch_letters(session, batch_id, limit=texts().limits.max_batch_print)
    if not rows:
        raise NotFound("Letters not found")
    _visible(session, ctx, rows)
    return rows


# --- printing (FR-ATT-064, FR-ATT-065) ------------------------------------------------------------


def _letterhead(session: Session) -> page.Letterhead:
    tenant = tenancy.get_tenant(session)
    head = tenant.settings.certificate_letterhead
    return page.Letterhead(
        name=tenant.name,
        address=head.address_en or "",
        affiliation=head.affiliation or "",
        place=head.place or "",
    )


def letter_values(letter: AttendanceLetterOut) -> dict[str, str]:
    """The placeholders of ``attendance_letters.yaml`` for one letter."""
    return {
        "student": letter.student.full_name or "your child",
        "section": letter.section.label,
        "admission_no": letter.student.admission_no or "",
        "percent": _pct(letter.percent),
        "attended": str(letter.attended_days),
        "counted": str(letter.counted_days),
        "as_of": _fmt(letter.as_of),
        "window_start": _fmt(letter.window_starts_on),
        "cutoff": _fmt(letter.cutoff_on),
        "threshold": str(letter.threshold_percent),
        "board": letter.board,
    }


def _page(letter: AttendanceLetterOut) -> page.LetterPage:
    cfg = texts()
    kind = cfg.kinds[letter.kind]
    values = letter_values(letter)
    issued = _fmt(letter.issued_at.astimezone(eligibility.IST).date())
    return page.LetterPage(
        reference=f"AL/{letter.issued_at.year}/{str(letter.id)[-8:].upper()}",
        issued_on=issued,
        student=values["student"],
        section=letter.section.label,
        admission_no=values["admission_no"],
        title=fill(kind.title, values),
        paragraphs=[fill(p, values) for p in kind.paragraphs],
        figures=[
            (
                "School days counted",
                f"{values['counted']} ({values['window_start']} to {values['as_of']})",
            ),
            ("Days attended (present or late)", values["attended"]),
            ("Attendance", f"{values['percent']}%"),
            (
                f"{letter.board} threshold",
                f"{values['threshold']}%, counted up to {values['cutoff']}",
            ),
        ],
        invitation=fill(cfg.invitation, values),
        note=fill(cfg.note, values),
        greeting=cfg.greeting,
        closing=cfg.closing,
        signatures=cfg.signatures,
        footer=f"Issued from SchoolOS on {issued} ({cfg.delivery_label(letter.delivery).lower()}; "
        f"letter text version {letter.text_version}, rule version {letter.rule_version}).",
    )


def letter_page(session: Session, ctx: UserContext, letter_id: uuid.UUID) -> str:
    """One letter as an A4 page (FR-ATT-064). Audited ``attendance_letter.printed``."""
    letter = _out(session, [_letter(session, ctx, letter_id)])[0]
    html = page.render_letters(
        f"Attendance letter {letter.section.label}", _letterhead(session), [_page(letter)]
    )
    _audit(session, "attendance_letter.printed", RESOURCE, letter.id, {"kind": letter.kind})
    log.info("academics.attendance_letter_printed", resource_id=letter.id)
    return html


def batch_page(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> str:
    """The letters of one issue (one section), one A4 page each in roll order (FR-ATT-065).
    Audited ``attendance_letters.batch_printed``."""
    letters = sorted(
        _out(session, _batch(session, ctx, batch_id)), key=lambda r: _roll_key(r.student)
    )
    html = page.render_letters(
        f"Attendance letters {letters[0].section.label}",
        _letterhead(session),
        [_page(letter) for letter in letters],
    )
    _audit(
        session,
        "attendance_letters.batch_printed",
        BATCH_RESOURCE,
        batch_id,
        {"letters": len(letters), "section_id": str(letters[0].section.id)},
    )
    log.info("academics.attendance_letters_printed", resource_id=batch_id, count=len(letters))
    return html


# --- the WhatsApp message (other modules; FR-ATT-071..FR-ATT-075) ---------------------------------


@dataclass(frozen=True, slots=True)
class LetterMessage:
    letter_id: uuid.UUID
    student_id: uuid.UUID
    percent: str
    """``68.4``: the attendance % printed on the letter."""
    as_of: str
    """``13 Nov 2026``: the date the figures are counted to."""
    as_of_on: dt.date


@dataclass(frozen=True, slots=True)
class LetterAudience:
    batch_id: uuid.UUID
    section_id: uuid.UUID
    letters: tuple[LetterMessage, ...]
    """The batch's letters recorded as delivered by WhatsApp."""
    other_letters: int
    """The batch's letters handed or posted (no message)."""


def letter_message_audience(
    session: Session, ctx: UserContext, batch_id: uuid.UUID
) -> LetterAudience:
    """For ``app.messaging.sends``: the batch's letters delivered by WhatsApp, with only the %
    and the as-of date each message carries (no name). ``attendance_eligibility.read`` in the
    batch's section; 404 otherwise."""
    if not ctx.has(READ):
        raise NotFound("Letters not found")
    rows = _batch(session, ctx, batch_id)
    picked = tuple(
        LetterMessage(
            letter_id=r.id,
            student_id=r.student_id,
            percent=_pct(r.percent),
            as_of=_fmt(r.as_of),
            as_of_on=r.as_of,
        )
        for r in rows
        if r.delivery == "whatsapp"
    )
    return LetterAudience(
        batch_id=batch_id,
        section_id=rows[0].section_id,
        letters=picked,
        other_letters=len(rows) - len(picked),
    )


# --- other modules --------------------------------------------------------------------------------


def export_tables(session: Session) -> list[Any]:
    """Worker only: the letter register for the full data export (``app.admin``)."""
    return lrepo.export_tables(session)


__all__ = [
    "MANAGE",
    "READ",
    "LetterAudience",
    "LetterMessage",
    "batch_page",
    "export_tables",
    "get_letter",
    "issue_letters",
    "letter_message_audience",
    "letter_page",
    "letter_values",
    "list_letters",
    "texts",
]
