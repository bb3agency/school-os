"""Admissions desk: the staff-entered enquiry register (ADR-0061; FR-ENQ-001..FR-ENQ-040;
docs/05 §16.11). Other modules call only this module.

- **Switch (FR-ENQ-001).** The school setting ``admissions_enabled`` (default off) shows the
  module; while it is off every route answers 404 ``module_hidden`` and the jobs skip the school.
- **Data class "prospective families" (ADR-0061).** Staff enter every enquiry (no public form):
  the child's first name, the class and year sought, the guardian's name and phone (C3:
  encrypted with the school's key; the phone also as a blind index comparable with guardians'
  phones, and its last four digits), the source, short notes (Aadhaar-checked). Purpose:
  admission follow-up only (invariant 14: no marketing analytics on identifiable data, no
  sharing); reports are counts.
- **Pipeline (FR-ENQ-006..FR-ENQ-010).** new → contacted → visit scheduled → visited →
  application → interaction scheduled → offered → admission fee paid → admitted, plus
  closed-lost with a reason code. Staff move an enquiry to any open stage (or back); admitted
  only through :func:`admit`.
- **Duplicates and siblings (FR-ENQ-012..FR-ENQ-015).** An enquiry with the same phone (blind
  index) or a similar child's first name for the same class and year (``app.dq`` name matching)
  is shown as a possible duplicate; staff may mark it, nothing is merged. A phone that matches a
  current guardian suggests a sibling; staff confirm the link.
- **Follow-ups (FR-ENQ-016..FR-ENQ-019).** Assignment, follow-up dates, call outcomes; a daily
  in-app reminder (counts, no names) to the assigned member or the holders of
  ``admissions.manage``.
- **WhatsApp (FR-ENQ-020..FR-ENQ-023).** One utility template only, the appointment
  confirmation, to the number the family gave and agreed to for it (recorded on the enquiry).
- **Admit (FR-ENQ-024..FR-ENQ-030).** Creates the student through ``students.service`` with the
  admission register values (BR-01: the register is the legal anchor; values are recorded
  unverified, nothing existing is changed), the guardian (or links the confirmed sibling's), and
  with fees on the admission fee receipt through ``fees.service``; the enquiry keeps the link.
- **Retention (FR-ENQ-036, FR-ENQ-037).** Enquiries not admitted are deleted
  ``retention_days`` after the season closes; admitted ones lose their contact fields then.
  Legal holds are asked first (ADR-0059).
- **Audit (FR-ENQ-038).** Every write in the same transaction: ids, codes and field names only,
  never names, phone numbers or notes.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.admissions import repository as repo
from app.admissions.config import (
    APPOINTMENT_STAGES,
    CLOSED,
    LOST_REASONS,
    SOURCES,
    STAGES,
    load_config,
)
from app.admissions.models import AdmissionEnquiry as Row
from app.admissions.models import AdmissionEnquiryEvent as Event
from app.admissions.schemas import (
    AdmitIn,
    AdmitOut,
    AdmitPreviewOut,
    CallLogIn,
    ClassRowOut,
    ClassSeatsOut,
    CountOut,
    DuplicateCheckIn,
    DuplicateCheckOut,
    DuplicateIn,
    DuplicateOut,
    EnquiryCreate,
    EnquiryDetailOut,
    EnquiryFields,
    EnquiryOut,
    EnquiryPage,
    EnquirySearchIn,
    EnquiryUpdate,
    EventOut,
    FollowUpState,
    MemberRefOut,
    OverdueRowOut,
    OverviewOut,
    PlanChoiceOut,
    ReportOut,
    SectionChoiceOut,
    SiblingChildOut,
    SiblingOut,
    SourceRowOut,
    StageIn,
    WeekRowOut,
    YearOut,
)
from app.audit import service as audit
from app.authz.context import UserContext
from app.core import holds
from app.core import purge as purging
from app.core.crypto import ciphertext_key_version
from app.core.db import context_free_session, tenant_session
from app.core.errors import Conflict, Forbidden, NotFound, PreconditionFailed, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.core.records import RecordTable
from app.core.redaction import contains_full_aadhaar
from app.core.subjects import ErasureOutcome, ReportSection, Subject
from app.core.textnorm import comparison_key
from app.dq import service as dq
from app.fees import service as fees
from app.identity import service as identity
from app.messaging import service as messaging
from app.notifications import service as notifications
from app.ops import service as ops
from app.students import crypto
from app.students import rotation as key_rotation
from app.students import service as students
from app.students.definitions import normalize_phone
from app.students.schemas import GuardianCreate, Relationship, StudentCreate, ValueIn
from app.tenancy import service as tenancy

READ: Final = "admissions.read"
MANAGE: Final = "admissions.manage"
ADMIT: Final = "admissions.admit"
REPORTS: Final = "admissions.reports"
MODULE: Final = "admissions"
RESOURCE: Final = "admission_enquiry"
TABLE: Final = "sis.admission_enquiries"
NAME_COLUMN: Final = "guardian_name_ciphertext"
PHONE_COLUMN: Final = "phone_ciphertext"
TEMPLATE: Final = "admission_appointment"
SOURCE_TYPE: Final = "admission_enquiry"
REMINDER_TEMPLATE: Final = "admissions.follow_up.due"
CONFIRM_EVENT: Final = "admissions.confirmation"
CONFIRM_TASK: Final = "admissions.send_confirmation"
PURGE_JOB: Final = "admissions.purge_closed"
RECORD_CLASS: Final = "admission_enquiries"
ERASED_EVENT: Final = "admissions.subject_erased"
IST: Final = ZoneInfo("Asia/Kolkata")
MANAGERS = notifications.PermissionSelector(MANAGE)
STUDENT_CREATE: Final = "student.create"
STUDENT_UPDATE: Final = "student.update_nonidentity"
APPOINTMENT_PHRASES: Final = {"visit": "school visit", "interaction": "admission interaction"}
PURGE_BATCH: Final = 200
OVERDUE_LIST_LIMIT: Final = 100

log = get_logger(__name__)


class ModuleHidden(NotFound):
    code = "module_hidden"

    def __init__(self) -> None:
        super().__init__("The admissions desk is switched off for this school.")


class EnquiryNotFound(NotFound):
    def __init__(self) -> None:
        super().__init__("Enquiry not found")


# --- helpers ------------------------------------------------------------------------------------


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _audit(
    session: Session,
    action: str,
    row: Row,
    extra: Mapping[str, Any] | None = None,
    *,
    system: bool = False,
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=RESOURCE,
        resource_id=row.id,
        summary={
            "stage": row.stage,
            "source": row.source,
            "class_id": str(row.class_id),
            "academic_year_id": str(row.academic_year_id),
            **dict(extra or {}),
        },
        actor_type="system" if system else "user",
        request_id=None if system else _request_id(),
    )


def enabled(session: Session) -> bool:
    """Whether the school switched the admissions desk on (``admissions_enabled``)."""
    return tenancy.module_enabled(session, MODULE)


def _require_on(session: Session) -> None:
    if not enabled(session):
        raise ModuleHidden()


def today(session: Session) -> dt.date:
    """Today in IST from the database clock."""
    return repo.now(session).astimezone(IST).date()


def _load(session: Session, enquiry_id: uuid.UUID, *, lock: bool = False) -> Row:
    row = repo.get(session, enquiry_id, lock=lock)
    if row is None:
        raise EnquiryNotFound()
    return row


def _check_version(row: Row, expected: int) -> None:
    if row.version != expected:
        raise PreconditionFailed("The enquiry was changed by someone else. Reload it.")


def _decrypt(session: Session, row: Row, column: str) -> str | None:
    blob: bytes | None = getattr(row, column)
    if blob is None:
        return None
    return crypto.decrypt_value(session, bytes(blob), table=TABLE, column=column, row_id=row.id)


def _phone(session: Session, row: Row) -> str | None:
    return _decrypt(session, row, PHONE_COLUMN)


def _guardian_name(session: Session, row: Row) -> str | None:
    return _decrypt(session, row, NAME_COLUMN)


def _secret_columns(
    session: Session, row_id: uuid.UUID, guardian_name: str, phone: str | None
) -> dict[str, Any]:
    name_blob, version = crypto.encrypt_value(
        session, guardian_name, table=TABLE, column=NAME_COLUMN, row_id=row_id
    )
    out: dict[str, Any] = {
        "guardian_name_ciphertext": name_blob,
        "key_version": version,
        "phone_ciphertext": None,
        "phone_bidx": None,
        "phone_last4": None,
    }
    if phone is not None:
        blob, _ = crypto.encrypt_value(
            session, phone, table=TABLE, column=PHONE_COLUMN, row_id=row_id
        )
        index = students.phone_index(session, phone, key_version=version)
        out.update(phone_ciphertext=blob, phone_bidx=index.digest, phone_last4=index.last4)
    return out


def _phone_digests(session: Session, phone: str) -> list[bytes]:
    """The blind index of ``phone`` under every key version the register uses."""
    versions = repo.phone_key_versions(session) | {tenancy.current_key_version(session)}
    return [students.phone_index(session, phone, key_version=v).digest for v in sorted(versions)]


def _season_closes_on(year_starts: dt.date) -> dt.date:
    return year_starts + dt.timedelta(days=load_config().season.closes_after_year_start_days)


def _follow_up_state(row: Row, day: dt.date) -> FollowUpState:
    if row.next_follow_up_on is None or row.stage in CLOSED:
        return "none"
    if row.next_follow_up_on == day:
        return "due_today"
    return "overdue" if row.next_follow_up_on < day else "upcoming"


@dataclass(slots=True)
class _Lookups:
    years: dict[uuid.UUID, str]
    classes: dict[uuid.UUID, str]
    members: dict[uuid.UUID, str]


def _lookups(session: Session, rows: Iterable[Row]) -> _Lookups:
    rows = list(rows)
    member_ids = {r.assigned_membership_id for r in rows if r.assigned_membership_id}
    return _Lookups(
        years={y.id: y.label for y in tenancy.list_academic_years(session)},
        classes={c.id: c.display_en for c in tenancy.list_classes(session)},
        members=identity.member_display_names(session, member_ids) if member_ids else {},
    )


def _out(session: Session, row: Row, names: _Lookups, day: dt.date) -> EnquiryOut:
    assigned = None
    if row.assigned_membership_id is not None:
        assigned = MemberRefOut(
            membership_id=row.assigned_membership_id,
            display_name=names.members.get(row.assigned_membership_id),
        )
    return EnquiryOut(
        id=row.id,
        academic_year_id=row.academic_year_id,
        year_label=names.years.get(row.academic_year_id),
        class_id=row.class_id,
        class_label=names.classes.get(row.class_id),
        child_first_name=row.child_first_name,
        guardian_name=_guardian_name(session, row),
        phone_last4=row.phone_last4,
        source=row.source,
        stage=row.stage,
        lost_reason=row.lost_reason,
        assigned=assigned,
        next_follow_up_on=row.next_follow_up_on,
        follow_up_state=_follow_up_state(row, day),
        appointment_at=row.appointment_at,
        appointment_kind=row.appointment_kind,
        whatsapp_agreed=row.whatsapp_agreed,
        sibling_guardian_id=row.sibling_guardian_id,
        duplicate_of=row.duplicate_of,
        student_id=row.student_id,
        fee_receipt_id=row.fee_receipt_id,
        admitted_at=row.admitted_at,
        contact_cleared=row.contact_cleared_at is not None,
        created_at=row.created_at,
        updated_at=row.updated_at,
        version=row.version,
    )


def _event(
    session: Session,
    row: Row,
    kind: str,
    *,
    actor: uuid.UUID | None,
    **values: Any,
) -> Event:
    return repo.insert_event(
        session,
        id=new_id(),
        tenant_id=row.tenant_id,
        enquiry_id=row.id,
        kind=kind,
        actor_user_id=actor,
        **values,
    )


# --- checks -------------------------------------------------------------------------------------


def _texts(values: Mapping[str, str | None]) -> list[dict[str, str]]:
    return [
        _error(field, "aadhaar_full_number_rejected")
        for field, value in values.items()
        if value and contains_full_aadhaar(value)
    ]


def _clean_phone(raw: str | None) -> str | None:
    if raw is None:
        return None
    return normalize_phone(raw, field_name="phone")


def _year(session: Session, year_id: uuid.UUID) -> Any:
    try:
        year = tenancy.get_academic_year(session, year_id)
    except NotFound:
        return None
    return None if year.archived_at is not None else year


def _class_ok(session: Session, class_id: uuid.UUID) -> bool:
    try:
        klass = tenancy.get_class(session, class_id)
    except NotFound:
        return False
    return klass.archived_at is None


def _assignable(session: Session) -> set[uuid.UUID]:
    """Active members who may work the register (``admissions.manage``)."""
    return set(identity.active_holders(session, MANAGE))


def _visible_guardian(session: Session, ctx: UserContext, guardian_id: uuid.UUID) -> bool:
    ids = students.guardian_student_ids(session, guardian_id)
    return bool(ids) and bool(students.summaries(session, ctx, ids))


def _check_fields(
    session: Session,
    ctx: UserContext,
    data: EnquiryFields,
    *,
    assigned_now: uuid.UUID | None = None,
) -> tuple[Any, str | None]:
    """422 for every field that needs attention; returns (year, clean phone). ``assigned_now``:
    who a stored enquiry is given to; leaving them is never an error, even after they left."""
    errors = _texts(
        {
            "child_first_name": data.child_first_name,
            "guardian_name": data.guardian_name,
            "notes": data.notes,
        }
    )
    year = _year(session, data.academic_year_id)
    if year is None:
        errors.append(_error("academic_year_id", "not_found"))
    if not _class_ok(session, data.class_id):
        errors.append(_error("class_id", "not_found"))
    phone: str | None = None
    try:
        phone = _clean_phone(data.phone)
    except ValidationFailed as exc:
        errors += exc.errors
    if data.whatsapp_agreed and data.phone is None:
        errors.append(_error("whatsapp_agreed", "whatsapp_needs_phone"))
    if (
        data.assigned_membership_id is not None
        and data.assigned_membership_id != assigned_now
        and data.assigned_membership_id not in _assignable(session)
    ):
        errors.append(_error("assigned_membership_id", "not_assignable"))
    if data.sibling_guardian_id is not None and not _visible_guardian(
        session, ctx, data.sibling_guardian_id
    ):
        errors.append(_error("sibling_guardian_id", "not_found"))
    if errors:
        raise ValidationFailed(errors)
    return year, phone


# --- duplicates and siblings (FR-ENQ-012..FR-ENQ-015) -------------------------------------------


def _duplicates(
    session: Session,
    *,
    academic_year_id: uuid.UUID,
    class_id: uuid.UUID,
    first_name: str | None,
    phone: str | None,
    exclude: uuid.UUID | None,
    names: _Lookups,
) -> list[DuplicateOut]:
    cfg = load_config().duplicates
    reasons: dict[uuid.UUID, set[str]] = {}
    rows: dict[uuid.UUID, Row] = {}
    if phone is not None:
        for row in repo.with_phone(session, _phone_digests(session, phone), exclude=exclude):
            reasons.setdefault(row.id, set()).add("phone")
            rows[row.id] = row
    if first_name:
        for row in repo.same_class(session, academic_year_id, class_id, exclude=exclude):
            if dq.name_match_class(first_name, row.child_first_name) in cfg.name_classes:
                reasons.setdefault(row.id, set()).add("name")
                rows[row.id] = row
    out = [
        DuplicateOut(
            id=row.id,
            child_first_name=row.child_first_name,
            class_label=names.classes.get(row.class_id),
            year_label=names.years.get(row.academic_year_id),
            stage=row.stage,
            reason="phone_and_name" if len(reasons[row.id]) == 2 else next(iter(reasons[row.id])),
            created_at=row.created_at,
        )
        for row in rows.values()
    ]
    out.sort(
        key=lambda d: (d.reason != "phone_and_name", d.reason != "phone", -d.created_at.timestamp())
    )
    return out[: cfg.max_shown]


def _siblings(session: Session, ctx: UserContext, phone: str | None) -> list[SiblingOut]:
    """Current guardians with this phone and their children the caller may see (a suggestion;
    staff confirm it). Empty without ``student.read_basic`` reach."""
    if phone is None:
        return []
    out: list[SiblingOut] = []
    for guardian_id in students.guardian_ids_by_phone(session, phone)[:5]:
        ids = students.guardian_student_ids(session, guardian_id)
        visible = students.summaries(session, ctx, ids)
        live = [s for s in visible.values() if s.status in ("active", "provisional")]
        if not live:
            continue
        name = next(
            (
                g.full_name
                for g in students.guardians_of_students(session, [s.id for s in live])
                if g.guardian_id == guardian_id
            ),
            None,
        )
        out.append(
            SiblingOut(
                guardian_id=guardian_id,
                guardian_name=name,
                children=[
                    SiblingChildOut(
                        student_id=s.id, display_name=s.display_name, class_section=s.class_section
                    )
                    for s in sorted(live, key=lambda s: (s.display_name or "", str(s.id)))
                ],
            )
        )
    return out


def check_duplicates(
    session: Session, ctx: UserContext, data: DuplicateCheckIn
) -> DuplicateCheckOut:
    """Before saving (``admissions.manage``): look-alike enquiries and sibling suggestions."""
    _require_on(session)
    try:
        phone = _clean_phone(data.phone)
    except ValidationFailed:
        phone = None
    names = _lookups(session, [])
    return DuplicateCheckOut(
        duplicates=_duplicates(
            session,
            academic_year_id=data.academic_year_id,
            class_id=data.class_id,
            first_name=data.child_first_name,
            phone=phone,
            exclude=data.exclude_id,
            names=names,
        ),
        siblings=_siblings(session, ctx, phone),
    )


# --- reads --------------------------------------------------------------------------------------


def _can_confirm(session: Session, row: Row, phone: str | None) -> bool:
    if (
        row.stage in CLOSED
        or not row.whatsapp_agreed
        or phone is None
        or row.appointment_at is None
        or row.appointment_at <= repo.now(session)
        or not messaging.available()
    ):
        return False
    return messaging.account_block(session, TEMPLATE) is None


def _timeline(session: Session, row: Row) -> list[EventOut]:
    events = repo.events_of(session, row.id)
    actors = identity.members_for_users(
        session, [e.actor_user_id for e in events if e.actor_user_id is not None]
    )
    statuses = messaging.message_statuses(
        session, [e.message_id for e in events if e.message_id is not None]
    )
    return [
        EventOut(
            id=e.id,
            kind=e.kind,
            from_stage=e.from_stage,
            to_stage=e.to_stage,
            call_outcome=e.call_outcome,
            note=e.note,
            appointment_at=e.appointment_at,
            fields=list(e.fields or []),
            message_status=statuses.get(e.message_id) if e.message_id else None,
            actor_name=actors[e.actor_user_id][1] if e.actor_user_id in actors else None,
            created_at=e.created_at,
        )
        for e in events
    ]


def _detail(session: Session, ctx: UserContext, row: Row) -> EnquiryDetailOut:
    names = _lookups(session, [row])
    day = today(session)
    phone = _phone(session, row)
    agreed_by = None
    if row.whatsapp_agreed_by is not None:
        found = identity.members_for_users(session, [row.whatsapp_agreed_by])
        agreed_by = found[row.whatsapp_agreed_by][1] if row.whatsapp_agreed_by in found else None
    base = _out(session, row, names, day)
    return EnquiryDetailOut(
        **base.model_dump(),
        phone=phone,
        notes=row.notes,
        whatsapp_agreed_at=row.whatsapp_agreed_at,
        whatsapp_agreed_by_name=agreed_by,
        timeline=_timeline(session, row),
        duplicates=_duplicates(
            session,
            academic_year_id=row.academic_year_id,
            class_id=row.class_id,
            first_name=row.child_first_name,
            phone=phone,
            exclude=row.id,
            names=names,
        )
        if row.contact_cleared_at is None
        else [],
        siblings=_siblings(session, ctx, phone) if row.stage != "admitted" else [],
        can_send_confirmation=_can_confirm(session, row, phone),
    )


def get_detail(session: Session, ctx: UserContext, enquiry_id: uuid.UUID) -> EnquiryDetailOut:
    """One enquiry with its timeline, look-alikes and sibling suggestion (``admissions.read``).
    Another school's: 404."""
    _require_on(session)
    return _detail(session, ctx, _load(session, enquiry_id))


