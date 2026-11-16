"""FT-07 attendance-shortage parent letters (FR-ATT-061..FR-ATT-080; US-4701..US-4705; docs/05
§6.4b, docs/08 §27).

- ``sis.attendance_letters``: the school's **append-only** register of the letters it issued to
  parents about board attendance (one row per letter): student, section, the letter kind
  (``watch`` | ``below_threshold`` | ``final_notice``), how it was delivered (``handed`` |
  ``posted`` | ``whatsapp``), the figures printed on it as of a date (attendance %, days attended
  of days counted, the threshold, the counting window and its cut-off, the eligibility status),
  the rule and letter-text versions, who issued it and when, and the batch it was issued in (one
  section, one kind, one delivery). ``tenant_id`` first, ``UNIQUE (tenant_id, id)``, composite FKs,
  RLS ENABLE + FORCE with ``tenant_isolation``, the restrictive ``offboarding_purge`` policy with
  SELECT and DELETE for ``sos_purger`` (ADR-0013, ADR-0029). ``sos_app`` may SELECT and INSERT
  only; a row trigger refuses every UPDATE (``attendance_letters_append_only``), so a letter once
  issued is never changed: a corrected or re-sent letter is a new row. C2 (an exam eligibility
  record with the attendance register; ``refused_official_record``).
- ``msg.messages.purpose`` allows ``attendance_letter`` (FR-ATT-071: the optional utility
  WhatsApp message to opted-in guardians with the school's name, the attendance % and the as-of
  date). The CHECK is rebuilt from the list as 0132_followups left it (``PURPOSES_0128`` there,
  which includes ``ptm_cancelled``; memory 6b73b87c) plus the new value.

No new permission: issuing needs ``attendance_eligibility.manage``, reading and printing
``attendance_eligibility.read`` and the WhatsApp message ``message.send`` (lead default, PO to
confirm).

Expand-only (invariant 12). Downgrade (lossy) deletes the ``attendance_letter`` messages (as the
owner, FORCE lifted for that statement and restored in the same transaction) before narrowing
the purpose CHECK, then drops the register.

Revision ID: 0133_attendance_letters
Revises: 0132_followups
Create Date: 2026-11-16
"""

from __future__ import annotations

from alembic import op

revision = "0133_attendance_letters"
down_revision = "0132_followups"
branch_labels = None
depends_on = None

TABLE = "sis.attendance_letters"

