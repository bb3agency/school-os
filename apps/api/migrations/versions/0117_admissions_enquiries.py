"""Admissions desk: the staff-entered enquiry register (ADR-0061; FR-ENQ-001..FR-ENQ-040; lead
decision D89, PO to confirm; docs/05 §16.11).

New data class "prospective families" (C2, contact fields C3). Staff enter every row; there is no
public parent form (a parent write would fall under ADR-0046).

- ``sis.admission_enquiries``: one row per enquiry for a child: the academic year and class
  sought, the child's first name (plus its comparison key for duplicate checks), the guardian's
  name and phone encrypted with the school's key (``guardian_name_ciphertext``,
  ``phone_ciphertext``; associated data ``tenant_id|sis.admission_enquiries|<column>|<id>``),
  the phone's blind index (``phone_bidx``) and last four digits under ``key_version``, the
  source tag, the pipeline stage (``closed_lost`` exactly with a reason code), the staff member
  it is assigned to, the next follow-up date, the current appointment (visit or interaction),
  short notes (<= 500 characters), whether the family agreed to a WhatsApp confirmation on this
  number (who recorded it and when), a suggested sibling's guardian, a ``duplicate_of`` link
  (marked by staff, never merged), the admitted student and the admission fee receipt, and
  ``season_closes_on`` (retention: enquiries not admitted are deleted 12 months after it).
- ``sis.admission_enquiry_events``: the enquiry's timeline (created, edited, stage changes,
  call outcomes, duplicate marks, queued WhatsApp confirmations, admission, contact cleared).
  Append-only for ``sos_app`` (SELECT, INSERT, DELETE for retention and erasure; UPDATE of
  ``note`` only, to blank call notes when an admitted enquiry's contact fields are cleared).

Both: ``tenant_id`` first, ``UNIQUE (tenant_id, id)``, composite FKs (into ``core.academic_years``,
``core.classes``, ``core.memberships``, ``sis.guardians``, ``sis.students``, ``fin.receipts``,
``msg.messages``), RLS ENABLE + FORCE ``tenant_isolation``, the restrictive ``offboarding_purge``
policy for ``sos_purger`` (ADR-0029), no ``definer_access``, nothing for ``sos_platform``.

Also: ``msg.messages.purpose`` allows ``admission_appointment`` (the utility appointment
confirmation, never promotional); the permission catalog gets ``admissions.read``,
``admissions.manage``, ``admissions.admit`` and ``admissions.reports``. Role grants of existing
schools change only with the post-migration system-role sync (ADR-0022).

Expand-only (invariant 12). Downgrade (lossy) drops both tables, deletes the
``admission_appointment`` messages (as the owner, FORCE lifted for that statement and restored in
the same transaction), restores the purpose CHECK and removes the catalog keys no role holds.

Revision ID: 0117_admissions_enquiries
Revises: 0116_wellbeing
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0117_admissions_enquiries"
down_revision = "0116_wellbeing"
branch_labels = None
depends_on = None

ENQUIRIES = "sis.admission_enquiries"
EVENTS = "sis.admission_enquiry_events"

OLD_PURPOSES = (
    "'optin_confirm','school_notice','absence_alert','fee_reminder','fee_receipt',"
    "'optin_stopped','school_closure','school_reopening','late_arrival','exam_fee_reminder'"
)
NEW_PURPOSES = OLD_PURPOSES + ",'admission_appointment'"

SOURCES = (
    "'walk_in','phone','whatsapp','referral_parent','referral_staff','signboard_pamphlet',"
    "'social_media','other'"
)
STAGES = (
    "'new','contacted','visit_scheduled','visited','application','interaction_scheduled',"
    "'offered','fee_paid','admitted','closed_lost'"
)
LOST_REASONS = (
    "'chose_other_school','fees','distance_transport','no_seat','not_eligible','no_response',"
    "'moved_away','duplicate','other'"
)
EVENT_KINDS = (
    "'created','updated','stage_changed','call_logged','duplicate_marked','message_queued',"
    "'admitted','contact_cleared'"
)
CALL_OUTCOMES = "'reached','no_answer','busy','wrong_number','call_back_later','not_interested'"

TABLES_SQL = f"""
CREATE TABLE sis.admission_enquiries (
  id                        uuid PRIMARY KEY,
  tenant_id                 uuid NOT NULL,
  academic_year_id          uuid NOT NULL,
  class_id                  uuid NOT NULL,
  child_first_name          text NOT NULL,
  child_name_key            text NOT NULL,
  guardian_name_ciphertext  bytea,
  phone_ciphertext          bytea,
  phone_bidx                bytea,
  phone_last4               text,
  key_version               int NOT NULL,
  source                    text NOT NULL,
  stage                     text NOT NULL DEFAULT 'new',
  lost_reason               text,
  assigned_membership_id    uuid,
  next_follow_up_on         date,
  last_reminded_on          date,
  appointment_at            timestamptz,
  appointment_kind          text,
  notes                     text,
  whatsapp_agreed           boolean NOT NULL DEFAULT false,
  whatsapp_agreed_at        timestamptz,
  whatsapp_agreed_by        uuid,
  sibling_guardian_id       uuid,
  duplicate_of              uuid,
  student_id                uuid,
  fee_receipt_id            uuid,
  admitted_at               timestamptz,
  contact_cleared_at        timestamptz,
  closed_at                 timestamptz,
  season_closes_on          date NOT NULL,
  created_by                uuid NOT NULL,
  created_at                timestamptz NOT NULL DEFAULT now(),
  updated_at                timestamptz NOT NULL DEFAULT now(),
  version                   int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT admission_enquiries_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT admission_enquiries_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT admission_enquiries_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT admission_enquiries_class_fk FOREIGN KEY (tenant_id, class_id)
    REFERENCES core.classes (tenant_id, id),
  CONSTRAINT admission_enquiries_assigned_fk FOREIGN KEY (tenant_id, assigned_membership_id)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT admission_enquiries_sibling_fk FOREIGN KEY (tenant_id, sibling_guardian_id)
    REFERENCES sis.guardians (tenant_id, id) ON DELETE SET NULL (sibling_guardian_id),
  CONSTRAINT admission_enquiries_duplicate_fk FOREIGN KEY (tenant_id, duplicate_of)
    REFERENCES sis.admission_enquiries (tenant_id, id) ON DELETE SET NULL (duplicate_of),
  CONSTRAINT admission_enquiries_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT admission_enquiries_receipt_fk FOREIGN KEY (tenant_id, fee_receipt_id)
    REFERENCES fin.receipts (tenant_id, id),
  CONSTRAINT admission_enquiries_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT admission_enquiries_agreed_by_fk FOREIGN KEY (whatsapp_agreed_by)
    REFERENCES core.users (id),
  CONSTRAINT admission_enquiries_first_name_len
    CHECK (char_length(child_first_name) BETWEEN 1 AND 60),
  CONSTRAINT admission_enquiries_name_key_len CHECK (char_length(child_name_key) <= 120),
  CONSTRAINT admission_enquiries_phone CHECK (
    (phone_ciphertext IS NULL) = (phone_bidx IS NULL)
    AND (phone_ciphertext IS NULL) = (phone_last4 IS NULL)
    AND (phone_last4 IS NULL OR phone_last4 ~ '^[0-9]{{4}}$')),
  CONSTRAINT admission_enquiries_contact CHECK (
    contact_cleared_at IS NOT NULL OR guardian_name_ciphertext IS NOT NULL),
  CONSTRAINT admission_enquiries_source_check CHECK (source IN ({SOURCES})),
  CONSTRAINT admission_enquiries_stage_check CHECK (stage IN ({STAGES})),
  CONSTRAINT admission_enquiries_lost CHECK (
    (stage = 'closed_lost') = (lost_reason IS NOT NULL)
    AND (lost_reason IS NULL OR lost_reason IN ({LOST_REASONS}))),
  CONSTRAINT admission_enquiries_closed CHECK (
    (stage IN ('closed_lost','admitted')) = (closed_at IS NOT NULL)),
  CONSTRAINT admission_enquiries_appointment CHECK (
    (appointment_at IS NULL) = (appointment_kind IS NULL)
    AND (appointment_kind IS NULL OR appointment_kind IN ('visit','interaction'))),
  CONSTRAINT admission_enquiries_notes_len
    CHECK (notes IS NULL OR char_length(notes) BETWEEN 1 AND 500),
  CONSTRAINT admission_enquiries_whatsapp CHECK (
    whatsapp_agreed = (whatsapp_agreed_at IS NOT NULL)
    AND whatsapp_agreed = (whatsapp_agreed_by IS NOT NULL)
    AND (NOT whatsapp_agreed OR phone_ciphertext IS NOT NULL)),
  CONSTRAINT admission_enquiries_admitted CHECK (
    (stage = 'admitted') = (admitted_at IS NOT NULL)
    AND (student_id IS NULL OR stage = 'admitted')
    AND (fee_receipt_id IS NULL OR student_id IS NOT NULL)),
  CONSTRAINT admission_enquiries_not_self CHECK (duplicate_of IS NULL OR duplicate_of <> id)
);
CREATE INDEX admission_enquiries_phone_idx ON sis.admission_enquiries (tenant_id, phone_bidx)
  WHERE phone_bidx IS NOT NULL;
