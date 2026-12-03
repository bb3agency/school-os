"""Committees register (FC-05; FR-CMT-001..FR-CMT-030; ADR-0068; docs/05 §16.13).

The school's statutory and board-required committees (safety, child protection, POSH Internal
Committee, the CBSE School Managing Committee or the RTE School Management Committee, PTA,
anti-bullying, grievance redressal): who sits on them, their terms, their meetings, minutes and
action points, with composition hints and reminders.

- **Catalogue (FR-CMT-001..FR-CMT-004).** ``committees.yaml`` (``verified: false``, a source
  per kind): kinds, roles, composition hints, usual term, meetings a year, whether the
  proceedings are confidential, the Appendix IX items a committee's list backs.
- **Committees (FR-CMT-005..FR-CMT-009).** ``committees.manage`` sets one up (one active
  committee per catalogue kind; ``other`` named by the school), changes its term and list
  document, dissolves it (kept, read-only).
- **Members (FR-CMT-010..FR-CMT-014).** Adults only: staff picked from the school's active
  members, or parents and external members typed with name and role. A phone is optional for
  typed members, encrypted under the school's key, shown only to ``committees.manage`` and
  erased when the member leaves. "Is a woman" is asked only on kinds with a women rule.
- **Composition (FR-CMT-015..FR-CMT-017).** The active members are checked against the kind's
  hints (``committees_config.composition``): gaps are shown, never enforced.
- **Meetings (FR-CMT-019..FR-CMT-023).** Date, attendees (members of the committee), typed
  minutes (encrypted; a full Aadhaar number is masked before it is stored) or a minutes document
  (its own access list applies), action points. Confidential kinds (POSH, child protection,
  anti-bullying, grievance) take minutes only as a document: no typed minutes or action points.
- **Reminders (FR-CMT-018).** Daily, in-app, to the holders of ``committees.manage``: the term
  ending (lead days, then every ``term_expired_every_days`` once ended) and the next meeting
  (one interval after the latest meeting or the term start). Idempotent per committee and lead
  day; a new meeting or a new term end restarts them.
- **Disclosure, packs (FR-CMT-024, FR-CMT-025).** Appendix IX items (SMC, PTA lists) show the
  committee that backs them and its list document; the inspection pack's committees item is
  ``ready`` when every applicable kind has a committee with no composition gap.
- **Audit (FR-CMT-026).** ``compliance.committee.*`` in the same transaction: ids, kind, dates,
  counts and codes; never names, phones, minutes or action point text.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.audit import service as audit
from app.authz.context import UserContext
from app.compliance import checks
from app.compliance import committees_config as cfg
from app.compliance import committees_repository as repo
from app.compliance import repository as cert_repo
from app.compliance import safety_config as safety_cfg
from app.compliance.committees_models import Committee, CommitteeMeeting, CommitteeMember
from app.compliance.committees_schemas import (
    CommitteeActionIn,
    CommitteeActionOut,
    CommitteeAttendeeOut,
    CommitteeCompositionOut,
    CommitteeCountsOut,
    CommitteeCreate,
    CommitteeDetailOut,
    CommitteeIssueOut,
    CommitteeKindOut,
    CommitteeMeetingDetailOut,
    CommitteeMeetingIn,
    CommitteeMeetingOut,
    CommitteeMemberCreate,
    CommitteeMemberOut,
    CommitteeMemberRemove,
    CommitteeMemberUpdate,
    CommitteeReturnOut,
    CommitteeRoleOut,
    CommitteeRoleRuleOut,
    CommitteesOverviewOut,
    CommitteeStaffOut,
    CommitteeSummaryOut,
    CommitteeUpdate,
)
from app.compliance.config import due_reminder
from app.compliance.schemas import DocumentRefOut
from app.core.crypto import ciphertext_key_version
from app.core.db import tenant_session
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.core.records import RecordTable
from app.core.redaction import contains_full_aadhaar, mask_aadhaar
from app.core.report_format import fmt_date
from app.core.subjects import ReportSection, Subject
from app.documents import service as documents
from app.identity import service as identity
from app.notifications import service as notifications
from app.staff import service as staff_register
from app.students import crypto
from app.students import rotation as key_rotation
from app.students.definitions import normalize_phone, phone_display
from app.tenancy import service as tenancy

READ: Final = "committees.read"
MANAGE: Final = "committees.manage"
RESOURCE: Final = "committee"
MEMBER_RESOURCE: Final = "committee_member"
MEETING_RESOURCE: Final = "committee_meeting"
TERM_TEMPLATE: Final = "compliance.committee.term_due"
MEETING_TEMPLATE: Final = "compliance.committee.meeting_due"
MEMBERS_CLASS: Final = "committee_members"
MANAGERS = notifications.PermissionSelector(MANAGE)
IST: Final = ZoneInfo("Asia/Kolkata")
MASK: Final = "••••"

PHONE_TABLE: Final = "ops.committee_members"
PHONE_COLUMN: Final = "phone_ciphertext"
MINUTES_TABLE: Final = "ops.committee_meetings"
MINUTES_COLUMN: Final = "minutes_ciphertext"

log = get_logger(__name__)

# A bad catalogue stops the API at start-up (FR-CMT-001).
cfg.catalogue()


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def today(session: Session) -> dt.date:
    """Today in IST from the database clock (as the certificate register)."""
    return cert_repo.now(session).astimezone(IST).date()


def _audit(
    session: Session,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    summary: Mapping[str, Any],
    *,
    system: bool = False,
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=dict(summary),
        actor_type="system" if system else "user",
        request_id=None if system else _request_id(),
    )


def _committee_summary(row: Committee) -> dict[str, Any]:
    return {
        "kind": row.kind,
        "term_start": row.term_start.isoformat(),
        "term_end": row.term_end.isoformat() if row.term_end else None,
        "status": row.status,
        "list_document_id": str(row.list_document_id) if row.list_document_id else None,
    }


# --- encryption (C3 values under the school's DEK) ------------------------------------------------


def _encrypt(
    session: Session, text: str, *, table: str, column: str, row_id: uuid.UUID
) -> tuple[bytes, int]:
    return crypto.encrypt_value(session, text, table=table, column=column, row_id=row_id)


def _decrypt(
    session: Session, blob: bytes | None, *, table: str, column: str, row_id: uuid.UUID
) -> str | None:
    if blob is None:
        return None
    return crypto.decrypt_value(session, bytes(blob), table=table, column=column, row_id=row_id)


def _phone(session: Session, row: CommitteeMember) -> str | None:
    raw = _decrypt(
        session, row.phone_ciphertext, table=PHONE_TABLE, column=PHONE_COLUMN, row_id=row.id
    )
    return phone_display(raw) if raw else None


def _minutes(session: Session, row: CommitteeMeeting) -> str | None:
    return _decrypt(
        session, row.minutes_ciphertext, table=MINUTES_TABLE, column=MINUTES_COLUMN, row_id=row.id
    )


# --- catalogue out ------------------------------------------------------------------------------


def _role_label(role: str) -> str:
    return cfg.catalogue().roles.get(role, role.replace("_", " ").capitalize())


def _kind(row: Committee) -> cfg.CommitteeKind:
    cat = cfg.catalogue()
    return cat.kinds.get(row.kind) or cat.kinds[cfg.OTHER]


def _display_name(row: Committee) -> str:
    return row.name or _kind(row).label


def _kind_out(key: str, kind: cfg.CommitteeKind, boards: Sequence[str]) -> CommitteeKindOut:
    rules = kind.composition
    return CommitteeKindOut(
        kind=key,
        label=kind.label,
        boards=list(kind.boards),
        confidential=kind.confidential,
        term_months=kind.term_months,
        meetings_per_year=kind.meetings_per_year,
        composition=CommitteeCompositionOut(
            min_members=rules.min_members,
            women_min=rules.women_min,
            women_share_min=rules.women_share_min,
            category_share_min=dict(rules.category_share_min),
            roles=[
                CommitteeRoleRuleOut(
                    role=r.role,
                    role_label=_role_label(r.role),
                    min=r.min,
                    max=r.max,
                    woman=r.woman,
                    category=r.category,
                )
                for r in rules.roles
            ],
            asks_gender=rules.asks_gender,
        ),
        note=kind.note,
        applies_note=kind.applies_note,
        source=kind.source,
        verified=kind.verified,
        applies=key != cfg.OTHER and kind.applies_to(boards),
        disclosure_items=list(kind.disclosure_items),
    )


# --- state of one committee -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _State:
    active_members: int
    issues: list[cfg.Issue]
    composition_state: str
    term_state: cfg.TermState
    last_meeting_on: dt.date | None
    next_meeting_due: dt.date | None
    meeting_state: cfg.MeetingState


def _seats(rows: Iterable[CommitteeMember]) -> list[cfg.Seat]:
    return [
        cfg.Seat(role=m.role, category=cast(cfg.Category, m.category), woman=m.is_woman)
        for m in rows
        if m.status == repo.ACTIVE
    ]


def _state(
    row: Committee,
    members: Sequence[CommitteeMember],
    last_held: dt.date | None,
    day: dt.date,
) -> _State:
    cat = cfg.catalogue()
    kind = _kind(row)
    seats = _seats(members)
    issues = cfg.composition(kind.composition, seats)
    has_hints = kind.composition != cfg.Composition()
    due = cfg.meeting_due(kind, row.term_start, last_held) if row.status == repo.ACTIVE else None
    return _State(
        active_members=len(seats),
        issues=issues,
        composition_state=("incomplete" if issues else "ok") if has_hints else "no_hints",
        term_state=cfg.term_state(row.term_end, day, due_soon_days=cat.term_due_soon_days),
        last_meeting_on=last_held,
        next_meeting_due=due,
        meeting_state=cfg.meeting_state(due, day, due_soon_days=cat.meeting_due_soon_days),
    )


def _summary_out(row: Committee, state: _State) -> CommitteeSummaryOut:
    kind = _kind(row)
    return CommitteeSummaryOut(
        id=row.id,
        kind=row.kind,
        kind_label=kind.label,
        name=row.name,
        display_name=_display_name(row),
        confidential=kind.confidential,
        status="dissolved" if row.status == "dissolved" else "active",
        term_start=row.term_start,
        term_end=row.term_end,
        term_state=state.term_state,
        active_members=state.active_members,
        composition_state=cast(Any, state.composition_state),
        issues_count=len(state.issues),
        last_meeting_on=state.last_meeting_on,
        next_meeting_due=state.next_meeting_due,
        meeting_state=state.meeting_state,
        version=row.version,
    )


def _issue_out(issue: cfg.Issue) -> CommitteeIssueOut:
    return CommitteeIssueOut(
        code=issue.code,
        role=issue.role,
        role_label=_role_label(issue.role) if issue.role else None,
        category=issue.category,
        needed=issue.needed,
        have=issue.have,
    )


def _states(session: Session, rows: Sequence[Committee], day: dt.date) -> dict[uuid.UUID, _State]:
    ids = [r.id for r in rows]
    by_committee: dict[uuid.UUID, list[CommitteeMember]] = {}
    for m in repo.members(session, ids, active_only=True):
        by_committee.setdefault(m.committee_id, []).append(m)
    last = repo.last_meetings(session, ids)
    return {r.id: _state(r, by_committee.get(r.id, []), last.get(r.id), day) for r in rows}


# --- overview and detail --------------------------------------------------------------------------


def _staff_options(session: Session, ctx: UserContext) -> list[CommitteeStaffOut]:
    if not ctx.has(MANAGE):
        return []
    return sorted(
        (
            CommitteeStaffOut(membership_id=m.membership_id, display_name=m.display_name)
            for m in identity.active_members(session)
        ),
        key=lambda o: o.display_name.casefold(),
    )


_ORDER: Final = {"overdue": 0, "due_soon": 1, "ok": 2, "none": 3}


def overview(session: Session, ctx: UserContext) -> CommitteesOverviewOut:
    """Every committee with its status chips (composition, next meeting, term), counts, the
    kinds that apply to the school with no committee yet, and the catalogue (``committees.read``;
    FR-CMT-005, FR-CMT-017)."""
    cat = cfg.catalogue()
    day = today(session)
    boards, _ = tenancy.school_boards(session)
    rows = repo.committees(session, include_dissolved=True)
    states = _states(session, rows, day)
    active = [r for r in rows if r.status == repo.ACTIVE]
    keys = list(cat.kinds)
    active.sort(
        key=lambda r: (
            _ORDER[states[r.id].meeting_state],
            keys.index(r.kind) if r.kind in keys else len(keys),
            _display_name(r).casefold(),
        )
    )
    items = [_summary_out(r, states[r.id]) for r in active]
    dissolved = [_summary_out(r, states[r.id]) for r in rows if r.status != repo.ACTIVE]
    have = {r.kind for r in active}
    missing = [k for k, v in cat.kinds_for(boards).items() if v.expected and k not in have]
    counts = CommitteeCountsOut(
        committees=len(items),
        composition_incomplete=sum(1 for i in items if i.composition_state == "incomplete"),
        meetings_due=sum(1 for i in items if i.meeting_state in ("overdue", "due_soon")),
        terms_ending=sum(1 for i in items if i.term_state in ("ending", "ended")),
        missing_kinds=len(missing),
    )
    return CommitteesOverviewOut(
        items=items,
        dissolved=dissolved,
        counts=counts,
        missing_kinds=missing,
        kinds=[_kind_out(k, v, boards) for k, v in cat.kinds.items()],
        roles=[CommitteeRoleOut(key=k, label=v) for k, v in cat.roles.items()],
        staff=_staff_options(session, ctx),
        term_due_soon_days=cat.term_due_soon_days,
        meeting_due_soon_days=cat.meeting_due_soon_days,
        verified=cat.verified,
        today=day,
    )


def _doc_refs(
    session: Session, ctx: UserContext, ids: Iterable[uuid.UUID | None]
) -> dict[uuid.UUID, DocumentRefOut]:
    wanted = sorted({i for i in ids if i is not None})
    if not wanted:
        return {}
    visible = documents.visible_document_ids(session, ctx, wanted)
    out: dict[uuid.UUID, DocumentRefOut] = {}
    for doc_id in wanted:
        title = documents.get_document(session, ctx, doc_id).title if doc_id in visible else None
        out[doc_id] = DocumentRefOut(id=doc_id, title=title)
    return out


def _member_outs(
    session: Session, ctx: UserContext, rows: Sequence[CommitteeMember]
) -> list[CommitteeMemberOut]:
    staff_ids = {m.membership_id for m in rows if m.membership_id is not None}
    names = identity.member_display_names(session, staff_ids) if staff_ids else {}
    active = {m for m in staff_ids if identity.is_active_member(session, m)}
    manager = ctx.has(MANAGE)
    out = []
    for m in rows:
        out.append(
            CommitteeMemberOut(
                id=m.id,
                category=cast(cfg.Category, m.category),
                membership_id=m.membership_id,
                display_name=names.get(m.membership_id) if m.membership_id else m.name,
                role=m.role,
                role_label=_role_label(m.role),
                is_woman=m.is_woman,
                has_phone=m.phone_ciphertext is not None,
                phone=_phone(session, m) if manager else None,
                from_on=m.from_on,
                left_on=m.left_on,
                status="left" if m.status == "left" else "active",
                staff_active=(m.membership_id in active) if m.membership_id else None,
                version=m.version,
            )
        )
    return out


def _action_outs(
    points: Sequence[Mapping[str, Any]], names: Mapping[uuid.UUID, str | None]
) -> list[CommitteeActionOut]:
    out = []
    for p in points:
        owner = uuid.UUID(p["owner_member_id"]) if p.get("owner_member_id") else None
        due = dt.date.fromisoformat(p["due_on"]) if p.get("due_on") else None
        out.append(
            CommitteeActionOut(
                text=str(p.get("text", "")),
                owner_member_id=owner,
                owner_name=names.get(owner) if owner else None,
                due_on=due,
                done=bool(p.get("done", False)),
            )
        )
    return out


def _meeting_outs(
    session: Session,
    ctx: UserContext,
    rows: Sequence[CommitteeMeeting],
    member_names: Mapping[uuid.UUID, str | None],
) -> list[CommitteeMeetingOut]:
    docs = _doc_refs(session, ctx, [r.minutes_document_id for r in rows])
    found = identity.members_for_users(session, [r.recorded_by for r in rows]) if rows else {}
    out = []
    for r in rows:
        actions = _action_outs(r.action_points or [], member_names)
        out.append(
            CommitteeMeetingOut(
                id=r.id,
                committee_id=r.committee_id,
                held_on=r.held_on,
                attendee_ids=list(r.attendee_ids or []),
                attendees_count=len(r.attendee_ids or []),
                has_minutes_text=r.minutes_ciphertext is not None,
                minutes_document=docs.get(r.minutes_document_id) if r.minutes_document_id else None,
                action_points=actions,
                open_actions=sum(1 for a in actions if not a.done),
                status="removed" if r.status == "removed" else "recorded",
                recorded_by_name=found.get(r.recorded_by, (None, None))[1],
                created_at=r.created_at,
                version=r.version,
            )
        )
    return out


def _get(session: Session, committee_id: uuid.UUID, *, lock: bool = False) -> Committee:
    row = repo.get_committee(session, committee_id, lock=lock)
    if row is None:
        raise NotFound("Committee not found")
    return row


def _returns(session: Session, row: Committee, day: dt.date) -> list[CommitteeReturnOut]:
    """The yearly returns of an active committee's kind, with when each is due (FR-FIT-104)."""
    kinds = {k: v for k, v in safety_cfg.checks().kinds.items() if v.committee == row.kind}
    if not kinds or row.status != repo.ACTIVE:
        return []
    return [
        CommitteeReturnOut(
            kind=s.kind,
            label=s.kind_label,
            note=kinds[s.kind].note,
            state=s.state,
            last_done_on=s.last_done_on,
            next_due=s.next_due,
        )
        for s in checks.statuses(session, day)
        if s.kind in kinds
    ]


