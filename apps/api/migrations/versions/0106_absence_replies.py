"""FP-09 absence alert replies and the late arrival alert (FR-MSG-066..075; ADR-0043 amendment
of 2026-11-15, Proposed pending privacy review; lead decision D88, PO to confirm; docs/05 §15.3).

- ``msg.settings`` gains two school switches, both ``false`` by default:
  ``absence_replies_enabled`` (absence alerts carry the two quick replies of ``absence_alert``
  version 3) and ``late_alerts_enabled`` (a ``late_arrival`` message for today's ``late``
  marks). ``sos_app`` may update both columns.
- New tenant table ``msg.absence_replies`` (C2): one row per absence message a parent answered
  with a quick reply: the reply code (``on_leave`` or ``call_me``, never free text), the
  student, guardian, absence date and the section of that day's mark, when the parent first and
  last answered, and the class teacher's task a "Please call me" created. ``tenant_id`` first,
  ``UNIQUE (tenant_id, id)``, ``UNIQUE (tenant_id, message_id)``, composite FKs into
  ``msg.messages`` (ON DELETE CASCADE: the reply goes with its message), ``sis.students``,
  ``sis.guardians`` (ON DELETE CASCADE), ``core.sections`` and ``ops.tasks`` (ON DELETE SET
  NULL (task_id)); RLS ENABLE + FORCE ``tenant_isolation``, the restrictive
  ``offboarding_purge`` policy for ``sos_purger`` (ADR-0029), no ``definer_access``, nothing
  for ``sos_platform``. ``sos_app``: SELECT, INSERT, UPDATE of the reply columns, DELETE
  (retention 13 months and erasure).
- ``msg.messages.purpose`` also allows ``late_arrival``; ``msg.send_runs.job`` also allows
  ``late_alerts``.
- ``ops.tasks.source`` also allows ``parent_reply``: a task SchoolOS creates for the class
  teacher when a parent taps "Please call me". Nobody signed in created it, so ``created_by``
  and ``created_by_membership`` are NULL exactly for that source (CHECK).

Expand-only (invariant 12). Downgrade (lossy) drops the table, deletes the ``parent_reply``
tasks, the ``late_arrival`` messages and ``late_alerts`` runs (as the owner, FORCE lifted for
those statements and restored in the same transaction), restores the CHECKs, ``NOT NULL`` and
drops the two columns.

Revision ID: 0106_absence_replies
Revises: 0105_invoice_payment_links
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0106_absence_replies"
down_revision = "0105_invoice_payment_links"
branch_labels = None
depends_on = None

TABLE = "msg.absence_replies"

OLD_PURPOSES = (
    "'optin_confirm','school_notice','absence_alert','fee_reminder','fee_receipt',"
    "'optin_stopped','school_closure','school_reopening'"
)
NEW_PURPOSES = OLD_PURPOSES + ",'late_arrival'"
OLD_JOBS = "'absence_alerts','fee_reminders'"
NEW_JOBS = OLD_JOBS + ",'late_alerts'"
OLD_SOURCES = "'manual','circular','portal_calendar'"
NEW_SOURCES = OLD_SOURCES + ",'parent_reply'"

UPGRADE_SQL = f"""
ALTER TABLE msg.settings ADD COLUMN absence_replies_enabled boolean NOT NULL DEFAULT false;
ALTER TABLE msg.settings ADD COLUMN late_alerts_enabled boolean NOT NULL DEFAULT false;

ALTER TABLE ops.tasks ALTER COLUMN created_by DROP NOT NULL;
ALTER TABLE ops.tasks ALTER COLUMN created_by_membership DROP NOT NULL;
ALTER TABLE ops.tasks DROP CONSTRAINT tasks_source_check;
ALTER TABLE ops.tasks ADD CONSTRAINT tasks_source_check CHECK (source IN ({NEW_SOURCES}));
ALTER TABLE ops.tasks ADD CONSTRAINT tasks_creator CHECK (
  (source = 'parent_reply') = (created_by IS NULL)
  AND (created_by IS NULL) = (created_by_membership IS NULL));

CREATE TABLE msg.absence_replies (
  id                uuid PRIMARY KEY,
  tenant_id         uuid NOT NULL,
  message_id        uuid NOT NULL,
  student_id        uuid NOT NULL,
  guardian_id       uuid NOT NULL,
  section_id        uuid,
  absent_on         date NOT NULL,
  reply_code        text NOT NULL,
  first_replied_at  timestamptz NOT NULL,
  replied_at        timestamptz NOT NULL,
  task_id           uuid,
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now(),
  version           int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT absence_replies_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT absence_replies_one_per_message UNIQUE (tenant_id, message_id),
  CONSTRAINT absence_replies_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT absence_replies_message_fk FOREIGN KEY (tenant_id, message_id)
    REFERENCES msg.messages (tenant_id, id) ON DELETE CASCADE,
  CONSTRAINT absence_replies_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT absence_replies_guardian_fk FOREIGN KEY (tenant_id, guardian_id)
    REFERENCES sis.guardians (tenant_id, id) ON DELETE CASCADE,
  CONSTRAINT absence_replies_section_fk FOREIGN KEY (tenant_id, section_id)
    REFERENCES core.sections (tenant_id, id),
  CONSTRAINT absence_replies_task_fk FOREIGN KEY (tenant_id, task_id)
    REFERENCES ops.tasks (tenant_id, id) ON DELETE SET NULL (task_id),
  CONSTRAINT absence_replies_code_check CHECK (reply_code IN ('on_leave','call_me')),
  CONSTRAINT absence_replies_order CHECK (replied_at >= first_replied_at)
);
CREATE INDEX absence_replies_section_day_idx
  ON msg.absence_replies (tenant_id, section_id, absent_on);
