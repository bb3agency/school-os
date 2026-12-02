"""Sibling concessions: the school's rule suggests a concession for the second and later child of a
family; every suggestion is an ordinary maker-checker concession request (FR-FEE-226..245;
US-4301..US-4305; ADR-0042, FR-FEE-008; lead defaults D92-C, PO to confirm; internal: other
modules use ``app.fees.service``).

- **Family (FR-FEE-228).** FM-07's: children who share a guardian on their student records
  (``sis.student_guardians``, linked by staff; never inferred from a phone number). Only live
  students (active or provisional) count. No family identity is stored.
- **Order (FR-FEE-229).** By date of birth (eldest = first child) or by admission date (first
  admitted = first child), as the rule says; a tie is broken by the other date, then by the
  student id. A family where a child has no date to order by is listed ``order_unknown`` and
  gets no suggestion until the record is fixed.
- **Amount (FR-FEE-230).** The tier with the highest ``from_position`` not above the child's
  position. ``percent``: that share of each covered line's charge (the concession flow's own
  rule). ``amount``: a fixed sum per child and year spread over the covered lines. ``cap``: at
  most this much per child and year (a capped percent becomes an amount). Only lines of the
  rule's heads on the year's open account; a line is left out when the concession would be more
  than the family still owes on it.
- **Sponsorships (FR-FEE-231; lead default D92-C).** The sibling concession reduces the
  family's share **before** a sponsor's percentage: a sponsorship approved later takes its
  percentage of the charge after concessions (FR-FEE-206). On a line an approved sponsorship
  already covers, the sponsor's agreed share never changes: the concession must fit in the
  family's part of the line (``DueLine.due``), else the line is left out; a fixed-amount
  concession uses only lines nothing is paid or sponsored on.
- **Never applied by itself (FR-FEE-232..234; invariant 6 spirit).** A suggestion becomes a
  pending ``sibling`` concession request (``fee.concession.request``, bulk in one transaction);
  another person approves each one with step-up in the fee approvals inbox (unchanged). A child
  with a pending or approved sibling concession (by rule or by hand) is never suggested again.
- **Re-evaluation (FR-FEE-235..237).** When a sibling leaves, an approved rule concession whose
  child no longer qualifies (or now falls into another tier) is listed for ending. Ending is an
  ordinary ``concession_reversal`` adjustment request (``fee.manage``) per instalment not yet
  due, approved by another person; nothing ends by itself.
- **Report (FR-FEE-238..240).** Rule concessions by position: requests, approved amount,
  reversed amount and the net cost to the school; hand-entered sibling concessions for
  comparison.
- **Notice of new suggestions (wave F10, FR-FEE-266..275; lead default, PO to confirm).** When
  a student is admitted at the admissions desk or a fee plan is applied, families of that year
  with a child now ``suggested`` that were not told before under the rule's current version get
  one in-app notification to the holders of ``fee.concession.request`` (counts only, opening
  ``/fees/siblings``). A family is told once per rule version and year
  (``fin.sibling_suggestion_notices``); saving the rule again (a new version) may tell it again.
  Nothing is requested or applied: the office still asks for each concession itself.

Answers carry ids, names, class and admission number only; never a date of birth or an
admission date (the order is shown as a position). Audit summaries carry ids, codes, counts and
amounts only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.errors import DomainError, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_logger
from app.fees import _common as c
from app.fees import approvals, ledger
from app.fees import repository as repo
from app.fees import sibling_repository as srepo
from app.fees.models import Concession, StudentFeeAccount
from app.fees.money import HUNDRED, ZERO, amount, percent_of, spread, total
from app.fees.schemas import AdjustmentCreate, ConcessionCreate, ConcessionTarget
from app.fees.sibling_models import SiblingConcessionLink, SiblingRule
from app.fees.sibling_schemas import (
    SiblingEndsIn,
    SiblingEndsOut,
    SiblingEndSuggestion,
    SiblingReportOut,
    SiblingReportRow,
    SiblingRequestsIn,
    SiblingRequestsOut,
    SiblingRuleExample,
    SiblingRuleIn,
    SiblingRuleOut,
    SiblingSkipped,
    SiblingSuggestion,
    SiblingSuggestionsOut,
    SiblingTarget,
    SiblingTierOut,
)
from app.identity import service as identity
from app.notifications import service as notifications
from app.students import service as students
from app.tenancy import service as tenancy

log = get_logger(__name__)

CONFIG_PATH: Final = Path(__file__).with_name("siblings.yaml")
ORDER_KEYS: Final = {"date_of_birth": "dob", "admission_date": "admission_date"}
Key = tuple[int, uuid.UUID]


# --- configuration (invariant 13) ----------------------------------------------------------------


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SiblingLimits(_Frozen):
    max_tiers: int = Field(ge=1, le=6)
    max_from_position: int = Field(ge=2, le=50)
    max_heads: int = Field(ge=1, le=40)
    max_percent: Decimal = Field(gt=0, le=100)
    bulk_max: int = Field(ge=1, le=200)
    list_max: int = Field(ge=10, le=10000)


class SiblingFamily(_Frozen):
    counted_statuses: tuple[str, ...] = Field(min_length=1)


class ExampleTier(_Frozen):
    from_position: int = Field(ge=2, le=10)
    basis: Literal["percent", "amount"]
    value: Decimal = Field(gt=0)


class SiblingExample(_Frozen):
    key: str
    example: Literal[True]
    label: str
    order_by: Literal["date_of_birth", "admission_date"]
    head_kinds: tuple[str, ...] = Field(min_length=1)
    tiers: tuple[ExampleTier, ...] = Field(min_length=1)
    cap: Decimal | None = None


class SiblingConfig(_Frozen):
    version: int = Field(ge=1)
    limits: SiblingLimits
    family: SiblingFamily
    examples: tuple[SiblingExample, ...]


@lru_cache(maxsize=1)
def load_config() -> SiblingConfig:
    cfg = SiblingConfig.model_validate(yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")))
    if set(cfg.family.counted_statuses) - {"active", "provisional"}:
        raise ValueError("only live students (active, provisional) may count as siblings")
    return cfg


# --- pure rule arithmetic ------------------------------------------------------------------------


@dataclass(frozen=True)
class Tier:
    from_position: int
    basis: str
    value: Decimal


def tiers_of(raw: Iterable[Mapping[str, Any]]) -> list[Tier]:
    return sorted(
        (Tier(int(t["from_position"]), str(t["basis"]), amount(t["value"])) for t in raw),
        key=lambda t: t.from_position,
    )


def tier_for(tiers: Sequence[Tier], position: int | None) -> Tier | None:
    """The tier with the highest ``from_position`` not above ``position`` (``None``: the first
    child, an unknown position, or a position before every tier)."""
    if position is None:
        return None
    found = None
    for tier in tiers:
        if tier.from_position <= position:
            found = tier
    return found


def order_family(
    members: Sequence[uuid.UUID],
    dates: Mapping[uuid.UUID, tuple[dt.date | None, dt.date | None]],
) -> dict[uuid.UUID, int] | None:
    """Positions (1 = first child) of a family, ordered by the first date then the second, then
    the id; ``None`` when a member has no first date."""
    if any(dates.get(m, (None, None))[0] is None for m in members):
        return None

    def key(m: uuid.UUID) -> tuple[dt.date, dt.date, str]:
        first, second = dates[m]
        return first or dt.date.min, second or dt.date.max, str(m)

    return {m: i + 1 for i, m in enumerate(sorted(members, key=key))}


@dataclass(frozen=True)
class Line:
    """One covered line: its charge, the room left to concede (charge less earlier concessions)
    and what the family still owes on it (after any sponsor's share)."""

    key: Key
    charged: Decimal
    room: Decimal
    family_due: Decimal


@dataclass(frozen=True)
class Plan:
    basis: str
    value: Decimal
    targets: tuple[tuple[Key, Decimal], ...]
    skipped: int

    @property
    def estimated(self) -> Decimal:
        return total(a for _, a in self.targets)


def plan_concession(lines: Sequence[Line], tier: Tier, cap: Decimal | None) -> Plan | None:
    """The concession request for one child (``None``: nothing to concede). Percent: of each
    line's charge, only lines where it fits in the family's part; capped percent becomes an
    amount. Amount: spread in order over lines nothing is paid or sponsored on."""
    if tier.basis == "percent":
        picked: list[tuple[Line, Decimal]] = []
        skipped = 0
        for line in lines:
            part = min(percent_of(line.charged, tier.value), line.room)
            if part <= 0:
                continue
            if part > line.family_due:
                skipped += 1
                continue
            picked.append((line, part))
        if not picked:
            return None
        if cap is None or total(p for _, p in picked) <= cap:
            return Plan("percent", tier.value, tuple((ln.key, p) for ln, p in picked), skipped)
        return _amount_plan([ln for ln, _ in picked], cap, skipped)
    value = min(tier.value, cap) if cap is not None else tier.value
    clean = [ln for ln in lines if ln.room > 0 and ln.family_due >= ln.room]
    return _amount_plan(clean, value, len([ln for ln in lines if ln.room > 0]) - len(clean))


def _amount_plan(lines: Sequence[Line], value: Decimal, skipped: int) -> Plan | None:
    room = [ln.room for ln in lines]
    value = min(value, total(room))
    if value <= 0:
        return None
    parts = spread(value, room)
    targets = tuple((ln.key, p) for ln, p in zip(lines, parts, strict=True) if p > 0)
    return Plan("amount", value, targets, skipped)


# --- the rule (FR-FEE-226, FR-FEE-227) -----------------------------------------------------------


def _tiers_out(raw: Iterable[Mapping[str, Any]]) -> list[SiblingTierOut]:
    return [
        SiblingTierOut(from_position=t.from_position, basis=t.basis, value=t.value)
        for t in tiers_of(raw)
    ]


def _examples(session: Session) -> list[SiblingRuleExample]:
    heads = [h for h in repo.list_heads(session) if h.active]
    out = []
    for ex in load_config().examples:
        out.append(
            SiblingRuleExample(
                key=ex.key,
                label=ex.label,
                order_by=ex.order_by,
                head_ids=[h.id for h in heads if h.kind in ex.head_kinds],
                tiers=[
                    SiblingTierOut(from_position=t.from_position, basis=t.basis, value=t.value)
                    for t in ex.tiers
                ],
                cap=ex.cap,
            )
        )
    return out


def _rule_out(session: Session, row: SiblingRule | None) -> SiblingRuleOut:
    examples = _examples(session)
    if row is None:
        return SiblingRuleOut(
            configured=False,
            enabled=False,
            order_by=None,
            head_ids=[],
            tiers=[],
            cap=None,
            version=None,
            updated_at=None,
            updated_by_name=None,
            examples=examples,
        )
    names = identity.member_display_names(session, [row.updated_by])
    return SiblingRuleOut(
        configured=True,
        enabled=row.enabled,
        order_by=row.order_by,
        head_ids=list(row.head_ids),
        tiers=_tiers_out(row.tiers),
        cap=row.cap,
        version=row.version,
        updated_at=row.updated_at,
        updated_by_name=names.get(row.updated_by),
        examples=examples,
    )


def get_rule(session: Session, ctx: UserContext) -> SiblingRuleOut:
    """The school's sibling rule (``configured = false``: none, the default) with the versioned
    examples (``fee.manage``, ``fee.concession.request``/``approve`` or ``finance.read``)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE, c.CONCESSION_REQUEST, c.CONCESSION_APPROVE, c.READ)
    return _rule_out(session, srepo.get_rule(session))


def _check_rule(session: Session, data: SiblingRuleIn) -> None:
    limits = load_config().limits
    if len(data.tiers) > limits.max_tiers:
        raise ValidationFailed([c.error("tiers", "too_many")])
    if len(set(data.head_ids)) != len(data.head_ids) or len(data.head_ids) > limits.max_heads:
        raise ValidationFailed([c.error("head_ids", "invalid")])
    heads = repo.heads_by_id(session)
    for i, head_id in enumerate(data.head_ids):
        head = heads.get(head_id)
        if head is None or not head.active:
            raise ValidationFailed([c.error(f"head_ids.{i}", "invalid")])
    seen: set[int] = set()
    for i, tier in enumerate(data.tiers):
        if tier.from_position in seen or tier.from_position > limits.max_from_position:
            raise ValidationFailed([c.error(f"tiers.{i}.from_position", "invalid")])
        seen.add(tier.from_position)
        if tier.basis == "percent" and tier.value > min(limits.max_percent, HUNDRED):
            raise ValidationFailed([c.error(f"tiers.{i}.value", "above_100_percent")])
        if tier.value > c.settings().limits.max_amount:
            raise ValidationFailed([c.error(f"tiers.{i}.value", "too_large")])
    if data.cap is not None and data.cap > c.settings().limits.max_amount:
        raise ValidationFailed([c.error("cap", "too_large")])


@contextmanager
def _db_errors() -> Iterator[None]:
    try:
        yield
    except DBAPIError as exc:
        mapped = srepo.translate_db_error(exc) or repo.translate_db_error(exc)
        if mapped is None:
            raise
        raise mapped from exc


def save_rule(
    session: Session, ctx: UserContext, data: SiblingRuleIn, *, expected_version: int | None
) -> SiblingRuleOut:
    """Set or change the school's sibling rule (``fee.manage``; ``If-Match``). A change never
    touches requests already made; it changes only what is suggested next. Audit
    ``fee.sibling_rule.saved`` (codes, counts and amounts only)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    _check_rule(session, data)
    tiers = [
        {"from_position": t.from_position, "basis": t.basis, "value": c.money_text(t.value)}
        for t in sorted(data.tiers, key=lambda t: t.from_position)
    ]
    values = {
        "enabled": data.enabled,
        "order_by": data.order_by,
        "head_ids": list(data.head_ids),
        "tiers": tiers,
        "cap": data.cap,
        "updated_by": ctx.membership_id,
    }
    row = srepo.get_rule(session, lock=True)
    with _db_errors():
        if row is None:
            row = srepo.insert_rule(session, {"id": new_id(), **values})
        else:
            c.check_version(row, expected_version)
            row = srepo.update_rule(session, row.id, values)
    c.record(
        session,
        action="fee.sibling_rule.saved",
        resource_type="fee_sibling_rule",
        resource_id=row.id,
        summary={
            "enabled": row.enabled,
            "order_by": row.order_by,
            "heads": len(row.head_ids),
            "tiers": [f"{t['from_position']}:{t['basis']}:{t['value']}" for t in tiers],
            "cap": c.money_text(row.cap) if row.cap is not None else None,
            "version": row.version,
        },
    )
    return _rule_out(session, row)


# --- families and positions (FR-FEE-228, FR-FEE-229) ---------------------------------------------


@dataclass
class Families:
    """Every live child's family (children sharing a guardian), with positions."""

    members: dict[uuid.UUID, list[uuid.UUID]] = field(default_factory=dict)  # key -> members
    family_of: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)  # student -> key
    positions: dict[uuid.UUID, int | None] = field(default_factory=dict)

    def size(self, student_id: uuid.UUID) -> int:
        key = self.family_of.get(student_id)
        return len(self.members.get(key, [])) if key is not None else 1