def detail(session: Session, ctx: UserContext, committee_id: uuid.UUID) -> CommitteeDetailOut:
    """One committee with its members (current and past), meetings, composition gaps and kind
    (``committees.read``; FR-CMT-006). Phones only for ``committees.manage``."""
    row = _get(session, committee_id)
    day = today(session)
    boards, _ = tenancy.school_boards(session)
    members = repo.members(session, [row.id])
    meetings = repo.meetings(session, row.id)
    state = _state(row, members, meetings[0].held_on if meetings else None, day)
    member_outs = _member_outs(session, ctx, members)
    names = {m.id: m.display_name for m in member_outs}
    docs = _doc_refs(session, ctx, [row.list_document_id])
    kind = _kind(row)
    base = _summary_out(row, state)
    return CommitteeDetailOut(
        **base.model_dump(),
        list_document=docs.get(row.list_document_id) if row.list_document_id else None,
        members=member_outs,
        meetings=_meeting_outs(session, ctx, meetings, names),
        issues=[_issue_out(i) for i in state.issues],
        kind_info=_kind_out(
            row.kind if row.kind in cfg.catalogue().kinds else cfg.OTHER, kind, boards
        ),
        suggested_term_end=cfg.suggested_term_end(kind, row.term_start),
        returns=_returns(session, row, day),
        dissolved_at=row.dissolved_at,
        created_at=row.created_at,
    )


