"""Who pays a fee line: the sponsors' outstanding shares (FM-11; FR-FEE-206, FR-FEE-207; internal to
``app.fees``).

An approved sponsorship froze, per covered line, what the sponsor is expected to pay
(``targets``). What the sponsor still owes on a line is that expectation less what its receipts
net paid there (payments, less cancellations and refunds of those receipts: all plain ledger
entries carrying the receipt). On a line, sponsorships take their share in the order they were
approved, never more than the line still owes; the rest of the line is the family's. An ended
sponsorship claims nothing (what its sponsor did not pay goes back to the family).

Pure except :func:`claims_by_account`, which reads the database. The ledger itself is unchanged:
this only splits a line's due into the family's part and the sponsors' parts.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.fees import sponsor_repository as srepo
from app.fees.account_scope import AccountIds
from app.fees.money import ZERO, amount, percent_of, spread, total

Key = tuple[int, uuid.UUID | None]
Claim = tuple[uuid.UUID, Decimal]


def split_line(claims: Sequence[Claim], due: Decimal) -> dict[uuid.UUID, Decimal]:
    """Each sponsorship's share of one line, in order, never more than its claim and never more
    than the line still owes (``due``)."""
    room = max(due, ZERO)
    out: dict[uuid.UUID, Decimal] = {}
    for sid, left in claims:
        take = min(max(left, ZERO), room)
        out[sid] = take
        room -= take
    return out


def target_key(t: Mapping[str, Any]) -> Key:
    head = t.get("head_id")
    return int(t["instalment_no"]), uuid.UUID(str(head)) if head else None


def expected_of(targets: Iterable[Mapping[str, Any]] | None) -> dict[Key, Decimal]:
    out: dict[Key, Decimal] = {}
    for t in targets or ():
        out[target_key(t)] = amount(t["amount"])
    return out


def claims_by_account(
    session: Session, account_ids: AccountIds
) -> dict[uuid.UUID, dict[Key, list[Claim]]]:
    """Per account and line, the approved sponsorships' claims (expected less net paid), in the
    order they were approved."""
    rows = srepo.sponsorships_of_accounts(session, account_ids, statuses=("approved",))
    if not rows:
        return {}
    paid = srepo.sponsor_paid_lines(session, [r.id for r in rows])
    out: dict[uuid.UUID, dict[Key, list[Claim]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        done = paid.get(r.id, {})
        for key, expected in expected_of(r.targets).items():
            out[r.account_id][key].append((r.id, expected - done.get(key, ZERO)))
    return {a: dict(per) for a, per in out.items()}


def compute_targets(
    lines: Sequence[tuple[Key, Decimal, Decimal]],
    *,
    basis: str,
    value: Decimal,
    cap: Decimal | None,
) -> list[Decimal]:
    """The sponsor's share of each covered line, in order. ``lines`` = ``(key, base, room)``:
    ``base`` is the line's charge after concessions, ``room`` what the family still owes on it.
    Percent: ``value`` % of the base, rounded half up to the paisa, never above the room; amount:
    ``value`` spread oldest line first within the room. ``cap`` then limits the total (spread
    oldest first over the parts)."""
    rooms = [max(room, ZERO) for _, _, room in lines]
    if basis == "percent":
        parts = [
            min(percent_of(max(base, ZERO), value), room)
            for (_, base, _), room in zip(lines, rooms, strict=True)
        ]
    else:
        parts = spread(min(value, total(rooms)), rooms)
    if cap is not None and total(parts) > cap:
        parts = spread(cap, parts)
    return parts


__all__ = [
    "Claim",
    "Key",
    "claims_by_account",
    "compute_targets",
    "expected_of",
    "split_line",
    "target_key",
]