def search(session: Session, ctx: UserContext, data: EnquirySearchIn) -> EnquiryPage:
    """The register, filtered (``admissions.read``): due first, then newest."""
    _require_on(session)
    day = today(session)
    phone_digests: tuple[bytes, ...] = ()
    if data.phone is not None:
        phone_digests = tuple(_phone_digests(session, normalize_phone(data.phone)))
    due_on = day if data.due == "today" else None
    due_before = None
    if data.due == "overdue":
        due_before = day - dt.timedelta(days=1)
    elif data.due == "due":
        due_before = day
    spec = repo.SearchSpec(
        academic_year_id=data.academic_year_id,
        class_id=data.class_id,
        stages=tuple(data.stages),
        source=data.source,
        assigned_membership_id=ctx.membership_id if data.mine else data.assigned_membership_id,
        unassigned=data.unassigned and not data.mine,
        due_on=due_on,
        due_on_or_before=due_before,
        open_only=data.open_only,
        name_key=comparison_key(data.query) if data.query else None,
        phone_digests=phone_digests,
    )
    offset = int(data.cursor) if data.cursor else 0
    rows = repo.search(session, spec, offset=offset, limit=data.limit)
    more = len(rows) > data.limit
    rows = rows[: data.limit]
    names = _lookups(session, rows)
    return EnquiryPage(
        data=[_out(session, r, names, day) for r in rows],
        next_cursor=str(offset + data.limit) if more else None,
        total=repo.count(session, spec),
        limit=data.limit,
    )