def _families(session: Session, order_by: str) -> Families:
    links = students.live_guardian_links(session)
    parent: dict[uuid.UUID, uuid.UUID] = {}

    def root(x: uuid.UUID) -> uuid.UUID:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first: dict[uuid.UUID, uuid.UUID] = {}
    for guardian_id, student_id in links:
        root(student_id)
        other = first.setdefault(guardian_id, student_id)
        a, b = root(other), root(student_id)
        if a != b:
            parent[max(a, b)] = min(a, b)
    groups: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for sid in parent:
        groups[root(sid)].append(sid)
    out = Families()
    multi = {k: sorted(v) for k, v in groups.items() if len(v) >= 2}
    statuses = students.record_statuses(session, [s for v in multi.values() for s in v])
    counted = set(load_config().family.counted_statuses)
    ids = [s for v in multi.values() for s in v if statuses.get(s) in counted]
    first_key = ORDER_KEYS[order_by]
    second_key = ORDER_KEYS["admission_date" if order_by == "date_of_birth" else "date_of_birth"]
    values = students.canonical_values(session, ids, [first_key, second_key])

    def as_date(sid: uuid.UUID, key: str) -> dt.date | None:
        raw = values.get(sid, {}).get(key)
        if raw is None or not raw.value:
            return None
        try:
            return dt.date.fromisoformat(raw.value[:10])
        except ValueError:
            return None

    for key, group in multi.items():
        live = [s for s in group if statuses.get(s) in counted]
        if len(live) < 2:
            continue
        out.members[key] = live
        dates = {s: (as_date(s, first_key), as_date(s, second_key)) for s in live}
        positions = order_family(live, dates)
        for s in live:
            out.family_of[s] = key
            out.positions[s] = positions[s] if positions is not None else None
    return out