# --- committees: write ----------------------------------------------------------------------------


def _check_document(
    session: Session, ctx: UserContext, document_id: uuid.UUID | None, field: str
) -> list[dict[str, str]]:
    if document_id is None:
        return []
    if documents.is_visible(session, ctx, document_id) and documents.evidence_exists(
        session, document_id
    ):
        return []
    return [_error(field, "document_not_found")]


def _check_fields(
    session: Session,
    ctx: UserContext,
    *,
    kind_key: str,
    name: str | None,
    term_start: dt.date,
    term_end: dt.date | None,
    list_document_id: uuid.UUID | None,
) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    if kind_key == cfg.OTHER and (name is None or len(name) < 3):
        errors.append(_error("name", "committee_name_required"))
    elif name is not None and len(name) < 3:
        errors.append(_error("name", "committee_name_too_short"))
    if name and contains_full_aadhaar(name):
        errors.append(_error("name", "aadhaar_full_number_rejected"))
    if term_end is not None and term_end < term_start:
        errors.append(_error("term_end", "term_end_before_start"))
    errors.extend(_check_document(session, ctx, list_document_id, "list_document_id"))
    return errors


def create(session: Session, ctx: UserContext, data: CommitteeCreate) -> CommitteeDetailOut:
    """Set up a committee (``committees.manage``; FR-CMT-007). Errors (422):
    ``unknown_committee_kind``, ``committee_name_required``, ``committee_name_too_short``,
    ``term_end_before_start``, ``document_not_found``, ``aadhaar_full_number_rejected``; 409
    ``committee_exists`` when the kind already has an active committee."""
    cat = cfg.catalogue()
    errors: list[dict[str, str]] = []
    if data.kind not in cat.kinds:
        errors.append(_error("kind", "unknown_committee_kind"))
    errors.extend(
        _check_fields(
            session,
            ctx,
            kind_key=data.kind,
            name=data.name,
            term_start=data.term_start,
            term_end=data.term_end,
            list_document_id=data.list_document_id,
        )
    )
    if errors:
        raise ValidationFailed(errors)
    if data.kind != cfg.OTHER and repo.active_of_kind(session, data.kind) is not None:
        raise Conflict(
            "The school already has this committee. Dissolve it before setting up a new one.",
            code="committee_exists",
        )
    row = repo.insert_committee(
        session,
        id=new_id(),
        tenant_id=cert_repo.current_tenant_id(session),
        kind=data.kind,
        name=data.name,
        term_start=data.term_start,
        term_end=data.term_end,
        list_document_id=data.list_document_id,
        created_by=ctx.user_id,
    )
    _audit(session, "compliance.committee.created", RESOURCE, row.id, _committee_summary(row))
    return detail(session, ctx, row.id)