def _years(session: Session) -> list[Any]:
    return [y for y in tenancy.list_academic_years(session) if y.archived_at is None]


def _default_year(session: Session, years: list[Any]) -> uuid.UUID | None:
    """The year whose admissions are running: the current year while its season is open, else the
    next year the school has set up (FR-DDA-163; ADR-0061 decision 4)."""
    current = next((y for y in years if y.is_current), None)
    if current is None:
        return years[0].id if years else None
    if _season_closes_on(current.starts_on) < today(session):
        later = [y for y in years if y.starts_on > current.starts_on]
        if later:
            return min(later, key=lambda y: y.starts_on).id  # type: ignore[no-any-return]
    return current.id  # type: ignore[no-any-return]


def _seat_rows(
    session: Session, academic_year_id: uuid.UUID, open_rows: Iterable[Row]
) -> list[ClassSeatsOut]:
    seats = tenancy.session_settings(session).admission_seats
    admitted = repo.admitted_students(session, academic_year_id)
    open_counts = Counter(r.class_id for r in open_rows)
    out: list[ClassSeatsOut] = []
    for klass in sorted(
        (c for c in tenancy.list_classes(session) if c.archived_at is None),
        key=lambda c: (c.sort_order, c.code),
    ):
        sections = tenancy.list_sections(
            session, academic_year_id=academic_year_id, class_id=klass.id
        )
        placed = {
            e.student_id
            for e in students.enrolled_in_sections(
                session, academic_year_id=academic_year_id, section_ids={s.id for s in sections}
            )
        }
        waiting = admitted.get(klass.id, set()) - placed
        limit = seats.get(klass.code)
        out.append(
            ClassSeatsOut(
                class_id=klass.id,
                class_label=klass.display_en,
                seats=limit,
                placed=len(placed),
                admitted=len(waiting),
                remaining=None if limit is None else limit - len(placed) - len(waiting),
                open_enquiries=open_counts.get(klass.id, 0),
            )
        )
    return out


def _messaging_ready(session: Session) -> bool:
    return messaging.available() and messaging.account_block(session, TEMPLATE) is None


def overview(session: Session, ctx: UserContext, academic_year_id: uuid.UUID | None) -> OverviewOut:
    """The desk's header (``admissions.read``): years, seats per class (capacity, placed,
    admitted, remaining), counts per stage (of the year), follow-ups due (of every year), the
    staff enquiries can be assigned to, and whether WhatsApp and fees are on."""
    _require_on(session)
    years = _years(session)
    year_id = academic_year_id or _default_year(session, years)
    if academic_year_id is not None and _year(session, academic_year_id) is None:
        raise NotFound("Academic year not found")
    day = today(session)
    rows = repo.report_rows(session, year_id) if year_id else []
    open_rows = [r for r in rows if r.stage not in CLOSED]
    staff: list[MemberRefOut] = []
    if ctx.has(MANAGE):
        holders = _assignable(session)
        found = identity.member_display_names(session, holders) if holders else {}
        staff = sorted(
            (MemberRefOut(membership_id=m, display_name=n) for m, n in found.items()),
            key=lambda m: ((m.display_name or "").casefold(), str(m.membership_id)),
        )
    return OverviewOut(
        today=day,
        academic_year_id=year_id,
        years=[YearOut(id=y.id, label=y.label, is_current=y.is_current) for y in years],
        classes=_seat_rows(session, year_id, open_rows) if year_id else [],
        stage_counts={s: sum(1 for r in rows if r.stage == s) for s in STAGES},
        # Every year's: the counts open "Follow-ups due", which lists them all (FR-DDA-162).
        due_today=repo.count(session, repo.SearchSpec(due_on=day)),
        overdue=repo.count(session, repo.SearchSpec(due_on_or_before=day - dt.timedelta(days=1))),
        staff=staff,
        messaging_ready=_messaging_ready(session),
        fees_on=fees.enabled(session, ctx.tenant_id),
    )


# --- writes -------------------------------------------------------------------------------------


def create(session: Session, ctx: UserContext, data: EnquiryCreate) -> EnquiryDetailOut:
    """Record an enquiry (``admissions.manage``; FR-ENQ-002..FR-ENQ-005). Errors (422):
    ``academic_year_id``/``class_id`` ``not_found``, ``invalid_phone``,
    ``whatsapp_needs_phone``, ``not_assignable``, ``sibling_guardian_id`` ``not_found``,
    ``aadhaar_full_number_rejected``. Look-alikes are returned, never merged."""
    _require_on(session)
    year, phone = _check_fields(session, ctx, data)
    row_id = new_id()
    now = repo.now(session)
    row = repo.insert(
        session,
        id=row_id,
        tenant_id=repo.current_tenant_id(session),
        academic_year_id=data.academic_year_id,
        class_id=data.class_id,
        child_first_name=data.child_first_name,
        child_name_key=comparison_key(data.child_first_name)[:120],
        source=data.source,
        stage="new",
        assigned_membership_id=data.assigned_membership_id,
        next_follow_up_on=data.next_follow_up_on,
        notes=data.notes,
        whatsapp_agreed=data.whatsapp_agreed,
        whatsapp_agreed_at=now if data.whatsapp_agreed else None,
        whatsapp_agreed_by=ctx.user_id if data.whatsapp_agreed else None,
        sibling_guardian_id=data.sibling_guardian_id,
        season_closes_on=_season_closes_on(year.starts_on),
        created_by=ctx.user_id,
        **_secret_columns(session, row_id, data.guardian_name, phone),
    )
    _event(session, row, "created", actor=ctx.user_id, to_stage="new")
    _audit(
        session,
        "admissions.enquiry.created",
        row,
        {
            "fields": sorted(
                k
                for k, given in (
                    ("phone", phone is not None),
                    ("notes", data.notes is not None),
                    ("assigned_membership_id", data.assigned_membership_id is not None),
                    ("sibling_guardian_id", data.sibling_guardian_id is not None),
                )
                if given
            ),
            "whatsapp_agreed": data.whatsapp_agreed,
        },
    )
    return _detail(session, ctx, row)