# --- suggestions (FR-FEE-228..234) ---------------------------------------------------------------


def _year_id(session: Session, academic_year_id: uuid.UUID | None) -> uuid.UUID | None:
    if academic_year_id is not None:
        return tenancy.get_academic_year(session, academic_year_id).id
    current = tenancy.get_current_academic_year(session)
    return current.id if current else None


def _lines(dues: ledger.Dues, head_ids: set[uuid.UUID]) -> list[Line]:
    out = []
    for bucket, line in dues.lines:
        if bucket.head_id is None or bucket.head_id not in head_ids or bucket.charged <= 0:
            continue
        out.append(
            Line(
                key=(bucket.instalment_no, bucket.head_id),
                charged=bucket.charged,
                room=max(bucket.charged + bucket.concession, ZERO),
                family_due=max(line.due, ZERO),
            )
        )
    return out


@dataclass
class _Candidate:
    account: StudentFeeAccount
    position: int | None
    family_size: int
    status: str
    plan: Plan | None = None
    concession_id: uuid.UUID | None = None


@dataclass
class _Picture:
    rule: SiblingRule | None
    year_id: uuid.UUID | None
    today: dt.date
    families: Families
    candidates: list[_Candidate]
    accounts: dict[uuid.UUID, StudentFeeAccount]


