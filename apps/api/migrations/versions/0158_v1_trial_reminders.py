"""Trial-end reminder e-mails to the school's billing contact, once per trial end (V1-3;
FR-SHW-043; docs/16 §5.8b, §9.2; lead decision D116, PO to confirm).

Schema ``platform`` only (control plane, no RLS, no student data; written by ``sos_platform``
through default privileges, nothing for ``sos_app``, ``sos_definer`` or ``sos_readonly``):

- ``platform.trial_reminders`` (new): one row per subscription, reminder step of ``billing.yaml``
  ``billing_emails.trial_reminders.schedule`` and trial end date, UNIQUE: the idempotency key of
  the daily job, so an extended trial is reminded again before its new end. Same claim and
  outcome states as ``platform.invoice_reminders``. No address, subject or body is stored.

Expand-only (invariant 12). Downgrade drops the table (lossy: the reminder history is lost; the
subscriptions are untouched).

Revision ID: 0158_v1_trial_reminders
Revises: 0157_q5_records2
Create Date: 2026-12-22
"""

from __future__ import annotations

from alembic import op

revision = "0158_v1_trial_reminders"
down_revision = "0157_q5_records2"
branch_labels = None
depends_on = None

UPGRADE_SQL = r"""
CREATE TABLE platform.trial_reminders (
  id               uuid PRIMARY KEY,
  subscription_id  uuid NOT NULL REFERENCES platform.subscriptions (id),
  reminder_key     text NOT NULL CHECK (reminder_key ~ '^[a-z][a-z0-9_]{0,39}$'),
  trial_ends_on    date NOT NULL,
  status           text NOT NULL
                     CHECK (status IN ('sending','sent','outcome_unknown','rejected')),
  template_key     text NOT NULL CHECK (template_key ~ '^[a-z_]+(\.[a-z_]+)+$'),
  template_version smallint NOT NULL CHECK (template_version >= 1),
  error_code       text CHECK (error_code ~ '^[A-Za-z_]{1,64}$'),
  claimed_at       timestamptz NOT NULL DEFAULT now(),
  sent_at          timestamptz,
  UNIQUE (subscription_id, reminder_key, trial_ends_on),
  CONSTRAINT trial_reminders_sent CHECK ((status = 'sent') = (sent_at IS NOT NULL))
);
REVOKE ALL ON platform.trial_reminders FROM PUBLIC;
COMMENT ON TABLE platform.trial_reminders IS
  'Trial-end reminder e-mails to the billing contact, once per subscription, step and trial end '
  '(FR-SHW-043). No address, subject or body; no student data.';
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute("DROP TABLE platform.trial_reminders")