def _require_editable(row: Row) -> None:
    if row.stage == "admitted" or row.contact_cleared_at is not None:
        raise Conflict("An admitted enquiry cannot be changed.", code="enquiry_admitted")


def update(
    session: Session,
    ctx: UserContext,
    enquiry_id: uuid.UUID,
    data: EnquiryUpdate,
    *,
    expected_version: int,
) -> EnquiryDetailOut:
    """Correct an enquiry (``admissions.manage``, ``If-Match``; FR-ENQ-004). A new phone needs a
    new WhatsApp agreement (recorded again when the box stays ticked). Errors: 409
    ``enquiry_admitted``, 412 stale ``If-Match``, 422 as :func:`create`."""
    _require_on(session)
    row = _load(session, enquiry_id, lock=True)
    _check_version(row, expected_version)
    _require_editable(row)
    year, phone = _check_fields(session, ctx, data, assigned_now=row.assigned_membership_id)
    old_phone = _phone(session, row)
    old_name = _guardian_name(session, row)
    values: dict[str, Any] = {
        "academic_year_id": data.academic_year_id,
        "class_id": data.class_id,
        "child_first_name": data.child_first_name,
        "child_name_key": comparison_key(data.child_first_name)[:120],
        "source": data.source,
        "assigned_membership_id": data.assigned_membership_id,
        "next_follow_up_on": data.next_follow_up_on,
        "notes": data.notes,
        "sibling_guardian_id": data.sibling_guardian_id,
    }
    changed = sorted(k for k, v in values.items() if k != "child_name_key" and getattr(row, k) != v)
    if data.guardian_name != old_name or phone != old_phone:
        values.update(_secret_columns(session, row.id, data.guardian_name, phone))
        changed += [
            f
            for f, moved in (
                ("guardian_name", data.guardian_name != old_name),
                ("phone", phone != old_phone),
            )
            if moved
        ]
    renewed = data.whatsapp_agreed and (not row.whatsapp_agreed or phone != old_phone)
    if renewed:
        values.update(
            whatsapp_agreed=True,
            whatsapp_agreed_at=repo.now(session),
            whatsapp_agreed_by=ctx.user_id,
        )
    elif not data.whatsapp_agreed:
        values.update(whatsapp_agreed=False, whatsapp_agreed_at=None, whatsapp_agreed_by=None)
    if data.whatsapp_agreed != row.whatsapp_agreed or renewed:
        changed.append("whatsapp_agreed")
    if data.academic_year_id != row.academic_year_id:
        values["season_closes_on"] = _season_closes_on(year.starts_on)
    if "next_follow_up_on" in changed:
        values["last_reminded_on"] = None
    updated = repo.update_row(session, row, values, expected_version=expected_version)
    if updated is None:
        raise PreconditionFailed("The enquiry was changed by someone else. Reload it.")
    fields = sorted(set(changed))
    if fields:
        _event(session, updated, "updated", actor=ctx.user_id, fields=fields)
        _audit(session, "admissions.enquiry.updated", updated, {"fields": fields})
    return _detail(session, ctx, updated)


def move_stage(
    session: Session,
    ctx: UserContext,
    enquiry_id: uuid.UUID,
    data: StageIn,
    *,
    expected_version: int,
) -> EnquiryDetailOut:
    """Move an enquiry to another stage (``admissions.manage``, ``If-Match``; FR-ENQ-006..
    FR-ENQ-010). A visit or interaction needs its date and time; closed-lost needs a reason.
    Errors: 409 ``enquiry_admitted``, 412, 422 ``appointment_required``,
    ``lost_reason_required``, ``lost_reason_not_allowed``, ``aadhaar_full_number_rejected``."""
    _require_on(session)
    row = _load(session, enquiry_id, lock=True)
    _check_version(row, expected_version)
    _require_editable(row)
    previous = row.stage  # update_row refreshes ``row`` in place
    errors = _texts({"note": data.note})
    kind = APPOINTMENT_STAGES.get(data.stage)
    if kind is not None and data.appointment_at is None:
        errors.append(_error("appointment_at", "appointment_required"))
    if kind is None and data.appointment_at is not None:
        errors.append(_error("appointment_at", "appointment_not_allowed"))
    if data.appointment_at is not None and data.appointment_at.tzinfo is None:
        errors.append(_error("appointment_at", "timezone_required"))
    if data.stage == "closed_lost" and data.lost_reason is None:
        errors.append(_error("lost_reason", "lost_reason_required"))
    if data.stage != "closed_lost" and data.lost_reason is not None:
        errors.append(_error("lost_reason", "lost_reason_not_allowed"))
    if errors:
        raise ValidationFailed(errors)
    closing = data.stage == "closed_lost"
    values: dict[str, Any] = {
        "stage": data.stage,
        "lost_reason": data.lost_reason,
        "closed_at": repo.now(session) if closing else None,
        "next_follow_up_on": None if closing else data.next_follow_up_on,
        "last_reminded_on": None,
    }
    if kind is not None:
        values.update(appointment_at=data.appointment_at, appointment_kind=kind)
    else:
        # The current appointment belongs to its stage; the timeline keeps it.
        values.update(appointment_at=None, appointment_kind=None)
    if not closing and row.duplicate_of is not None:
        values["duplicate_of"] = None
    updated = repo.update_row(session, row, values, expected_version=expected_version)
    if updated is None:
        raise PreconditionFailed("The enquiry was changed by someone else. Reload it.")
    _event(
        session,
        updated,
        "stage_changed",
        actor=ctx.user_id,
        from_stage=previous,
        to_stage=data.stage,
        note=data.note,
        appointment_at=data.appointment_at,
    )
    _audit(
        session,
        "admissions.enquiry.stage_changed",
        updated,
        {"from_stage": previous, "lost_reason": data.lost_reason},
    )
    return _detail(session, ctx, updated)


def log_call(
    session: Session,
    ctx: UserContext,
    enquiry_id: uuid.UUID,
    data: CallLogIn,
    *,
    expected_version: int,
) -> EnquiryDetailOut:
    """Log a call and its outcome and set the next follow-up (``admissions.manage``,
    ``If-Match``; FR-ENQ-017). A new enquiry whose family was reached moves to contacted
    (recorded as a stage change). Errors: 409 ``enquiry_admitted``, 412, 422
    ``aadhaar_full_number_rejected``."""
    _require_on(session)
    row = _load(session, enquiry_id, lock=True)
    _check_version(row, expected_version)
    _require_editable(row)
    errors = _texts({"note": data.note})
    if errors:
        raise ValidationFailed(errors)
    values: dict[str, Any] = {"next_follow_up_on": data.next_follow_up_on, "last_reminded_on": None}
    moved = row.stage == "new" and data.outcome == "reached"
    if moved:
        values["stage"] = "contacted"
    if row.stage == "closed_lost":
        values["next_follow_up_on"] = None
    updated = repo.update_row(session, row, values, expected_version=expected_version)
    if updated is None:
        raise PreconditionFailed("The enquiry was changed by someone else. Reload it.")
    _event(
        session,
        updated,
        "call_logged",
        actor=ctx.user_id,
        call_outcome=data.outcome,
        note=data.note,
    )
    if moved:
        _event(
            session,
            updated,
            "stage_changed",
            actor=ctx.user_id,
            from_stage="new",
            to_stage="contacted",
        )
    _audit(session, "admissions.enquiry.call_logged", updated, {"outcome": data.outcome})
    return _detail(session, ctx, updated)


def mark_duplicate(
    session: Session,
    ctx: UserContext,
    enquiry_id: uuid.UUID,
    data: DuplicateIn,
    *,
    expected_version: int,
) -> EnquiryDetailOut:
    """Close an enquiry as a duplicate of another (``admissions.manage``, ``If-Match``;
    FR-ENQ-014). Nothing is merged: the other enquiry is unchanged. Errors: 409
    ``enquiry_admitted``, 412, 422 ``duplicate_of`` ``not_found`` / ``same_enquiry`` /
    ``duplicate_loop``."""
    _require_on(session)
    row = _load(session, enquiry_id, lock=True)
    _check_version(row, expected_version)
    _require_editable(row)
    previous = row.stage  # update_row refreshes ``row`` in place
    if data.duplicate_of == row.id:
        raise ValidationFailed([_error("duplicate_of", "same_enquiry")])
    other = repo.get(session, data.duplicate_of)
    if other is None:
        raise ValidationFailed([_error("duplicate_of", "not_found")])
    if other.duplicate_of == row.id:
        raise ValidationFailed([_error("duplicate_of", "duplicate_loop")])
    updated = repo.update_row(
        session,
        row,
        {
            "stage": "closed_lost",
            "lost_reason": "duplicate",
            "duplicate_of": other.id,
            "closed_at": repo.now(session),
            "next_follow_up_on": None,
            "appointment_at": None,
            "appointment_kind": None,
        },
        expected_version=expected_version,
    )
    if updated is None:
        raise PreconditionFailed("The enquiry was changed by someone else. Reload it.")
    _event(
        session,
        updated,
        "duplicate_marked",
        actor=ctx.user_id,
        from_stage=previous,
        to_stage="closed_lost",
    )
    _audit(session, "admissions.enquiry.duplicate_marked", updated, {"duplicate_of": str(other.id)})
    return _detail(session, ctx, updated)