def _picture(
    session: Session,
    academic_year_id: uuid.UUID | None,
    *,
    only: set[uuid.UUID] | None = None,
) -> _Picture:
    rule = srepo.get_rule(session)
    year_id = _year_id(session, academic_year_id)
    today = c.today(session)
    if rule is None or year_id is None:
        return _Picture(rule, year_id, today, Families(), [], {})
    families = _families(session, rule.order_by)
    accounts = {
        a.id: a
        for a in repo.accounts_for_year(session, year_id, list(families.family_of))
        if a.status == "open"
    }
    if not rule.enabled:
        return _Picture(rule, year_id, today, families, [], accounts)
    tiers = tiers_of(rule.tiers)
    existing: dict[uuid.UUID, Concession] = {}
    for row in srepo.sibling_concessions_of_accounts(session, list(accounts)):
        if row.status in ("pending", "approved") and row.account_id not in existing:
            existing[row.account_id] = row
    wanted = [
        a
        for a in accounts.values()
        if (only is None or a.id in only)
        and (
            families.positions.get(a.student_id) is None
            or tier_for(tiers, families.positions.get(a.student_id)) is not None
        )
    ]
    pending_dues = [a for a in wanted if a.id not in existing]
    dues = ledger.dues_of(session, pending_dues, today) if pending_dues else {}
    heads = set(rule.head_ids)
    out: list[_Candidate] = []
    for account in sorted(wanted, key=lambda a: str(a.id)):
        position = families.positions.get(account.student_id)
        size = families.size(account.student_id)
        if position is None:
            out.append(_Candidate(account, None, size, "order_unknown"))
            continue
        found = existing.get(account.id)
        if found is not None:
            status = "approved" if found.status == "approved" else "requested"
            out.append(_Candidate(account, position, size, status, concession_id=found.id))
            continue
        tier = tier_for(tiers, position)
        plan = (
            plan_concession(_lines(dues[account.id], heads), tier, rule.cap)
            if tier is not None
            else None
        )
        out.append(
            _Candidate(
                account,
                position,
                size,
                "suggested" if plan is not None else "nothing_to_concede",
                plan=plan,
            )
        )
    return _Picture(rule, year_id, today, families, out, accounts)


