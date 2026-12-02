"""Closing open payment links when their dues change (FR-PAY-006; internal to ``app.fees``).

Any receipt on instalments that an open payment link asks for closes that link at once in the
same transaction (status ``cancelled``), so a parent cannot pay a second time for what the
counter already took; the worker then cancels the link at the provider
(``fees.cancel_payment_links``, outbox event :data:`CANCEL_EVENT`). A payment that still arrives
for a closed link becomes a reconciliation exception, never a second receipt (FR-PAY-009).

An approved concession, waiver, write-off, plan change or sponsorship can leave an open link asking
for more than the family still owes; that payment could not be receipted either, so such links are
closed the same way (:func:`close_too_large`, FR-FEE-285). A link that asks for less than is due
(a late fee added later) stays: it is a part payment.

This module depends only on the ledger, the online repository and the outbox, so the counter's
receipt code can call it without importing the online payments service.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Collection
from decimal import Decimal
from typing import Final

from sqlalchemy.orm import Session

from app.fees import _common as c
from app.fees import ledger
from app.fees import online_repository as orepo
from app.fees.models import StudentFeeAccount
from app.fees.money import ZERO, total
from app.fees.online_models import PaymentIntent
from app.ops import service as ops

CANCEL_EVENT: Final = "fees.payment_links.cancel"
CANCEL_TASK: Final = "fees.cancel_payment_links"

ops.register_outbox_route(CANCEL_EVENT, CANCEL_TASK)


def close_overlapping(
    session: Session,
    account_id: uuid.UUID,
    instalments: Collection[int],
    *,
    keep: uuid.UUID | None = None,
    cancelled_by: uuid.UUID | None = None,
) -> list[uuid.UUID]:
    """Close every open link of ``account_id`` that asks for any of ``instalments`` (except
    ``keep``) and queue their cancellation at the provider. Returns the closed intent ids."""
    wanted = set(instalments)
    if not wanted:
        return []
    return _close(
        session,
        account_id,
        lambda i: i.id != keep and bool(wanted.intersection(i.instalments)),
        cancelled_by,
    )


def close_too_large(
    session: Session, account: StudentFeeAccount, *, cancelled_by: uuid.UUID | None
) -> list[uuid.UUID]:
    """Close the open links of ``account`` (locked by the caller) that ask for more than the
    family now owes on their instalments. Called after a credit or a sponsorship was written and
    before its audit event (FR-FEE-282, FR-FEE-285). Returns the closed intent ids."""
    due: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for bucket, line in ledger.dues_for(session, account, c.today(session)).lines:
        if line.collectable and line.due > 0:
            due[bucket.instalment_no] += line.due
    return _close(
        session,
        account.id,
        lambda i: i.amount > total(due[no] for no in set(i.instalments)),
        cancelled_by,
    )


def _close(
    session: Session,
    account_id: uuid.UUID,
    wanted: Callable[[PaymentIntent], bool],
    cancelled_by: uuid.UUID | None,
) -> list[uuid.UUID]:
    now = orepo.now(session)
    closed: list[uuid.UUID] = []
    for intent in orepo.open_intents(session, account_id, lock=True):
        if not wanted(intent):
            continue
        orepo.update_intent(
            session,
            intent.id,
            {
                "status": "cancelled",
                "cancelled_at": now,
                "cancelled_by": cancelled_by,
                "closed_at": now,
            },
        )
        closed.append(intent.id)
    if closed:
        ops.enqueue_event(session, CANCEL_EVENT, {"intent_ids": [str(i) for i in closed]})
    return closed


__all__ = ["CANCEL_EVENT", "CANCEL_TASK", "close_overlapping", "close_too_large"]