def _stale() -> PreconditionFailed:
    return PreconditionFailed("The committee was changed by someone else. Reload it.")


def _require_active(row: Committee) -> None:
    if row.status != repo.ACTIVE:
        raise Conflict("This committee was dissolved.", code="committee_dissolved")


def update(
    session: Session,
    ctx: UserContext,
    committee_id: uuid.UUID,
    data: CommitteeUpdate,
    *,
    expected_version: int,
) -> CommitteeDetailOut:
    """Change the name, term or list document (``committees.manage``, ``If-Match``;
    FR-CMT-008). A new term end restarts the term reminders. Errors as :func:`create`; 409
    ``committee_dissolved``; 412 stale ``If-Match``."""
    row = _get(session, committee_id, lock=True)
    if row.version != expected_version:
        raise _stale()
    _require_active(row)
    errors = _check_fields(
        session,
        ctx,
        kind_key=row.kind,
        name=data.name,
        term_start=data.term_start,
        term_end=data.term_end,
        list_document_id=data.list_document_id,
    )
    if errors:
        raise ValidationFailed(errors)
    values: dict[str, Any] = {
        "name": data.name,
        "term_start": data.term_start,
        "term_end": data.term_end,
        "list_document_id": data.list_document_id,
    }
    if data.term_end != row.term_end:
        values |= {"term_reminded_lead": None, "term_reminded_on": None}
    if data.term_start != row.term_start:
        values |= {"meeting_reminded_lead": None, "meeting_reminded_on": None}
    changed = sorted(
        k
        for k in ("name", "term_start", "term_end", "list_document_id")
        if values[k] != getattr(row, k)
    )
    updated = repo.update_committee(session, row, values, expected_version=expected_version)
    if updated is None:
        raise _stale()
    _audit(
        session,
        "compliance.committee.updated",
        RESOURCE,
        updated.id,
        {**_committee_summary(updated), "fields": changed},
    )
    return detail(session, ctx, updated.id)


def dissolve(
    session: Session, ctx: UserContext, committee_id: uuid.UUID, *, expected_version: int
) -> CommitteeDetailOut:
    """Dissolve a committee (kept, read-only, no reminders; ``committees.manage``,
    ``If-Match``; FR-CMT-009). Its typed members' phones are erased. 409
    ``committee_dissolved``; 412 stale ``If-Match``."""
    row = _get(session, committee_id, lock=True)
    if row.version != expected_version:
        raise _stale()
    _require_active(row)
    day = today(session)
    left = 0
    for m in repo.members(session, [row.id], active_only=True):
        repo.update_member(
            session,
            m,
            {
                "status": "left",
                "left_on": max(day, m.from_on),
                "phone_ciphertext": None,
                "key_version": None,
            },
            expected_version=m.version,
        )
        left += 1
    updated = repo.update_committee(
        session,
        row,
        {
            "status": "dissolved",
            "dissolved_at": cert_repo.now(session),
            "dissolved_by": ctx.user_id,
        },
        expected_version=expected_version,
    )
    if updated is None:
        raise _stale()
    _audit(
        session,
        "compliance.committee.dissolved",
        RESOURCE,
        updated.id,
        {**_committee_summary(updated), "members_left": left},
    )
    return detail(session, ctx, updated.id)


# --- members --------------------------------------------------------------------------------------