@dataclass(frozen=True)
class _End:
    link: SiblingConcessionLink
    concession: Concession
    position_now: int | None
    size_now: int
    reason: str
    reversible: dict[Key, Decimal]
    requested: bool


def _ends(session: Session, pic: _Picture) -> list[_End]:
    """Approved rule concessions of the year whose child no longer qualifies or changed tier."""
    if pic.rule is None or pic.year_id is None:
        return []
    year_accounts = {
        a.id: a for a in repo.accounts_for_year(session, pic.year_id) if a.status == "open"
    }
    links = srepo.links_of_accounts(session, list(year_accounts))
    if not links:
        return []
    concessions = {
        r.id: r for r in repo.concessions_of_accounts(session, {x.account_id for x in links})
    }
    tiers = tiers_of(pic.rule.tiers)
    statuses = students.record_statuses(session, {x.student_id for x in links})
    counted = set(load_config().family.counted_statuses)
    ends_by_link = srepo.ends_of_links(session, [x.id for x in links])
    candidates: list[tuple[SiblingConcessionLink, Concession, int | None, int, str]] = []
    for link in links:
        row = concessions.get(link.concession_id)
        if row is None or row.status != "approved" or statuses.get(link.student_id) not in counted:
            continue
        position_now = pic.families.positions.get(link.student_id)
        size_now = pic.families.size(link.student_id)
        if link.student_id not in pic.families.family_of:
            position_now, reason = None, "no_longer_qualifies"
        elif position_now is None:
            continue  # order unknown: nothing to say until the record is fixed
        elif tier_for(tiers, position_now) is None:
            reason = "no_longer_qualifies"
        elif tier_for(tiers, position_now) != tier_for(tiers, link.position):
            reason = "tier_changed"
        else:
            continue
        candidates.append((link, row, position_now, size_now, reason))
    conceded = srepo.conceded_lines(session, [r.id for _, r, *_ in candidates])
    due_dates = _due_dates(session, [year_accounts[x.account_id] for x, *_ in candidates])
    out = []
    for link, row, position_now, size_now, reason in candidates:
        dates = due_dates.get(link.account_id, {})
        reversible = {
            key: part
            for key, part in conceded.get(row.id, {}).items()
            if part > 0 and (d := dates.get(key)) is not None and d > pic.today
        }
        requested = any(
            adj.status in ("pending", "approved") for _, adj in ends_by_link.get(link.id, [])
        )
        out.append(_End(link, row, position_now, size_now, reason, reversible, requested))
    return out


def _due_dates(
    session: Session, accounts: Sequence[StudentFeeAccount]
) -> dict[uuid.UUID, dict[Key, dt.date]]:
    if not accounts:
        return {}
    dues = ledger.dues_of(session, list({a.id: a for a in accounts}.values()), c.today(session))
    out: dict[uuid.UUID, dict[Key, dt.date]] = {}
    for account_id, d in dues.items():
        out[account_id] = {
            (b.instalment_no, b.head_id): line.due_on
            for b, line in d.lines
            if b.head_id is not None and line.due_on is not None
        }
    return out


