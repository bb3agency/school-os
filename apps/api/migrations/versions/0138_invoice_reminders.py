"""Billing e-mails from the control plane: invoice payment reminders and usage-threshold
e-mails to the school's billing contact (FR-PLT-019, FR-PLT-021; FR-PLT-061..069, FR-PLT-080..082; docs/16
§5.8b; lead decision D94, PO to confirm).

Schema ``platform`` only (control plane, no RLS, no student data; written by ``sos_platform``
through default privileges, nothing for ``sos_app``, ``sos_definer`` or ``sos_readonly``):

- ``platform.invoice_reminders`` (new): one row per invoice and reminder step of
  ``billing.yaml`` ``invoice_reminders.schedule`` (``reminder_key``: ``issued``, ``due_soon``,
  ``due_today``, ``overdue_7``, ``overdue_14``), UNIQUE ``(invoice_id, reminder_key)``: the
  idempotency key of the daily job. The job claims the row (``sending``) before it calls the
  e-mail provider and settles it after (``sent``, ``outcome_unknown``, ``rejected``). A
  claim left behind by a crash is shown as ``outcome_unknown`` and never sent again. No address,
  subject or body is stored.
- ``platform.invoice_reminder_pauses`` (new): an operator's pause of one invoice's reminders
  (primary key ``invoice_id``; who, when, a reason of 10-500 characters). Resuming deletes the
  row; both are audited. Issued invoices themselves stay frozen (``invoices_frozen``).
- ``platform.usage_threshold_emails`` (new): one row per threshold crossing
  (``platform.usage_threshold_events``) e-mailed to the school's billing contact, with the same
  claim and outcome states plus ``superseded`` (a higher threshold of the same metric and period
  was e-mailed in the same run).

Expand-only (invariant 12). Downgrade drops the three tables (lossy: the reminder history is
lost; the invoices and crossings themselves are untouched).

Revision ID: 0138_invoice_reminders
Revises: 0136_fee_followups
Create Date: 2026-11-16
"""

from __future__ import annotations

from alembic import op

revision = "0138_invoice_reminders"
down_revision = "0136_fee_followups"
branch_labels = None
depends_on = None

UPGRADE_SQL = r"""
CREATE TABLE platform.invoice_reminders (
  id            uuid PRIMARY KEY,
  invoice_id    uuid NOT NULL REFERENCES platform.invoices (id),
  reminder_key  text NOT NULL CHECK (reminder_key ~ '^[a-z][a-z0-9_]{0,39}$'),
  offset_days   smallint NOT NULL CHECK (offset_days BETWEEN -60 AND 120),
  send_on       date NOT NULL,
  status        text NOT NULL
                  CHECK (status IN ('sending','sent','outcome_unknown','rejected')),
  template_key  text NOT NULL CHECK (template_key ~ '^[a-z_]+(\.[a-z_]+)+$'),
  template_version smallint NOT NULL CHECK (template_version >= 1),
  with_payment_link boolean NOT NULL DEFAULT false,
  error_code    text CHECK (error_code ~ '^[A-Za-z_]{1,64}$'),
  claimed_at    timestamptz NOT NULL DEFAULT now(),
  sent_at       timestamptz,
  UNIQUE (invoice_id, reminder_key),
  CONSTRAINT invoice_reminders_sent CHECK ((status = 'sent') = (sent_at IS NOT NULL))
);
CREATE INDEX invoice_reminders_invoice
  ON platform.invoice_reminders (invoice_id, send_on);
REVOKE ALL ON platform.invoice_reminders FROM PUBLIC;
COMMENT ON TABLE platform.invoice_reminders IS
  'Payment reminder e-mails of SchoolOS invoices, once per invoice and reminder step '
  '(FR-PLT-019). No address, subject or body; no student data.';

CREATE TABLE platform.invoice_reminder_pauses (
  invoice_id  uuid PRIMARY KEY REFERENCES platform.invoices (id),
  paused_by   uuid NOT NULL REFERENCES platform.operators (id),
  paused_at   timestamptz NOT NULL DEFAULT now(),
  reason      text NOT NULL CHECK (char_length(reason) BETWEEN 10 AND 500)
);
REVOKE ALL ON platform.invoice_reminder_pauses FROM PUBLIC;
COMMENT ON TABLE platform.invoice_reminder_pauses IS
  'Operator pauses of one invoice''s payment reminders (FR-PLT-019); resuming deletes the row.';

CREATE TABLE platform.usage_threshold_emails (
  tenant_id     uuid NOT NULL,
  metric        text NOT NULL,
  threshold     smallint NOT NULL,
  period_start  date NOT NULL,
  status        text NOT NULL
                  CHECK (status IN ('sending','sent','outcome_unknown','rejected','superseded')),
  template_key  text NOT NULL CHECK (template_key ~ '^[a-z_]+(\.[a-z_]+)+$'),
  template_version smallint NOT NULL CHECK (template_version >= 1),
  error_code    text CHECK (error_code ~ '^[A-Za-z_]{1,64}$'),
  claimed_at    timestamptz NOT NULL DEFAULT now(),
  sent_at       timestamptz,
  PRIMARY KEY (tenant_id, metric, threshold, period_start),
  FOREIGN KEY (tenant_id, metric, threshold, period_start)
    REFERENCES platform.usage_threshold_events (tenant_id, metric, threshold, period_start),
  CONSTRAINT usage_threshold_emails_sent CHECK ((status = 'sent') = (sent_at IS NOT NULL))
);
REVOKE ALL ON platform.usage_threshold_emails FROM PUBLIC;
COMMENT ON TABLE platform.usage_threshold_emails IS
  'Usage-threshold e-mails to the school''s billing contact, once per crossing (FR-PLT-021). '
  'Counts and codes only; no address, subject or body.';
"""

DOWNGRADE_SQL = r"""
DROP TABLE platform.usage_threshold_emails;
DROP TABLE platform.invoice_reminder_pauses;
DROP TABLE platform.invoice_reminders;
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_SQL)