# --- WhatsApp appointment confirmation (FR-ENQ-020..FR-ENQ-023) ---------------------------------


class ConfirmationRefused(Conflict):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail, code=code)


def _already_confirmed(session: Session, row: Row) -> bool:
    """Once per appointment time; a message that was not sent (``skipped``) does not count, so a
    visit moved away and back can be confirmed (FR-ENQ-045)."""
    ids = [
        e.message_id
        for e in repo.events_of(session, row.id)
        if e.kind == "message_queued"
        and e.appointment_at == row.appointment_at
        and e.message_id is not None
    ]
    return any(s != "skipped" for s in messaging.message_statuses(session, ids).values())


def _no_longer_true(session: Session, row: Row, message_id: uuid.UUID) -> str | None:
    """Why a queued confirmation must not go out any more, or ``None`` (FR-ENQ-045): the enquiry
    was closed or admitted, the appointment was moved, changed or cancelled, or its time passed
    while the message waited."""
    if row.stage in CLOSED:
        return "enquiry_closed"
    events = repo.events_of(session, row.id)  # newest first
    at = next((i for i, e in enumerate(events) if e.message_id == message_id), None)
    if at is None:
        return None
    # The stage the message was written for: the last change before it was queued.
    stage = next((e.to_stage for e in events[at + 1 :] if e.kind == "stage_changed"), None)
    if row.appointment_at != events[at].appointment_at or row.stage != stage:
        return "appointment_changed"
    if row.appointment_at is not None and row.appointment_at <= repo.now(session):
        return "too_late"
    return None


def send_confirmation(
    session: Session, ctx: UserContext, enquiry_id: uuid.UUID, *, expected_version: int
) -> EnquiryDetailOut:
    """Queue the WhatsApp appointment confirmation (utility template ``admission_appointment``)
    to the enquiry's number (``admissions.manage``, ``If-Match``). Only when the family agreed
    for this number and there is an appointment ahead; once per appointment time. Errors (409):
    ``enquiry_admitted``, ``whatsapp_not_agreed``, ``no_appointment``, ``appointment_past``,
    ``messaging_not_connected``, ``confirmation_already_sent``; 412 stale ``If-Match``."""
    _require_on(session)
    row = _load(session, enquiry_id, lock=True)
    _check_version(row, expected_version)
    _require_editable(row)
    if row.stage == "closed_lost":
        raise ConfirmationRefused("enquiry_closed", "This enquiry is closed.")
    phone = _phone(session, row)
    if not row.whatsapp_agreed or phone is None:
        raise ConfirmationRefused(
            "whatsapp_not_agreed",
            "The family has not agreed to a WhatsApp confirmation on this number. Call them.",
        )
    if row.appointment_at is None or row.appointment_kind is None:
        raise ConfirmationRefused("no_appointment", "Schedule the visit or interaction first.")
    if row.appointment_at <= repo.now(session):
        raise ConfirmationRefused("appointment_past", "The appointment time has passed.")
    if not _messaging_ready(session):
        raise ConfirmationRefused(
            "messaging_not_connected",
            "WhatsApp is not connected or the template is not approved yet. Call the family.",
        )
    if _already_confirmed(session, row):
        raise ConfirmationRefused(
            "confirmation_already_sent", "The confirmation for this time was already sent."
        )
    local = row.appointment_at.astimezone(IST)
    queued = messaging.queue_message(
        session,
        purpose=TEMPLATE,
        guardian_id=None,
        student_id=None,
        source_type=SOURCE_TYPE,
        source_id=row.id,
        dedupe_key=f"appointment:{local.strftime('%Y%m%dT%H%M')}",
        variables={
            "school_name": tenancy.school_display_name(session)[:60],
            "appointment": APPOINTMENT_PHRASES[row.appointment_kind],
            "child_first_name": row.child_first_name[:40],
            "date": local.strftime("%d %b %Y"),
            "time": local.strftime("%I:%M %p"),
        },
        created_by=ctx.user_id,
    )
    if queued is None:  # pragma: no cover - a null guardian never meets the unique key
        raise ConfirmationRefused("confirmation_already_sent", "Already sent.")
    updated = repo.update_row(session, row, {}, expected_version=expected_version)
    if updated is None:
        raise PreconditionFailed("The enquiry was changed by someone else. Reload it.")
    _event(
        session,
        updated,
        "message_queued",
        actor=ctx.user_id,
        message_id=queued.message_id,
        appointment_at=row.appointment_at,
    )
    ops.enqueue_event(
        session, CONFIRM_EVENT, {"enquiry_id": row.id, "message_id": queued.message_id}
    )
    _audit(
        session,
        "admissions.enquiry.confirmation_queued",
        updated,
        {"message_id": str(queued.message_id)},
    )
    return _detail(session, ctx, updated)


def deliver_confirmation(tenant_id: uuid.UUID, enquiry_id: uuid.UUID, message_id: uuid.UUID) -> str:
    """Worker: send one queued confirmation to the enquiry's number (decrypted in memory only,
    never logged). Without the enquiry or its number the message is skipped, and so is one that
    is no longer true (:func:`_no_longer_true`; the reason is kept on the message). Returns the
    message status."""
    with tenant_session(tenant_id) as session:
        row = repo.get(session, enquiry_id)
        phone = _phone(session, row) if row is not None and row.whatsapp_agreed else None
        skip = _no_longer_true(session, row, message_id) if row is not None else None
    return messaging.deliver(tenant_id, message_id, to=phone, skip=skip)


ops.register_outbox_route(CONFIRM_EVENT, CONFIRM_TASK)


# --- admit (FR-ENQ-024..FR-ENQ-030) -------------------------------------------------------------


def _require_admissible(row: Row) -> None:
    _require_editable(row)
    if row.stage == "closed_lost":
        raise Conflict("Reopen the enquiry before admitting.", code="enquiry_closed")


def _sections(session: Session, row: Row) -> list[Any]:
    return [
        s
        for s in tenancy.list_sections(
            session, academic_year_id=row.academic_year_id, class_id=row.class_id
        )
        if s.archived_at is None
    ]


def _seats_remaining(session: Session, row: Row) -> int | None:
    for seat in _seat_rows(session, row.academic_year_id, []):
        if seat.class_id == row.class_id:
            return seat.remaining
    return None


def _sibling(session: Session, ctx: UserContext, row: Row) -> SiblingOut | None:
    if row.sibling_guardian_id is None:
        return None
    ids = students.guardian_student_ids(session, row.sibling_guardian_id)
    visible = students.summaries(session, ctx, ids)
    if not visible:
        return None
    name = next(
        (
            g.full_name
            for g in students.guardians_of_students(session, list(visible))
            if g.guardian_id == row.sibling_guardian_id
        ),
        None,
    )
    return SiblingOut(
        guardian_id=row.sibling_guardian_id,
        guardian_name=name,
        children=[
            SiblingChildOut(
                student_id=s.id, display_name=s.display_name, class_section=s.class_section
            )
            for s in visible.values()
        ],
    )


def admit_preview(session: Session, ctx: UserContext, enquiry_id: uuid.UUID) -> AdmitPreviewOut:
    """What the admit form needs (``admissions.admit``): the proposed admission number, the
    sections of the class and year sought, the confirmed sibling, seats remaining and, with fees
    on, the class's active fee plans."""
    _require_on(session)
    row = _load(session, enquiry_id)
    on = fees.enabled(session, ctx.tenant_id)
    return AdmitPreviewOut(
        enquiry_id=row.id,
        child_first_name=row.child_first_name,
        guardian_name=_guardian_name(session, row),
        proposed_admission_no=students.suggest_admission_number(session),
        sections=[SectionChoiceOut(id=s.id, name=s.name) for s in _sections(session, row)],
        sibling=_sibling(session, ctx, row),
        seats_remaining=_seats_remaining(session, row),
        fees_on=on,
        can_collect_fee=on and fees.can_collect(ctx),
        plans=[
            PlanChoiceOut(id=p.plan_id, name=p.name, category_code=p.category_code)
            for p in (
                fees.admission_plans(session, row.academic_year_id, row.class_id) if on else []
            )
        ],
    )


_VALUE_FIELDS: Final = {
    "full_name": "full_name",
    "dob": "date_of_birth",
    "gender": "gender",
    "admission_no": "admission_no",
    "admission_date": "admission_date",
    "udise_pen": "udise_pen",
    "father_name": "father_name",
    "mother_name": "mother_name",
}