CREATE INDEX admission_enquiries_year_class_idx
  ON sis.admission_enquiries (tenant_id, academic_year_id, class_id);
CREATE INDEX admission_enquiries_follow_up_idx
  ON sis.admission_enquiries (tenant_id, next_follow_up_on)
  WHERE stage NOT IN ('admitted','closed_lost');
CREATE INDEX admission_enquiries_assigned_idx
  ON sis.admission_enquiries (tenant_id, assigned_membership_id);
CREATE INDEX admission_enquiries_season_idx
  ON sis.admission_enquiries (tenant_id, season_closes_on);
CREATE UNIQUE INDEX admission_enquiries_one_per_student
  ON sis.admission_enquiries (tenant_id, student_id) WHERE student_id IS NOT NULL;
CREATE TRIGGER admission_enquiries_set_updated_at BEFORE UPDATE ON sis.admission_enquiries
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.admission_enquiry_events (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  enquiry_id       uuid NOT NULL,
  kind             text NOT NULL,
  from_stage       text,
  to_stage         text,
  call_outcome     text,
  note             text,
  appointment_at   timestamptz,
  fields           text[] NOT NULL DEFAULT '{{}}',
  message_id       uuid,
  actor_user_id    uuid,
  created_at       timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT admission_enquiry_events_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT admission_enquiry_events_tenant_fk FOREIGN KEY (tenant_id)
    REFERENCES core.tenants (id),
  CONSTRAINT admission_enquiry_events_enquiry_fk FOREIGN KEY (tenant_id, enquiry_id)
    REFERENCES sis.admission_enquiries (tenant_id, id) ON DELETE CASCADE,
  CONSTRAINT admission_enquiry_events_message_fk FOREIGN KEY (tenant_id, message_id)
    REFERENCES msg.messages (tenant_id, id) ON DELETE SET NULL (message_id),
  CONSTRAINT admission_enquiry_events_actor_fk FOREIGN KEY (actor_user_id)
    REFERENCES core.users (id),
  CONSTRAINT admission_enquiry_events_kind_check CHECK (kind IN ({EVENT_KINDS})),
  CONSTRAINT admission_enquiry_events_stages CHECK (
    (from_stage IS NULL OR from_stage IN ({STAGES}))
    AND (to_stage IS NULL OR to_stage IN ({STAGES}))),
  CONSTRAINT admission_enquiry_events_outcome CHECK (
    (kind = 'call_logged') = (call_outcome IS NOT NULL)
    AND (call_outcome IS NULL OR call_outcome IN ({CALL_OUTCOMES}))),
  CONSTRAINT admission_enquiry_events_note_len
    CHECK (note IS NULL OR char_length(note) BETWEEN 1 AND 300),
  CONSTRAINT admission_enquiry_events_fields_len CHECK (cardinality(fields) <= 20)
);
CREATE INDEX admission_enquiry_events_enquiry_idx
  ON sis.admission_enquiry_events (tenant_id, enquiry_id, created_at);