def suggestions(
    session: Session, ctx: UserContext, academic_year_id: uuid.UUID | None = None
) -> SiblingSuggestionsOut:
    """Who qualifies under the school's rule for the year (default: current), and approved rule
    concessions to consider ending (``fee.concession.request``, ``fee.concession.approve`` or
    ``fee.manage``). Only students the caller may see are named and listed (inv. 3). Nothing is
    written."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.CONCESSION_REQUEST, c.CONCESSION_APPROVE, c.MANAGE)
    pic = _picture(session, academic_year_id)
    ends = _ends(session, pic)
    people = students.summaries(
        session,
        ctx,
        {x.account.student_id for x in pic.candidates} | {e.link.student_id for e in ends},
    )
    rows: list[SiblingSuggestion] = []
    for x in pic.candidates:
        who = people.get(x.account.student_id)
        if who is None:
            continue
        plan = x.plan
        rows.append(
            SiblingSuggestion(
                student_id=x.account.student_id,
                display_name=who.display_name,
                admission_no=who.admission_no,
                class_section=who.class_section,
                account_id=x.account.id,
                position=x.position,
                family_size=x.family_size,
                status=x.status,
                basis=plan.basis if plan else None,
                value=plan.value if plan else None,
                estimated_amount=plan.estimated if plan else ZERO,
                targets=[
                    SiblingTarget(instalment_no=k[0], head_id=k[1], amount=a)
                    for k, a in (plan.targets if plan else ())
                ],
                skipped_lines=plan.skipped if plan else 0,
                concession_id=x.concession_id,
            )
        )
    order = {"suggested": 0, "order_unknown": 1, "nothing_to_concede": 2, "requested": 3}
    rows.sort(key=lambda r: (order.get(r.status, 4), r.class_section or "", r.display_name or ""))
    end_rows = []
    for e in ends:
        who = people.get(e.link.student_id)
        if who is None:
            continue
        end_rows.append(
            SiblingEndSuggestion(
                concession_id=e.concession.id,
                student_id=e.link.student_id,
                display_name=who.display_name,
                class_section=who.class_section,
                account_id=e.link.account_id,
                position_then=e.link.position,
                position_now=e.position_now,
                family_size_now=e.size_now,
                reason_code=e.reason,
                approved_amount=e.concession.total_amount or ZERO,
                reversible_amount=total(e.reversible.values()),
                status="end_requested"
                if e.requested
                else ("suggested" if e.reversible else "nothing_to_reverse"),
            )
        )
    limit = load_config().limits.list_max
    return SiblingSuggestionsOut(
        academic_year_id=pic.year_id,
        as_of=pic.today,
        rule_enabled=bool(pic.rule and pic.rule.enabled),
        rule_version=pic.rule.version if pic.rule else None,
        families=len(pic.families.members),
        suggested=sum(1 for r in rows if r.status == "suggested"),
        suggestions=rows[:limit],
        ends=end_rows[:limit],
    )


# --- notice of new suggestions (FR-FEE-266..275) ------------------------------------------------

NOTICE_TEMPLATE: Final = "fee.sibling_suggestions.new"
NOTICE_TRIGGERS: Final = frozenset({"admission", "plan_applied"})


def notify_new_suggestions(
    session: Session, academic_year_id: uuid.UUID | None, *, trigger: str
) -> int:
    """Tell the holders of ``fee.concession.request`` about families of the year (default:
    current) that now have a child ``suggested`` under the rule and were not told before for
    the rule's version (FR-FEE-266..270). One notification per call, counts only (families and
    children), linking to the suggestions list; returns the families told. Nothing is requested
    or applied (FR-FEE-271). Runs in the caller's transaction (an admission or a plan apply);
    with fees off, no rule, the rule off or no new family it does nothing. Logs counts only."""
    if trigger not in NOTICE_TRIGGERS:
        raise ValueError(trigger)
    if not c.fees_on(session, repo.current_tenant_id(session)):
        return 0
    rule = srepo.get_rule(session)
    if rule is None or not rule.enabled:
        return 0
    pic = _picture(session, academic_year_id)
    if pic.rule is None or pic.year_id is None:
        return 0
    by_family: dict[uuid.UUID, int] = defaultdict(int)
    for x in pic.candidates:
        if x.status != "suggested":
            continue
        family = pic.families.family_of.get(x.account.student_id)
        if family is None:
            continue
        by_family[min(pic.families.members[family])] += 1
    if not by_family:
        return 0
    told = srepo.record_notices(
        session,
        [
            {
                "id": new_id(),
                "rule_id": pic.rule.id,
                "rule_version": pic.rule.version,
                "academic_year_id": pic.year_id,
                "family_key": key,
                "children": min(count, 50),
                "trigger": trigger,
            }
            for key, count in sorted(by_family.items(), key=lambda kv: str(kv[0]))
        ],
    )
    if not told:
        return 0
    children = sum(by_family[k] for k in told)
    notifications.notify(
        session,
        tenant_id=repo.current_tenant_id(session),
        recipients=notifications.PermissionSelector(c.CONCESSION_REQUEST),
        template_key=NOTICE_TEMPLATE,
        params={"families": len(told), "children": children},
        resource_id=pic.year_id,  # a list notice: opens the sibling suggestions
    )
    log.info("fees.sibling_suggestions.notified", count=len(told), trigger=trigger)
    return len(told)


_POSITION_WORDS: Final = {2: "2nd", 3: "3rd"}


def _position_text(position: int) -> str:
    return _POSITION_WORDS.get(position, f"{position}th")


def _default_reason(position: int, plan: Plan) -> str:
    share = f"{plan.value}%" if plan.basis == "percent" else f"Rs {plan.value}"
    return f"Sibling concession under the school's rule: {_position_text(position)} child, {share}."


def request_concessions(
    session: Session, ctx: UserContext, data: SiblingRequestsIn
) -> SiblingRequestsOut:
    """Turn suggestions into pending ``sibling`` concession requests (``fee.concession.request``;
    ``Idempotency-Key``), one per account, in one transaction. Each suggestion is recomputed;
    an account that is no longer ``suggested`` (or that the caller cannot see) is skipped with
    its status as the code. Each request is the ordinary flow (``fee.concession.requested``
    audit, approvers notified); audit ``fee.sibling_concession.requested`` (counts)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.CONCESSION_REQUEST)
    if len(data.account_ids) > load_config().limits.bulk_max:
        raise ValidationFailed([c.error("account_ids", "too_many")])
    if len(set(data.account_ids)) != len(data.account_ids):
        raise ValidationFailed([c.error("account_ids", "duplicate")])
    reason = c.clean_reason("reason", data.reason, required=False)
    rule = srepo.get_rule(session)
    if rule is None or not rule.enabled:
        raise ValidationFailed(
            [c.error("account_ids", "no_sibling_rule")],
            detail="The school has no sibling rule switched on. Set it in fee settings first.",
        )
    pic = _picture(session, data.academic_year_id, only=set(data.account_ids))
    by_account = {x.account.id: x for x in pic.candidates}
    seen = students.summaries(session, ctx, {x.account.student_id for x in pic.candidates})
    requested = []
    skipped: list[SiblingSkipped] = []
    # Every account before the first request is audited (FR-FEE-282).
    repo.lock_accounts(session, by_account)
    for account_id in data.account_ids:
        x = by_account.get(account_id)
        if x is None or x.account.student_id not in seen:
            skipped.append(SiblingSkipped(id=account_id, code="not_suggested"))
            continue
        if x.status != "suggested" or x.plan is None or x.position is None:
            skipped.append(SiblingSkipped(id=account_id, code=x.status))
            continue
        body = ConcessionCreate(
            concession_type="sibling",
            basis=x.plan.basis,
            value=x.plan.value,
            targets=[ConcessionTarget(instalment_no=k[0], head_id=k[1]) for k, _ in x.plan.targets],
            reason=reason or _default_reason(x.position, x.plan),
        )
        nested = session.begin_nested()
        try:
            out = approvals.request_concession(session, ctx, account_id, body)
            with _db_errors():
                srepo.insert_link(
                    session,
                    {
                        "id": new_id(),
                        "concession_id": out.id,
                        "account_id": account_id,
                        "student_id": x.account.student_id,
                        "rule_id": rule.id,
                        "rule_version": rule.version,
                        "position": x.position,
                        "family_size": x.family_size,
                        "order_by": rule.order_by,
                    },
                )
            nested.commit()
        except DomainError as exc:
            nested.rollback()
            skipped.append(SiblingSkipped(id=account_id, code=getattr(exc, "code", "invalid")))
            continue
        requested.append(out)
    c.record(
        session,
        action="fee.sibling_concession.requested",
        resource_type="fee_sibling_rule",
        resource_id=rule.id,
        summary={
            "academic_year_id": data.academic_year_id,
            "requested": len(requested),
            "skipped": len(skipped),
            "concession_ids": [r.id for r in requested],
            "rule_version": rule.version,
        },
    )
    log.info(
        "fee.sibling_concession.requested", resource_type="fee_sibling_rule", count=len(requested)
    )
    return SiblingRequestsOut(requested=requested, skipped=skipped)


