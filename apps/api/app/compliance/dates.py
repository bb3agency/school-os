"""All compliance dates in one list (FR-FIT-105): what lapses, what is due and what has to be
applied for, over the certificates, the safety checks and returns, the policies, the committees
and the portal calendar.

A read over the registers that already hold the dates; nothing is stored and no reminder is sent
from here. Every part keeps its own permission: the committees' dates need ``committees.read``
and the portal windows ``dq.readiness.read``; a caller without one simply does not get those
lines. School-level facts only, no student data.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Final

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.compliance import checks, committees, safety_page, service
from app.compliance import repository as repo
from app.compliance import safety_repository as safety_repo
from app.compliance.config import catalogue
from app.compliance.dates_schemas import ComplianceDateOut, ComplianceDatesOut, DateSource
from app.dq import service as dq
from app.identity import service as identity
from app.tenancy import service as tenancy

READ: Final = "compliance.read"
PORTAL_READ: Final = "dq.readiness.read"
# One year ahead, and "due soon" for what an office can still prepare this month.
HORIZON_DAYS: Final = 366
DUE_SOON_DAYS: Final = 30


def _item(
    source: DateSource, key: str, title: str, due_on: dt.date, day: dt.date, **extra: object
) -> ComplianceDateOut:
    left = (due_on - day).days
    state = "overdue" if left < 0 else "due_soon" if left <= DUE_SOON_DAYS else "later"
    return ComplianceDateOut.model_validate(
        {
            "source": source,
            "key": f"{source}:{key}",
            "title": title,
            "due_on": due_on,
            "days_left": left,
            "state": state,
            **extra,
        }
    )


def _certificates(session: Session, day: dt.date) -> Iterable[ComplianceDateOut]:
    cat = catalogue()
    rows = repo.current_rows(session)
    owners = {r.owner_membership_id for r in rows if r.owner_membership_id is not None}
    names = identity.member_display_names(session, owners) if owners else {}
    for r in rows:
        if r.valid_until is None:
            continue
        extra = {
            "detail": r.covers,
            "record_id": r.id,
            "owner_name": names.get(r.owner_membership_id) if r.owner_membership_id else None,
        }
        title = service.kind_label(r)
        # Once the day to apply has passed only the lapse is left: SchoolOS does not know whether
        # the school applied, so it does not keep calling it overdue.
        apply_by = cat.apply_by(r.kind, r.valid_until)
        if apply_by is not None and apply_by >= day:
            yield _item("certificate_apply", str(r.id), title, apply_by, day, **extra)
        yield _item("certificate", str(r.id), title, r.valid_until, day, **extra)


def _committees(session: Session, ctx: UserContext, day: dt.date) -> Iterable[ComplianceDateOut]:
    if not ctx.has(committees.READ):
        return
    for c in committees.overview(session, ctx).items:
        if c.term_end is not None:
            yield _item(
                "committee_term", str(c.id), c.display_name, c.term_end, day, record_id=c.id
            )
        if c.next_meeting_due is not None:
            yield _item(
                "committee_meeting",
                str(c.id),
                c.display_name,
                c.next_meeting_due,
                day,
                record_id=c.id,
            )


def dates(session: Session, ctx: UserContext) -> ComplianceDatesOut:
    """Everything due in the next year, and what is overdue (``compliance.read``;
    FR-FIT-105)."""
    day = service.today(session)
    until = day + dt.timedelta(days=HORIZON_DAYS)
    statuses = checks.statuses(session, day)
    items = [
        *_certificates(session, day),
        *(
            _item("check", s.kind, s.kind_label, s.next_due, day)
            for s in statuses
            if s.next_due is not None
        ),
        *(
            _item("policy", str(p.id), p.title, p.review_due, day, record_id=p.id)
            for p in safety_repo.policies(session, active_only=True)
        ),
        *_committees(session, ctx, day),
    ]
    if ctx.has(PORTAL_READ):
        items += [
            _item("portal", f"{w.event_key}:{w.closes_on}", w.label_en, w.closes_on, day)
            for w in dq.windows_closing(session, day, HORIZON_DAYS)
        ]
    items = sorted(
        (i for i in items if i.due_on <= until), key=lambda i: (i.due_on, i.title.casefold(), i.key)
    )
    return ComplianceDatesOut(
        items=items,
        overdue=sum(1 for i in items if i.state == "overdue"),
        due_soon=sum(1 for i in items if i.state == "due_soon"),
        due_soon_days=DUE_SOON_DAYS,
        until=until,
        certificates_missing=service.missing_count(session),
        checks_never=sum(1 for s in statuses if s.state == "never"),
        today=day,
    )


def print_page(session: Session, ctx: UserContext) -> str:
    """The list as an A4 page, month by month (``compliance.read``; FR-FIT-105)."""
    out = dates(session, ctx)
    tenant = tenancy.get_tenant(session)
    return safety_page.render_dates(
        safety_page.DatesData(
            school_name=tenant.name,
            school_address=tenant.settings.certificate_letterhead.address_en,
            until=out.until,
            items=out.items,
            printed_at=dt.datetime.now(dt.UTC),
        )
    )


__all__ = ["DUE_SOON_DAYS", "HORIZON_DAYS", "READ", "dates", "print_page"]