def _student_values(data: AdmitIn, class_code: str | None) -> list[ValueIn]:
    register = "admission_register"
    values = [
        ValueIn(attribute_key="full_name", source=register, value=data.full_name),
        ValueIn(attribute_key="admission_no", source=register, value=data.admission_no),
        ValueIn(
            attribute_key="admission_date", source=register, value=data.admission_date.isoformat()
        ),
    ]
    if data.date_of_birth is not None:
        values.append(
            ValueIn(attribute_key="dob", source=register, value=data.date_of_birth.isoformat())
        )
    if data.gender is not None:
        values.append(ValueIn(attribute_key="gender", source=register, value=data.gender))
    if data.udise_pen is not None:
        values.append(
            ValueIn(attribute_key="udise_pen", source="tc_incoming", value=data.udise_pen)
        )
    # FR-ENQ-041 (wave F15): the parents' names as in the register, so a TC is not blocked.
    for key, name in (("father_name", data.father_name), ("mother_name", data.mother_name)):
        if name is not None:
            values.append(ValueIn(attribute_key=key, source=register, value=name))
    # FR-FIT-001: the register's "class in which admitted" is the class this seat was for.
    if class_code:
        values.append(ValueIn(attribute_key="admission_class", source=register, value=class_code))
    return values


def _remap(exc: ValidationFailed, values: list[ValueIn]) -> ValidationFailed:
    """The students service names fields ``values.<i>.value``: name them as the admit form."""
    errors = []
    for err in exc.errors:
        field = err.get("field", "")
        parts = field.split(".")
        if len(parts) >= 2 and parts[0] == "values" and parts[1].isdecimal():
            index = int(parts[1])
            if index < len(values):
                field = _VALUE_FIELDS.get(values[index].attribute_key, field)
        errors.append({**err, "field": field})
    return ValidationFailed(errors, str(exc))


def _check_admit(session: Session, ctx: UserContext, row: Row, data: AdmitIn) -> None:
    errors: list[dict[str, str]] = _texts(
        {
            "full_name": data.full_name,
            "father_name": data.father_name,
            "mother_name": data.mother_name,
            "guardian_name": data.guardian_name,
        }
    )
    if data.section_id is not None and data.section_id not in {
        s.id for s in _sections(session, row)
    }:
        errors.append(_error("section_id", "not_for_this_class"))
    if data.link_sibling_guardian and row.sibling_guardian_id is None:
        errors.append(_error("link_sibling_guardian", "no_sibling"))
    if data.fee is not None:
        if not fees.enabled(session, ctx.tenant_id):
            errors.append(_error("fee", "fees_off"))
        elif data.section_id is None:
            errors.append(_error("fee", "section_required"))
    if errors:
        raise ValidationFailed(errors)
    if data.fee is not None and not fees.can_collect(ctx):
        raise Forbidden(
            "Taking the admission fee needs fee collection.", code="fee_collect_required"
        )


def _admit_guardian(
    session: Session, ctx: UserContext, row: Row, data: AdmitIn, student_id: uuid.UUID
) -> Any:
    """The new student's primary guardian: the confirmed sibling's, or a new one from the
    enquiry's name and phone."""
    if data.link_sibling_guardian and row.sibling_guardian_id is not None:
        return students.add_guardian(
            session,
            ctx,
            student_id,
            GuardianCreate(
                relationship=data.relationship,
                is_primary=True,
                guardian_id=row.sibling_guardian_id,
            ),
        )
    else:
        name = _guardian_name(session, row)
        if name is None:  # pragma: no cover - refused by _require_editable
            raise Conflict("The enquiry has no guardian name.", code="enquiry_admitted")
        return students.add_guardian(
            session,
            ctx,
            student_id,
            GuardianCreate(
                relationship=data.relationship,
                is_primary=True,
                full_name=name,
                phone=_phone(session, row),
            ),
        )


def _same_person(
    relationship: str, key: str, linked: Sequence[tuple[str, str]], *, sibling_key: str | None
) -> bool:
    """Whether a name on the admit form is someone already linked to the new student (FR-ENQ-044).
    The same name is the same person, except that a father and a mother are always two people;
    the linked sibling's guardian keeps her own name whatever relationship was chosen."""
    if key == sibling_key:
        return True
    return any(
        key == other_key and {relationship, other} != {"father", "mother"}
        for other, other_key in linked
    )


def _admit_parents(
    session: Session, ctx: UserContext, data: AdmitIn, student_id: uuid.UUID, primary: Any
) -> list[uuid.UUID]:
    """FR-ENQ-041: the father, mother and other guardian named on the admit form become the new
    student's guardians (name only, not primary) through ``students.service``, which keeps the
    guardian rules (classification, audit). The primary guardian already stands for its own
    relationship, so that name is not added twice, and neither is a person already linked under
    another relationship (FR-ENQ-044). Nobody is merged: existing records do not change."""
    added: list[uuid.UUID] = []
    primary_key = comparison_key(primary.full_name)
    sibling_key = primary_key if data.link_sibling_guardian else None
    linked: list[tuple[str, str]] = [(str(data.relationship), primary_key)]
    named: tuple[tuple[Relationship, str | None], ...] = (
        ("father", data.father_name),
        ("mother", data.mother_name),
        ("guardian", data.guardian_name),
    )
    for relationship, name in named:
        if name is None or relationship == data.relationship:
            continue
        key = comparison_key(name)
        if _same_person(relationship, key, linked, sibling_key=sibling_key):
            continue
        linked.append((relationship, key))
        guardian = students.add_guardian(
            session,
            ctx,
            student_id,
            GuardianCreate(relationship=relationship, is_primary=False, full_name=name),
        )
        added.append(guardian.id)
    return added


def admit(
    session: Session,
    ctx: UserContext,
    enquiry_id: uuid.UUID,
    data: AdmitIn,
    *,
    expected_version: int,
) -> AdmitOut:
    """Admit the enquiry (``admissions.admit``, also ``student.create`` school-wide and
    ``student.update_nonidentity``, ``If-Match``): create the student with the admission
    register values (recorded unverified; BR-01), its guardian from the enquiry (or link the
    confirmed sibling's guardian), the father's and mother's register names and the guardians
    named on the form (FR-ENQ-041), and with ``fee`` the admission fee receipt (``fee.collect``).
    One transaction. Errors: 403 ``student_create_required`` / ``fee_collect_required``; 409
    ``enquiry_admitted``, ``enquiry_closed``, ``duplicate_admission_no`` (from students), the
    fees errors; 412; 422 ``section_id`` ``not_for_this_class``, ``fee`` ``fees_off`` /
    ``section_required``, ``link_sibling_guardian`` ``no_sibling``, the students errors."""
    _require_on(session)
    # Creating needs the permission school-wide, as on POST /students: a role limited to its own
    # classes cannot add students through the desk.
    if not (
        ctx.has(STUDENT_CREATE)
        and ctx.scope_for(STUDENT_CREATE).school_wide
        and ctx.has(STUDENT_UPDATE)
    ):
        raise Forbidden(
            "Admitting needs permission to add students.", code="student_create_required"
        )
    row = _load(session, enquiry_id, lock=True)
    _check_version(row, expected_version)
    _require_admissible(row)
    previous = row.stage  # update_row refreshes ``row`` in place
    _check_admit(session, ctx, row, data)
    if data.fee is not None:
        fees.lock_for_admission_fee(session, ctx, data.fee.plan_id)
    code = next((c.code for c in tenancy.list_classes(session) if c.id == row.class_id), None)
    values = _student_values(data, code)
    try:
        student = students.create_student(
            session,
            ctx,
            StudentCreate(
                values=values,
                status="active",
                section_id=data.section_id,
                roll_no=data.roll_no,
                admission_kind=data.admission_kind,
            ),
        )
    except ValidationFailed as exc:
        raise _remap(exc, values) from None
    guardian = _admit_guardian(session, ctx, row, data, student.id)
    others = _admit_parents(session, ctx, data, student.id, guardian)
    receipt = None
    if data.fee is not None:
        receipt = fees.collect_admission_fee(
            session,
            ctx,
            student_id=student.id,
            plan_id=data.fee.plan_id,
            amount=data.fee.amount,
            mode=data.fee.mode,
            mode_details=data.fee.mode_details,
            utr=data.fee.utr,
            include_past_instalments=data.fee.include_past_instalments,
        )
    now = repo.now(session)
    updated = repo.update_row(
        session,
        row,
        {
            "stage": "admitted",
            "lost_reason": None,
            "student_id": student.id,
            "fee_receipt_id": receipt.receipt_id if receipt else None,
            "admitted_at": now,
            "closed_at": now,
            "next_follow_up_on": None,
            "duplicate_of": None,
        },
        expected_version=expected_version,
    )
    if updated is None:
        raise PreconditionFailed("The enquiry was changed by someone else. Reload it.")
    # FR-FEE-266 (wave F10): a new child can make a family qualify under the school's sibling
    # rule; the concession requesters are told (counts only; nothing is requested).
    fees.notify_new_sibling_suggestions(session, row.academic_year_id, trigger="admission")
    _event(
        session, updated, "admitted", actor=ctx.user_id, from_stage=previous, to_stage="admitted"
    )
    _audit(
        session,
        "admissions.enquiry.admitted",
        updated,
        {
            "from_stage": previous,
            "student_id": str(student.id),
            "guardian_id": str(guardian.id),
            "other_guardian_ids": [str(g) for g in others],
            "section_id": str(data.section_id) if data.section_id else None,
            "receipt_id": str(receipt.receipt_id) if receipt else None,
            "sibling_linked": data.link_sibling_guardian,
        },
    )
    return AdmitOut(
        id=updated.id,
        student_id=student.id,
        guardian_id=guardian.id,
        receipt_id=receipt.receipt_id if receipt else None,
        receipt_number=receipt.receipt_number if receipt else None,
        receipt_amount=receipt.amount if receipt else None,
        version=updated.version,
    )