def request_ends(session: Session, ctx: UserContext, data: SiblingEndsIn) -> SiblingEndsOut:
    """Ask to end approved rule concessions whose child no longer qualifies or changed tier
    (``fee.manage``; ``Idempotency-Key``): one ``concession_reversal`` adjustment request per
    instalment not yet due, each approved by another person (unchanged flow). Concessions that
    are not listed for ending, already have an end request, or have nothing left to reverse are
    skipped. Audit ``fee.sibling_concession.end_requested`` (counts)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.MANAGE)
    if len(data.concession_ids) > load_config().limits.bulk_max:
        raise ValidationFailed([c.error("concession_ids", "too_many")])
    if len(set(data.concession_ids)) != len(data.concession_ids):
        raise ValidationFailed([c.error("concession_ids", "duplicate")])
    reason = c.clean_reason("reason", data.reason, required=False)
    pic = _picture(session, data.academic_year_id)
    ends = {e.concession.id: e for e in _ends(session, pic)}
    seen = students.summaries(session, ctx, {e.link.student_id for e in ends.values()})
    made = []
    skipped: list[SiblingSkipped] = []
    # Every account before the first request is audited (FR-FEE-282).
    repo.lock_accounts(session, {ends[i].link.account_id for i in data.concession_ids if i in ends})
    for concession_id in data.concession_ids:
        e = ends.get(concession_id)
        if e is None or e.link.student_id not in seen:
            skipped.append(SiblingSkipped(id=concession_id, code="not_suggested"))
            continue
        if e.requested:
            skipped.append(SiblingSkipped(id=concession_id, code="end_requested"))
            continue
        if not e.reversible:
            skipped.append(SiblingSkipped(id=concession_id, code="nothing_to_reverse"))
            continue
        text = reason or (
            "Sibling concession ends: a sibling left, so this child "
            + (
                "no longer qualifies under the school's rule."
                if e.reason == "no_longer_qualifies"
                else "now falls into another tier of the school's rule."
            )
        )
        for (instalment_no, head_id), part in sorted(e.reversible.items(), key=lambda kv: kv[0][0]):
            adj = approvals.request_adjustment(
                session,
                ctx,
                e.link.account_id,
                AdjustmentCreate(
                    instalment_no=instalment_no,
                    head_id=head_id,
                    amount=part,
                    reason_code="concession_reversal",
                    reason=text,
                ),
            )
            srepo.insert_end(
                session,
                {
                    "id": new_id(),
                    "link_id": e.link.id,
                    "adjustment_id": adj.id,
                    "reason_code": e.reason,
                    "requested_by": ctx.membership_id,
                },
            )
            made.append(adj)
    c.record(
        session,
        action="fee.sibling_concession.end_requested",
        resource_type="fee_sibling_rule",
        resource_id=pic.rule.id if pic.rule else None,
        summary={
            "academic_year_id": data.academic_year_id,
            "adjustments": len(made),
            "skipped": len(skipped),
            "adjustment_ids": [a.id for a in made],
        },
    )
    return SiblingEndsOut(adjustments=made, skipped=skipped)


# --- report (FR-FEE-238..240) --------------------------------------------------------------------


def report(
    session: Session, ctx: UserContext, academic_year_id: uuid.UUID | None = None
) -> SiblingReportOut:
    """Sibling concessions given by rule in the year (default: current), by position, and their
    cost to the school (approved less approved reversals); hand-entered sibling concessions for
    comparison (``finance.read`` or ``fee.manage``). Counts and amounts only. Audit
    ``fee.sibling_concession.report_viewed``."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.READ, c.MANAGE)
    year_id = _year_id(session, academic_year_id)
    label = tenancy.get_academic_year(session, year_id).label if year_id else None
    accounts = [a.id for a in repo.accounts_for_year(session, year_id)] if year_id else []
    links = srepo.links_of_accounts(session, accounts)
    linked = {x.concession_id: x for x in links}
    rows = srepo.sibling_concessions_of_accounts(session, accounts)
    ends = srepo.ends_of_links(session, [x.id for x in links])
    rule = srepo.get_rule(session)
    last = max((t.from_position for t in tiers_of(rule.tiers)), default=2) if rule else 2
    last = max([last, *(x.position for x in links)]) if links else last
    buckets: dict[int, dict[str, Any]] = {
        p: {"requests": 0, "pending": 0, "approved": 0, "amount": ZERO, "reversed": ZERO}
        for p in range(2, last + 1)
    }
    by_hand = 0
    by_hand_amount = ZERO
    for row in rows:
        link = linked.get(row.id)
        if link is None:
            if row.status == "approved":
                by_hand += 1
                by_hand_amount += row.total_amount or ZERO
            continue
        b = buckets.setdefault(
            link.position,
            {"requests": 0, "pending": 0, "approved": 0, "amount": ZERO, "reversed": ZERO},
        )
        b["requests"] += 1
        if row.status == "pending":
            b["pending"] += 1
        if row.status == "approved":
            b["approved"] += 1
            b["amount"] += row.total_amount or ZERO
            b["reversed"] += total(
                adj.amount for _, adj in ends.get(link.id, []) if adj.status == "approved"
            )
    out_rows = [
        SiblingReportRow(
            position=p,
            requests=b["requests"],
            pending=b["pending"],
            approved=b["approved"],
            approved_amount=b["amount"],
            reversed_amount=b["reversed"],
            net_cost=b["amount"] - b["reversed"],
        )
        for p, b in sorted(buckets.items())
    ]
    approved = total(r.approved_amount for r in out_rows)
    reversed_ = total(r.reversed_amount for r in out_rows)
    c.record(
        session,
        action="fee.sibling_concession.report_viewed",
        resource_type="fee_sibling_rule",
        resource_id=rule.id if rule else None,
        summary={"academic_year_id": year_id, "rows": len(out_rows)},
    )
    return SiblingReportOut(
        academic_year_id=year_id,
        academic_year_label=label,
        rows=out_rows,
        total_approved=approved,
        total_reversed=reversed_,
        total_net_cost=approved - reversed_,
        by_hand_approved=by_hand,
        by_hand_amount=by_hand_amount,
    )


__all__ = [
    "CONFIG_PATH",
    "Line",
    "Plan",
    "SiblingConfig",
    "Tier",
    "get_rule",
    "load_config",
    "order_family",
    "plan_concession",
    "report",
    "request_concessions",
    "request_ends",
    "save_rule",
    "suggestions",
    "tier_for",
    "tiers_of",
]
