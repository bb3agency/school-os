"""What the receipt maker-checker does for a financing receipt (FR-FEE-172, FR-FEE-173;
ADR-0063; internal to ``app.fees``).

Depends only on the financing repository, so the approvals code can call it without importing
the financing service (which itself raises cancellation requests through the approvals code).

- An approved cancellation of a ``financing`` receipt (a partner clawback, or a wrong entry)
  reverses the school's financing cost of that receipt in the same transaction: one append-only
  ``subvention_reversal`` entry, dated the cancellation date.
- A financing receipt is never refunded to the parent: the money came from the partner and goes
  back to the partner through a clawback (cancellation).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Final

from sqlalchemy.orm import Session

from app.core.errors import Conflict
from app.core.ids import new_id
from app.fees import financing_repository as frepo
from app.fees.models import Receipt, ReceiptCancellation

MODE: Final = "financing"
CLAWBACK_REASON: Final = "financing_clawback"


def check_cancellation_request(receipt: Receipt, reason_code: str) -> None:
    """``financing_clawback`` is for financing receipts only (409 ``not_a_financing_receipt``)."""
    if reason_code == CLAWBACK_REASON and receipt.mode != MODE:
        raise Conflict(
            "Only a receipt paid through a financing partner can be clawed back.",
            code="not_a_financing_receipt",
        )


def refuse_refund(receipt: Receipt) -> None:
    """409 ``refund_through_partner`` for a financing receipt."""
    if receipt.mode == MODE:
        raise Conflict(
            "This fee was paid through a financing partner, so it is not refunded to the parent. "
            "If the partner takes the settlement back, record a clawback.",
            code="refund_through_partner",
        )


def after_cancellation(
    session: Session,
    receipt: Receipt,
    cancellation: ReceiptCancellation,
    *,
    on: dt.date,
    by: uuid.UUID,
) -> None:
    """Reverse the financing cost of a cancelled financing receipt (once)."""
    if receipt.mode != MODE:
        return
    costs = frepo.costs_of_receipts(session, [receipt.id])
    if any(e.entry_kind == "subvention_reversal" for e in costs):
        return
    for e in costs:
        if e.entry_kind != "subvention":
            continue
        frepo.insert_cost(
            session,
            {
                "id": new_id(),
                "line_id": e.line_id,
                "receipt_id": receipt.id,
                "partner_id": e.partner_id,
                "entry_kind": "subvention_reversal",
                "amount": -e.amount,
                "entry_date": on,
                "cancellation_id": cancellation.id,
                "posted_by": by,
            },
        )


__all__ = ["after_cancellation", "check_cancellation_request", "refuse_refund"]