def _member_summary(row: CommitteeMember, extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return {
        "committee_id": str(row.committee_id),
        "category": row.category,
        "membership_id": str(row.membership_id) if row.membership_id else None,
        "role": row.role,
        "contact_held": row.phone_ciphertext is not None,
        "status": row.status,
        **dict(extra or {}),
    }


def _phone_value(raw: str | None, errors: list[dict[str, str]]) -> str | None:
    if raw is None or not raw.strip():
        return None
    try:
        return normalize_phone(raw)
    except ValidationFailed as exc:
        errors.extend(exc.errors)
        return None


def _check_member(
    kind: cfg.CommitteeKind,
    *,
    category: str,
    name: str | None,
    role: str,
    is_woman: bool | None,
    phone: str | None,
    errors: list[dict[str, str]],
) -> str | None:
    """Shared member rules; returns the normalised phone."""
    if role not in cfg.catalogue().roles:
        errors.append(_error("role", "unknown_committee_role"))
    if category == "staff":
        if name is not None:
            errors.append(_error("name", "name_not_for_staff"))
        if phone:
            errors.append(_error("phone", "phone_not_for_staff"))
    elif name is None or len(name) < 2:
        errors.append(_error("name", "member_name_required"))
    elif contains_full_aadhaar(name):
        errors.append(_error("name", "aadhaar_full_number_rejected"))
    if is_woman is not None and not kind.composition.asks_gender:
        errors.append(_error("is_woman", "gender_not_asked"))
    return _phone_value(phone, errors) if category != "staff" else None


def add_member(
    session: Session, ctx: UserContext, committee_id: uuid.UUID, data: CommitteeMemberCreate
) -> CommitteeDetailOut:
    """Add a member (``committees.manage``; FR-CMT-010..FR-CMT-012). Errors (422):
    ``unknown_committee_role``, ``membership_required``, ``member_not_active``,
    ``membership_not_allowed``, ``member_name_required``, ``name_not_for_staff``,
    ``phone_not_for_staff``, ``invalid_phone``, ``gender_not_asked``, ``joined_in_future``,
    ``aadhaar_full_number_rejected``; 409 ``committee_dissolved``, ``already_on_committee``."""
    row = _get(session, committee_id, lock=True)
    _require_active(row)
    kind = _kind(row)
    day = today(session)
    errors: list[dict[str, str]] = []
    if data.category == "staff":
        if data.membership_id is None:
            errors.append(_error("membership_id", "membership_required"))
        elif not identity.is_active_member(session, data.membership_id):
            errors.append(_error("membership_id", "member_not_active"))
    elif data.membership_id is not None:
        errors.append(_error("membership_id", "membership_not_allowed"))
    phone = _check_member(
        kind,
        category=data.category,
        name=data.name,
        role=data.role,
        is_woman=data.is_woman,
        phone=data.phone,
        errors=errors,
    )
    from_on = data.from_on or day
    if from_on > day:
        errors.append(_error("from_on", "joined_in_future"))
    if errors:
        raise ValidationFailed(errors)
    if data.membership_id is not None and repo.active_seat(session, row.id, data.membership_id):
        raise Conflict(
            "This staff member is already on the committee.", code="already_on_committee"
        )
    member_id = new_id()
    blob, version = (
        _encrypt(session, phone, table=PHONE_TABLE, column=PHONE_COLUMN, row_id=member_id)
        if phone
        else (None, None)
    )
    member = repo.insert_member(
        session,
        id=member_id,
        tenant_id=row.tenant_id,
        committee_id=row.id,
        category=data.category,
        membership_id=data.membership_id if data.category == "staff" else None,
        name=data.name if data.category != "staff" else None,
        role=data.role,
        is_woman=data.is_woman,
        phone_ciphertext=blob,
        key_version=version,
        from_on=from_on,
        created_by=ctx.user_id,
    )
    _audit(
        session,
        "compliance.committee_member.added",
        MEMBER_RESOURCE,
        member.id,
        _member_summary(member),
    )
    return detail(session, ctx, row.id)


def _get_member(session: Session, member_id: uuid.UUID) -> tuple[CommitteeMember, Committee]:
    member = repo.get_member(session, member_id, lock=True)
    if member is None:
        raise NotFound("Committee member not found")
    return member, _get(session, member.committee_id, lock=True)


def update_member(
    session: Session,
    ctx: UserContext,
    member_id: uuid.UUID,
    data: CommitteeMemberUpdate,
    *,
    expected_version: int,
) -> CommitteeDetailOut:
    """Change a member's role, typed name, phone or start date (``committees.manage``,
    ``If-Match``; FR-CMT-013). Errors as :func:`add_member`; 409 ``member_left``."""
    member, row = _get_member(session, member_id)
    if member.version != expected_version:
        raise PreconditionFailed("The member was changed by someone else. Reload it.")
    _require_active(row)
    if member.status != repo.ACTIVE:
        raise Conflict("This member has left the committee.", code="member_left")
    errors: list[dict[str, str]] = []
    phone = _check_member(
        _kind(row),
        category=member.category,
        name=data.name,
        role=data.role,
        is_woman=data.is_woman,
        phone=data.phone,
        errors=errors,
    )
    if data.from_on > today(session):
        errors.append(_error("from_on", "joined_in_future"))
    if errors:
        raise ValidationFailed(errors)
    old_phone = _decrypt(
        session, member.phone_ciphertext, table=PHONE_TABLE, column=PHONE_COLUMN, row_id=member.id
    )
    values: dict[str, Any] = {
        "role": data.role,
        "is_woman": data.is_woman,
        "from_on": data.from_on,
    }
    if member.category != "staff":
        values["name"] = data.name
    fields = sorted(k for k, v in values.items() if getattr(member, k) != v)
    if phone != old_phone:
        blob, version = (
            _encrypt(session, phone, table=PHONE_TABLE, column=PHONE_COLUMN, row_id=member.id)
            if phone
            else (None, None)
        )
        values |= {"phone_ciphertext": blob, "key_version": version}
        fields.append("contact")
    updated = repo.update_member(session, member, values, expected_version=expected_version)
    if updated is None:
        raise PreconditionFailed("The member was changed by someone else. Reload it.")
    _audit(
        session,
        "compliance.committee_member.updated",
        MEMBER_RESOURCE,
        updated.id,
        _member_summary(updated, {"fields": sorted(fields)}),
    )
    return detail(session, ctx, row.id)


def remove_member(
    session: Session,
    ctx: UserContext,
    member_id: uuid.UUID,
    data: CommitteeMemberRemove,
    *,
    expected_version: int,
) -> CommitteeDetailOut:
    """Record that a member left (kept as a past member; the phone is erased;
    ``committees.manage``, ``If-Match``; FR-CMT-014). Errors: 422 ``left_before_joined``,
    ``left_in_future``; 409 ``member_left``, ``committee_dissolved``; 412 stale."""
    member, row = _get_member(session, member_id)
    if member.version != expected_version:
        raise PreconditionFailed("The member was changed by someone else. Reload it.")
    _require_active(row)
    if member.status != repo.ACTIVE:
        raise Conflict("This member has already left the committee.", code="member_left")
    day = today(session)
    left_on = data.left_on or day
    errors = []
    if left_on < member.from_on:
        errors.append(_error("left_on", "left_before_joined"))
    if left_on > day:
        errors.append(_error("left_on", "left_in_future"))
    if errors:
        raise ValidationFailed(errors)
    updated = repo.update_member(
        session,
        member,
        {"status": "left", "left_on": left_on, "phone_ciphertext": None, "key_version": None},
        expected_version=expected_version,
    )
    if updated is None:
        raise PreconditionFailed("The member was changed by someone else. Reload it.")
    _audit(
        session,
        "compliance.committee_member.left",
        MEMBER_RESOURCE,
        updated.id,
        _member_summary(updated, {"left_on": left_on.isoformat()}),
    )
    return detail(session, ctx, row.id)


# --- meetings -------------------------------------------------------------------------------------


def _mask(text: str | None) -> tuple[str | None, bool]:
    if text is None:
        return None, False
    masked = mask_aadhaar(text)
    return masked, masked != text


def _check_meeting(
    session: Session,
    ctx: UserContext,
    row: Committee,
    data: CommitteeMeetingIn,
    member_ids: set[uuid.UUID],
) -> None:
    kind = _kind(row)
    errors: list[dict[str, str]] = []
    if data.held_on > today(session):
        errors.append(_error("held_on", "held_in_future"))
    if data.held_on < row.term_start:
        errors.append(_error("held_on", "held_before_term"))
    if len(set(data.attendee_ids)) != len(data.attendee_ids):
        errors.append(_error("attendee_ids", "attendee_repeated"))
    if any(a not in member_ids for a in data.attendee_ids):
        errors.append(_error("attendee_ids", "attendee_not_member"))
    if kind.confidential:
        if data.minutes_text is not None:
            errors.append(_error("minutes_text", "minutes_text_confidential"))
        if data.action_points:
            errors.append(_error("action_points", "action_points_confidential"))
    for i, point in enumerate(data.action_points):
        if point.owner_member_id is not None and point.owner_member_id not in member_ids:
            errors.append(_error(f"action_points.{i}.owner_member_id", "action_owner_not_member"))
    errors.extend(_check_document(session, ctx, data.minutes_document_id, "minutes_document_id"))
    if errors:
        raise ValidationFailed(errors)


def _actions_json(points: Sequence[CommitteeActionIn]) -> tuple[list[dict[str, Any]], bool]:
    out: list[dict[str, Any]] = []
    masked_any = False
    for p in points:
        text, masked = _mask(p.text)
        masked_any = masked_any or masked
        out.append(
            {
                "text": text,
                "owner_member_id": str(p.owner_member_id) if p.owner_member_id else None,
                "due_on": p.due_on.isoformat() if p.due_on else None,
                "done": p.done,
            }
        )
    return out, masked_any


def _meeting_summary(
    row: CommitteeMeeting, extra: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    points = row.action_points or []
    return {
        "committee_id": str(row.committee_id),
        "held_on": row.held_on.isoformat(),
        "attendees": len(row.attendee_ids or []),
        "minutes_typed": row.minutes_ciphertext is not None,
        "minutes_document_id": str(row.minutes_document_id) if row.minutes_document_id else None,
        "action_points": len(points),
        "actions_done": sum(1 for p in points if p.get("done")),
        "status": row.status,
        **dict(extra or {}),
    }


def meeting(
    session: Session, ctx: UserContext, meeting_id: uuid.UUID, *, masked: bool = False
) -> CommitteeMeetingDetailOut:
    """One meeting with its minutes, attendees and action points (``committees.read``;
    FR-CMT-021). The minutes document's title shows only when its access list lets you see it."""
    row = repo.get_meeting(session, meeting_id)
    if row is None:
        raise NotFound("Meeting not found")
    committee = _get(session, row.committee_id)
    members = _member_outs(session, ctx, repo.members(session, [committee.id]))
    names = {m.id: m.display_name for m in members}
    roles = {m.id: m.role_label for m in members}
    (base,) = _meeting_outs(session, ctx, [row], names)
    kind = _kind(committee)
    return CommitteeMeetingDetailOut(
        **base.model_dump(),
        committee_name=_display_name(committee),
        committee_kind_label=kind.label,
        confidential=kind.confidential,
        minutes_text=_minutes(session, row),
        attendees=[
            CommitteeAttendeeOut(
                member_id=a, display_name=names.get(a), role_label=roles.get(a, "")
            )
            for a in row.attendee_ids or []
        ],
        members=members,
        masked=masked,
    )


def _committee_member_ids(session: Session, committee_id: uuid.UUID) -> set[uuid.UUID]:
    return {m.id for m in repo.members(session, [committee_id])}


def record_meeting(
    session: Session, ctx: UserContext, committee_id: uuid.UUID, data: CommitteeMeetingIn
) -> CommitteeMeetingDetailOut:
    """Record a meeting (``committees.manage``; FR-CMT-019, FR-CMT-020). A full Aadhaar number
    in the minutes or action points is masked before it is stored (``masked``). Errors (422):
    ``held_in_future``, ``held_before_term``, ``attendee_repeated``, ``attendee_not_member``,
    ``minutes_text_confidential``, ``action_points_confidential``, ``action_owner_not_member``,
    ``document_not_found``; 409 ``committee_dissolved``. Restarts the meeting reminders."""
    row = _get(session, committee_id, lock=True)
    _require_active(row)
    _check_meeting(session, ctx, row, data, _committee_member_ids(session, row.id))
    minutes, masked = _mask(data.minutes_text)
    actions, actions_masked = _actions_json(data.action_points)
    meeting_id = new_id()
    blob, version = (
        _encrypt(session, minutes, table=MINUTES_TABLE, column=MINUTES_COLUMN, row_id=meeting_id)
        if minutes
        else (None, None)
    )
    created = repo.insert_meeting(
        session,
        id=meeting_id,
        tenant_id=row.tenant_id,
        committee_id=row.id,
        held_on=data.held_on,
        attendee_ids=list(data.attendee_ids),
        minutes_ciphertext=blob,
        key_version=version,
        minutes_document_id=data.minutes_document_id,
        action_points=actions,
        recorded_by=ctx.user_id,
    )
    repo.mark_reminded(session, row.id, meeting_reminded_lead=None, meeting_reminded_on=None)
    _audit(
        session,
        "compliance.committee_meeting.recorded",
        MEETING_RESOURCE,
        created.id,
        _meeting_summary(created, {"masked": masked or actions_masked}),
    )
    return meeting(session, ctx, created.id, masked=masked or actions_masked)


def _get_meeting(session: Session, meeting_id: uuid.UUID) -> tuple[CommitteeMeeting, Committee]:
    row = repo.get_meeting(session, meeting_id, lock=True)
    if row is None:
        raise NotFound("Meeting not found")
    return row, _get(session, row.committee_id, lock=True)


def update_meeting(
    session: Session,
    ctx: UserContext,
    meeting_id: uuid.UUID,
    data: CommitteeMeetingIn,
    *,
    expected_version: int,
) -> CommitteeMeetingDetailOut:
    """Replace a meeting's date, attendees, minutes and action points (e.g. tick an action
    done; ``committees.manage``, ``If-Match``; FR-CMT-022). Errors as :func:`record_meeting`;
    409 ``meeting_removed``; 412 stale."""
    row, committee = _get_meeting(session, meeting_id)
    if row.version != expected_version:
        raise PreconditionFailed("The meeting was changed by someone else. Reload it.")
    _require_active(committee)
    if row.status != repo.RECORDED:
        raise Conflict("This meeting was removed.", code="meeting_removed")
    _check_meeting(session, ctx, committee, data, _committee_member_ids(session, committee.id))
    minutes, masked = _mask(data.minutes_text)
    actions, actions_masked = _actions_json(data.action_points)
    values: dict[str, Any] = {
        "held_on": data.held_on,
        "attendee_ids": list(data.attendee_ids),
        "minutes_document_id": data.minutes_document_id,
        "action_points": actions,
    }
    if minutes != _minutes(session, row):
        blob, version = (
            _encrypt(session, minutes, table=MINUTES_TABLE, column=MINUTES_COLUMN, row_id=row.id)
            if minutes
            else (None, None)
        )
        values |= {"minutes_ciphertext": blob, "key_version": version}
    updated = repo.update_meeting(session, row, values, expected_version=expected_version)
    if updated is None:
        raise PreconditionFailed("The meeting was changed by someone else. Reload it.")
    if data.held_on != row.held_on:
        repo.mark_reminded(
            session, committee.id, meeting_reminded_lead=None, meeting_reminded_on=None
        )
    _audit(
        session,
        "compliance.committee_meeting.updated",
        MEETING_RESOURCE,
        updated.id,
        _meeting_summary(updated, {"masked": masked or actions_masked}),
    )
    return meeting(session, ctx, updated.id, masked=masked or actions_masked)


def remove_meeting(
    session: Session, ctx: UserContext, meeting_id: uuid.UUID, *, expected_version: int
) -> CommitteeMeetingDetailOut:
    """Remove a meeting recorded by mistake (kept as removed; no longer counts for the next
    meeting; ``committees.manage``, ``If-Match``; FR-CMT-023). 409 ``meeting_removed``,
    ``committee_dissolved``; 412 stale."""
    row, committee = _get_meeting(session, meeting_id)
    if row.version != expected_version:
        raise PreconditionFailed("The meeting was changed by someone else. Reload it.")
    _require_active(committee)
    if row.status != repo.RECORDED:
        raise Conflict("This meeting was already removed.", code="meeting_removed")
    updated = repo.update_meeting(
        session,
        row,
        {"status": "removed", "removed_at": cert_repo.now(session), "removed_by": ctx.user_id},
        expected_version=expected_version,
    )
    if updated is None:
        raise PreconditionFailed("The meeting was changed by someone else. Reload it.")
    repo.mark_reminded(session, committee.id, meeting_reminded_lead=None, meeting_reminded_on=None)
    _audit(
        session,
        "compliance.committee_meeting.removed",
        MEETING_RESOURCE,
        updated.id,
        _meeting_summary(updated),
    )
    return meeting(session, ctx, updated.id)


# --- reminders (FR-CMT-018) -----------------------------------------------------------------------


def send_reminders(tenant_id: uuid.UUID, *, day: dt.date | None = None) -> int:
    """Daily, one school: in-app reminders of committee terms ending or ended and of meetings
    due or overdue, to the holders of ``committees.manage``. Returns how many were sent."""
    cat = cfg.catalogue()
    rules = cat.reminders
    sent = 0
    with tenant_session(tenant_id) as session:
        on = day or today(session)
        rows = repo.active_for_reminder(session)
        last = repo.last_meetings(session, [r.id for r in rows])
        for row in rows:
            kind = _kind(row)
            term = due_reminder(
                row.term_end,
                on,
                lead_days=rules.term_lead_days,
                expired_every_days=rules.term_expired_every_days,
                last_lead=row.term_reminded_lead,
                last_on=row.term_reminded_on,
            )
            if term is not None:
                notified = notifications.notify(
                    session,
                    tenant_id=tenant_id,
                    recipients=MANAGERS,
                    template_key=TERM_TEMPLATE,
                    params={
                        "committee": kind.label,
                        "days": term.days,
                        "state": "ended" if term.expired else "ending",
                    },
                    resource_id=row.id,
                    dedupe_key=f"{TERM_TEMPLATE}:{row.id}:{term.lead}:{on.isoformat()}",
                )
                repo.mark_reminded(
                    session, row.id, term_reminded_lead=term.lead, term_reminded_on=on
                )
                _audit(
                    session,
                    "compliance.committee.reminded",
                    RESOURCE,
                    row.id,
                    {
                        "kind": row.kind,
                        "reminder": "term",
                        "lead_day": term.lead,
                        "notified": notified,
                    },
                    system=True,
                )
                sent += 1
            due_on = cfg.meeting_due(kind, row.term_start, last.get(row.id))
            meet = (
                due_reminder(
                    due_on,
                    on,
                    lead_days=rules.meeting_lead_days,
                    expired_every_days=rules.meeting_overdue_every_days,
                    last_lead=row.meeting_reminded_lead,
                    last_on=row.meeting_reminded_on,
                )
                if due_on is not None
                else None
            )
            if meet is not None:
                notified = notifications.notify(
                    session,
                    tenant_id=tenant_id,
                    recipients=MANAGERS,
                    template_key=MEETING_TEMPLATE,
                    params={
                        "committee": kind.label,
                        "days": meet.days,
                        "state": "overdue" if meet.expired else "due",
                    },
                    resource_id=row.id,
                    dedupe_key=f"{MEETING_TEMPLATE}:{row.id}:{meet.lead}:{on.isoformat()}",
                )
                repo.mark_reminded(
                    session, row.id, meeting_reminded_lead=meet.lead, meeting_reminded_on=on
                )
                _audit(
                    session,
                    "compliance.committee.reminded",
                    RESOURCE,
                    row.id,
                    {
                        "kind": row.kind,
                        "reminder": "meeting",
                        "lead_day": meet.lead,
                        "notified": notified,
                    },
                    system=True,
                )
                sent += 1
    log.info("compliance.committee_reminders_sent", count=sent)
    return sent


# --- disclosure and inspection packs (FR-CMT-024, FR-CMT-025) ----------------------------------


@dataclass(frozen=True, slots=True)
class DisclosureCommittee:
    """An active committee whose list backs one Appendix IX item."""

    committee_id: uuid.UUID
    kind: str
    kind_label: str
    display_name: str
    active_members: int
    composition_ok: bool
    term_end: dt.date | None
    term_state: cfg.TermState
    last_meeting_on: dt.date | None
    document_id: uuid.UUID | None


def disclosure_committees(session: Session) -> dict[str, list[DisclosureCommittee]]:
    """Appendix IX item key -> the active committees of the kinds that back it (catalogue
    ``disclosure_items``; FR-CMT-024). Counts and the committee's own list document only; no
    permission check (``app.disclosure`` calls it for its editors); never member names."""
    cat = cfg.catalogue()
    day = today(session)
    rows = [r for r in repo.committees(session) if r.kind in cat.kinds]
    states = _states(session, rows, day)
    out: dict[str, list[DisclosureCommittee]] = {}
    for row in rows:
        state = states[row.id]
        for item in cat.kinds[row.kind].disclosure_items:
            out.setdefault(item, []).append(
                DisclosureCommittee(
                    committee_id=row.id,
                    kind=row.kind,
                    kind_label=cat.kinds[row.kind].label,
                    display_name=_display_name(row),
                    active_members=state.active_members,
                    composition_ok=state.composition_state != "incomplete",
                    term_end=row.term_end,
                    term_state=state.term_state,
                    last_meeting_on=state.last_meeting_on,
                    document_id=row.list_document_id,
                )
            )
    return out


@dataclass(frozen=True, slots=True)
class Readiness:
    """Applicable kinds with an active committee whose composition has no gap."""

    ready: int
    applicable: int


def readiness(session: Session) -> Readiness:
    """For the inspection pack's committees item (FR-CMT-025): how many of the kinds that
    apply to the school have an active committee with no composition gap and a term that has
    not ended."""
    cat = cfg.catalogue()
    boards, _ = tenancy.school_boards(session)
    rows = [r for r in repo.committees(session) if r.kind in cat.kinds_for(boards)]
    have = {r.kind for r in rows}
    expected = {k for k, v in cat.kinds_for(boards).items() if v.expected or k in have}
    states = _states(session, rows, today(session))
    good = {
        r.kind
        for r in rows
        if states[r.id].composition_state != "incomplete" and states[r.id].term_state != "ended"
    }
    return Readiness(ready=len(good), applicable=len(expected))


# --- export, access report, key rotation --------------------------------------------------------


def export_records(session: Session, *, include_sensitive: bool) -> list[RecordTable]:
    """The register for the school's full data export (FR-CMT-027). Phones and typed minutes
    are ``••••`` unless the export includes restricted values; ciphertext never leaves."""
    members = [
        (
            m.id,
            m.committee_id,
            m.category,
            m.membership_id,
            m.name,
            m.role,
            m.is_woman,
            (
                _decrypt(
                    session, m.phone_ciphertext, table=PHONE_TABLE, column=PHONE_COLUMN, row_id=m.id
                )
                if include_sensitive
                else (MASK if m.phone_ciphertext is not None else None)
            ),
            m.from_on,
            m.left_on,
            m.status,
            m.created_by,
            m.created_at,
            m.updated_at,
        )
        for m in repo.all_members(session)
    ]
    meetings = [
        (
            r.id,
            r.committee_id,
            r.held_on,
            ",".join(str(a) for a in r.attendee_ids or []),
            (
                _minutes(session, r)
                if include_sensitive
                else (MASK if r.minutes_ciphertext is not None else None)
            ),
            r.minutes_document_id,
            r.action_points,
            r.status,
            r.recorded_by,
            r.created_at,
            r.updated_at,
        )
        for r in repo.all_meetings(session)
    ]
    return [
        repo.export_committees(session),
        RecordTable(
            name="committee_members",
            columns=(
                "id",
                "committee_id",
                "category",
                "membership_id",
                "name",
                "role",
                "is_woman",
                "phone",
                "from_on",
                "left_on",
                "status",
                "created_by",
                "created_at",
                "updated_at",
            ),
            rows=[tuple(_plain(v) for v in r) for r in members],
        ),
        RecordTable(
            name="committee_meetings",
            columns=(
                "id",
                "committee_id",
                "held_on",
                "attendee_ids",
                "minutes_text",
                "minutes_document_id",
                "action_points",
                "status",
                "recorded_by",
                "created_at",
                "updated_at",
            ),
            rows=[tuple(_plain(v) for v in r) for r in meetings],
        ),
    ]


def _plain(value: object) -> object:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    return value


def subject_report(session: Session, subject: Subject) -> list[ReportSection]:
    """A staff member's own seats on committees: committee, role and dates ([] for other
    kinds; FR-CMT-028). Wave F9 (FR-STF-044): a staff register subject (kind ``staff``) sees
    the seats of the login linked to their entry; staff seats always name a login, so a person
    without one holds no staff seat."""
    membership_id = staff_register.subject_login(session, subject)
    if membership_id is None:
        return []
    seats = repo.seats_of_membership(session, membership_id)
    if not seats:
        return []
    committees = {c.id: c for c in repo.committees(session, include_dissolved=True)}
    rows = []
    for s in seats:
        committee = committees.get(s.committee_id)
        rows.append(
            (
                _display_name(committee) if committee else "Committee",
                _role_label(s.role),
                fmt_date(s.from_on),
                fmt_date(s.left_on) if s.left_on else "Current",
            )
        )
    return [
        ReportSection(
            class_key=MEMBERS_CLASS,
            title="School committees",
            columns=("Committee", "Role", "From", "Until"),
            rows=tuple(rows),
        )
    ]


def reencrypt_batch(
    session: Session, keyring: crypto.TenantKeyring, target_version: int, limit: int
) -> int:
    """DEK rotation (``app.students.rotation.Reencryptor``): typed members' phones and typed
    minutes under another key version are re-encrypted to ``target_version`` with the same
    associated data (rows locked, ``SKIP LOCKED``); at most ``limit`` rows; returns how many."""
    done = 0
    cells: list[tuple[str, str, uuid.UUID, bytes | None, Any]] = [
        (PHONE_TABLE, PHONE_COLUMN, m.id, m.phone_ciphertext, repo.set_phone_ciphertext)
        for m in repo.stale_phones(session, target_version, limit)
    ]
    left = limit - len(cells)
    if left > 0:
        cells += [
            (MINUTES_TABLE, MINUTES_COLUMN, r.id, r.minutes_ciphertext, repo.set_minutes_ciphertext)
            for r in repo.stale_minutes(session, target_version, left)
        ]
    for table, column, row_id, raw, setter in cells:
        if raw is None:  # pragma: no cover - the queries select rows with a value
            continue
        blob = bytes(raw)
        if ciphertext_key_version(blob) != target_version:
            blob = crypto.reencrypt_value(
                session,
                blob,
                table=table,
                column=column,
                row_id=row_id,
                key_version=target_version,
                keyring=keyring,
            )
        setter(session, row_id, blob, target_version)
        done += 1
    return done


key_rotation.register_reencryptor("committees", reencrypt_batch)


__all__ = [
    "MANAGE",
    "MEETING_TEMPLATE",
    "MEMBERS_CLASS",
    "READ",
    "TERM_TEMPLATE",
    "DisclosureCommittee",
    "Readiness",
    "add_member",
    "create",
    "detail",
    "disclosure_committees",
    "dissolve",
    "export_records",
    "meeting",
    "overview",
    "readiness",
    "record_meeting",
    "reencrypt_batch",
    "remove_meeting",
    "remove_member",
    "send_reminders",
    "subject_report",
    "today",
    "update",
    "update_meeting",
    "update_member",
]