CREATE INDEX absence_replies_student_day_idx
  ON msg.absence_replies (tenant_id, student_id, absent_on);
CREATE INDEX absence_replies_guardian_idx ON msg.absence_replies (tenant_id, guardian_id);
CREATE INDEX absence_replies_replied_idx ON msg.absence_replies (tenant_id, replied_at);
CREATE TRIGGER absence_replies_set_updated_at BEFORE UPDATE ON msg.absence_replies
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

ALTER TABLE msg.messages DROP CONSTRAINT messages_purpose_check;
ALTER TABLE msg.messages ADD CONSTRAINT messages_purpose_check
  CHECK (purpose IN ({NEW_PURPOSES}));
ALTER TABLE msg.send_runs DROP CONSTRAINT send_runs_job_check;
ALTER TABLE msg.send_runs ADD CONSTRAINT send_runs_job_check CHECK (job IN ({NEW_JOBS}));
"""

GRANTS_SQL = r"""
GRANT UPDATE (absence_replies_enabled, late_alerts_enabled) ON msg.settings TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON msg.absence_replies FROM sos_app;
GRANT SELECT, INSERT, DELETE ON msg.absence_replies TO sos_app;
GRANT UPDATE (reply_code, replied_at, task_id, section_id, updated_at, version)
  ON msg.absence_replies TO sos_app;
"""

UNFORCE_TASKS = "ALTER TABLE ops.tasks NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's parent_reply tasks on downgrade before narrowing the source CHECK; FORCE is restored in the same transaction
REFORCE_TASKS = "ALTER TABLE ops.tasks FORCE ROW LEVEL SECURITY"
UNFORCE_MESSAGES = "ALTER TABLE msg.messages NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's late_arrival messages on downgrade before narrowing the purpose CHECK; FORCE is restored in the same transaction
REFORCE_MESSAGES = "ALTER TABLE msg.messages FORCE ROW LEVEL SECURITY"
UNFORCE_RUNS = "ALTER TABLE msg.send_runs NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's late_alerts runs on downgrade before narrowing the job CHECK; FORCE is restored in the same transaction
REFORCE_RUNS = "ALTER TABLE msg.send_runs FORCE ROW LEVEL SECURITY"


def upgrade() -> None:
    op.execute(UPGRADE_SQL)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} "
        "USING (tenant_id = core.current_tenant()) "
        "WITH CHECK (tenant_id = core.current_tenant())"
    )
    # ADR-0029: the offboarding purge deletes these rows as sos_purger, only while the school
    # is offboarding and the transaction-local purge flag names it.
    op.execute(f"GRANT SELECT, DELETE ON {TABLE} TO sos_purger")
    op.execute(
        f"CREATE POLICY offboarding_purge ON {TABLE} AS RESTRICTIVE FOR ALL TO sos_purger "
        "USING (core.tenant_purge_allowed())"
    )
    op.execute(GRANTS_SQL)


def downgrade() -> None:
    # Lossy: replies, parent_reply tasks, late arrival messages and runs cannot exist below.
    op.execute(f"DROP TABLE IF EXISTS {TABLE}")
    op.execute(UNFORCE_TASKS)
    op.execute("DELETE FROM ops.tasks WHERE source = 'parent_reply'")
    op.execute(REFORCE_TASKS)
    op.execute("ALTER TABLE ops.tasks DROP CONSTRAINT IF EXISTS tasks_creator")
    op.execute("ALTER TABLE ops.tasks DROP CONSTRAINT tasks_source_check")
    op.execute(
        f"ALTER TABLE ops.tasks ADD CONSTRAINT tasks_source_check CHECK (source IN ({OLD_SOURCES}))"
    )
    op.execute("ALTER TABLE ops.tasks ALTER COLUMN created_by SET NOT NULL")
    op.execute("ALTER TABLE ops.tasks ALTER COLUMN created_by_membership SET NOT NULL")
    op.execute(UNFORCE_MESSAGES)
    op.execute("DELETE FROM msg.messages WHERE purpose = 'late_arrival'")
    op.execute(REFORCE_MESSAGES)
    op.execute("ALTER TABLE msg.messages DROP CONSTRAINT messages_purpose_check")
    op.execute(
        "ALTER TABLE msg.messages ADD CONSTRAINT messages_purpose_check "
        f"CHECK (purpose IN ({OLD_PURPOSES}))"
    )
    op.execute(UNFORCE_RUNS)
    op.execute("DELETE FROM msg.send_runs WHERE job = 'late_alerts'")
    op.execute(REFORCE_RUNS)
    op.execute("ALTER TABLE msg.send_runs DROP CONSTRAINT send_runs_job_check")
    op.execute(
        f"ALTER TABLE msg.send_runs ADD CONSTRAINT send_runs_job_check CHECK (job IN ({OLD_JOBS}))"
    )
    op.execute("ALTER TABLE msg.settings DROP COLUMN IF EXISTS late_alerts_enabled")
    op.execute("ALTER TABLE msg.settings DROP COLUMN IF EXISTS absence_replies_enabled")