# --- reports (FR-ENQ-031..FR-ENQ-035) -----------------------------------------------------------


def _week_start(moment: dt.datetime) -> dt.date:
    day = moment.astimezone(IST).date()
    return day - dt.timedelta(days=day.weekday())


def report(session: Session, ctx: UserContext, academic_year_id: uuid.UUID | None) -> ReportOut:
    """Counts for the owner and principal (``admissions.reports``): by source (with conversion),
    stage, class and week, lost reasons and follow-ups due. Names of enquiries with an overdue
    follow-up only for holders of ``admissions.read``. Counts under 5 are shown (the school's own
    pipeline); nothing here can be downloaded."""
    _require_on(session)
    years = _years(session)
    year_id = academic_year_id or _default_year(session, years)
    if academic_year_id is not None and _year(session, academic_year_id) is None:
        raise NotFound("Academic year not found")
    rows = repo.report_rows(session, year_id) if year_id else []
    day = today(session)
    admitted = [r for r in rows if r.stage == "admitted"]
    by_source = []
    for source in SOURCES:
        mine = [r for r in rows if r.source == source]
        won = sum(1 for r in mine if r.stage == "admitted")
        by_source.append(
            SourceRowOut(
                source=source,
                enquiries=len(mine),
                admitted=won,
                conversion_percent=round(100 * won / len(mine), 1) if mine else None,
            )
        )
    names = _lookups(session, rows)
    classes: dict[uuid.UUID, list[Row]] = {}
    for r in rows:
        classes.setdefault(r.class_id, []).append(r)
    by_class = sorted(
        (
            ClassRowOut(
                class_id=class_id,
                class_label=names.classes.get(class_id, ""),
                enquiries=len(items),
                admitted=sum(1 for r in items if r.stage == "admitted"),
            )
            for class_id, items in classes.items()
        ),
        key=lambda c: (c.class_label, str(c.class_id)),
    )
    weeks: dict[dt.date, list[int]] = {}
    for r in rows:
        weeks.setdefault(_week_start(r.created_at), [0, 0])[0] += 1
        if r.admitted_at is not None:
            weeks.setdefault(_week_start(r.admitted_at), [0, 0])[1] += 1
    open_rows = [r for r in rows if r.stage not in CLOSED and r.next_follow_up_on is not None]
    overdue = sorted(
        (r for r in open_rows if r.next_follow_up_on is not None and r.next_follow_up_on < day),
        key=lambda r: (r.next_follow_up_on, r.created_at),
    )
    shown = ctx.has(READ)
    return ReportOut(
        academic_year_id=year_id,
        total=len(rows),
        admitted=len(admitted),
        by_source=by_source,
        by_stage=[CountOut(key=s, count=sum(1 for r in rows if r.stage == s)) for s in STAGES],
        by_class=by_class,
        by_week=[
            WeekRowOut(week_start=w, enquiries=v[0], admitted=v[1])
            for w, v in sorted(weeks.items())
        ],
        lost_reasons=[
            CountOut(key=k, count=sum(1 for r in rows if r.lost_reason == k)) for k in LOST_REASONS
        ],
        due_today=sum(1 for r in open_rows if r.next_follow_up_on == day),
        overdue=len(overdue),
        overdue_list=[
            OverdueRowOut(
                id=r.id,
                child_first_name=r.child_first_name,
                class_label=names.classes.get(r.class_id),
                assigned_name=names.members.get(r.assigned_membership_id)
                if r.assigned_membership_id
                else None,
                next_follow_up_on=r.next_follow_up_on,
            )
            for r in overdue[:OVERDUE_LIST_LIMIT]
        ]
        if shown
        else [],
        names_shown=shown,
    )


# --- follow-up reminders (FR-ENQ-018, FR-ENQ-019) -----------------------------------------------


def _reminder_due(row: Row, day: dt.date, every: int) -> bool:
    if row.next_follow_up_on is None or row.last_reminded_on == day:
        return False
    if row.next_follow_up_on == day:
        return True
    return row.last_reminded_on is None or (day - row.last_reminded_on).days >= every


def send_reminders(tenant_id: uuid.UUID, *, day: dt.date | None = None) -> int:
    """Daily, one school: one in-app reminder per member with follow-ups due today or overdue
    (counts only, never names), to the assigned member or, unassigned, the holders of
    ``admissions.manage``. A member is reminded when one of their follow-ups falls due (or is
    due again); the notice counts all they have due, as the list it opens does (FR-DDA-161).
    Idempotent per row and day. Returns the enquiries reminded."""
    every = load_config().follow_up.overdue_every_days
    with tenant_session(tenant_id) as session:
        if not enabled(session):
            return 0
        on = day or today(session)
        waiting = repo.due_for_reminder(session, on)
        due = [r for r in waiting if _reminder_due(r, on, every)]
        active = set(identity.active_holders(session, MANAGE))

        def owner_of(row: Row) -> uuid.UUID | None:
            assignee = row.assigned_membership_id
            return assignee if assignee in active else None

        groups: dict[uuid.UUID | None, list[Row]] = {}
        for row in waiting:
            groups.setdefault(owner_of(row), []).append(row)
        for owner in dict.fromkeys(owner_of(row) for row in due):
            rows = groups[owner]
            count = len(rows)
            overdue = sum(1 for r in rows if r.next_follow_up_on and r.next_follow_up_on < on)
            notifications.notify(
                session,
                tenant_id=tenant_id,
                recipients=[owner] if owner is not None else MANAGERS,
                template_key=REMINDER_TEMPLATE,
                params={"count": count, "overdue": overdue},
                resource_id=tenant_id,  # a list notice: opens the follow-ups due today
                dedupe_key=f"{REMINDER_TEMPLATE}:{owner or 'team'}:{on.isoformat()}",
            )
        repo.mark_reminded(session, [r.id for r in due], on)
    log.info("admissions.reminders_sent", count=len(due))
    return len(due)


# --- retention (FR-ENQ-036, FR-ENQ-037) ---------------------------------------------------------


def purge_closed(tenant_id: uuid.UUID) -> dict[str, int]:
    """Daily retention, one school: enquiries not admitted are deleted ``retention_days`` after
    their season closed; admitted enquiries lose their contact fields then (the student's record
    holds them). In batches, each in its own transaction. A legal hold on the record class keeps
    everything; one on a student keeps that student's enquiry and its duplicates. Counts
    only."""
    cfg = load_config().season
    totals = {"deleted": 0, "cleared": 0}
    while True:
        with tenant_session(tenant_id) as session:
            held = holds.check(
                session, job="admissions.purge_closed", record_class="admission_enquiries"
            )
            if held.whole_class:
                return totals
            before = today(session) - dt.timedelta(days=cfg.retention_days)
            # Held enquiries are left out by the queries: held rows that sort first would
            # otherwise fill every batch and stop the later ones for good.
            ids = repo.expired_unadmitted(
                session, before, PURGE_BATCH, keep_students=held.student_ids
            )
            deleted = repo.delete_enquiries(session, ids)
            admitted = repo.expired_admitted_contacts(
                session, before, PURGE_BATCH, keep_students=held.student_ids
            )
            rows = repo.get_many(session, admitted)
            cleared = repo.clear_contact(session, admitted, repo.now(session))
            for enquiry_id in admitted:
                _event(session, rows[enquiry_id], "contact_cleared", actor=None)
        totals["deleted"] += deleted
        totals["cleared"] += cleared
        if len(ids) < PURGE_BATCH and len(admitted) < PURGE_BATCH:
            break
        if not deleted and not cleared:
            break
    if totals["deleted"] or totals["cleared"]:
        log.info(
            "admissions.purged", count=totals["deleted"], outcome=f"cleared:{totals['cleared']}"
        )
    return totals


def school_ids(statuses: tuple[str, ...] = ("active",)) -> list[uuid.UUID]:
    """Schools in ``statuses`` (default active; the jobs check each one's switch in its own
    session)."""
    with context_free_session() as session:
        return tenancy.list_tenant_ids(session, statuses)


# --- key rotation (SEC-012) ---------------------------------------------------------------------