ALTER TABLE msg.messages DROP CONSTRAINT messages_purpose_check;
ALTER TABLE msg.messages ADD CONSTRAINT messages_purpose_check
  CHECK (purpose IN ({NEW_PURPOSES}));
"""  # noqa: S608 - DDL built from the constant vocabularies above, no input

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.admission_enquiries FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.admission_enquiries TO sos_app;
GRANT UPDATE (academic_year_id, class_id, child_first_name, child_name_key,
  guardian_name_ciphertext, phone_ciphertext, phone_bidx, phone_last4, key_version, source,
  stage, lost_reason, assigned_membership_id, next_follow_up_on, last_reminded_on,
  appointment_at, appointment_kind, notes, whatsapp_agreed, whatsapp_agreed_at,
  whatsapp_agreed_by, sibling_guardian_id, duplicate_of, student_id, fee_receipt_id,
  admitted_at, contact_cleared_at, closed_at, season_closes_on, updated_at, version)
  ON sis.admission_enquiries TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.admission_enquiry_events FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.admission_enquiry_events TO sos_app;
GRANT UPDATE (note) ON sis.admission_enquiry_events TO sos_app;
"""

UNFORCE_MESSAGES = "ALTER TABLE msg.messages NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's admission_appointment messages on downgrade before narrowing the purpose CHECK; FORCE is restored in the same transaction
REFORCE_MESSAGES = "ALTER TABLE msg.messages FORCE ROW LEVEL SECURITY"

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "admissions.read",
        "description": (
            "See the admission enquiry register, families who asked about a seat, their stage, "
            "follow-ups and timeline (prospective families, admission follow-up only)"
        ),
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "admissions.manage",
        "description": (
            "Record and edit admission enquiries, assign them, log calls, move them through the "
            "stages and send the appointment confirmation on WhatsApp"
        ),
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "admissions.admit",
        "description": (
            "Admit an enquiry, creating the student and guardian records, the admission register "
            "number and the admission fee receipt"
        ),
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "admissions.reports",
        "description": (
            "See admission counts by source, stage, class and week, conversion per source and "
            "overdue follow-ups (counts only)"
        ),
        "sensitivity": "normal",
        "step_up": False,
        "is_platform": False,
    },
)

