"""The fee counter as schools work it (wave N1-3; FR-FIT-040..059; lead decision D114).

Expand only: CHECKs are replaced by wider ones; every existing row satisfies them.

- ``fin.receipts.mode`` and ``fin.sponsor_payments.mode`` also accept ``card`` (the school's own
  card machine); a card receipt carries the approval code of the charge slip in
  ``mode_details`` (``receipts_card_details``). Never a card number.
- ``fin.receipt_cancellations.reason_code`` also accepts ``wrong_mode`` (entered as cash, paid by
  UPI).
- ``fin.adjustments.reason_code`` also accepts ``cheque_return_charge``: what the bank charged the
  school for a returned cheque, asked of the family on the late-fee line (no head, above zero),
  approved by another person like every adjustment.
- ``fin.fee_settings.paper_size`` also accepts ``A5_2`` (two A5 sheets: parent and school copy),
  ``A4_2`` (both copies on one A4 sheet) and ``ROLL80`` (an 80 mm receipt roll).

Downgrade restores the narrower CHECKs. It fails while a row uses a new value (a CHECK is validated
against every row, whatever row level security shows): a card receipt is never rewritten.

Revision ID: 0152_n1_fees
Revises: 0149_x1_invites
Create Date: 2026-12-03
"""

from __future__ import annotations

from alembic import op

revision = "0152_n1_fees"
down_revision = "0149_x1_invites"
branch_labels = None
depends_on = None

#: (table, constraint, CHECK before, CHECK after)
CHECKS = (
    (
        "fin.receipts",
        "receipts_mode_check",
        "mode IN ('cash','cheque','bank_transfer','upi_qr','razorpay','financing')",
        "mode IN ('cash','cheque','bank_transfer','upi_qr','card','razorpay','financing')",
    ),
    (
        "fin.sponsor_payments",
        "sponsor_payments_mode_check",
        "mode IN ('cash','cheque','bank_transfer','upi_qr')",
        "mode IN ('cash','cheque','bank_transfer','upi_qr','card')",
    ),
    (
        "fin.receipt_cancellations",
        "receipt_cancellations_reason_code_check",
        "reason_code IN ('wrong_student','wrong_amount','cheque_dishonoured','duplicate_entry',"
        "'other','financing_clawback')",
        "reason_code IN ('wrong_student','wrong_amount','wrong_mode','cheque_dishonoured',"
        "'duplicate_entry','other','financing_clawback')",
    ),
    (
        "fin.adjustments",
        "adjustments_reason_code_check",
        "reason_code IN ('late_fee_waiver','plan_change','concession_reversal','correction',"
        "'write_off','addon_removal','other')",
        "reason_code IN ('late_fee_waiver','plan_change','concession_reversal','correction',"
        "'write_off','addon_removal','cheque_return_charge','other')",
    ),
    (
        "fin.adjustments",
        "adjustments_waiver_shape",
        "(reason_code = 'late_fee_waiver') = (head_id IS NULL) "
        "AND (reason_code <> 'late_fee_waiver' OR amount < 0)",
        "(reason_code IN ('late_fee_waiver','cheque_return_charge')) = (head_id IS NULL) "
        "AND (reason_code <> 'late_fee_waiver' OR amount < 0) "
        "AND (reason_code <> 'cheque_return_charge' OR amount > 0)",
    ),
    (
        "fin.fee_settings",
        "fee_settings_paper_size_check",
        "paper_size IN ('A5','A4')",
        "paper_size IN ('A5','A4','A5_2','A4_2','ROLL80')",
    ),
)


def _replace(table: str, name: str, check: str) -> None:
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({check})")


def upgrade() -> None:
    for table, name, _, after in CHECKS:
        _replace(table, name, after)
    op.execute(
        "ALTER TABLE fin.receipts ADD CONSTRAINT receipts_card_details "
        "CHECK (mode <> 'card' OR mode_details ? 'approval_code')"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE fin.receipts DROP CONSTRAINT IF EXISTS receipts_card_details")
    for table, name, before, _ in reversed(CHECKS):
        _replace(table, name, before)