UPGRADE_SQL = r"""
CREATE TABLE sis.attendance_letters (
  id                uuid PRIMARY KEY,
  tenant_id         uuid NOT NULL,
  academic_year_id  uuid NOT NULL,
  batch_id          uuid NOT NULL,
  student_id        uuid NOT NULL,
  section_id        uuid NOT NULL,
  board             text NOT NULL CHECK (board IN ('BSEAP','CBSE','CISCE')),
  kind              text NOT NULL,
  delivery          text NOT NULL,
  as_of             date NOT NULL,
  percent           numeric(4,1) NOT NULL CHECK (percent BETWEEN 0 AND 100),
  attended_days     smallint NOT NULL CHECK (attended_days BETWEEN 0 AND 366),
  counted_days      smallint NOT NULL CHECK (counted_days BETWEEN 1 AND 366),
  threshold_percent smallint NOT NULL CHECK (threshold_percent BETWEEN 1 AND 100),
  window_starts_on  date NOT NULL,
  cutoff_on         date NOT NULL,
  status            text NOT NULL,
  rule_version      integer NOT NULL CHECK (rule_version >= 1),
  text_version      integer NOT NULL CHECK (text_version >= 1),
  issued_by         uuid NOT NULL,
  issued_at         timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT attendance_letters_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT attendance_letters_kind CHECK (kind IN ('watch','below_threshold','final_notice')),
  CONSTRAINT attendance_letters_delivery CHECK (delivery IN ('handed','posted','whatsapp')),
  CONSTRAINT attendance_letters_status CHECK (status IN ('watch','at_risk','short')),
  CONSTRAINT attendance_letters_days CHECK (attended_days <= counted_days),
  CONSTRAINT attendance_letters_window CHECK (cutoff_on >= window_starts_on),
  CONSTRAINT attendance_letters_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT attendance_letters_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT attendance_letters_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT attendance_letters_section_fk FOREIGN KEY (tenant_id, section_id)
    REFERENCES core.sections (tenant_id, id),
  CONSTRAINT attendance_letters_issued_by_fk FOREIGN KEY (issued_by) REFERENCES core.users (id)
);
CREATE INDEX attendance_letters_year_idx
  ON sis.attendance_letters (tenant_id, academic_year_id, issued_at);
CREATE INDEX attendance_letters_batch_idx ON sis.attendance_letters (tenant_id, batch_id);
CREATE INDEX attendance_letters_student_idx ON sis.attendance_letters (tenant_id, student_id);
CREATE INDEX attendance_letters_section_idx ON sis.attendance_letters (tenant_id, section_id);

-- FR-ATT-063: a letter once issued is never changed (the offboarding purge deletes; nothing
-- updates).
CREATE FUNCTION sis.tg_attendance_letters_append_only() RETURNS trigger
  LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RAISE EXCEPTION 'attendance letters are append-only'
    USING ERRCODE = 'check_violation', CONSTRAINT = 'attendance_letters_append_only';
END;
$$;
CREATE TRIGGER attendance_letters_append_only BEFORE UPDATE ON sis.attendance_letters
  FOR EACH ROW EXECUTE FUNCTION sis.tg_attendance_letters_append_only();
"""

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.attendance_letters FROM sos_app;
GRANT SELECT, INSERT ON sis.attendance_letters TO sos_app;
"""

# The purposes as 0132_followups left them (its PURPOSES_0128), plus the letter message.
PURPOSES_0132 = (
    "'optin_confirm','school_notice','absence_alert','fee_reminder','fee_receipt',"
    "'optin_stopped','school_closure','school_reopening','late_arrival','exam_fee_reminder',"
    "'admission_appointment','report_card','ptm_invitation','ptm_cancelled'"
)
PURPOSES_0133 = PURPOSES_0132 + ",'attendance_letter'"

UNFORCE_MESSAGES = "ALTER TABLE msg.messages NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's attendance_letter messages on downgrade before narrowing the purpose CHECK; FORCE is restored in the same transaction
REFORCE_MESSAGES = "ALTER TABLE msg.messages FORCE ROW LEVEL SECURITY"


def _purposes_sql(values: str) -> str:
    return (
        "ALTER TABLE msg.messages DROP CONSTRAINT messages_purpose_check;\n"
        "ALTER TABLE msg.messages ADD CONSTRAINT messages_purpose_check "
        f"CHECK (purpose IN ({values}));"
    )


def upgrade() -> None:
    op.execute(UPGRADE_SQL)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} "
        "USING (tenant_id = core.current_tenant()) "
        "WITH CHECK (tenant_id = core.current_tenant())"
    )
    # ADR-0029: the offboarding purge deletes these rows as sos_purger, only while the school is
    # offboarding and the transaction-local purge flag names it.
    op.execute(f"GRANT SELECT, DELETE ON {TABLE} TO sos_purger")
    op.execute(
        f"CREATE POLICY offboarding_purge ON {TABLE} AS RESTRICTIVE FOR ALL TO sos_purger "
        "USING (core.tenant_purge_allowed())"
    )
    op.execute(GRANTS_SQL)
    op.execute(_purposes_sql(PURPOSES_0133))


def downgrade() -> None:
    # Lossy: the letter register and the letter messages cannot exist below this revision.
    op.execute(UNFORCE_MESSAGES)
    op.execute("DELETE FROM msg.messages WHERE purpose = 'attendance_letter'")
    op.execute(REFORCE_MESSAGES)
    op.execute(_purposes_sql(PURPOSES_0132))
    op.execute(f"DROP TABLE IF EXISTS {TABLE}")
    op.execute("DROP FUNCTION IF EXISTS sis.tg_attendance_letters_append_only()")