UPSERT = sa.text(
    """
    INSERT INTO core.permissions (key, description, sensitivity, step_up, is_platform)
    VALUES (:key, :description, :sensitivity, :step_up, :is_platform)
    ON CONFLICT (key) DO UPDATE SET
      description = EXCLUDED.description,
      sensitivity = EXCLUDED.sensitivity,
      step_up = EXCLUDED.step_up,
      is_platform = EXCLUDED.is_platform
    """
)


def _protect(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        "USING (tenant_id = core.current_tenant()) "
        "WITH CHECK (tenant_id = core.current_tenant())"
    )
    # ADR-0029: the offboarding purge deletes these rows as sos_purger, only while the school
    # is offboarding and the transaction-local purge flag names it.
    op.execute(f"GRANT SELECT, DELETE ON {table} TO sos_purger")
    op.execute(
        f"CREATE POLICY offboarding_purge ON {table} AS RESTRICTIVE FOR ALL TO sos_purger "
        "USING (core.tenant_purge_allowed())"
    )


def upgrade() -> None:
    op.execute(TABLES_SQL)
    _protect(ENQUIRIES)
    _protect(EVENTS)
    op.execute(GRANTS_SQL)
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        bind.execute(UPSERT, row)


def downgrade() -> None:
    # Lossy: the enquiry register and the appointment confirmations cannot exist below.
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        savepoint = bind.begin_nested()
        try:
            bind.execute(sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]})
            savepoint.commit()
        except sa.exc.IntegrityError:
            savepoint.rollback()
    op.execute(f"DROP TABLE IF EXISTS {EVENTS}")
    op.execute(f"DROP TABLE IF EXISTS {ENQUIRIES}")
    op.execute(UNFORCE_MESSAGES)
    op.execute("DELETE FROM msg.messages WHERE purpose = 'admission_appointment'")
    op.execute(REFORCE_MESSAGES)
    op.execute("ALTER TABLE msg.messages DROP CONSTRAINT messages_purpose_check")
    op.execute(
        "ALTER TABLE msg.messages ADD CONSTRAINT messages_purpose_check "
        f"CHECK (purpose IN ({OLD_PURPOSES}))"
    )