def reencrypt_batch(
    session: Session, keyring: crypto.TenantKeyring, target_version: int, limit: int
) -> int:
    """DEK rotation (``app.students.rotation.Reencryptor``): the guardian name and phone under
    another key version are re-encrypted to ``target_version`` with the same associated data,
    and the phone index recomputed under it. Rows are locked (``SKIP LOCKED``)."""
    done = 0
    for row in repo.stale_ciphertexts(session, target_version, limit):
        values: dict[str, Any] = {"key_version": target_version}
        for column in (NAME_COLUMN, PHONE_COLUMN):
            blob: bytes | None = getattr(row, column)
            if blob is None or ciphertext_key_version(bytes(blob)) == target_version:
                continue
            values[column] = crypto.reencrypt_value(
                session,
                bytes(blob),
                table=TABLE,
                column=column,
                row_id=row.id,
                key_version=target_version,
                keyring=keyring,
            )
        phone = _phone(session, row)
        if phone is not None:
            values["phone_bidx"] = students.phone_index(
                session, phone, key_version=target_version
            ).digest
        repo.set_values(session, row.id, values)
        done += 1
    return done


key_rotation.register_reencryptor("admissions", reencrypt_batch)


def key_references(session: Session, key_version: int) -> int:
    """Rows whose contact ciphertext still uses ``key_version`` (retiring a key waits for 0)."""
    return repo.key_census(session).get(key_version, 0)


tenancy.KEY_REFERENCE_COUNTERS.append(key_references)


# --- full export, offboarding -------------------------------------------------------------------

EXPORT_COLUMNS: Final = (
    "id",
    "academic_year_id",
    "class_id",
    "child_first_name",
    "guardian_name",
    "phone",
    "phone_state",
    "source",
    "stage",
    "lost_reason",
    "assigned_membership_id",
    "next_follow_up_on",
    "appointment_at",
    "appointment_kind",
    "notes",
    "whatsapp_agreed",
    "whatsapp_agreed_at",
    "sibling_guardian_id",
    "duplicate_of",
    "student_id",
    "fee_receipt_id",
    "admitted_at",
    "contact_cleared_at",
    "closed_at",
    "season_closes_on",
    "created_by",
    "created_at",
    "updated_at",
    "version",
)
MASK: Final = "••••"


def export_records(session: Session, *, include_sensitive: bool) -> list[RecordTable]:
    """The register for the school's full data export (FR-ENQ-039): every enquiry (guardian
    names in clear; phone numbers ``••••`` unless ``include_sensitive``) and the timeline. No
    blind indexes or ciphertext. The only way identifiable enquiry data leaves SchoolOS."""
    rows, events = repo.export_tables(session)
    out: list[tuple[object, ...]] = []
    for r in rows:
        phone: str | None = None
        state: str | None = None
        if r.phone_ciphertext is not None:
            if include_sensitive:
                phone, state = _phone(session, r), "value"
            else:
                phone, state = MASK, "masked"
        out.append(
            (
                r.id,
                r.academic_year_id,
                r.class_id,
                r.child_first_name,
                _guardian_name(session, r),
                phone,
                state,
                r.source,
                r.stage,
                r.lost_reason,
                r.assigned_membership_id,
                r.next_follow_up_on,
                r.appointment_at,
                r.appointment_kind,
                r.notes,
                r.whatsapp_agreed,
                r.whatsapp_agreed_at,
                r.sibling_guardian_id,
                r.duplicate_of,
                r.student_id,
                r.fee_receipt_id,
                r.admitted_at,
                r.contact_cleared_at,
                r.closed_at,
                r.season_closes_on,
                r.created_by,
                r.created_at,
                r.updated_at,
                r.version,
            )
        )
    notes = () if include_sensitive else ("c3_masked",)
    return [
        RecordTable(name="admission_enquiries", columns=EXPORT_COLUMNS, rows=out, notes=notes),
        events,
    ]


_PURGE = purging.PurgeTables(
    deleted=("sis.admission_enquiry_events", "sis.admission_enquiries"),
)


def tenant_data_counts(session: Session) -> dict[str, int]:
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    """Delete the school's enquiry register (offboarding only; ADR-0029)."""
    return _PURGE.delete(session)


tenancy.register_data_owner(
    tenancy.TenantDataOwner(name="admissions", count=tenant_data_counts, purge=purge_tenant_data)
)


# --- access report and erasure (ADR-0048; FR-ENQ-040) -------------------------------------------


# Ids per statement when a subject's enquiries are checked or deleted (bound-parameter limit).
_SUBJECT_CHUNK: Final = 5000
# Enquiries the access report lists (the count above them is always complete).
_REPORT_SHOWN: Final = 500


def _subject_ids(session: Session, subject: Subject) -> list[uuid.UUID]:
    """Every enquiry of the subject, oldest first (no cap; FR-QA5-150)."""
    if subject.kind == "student":
        return repo.subject_ids(session, student_id=subject.id)
    if subject.kind != "guardian":
        return []
    digests = []
    for version in sorted(repo.phone_key_versions(session)):
        found = students.guardian_phone_index(session, subject.id, key_version=version)
        if found is not None:
            digests.append(found.digest)
    return repo.subject_ids(session, digests=digests, guardian_id=subject.id)


def _chunks(ids: list[uuid.UUID]) -> Iterator[list[uuid.UUID]]:
    for start in range(0, len(ids), _SUBJECT_CHUNK):
        yield ids[start : start + _SUBJECT_CHUNK]


def _fmt_date(value: dt.date | dt.datetime | None) -> str:
    if value is None:
        return ""
    if isinstance(value, dt.datetime):
        value = value.astimezone(IST).date()
    return value.strftime("%d/%m/%Y")


def subject_report(session: Session, subject: Subject) -> list[ReportSection]:
    """The subject's admission enquiries (a guardian: enquiries with their phone or linked to
    them as a sibling's guardian; a student: the enquiry that led to the admission). The
    family's own entries only; staff notes are summarised as present or not."""
    ids = _subject_ids(session, subject)
    if not ids:
        return []
    found = repo.get_many(session, ids[:_REPORT_SHOWN])
    shown = [found[i] for i in ids[:_REPORT_SHOWN] if i in found]
    names = _lookups(session, shown)
    events = repo.event_counts(session, [r.id for r in shown])
    return [
        ReportSection(
            class_key=RECORD_CLASS,
            title="Admission enquiries",
            columns=(
                "Enquired on",
                "Year sought",
                "Class sought",
                "Child's first name",
                "Phone ending",
                "Source",
                "Stage",
                "WhatsApp confirmation agreed",
                "Notes held",
                "Timeline entries",
                "Admitted on",
            ),
            rows=tuple(
                (
                    _fmt_date(r.created_at),
                    names.years.get(r.academic_year_id, ""),
                    names.classes.get(r.class_id, ""),
                    r.child_first_name,
                    r.phone_last4 or "",
                    r.source.replace("_", " "),
                    r.stage.replace("_", " "),
                    "Yes" if r.whatsapp_agreed else "No",
                    "Yes" if r.notes else "No",
                    str(events.get(r.id, 0)),
                    _fmt_date(r.admitted_at),
                )
                for r in shown
            ),
            note=(
                f"Showing the first {_REPORT_SHOWN} of {len(ids)} entries"
                if len(ids) > _REPORT_SHOWN
                else None
            ),
        )
    ]


def erase_for_subject(
    session: Session, subject: Subject, class_keys: Collection[str], *, dry_run: bool
) -> list[ErasureOutcome]:
    """Delete the subject's enquiries and their timelines (a dry run only counts them). The
    student record an admission created is not touched (it is an official record)."""
    if RECORD_CLASS not in class_keys or subject.kind not in ("student", "guardian"):
        return []
    ids = _subject_ids(session, subject)
    # A guardian's erasure keeps the enquiries about a child under a legal hold (ADR-0059).
    held = holds.check(session, job="privacy.erasure", record_class=RECORD_CLASS)
    kept: set[uuid.UUID] = set(ids) if held.whole_class else set()
    if not held.whole_class and held.student_ids:
        for part in _chunks(ids):
            kept |= repo.about_students(session, part, held.student_ids)
    ids = [i for i in ids if i not in kept]
    if dry_run:
        return [ErasureOutcome(RECORD_CLASS, len(ids), held=len(kept))]
    count = sum(repo.delete_enquiries(session, part) for part in _chunks(ids))
    audit.record(
        session,
        action=ERASED_EVENT,
        resource_type=subject.kind,
        resource_id=subject.id,
        summary={"class": RECORD_CLASS, "count": count},
        request_id=_request_id(),
    )
    return [ErasureOutcome(RECORD_CLASS, count, held=len(kept))]


__all__ = [
    "ADMIT",
    "CONFIRM_TASK",
    "MANAGE",
    "PURGE_JOB",
    "READ",
    "REPORTS",
    "ConfirmationRefused",
    "ModuleHidden",
    "admit",
    "admit_preview",
    "check_duplicates",
    "create",
    "deliver_confirmation",
    "enabled",
    "erase_for_subject",
    "export_records",
    "get_detail",
    "key_references",
    "log_call",
    "mark_duplicate",
    "move_stage",
    "overview",
    "purge_closed",
    "purge_tenant_data",
    "reencrypt_batch",
    "report",
    "school_ids",
    "search",
    "send_confirmation",
    "send_reminders",
    "subject_report",
    "tenant_data_counts",
    "today",
    "update",
]
