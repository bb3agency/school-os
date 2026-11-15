"""Staff register and staff safety register (wave F8; FO-07, FC-04; ADR-0067;
FR-STF-001..FR-STF-040; lead defaults, PO to confirm; docs/05 §16.12).

- ``ops.staff_members``: the people who work at the school, with or without a SchoolOS login
  (drivers, ayahs, security, cooks too): name, designation, category, appointment type, the
  fields the UDISE+ teacher module asks for (gender, date of birth, academic and professional
  qualification, levels and subjects taught; ``verified: false``), joining and leaving dates,
  whether the person works with children, the phone (C3 ciphertext under the school's DEK and
  its last four digits) and an optional link to a membership. C2. Never Aadhaar, never salary,
  bank or provident fund details.
- ``ops.staff_verifications``: police or character verification, psychometric evaluation and
  previous-employer references per person: requested and received dates, the issuing station or
  agency, the result (``pending``, ``clear``, ``adverse``; never the report's content), an
  optional evidence document and the re-verification date. C3.
- ``ops.staff_trainings`` / ``ops.staff_training_attendees``: child protection, POCSO
  awareness, first aid, fire safety, policy briefings and the wellbeing topics, with the
  register people who attended (ticks).

Tenant tables like 0122 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE
with ``tenant_isolation``, composite FKs, offboarding ``offboarding_purge`` and ``sos_purger``
grants; ADR-0029). ``sos_app`` gets only the column grants it needs and never TRUNCATE. Four
permissions: ``staff.read``, ``staff.manage``, ``staff.safety.read``, ``staff.safety.manage``.
No shared CHECK is rebuilt (message purposes, export kinds and handle kinds are unchanged).

Expand-only (invariant 12). Downgrade is lossy: the four tables are dropped and the permissions
are removed when no role holds them.

Revision ID: 0124_staff_register
Revises: 0123_committees
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0124_staff_register"
down_revision = "0123_committees"
branch_labels = None
depends_on = None

TABLES = (
    "ops.staff_members",
    "ops.staff_verifications",
    "ops.staff_trainings",
    "ops.staff_training_attendees",
)

TABLES_SQL = r"""
CREATE TABLE ops.staff_members (
  id                          uuid PRIMARY KEY,
  tenant_id                   uuid NOT NULL,
  full_name                   text NOT NULL,
  designation                 text NOT NULL,
  category                    text NOT NULL,
  appointment_type            text,
  gender                      text,
  date_of_birth               date,
  joined_on                   date,
  left_on                     date,
  works_with_children         boolean NOT NULL DEFAULT true,
  academic_qualification      text,
  professional_qualification  text,
  teaching_levels             text[] NOT NULL DEFAULT '{}',
  subjects                    text[] NOT NULL DEFAULT '{}',
  phone_ciphertext            bytea,
  phone_last4                 text,
  key_version                 int,
  membership_id               uuid,
  created_by                  uuid NOT NULL,
  updated_by                  uuid NOT NULL,
  created_at                  timestamptz NOT NULL DEFAULT now(),
  updated_at                  timestamptz NOT NULL DEFAULT now(),
  version                     int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT staff_members_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT staff_members_membership_once UNIQUE (tenant_id, membership_id),
  CONSTRAINT staff_members_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT staff_members_membership_fk FOREIGN KEY (tenant_id, membership_id)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT staff_members_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT staff_members_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id),
  CONSTRAINT staff_members_name_len CHECK (char_length(full_name) BETWEEN 2 AND 120),
  CONSTRAINT staff_members_designation_len CHECK (char_length(designation) BETWEEN 2 AND 80),
  CONSTRAINT staff_members_category CHECK (
    category IN ('teaching','non_teaching','transport','support')),
  CONSTRAINT staff_members_appointment CHECK (
    appointment_type IS NULL
    OR appointment_type IN ('regular','contract','part_time','outsourced')),
  CONSTRAINT staff_members_gender CHECK (
    gender IS NULL OR gender IN ('female','male','transgender')),
  CONSTRAINT staff_members_codes CHECK (
    (academic_qualification IS NULL OR academic_qualification ~ '^[a-z][a-z0-9_]{1,40}$')
    AND (professional_qualification IS NULL
         OR professional_qualification ~ '^[a-z][a-z0-9_]{1,40}$')),
  CONSTRAINT staff_members_lists CHECK (
    cardinality(teaching_levels) <= 6 AND cardinality(subjects) <= 10),
  CONSTRAINT staff_members_dates CHECK (
    left_on IS NULL OR joined_on IS NULL OR left_on >= joined_on),
  CONSTRAINT staff_members_phone CHECK (
    (phone_ciphertext IS NULL) = (phone_last4 IS NULL)
    AND (phone_ciphertext IS NULL) = (key_version IS NULL)
    AND (phone_last4 IS NULL OR phone_last4 ~ '^[0-9]{4}$'))
);
CREATE INDEX staff_members_name_idx ON ops.staff_members (tenant_id, lower(full_name));
CREATE TRIGGER staff_members_set_updated_at BEFORE UPDATE ON ops.staff_members
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE ops.staff_verifications (
  id                  uuid PRIMARY KEY,
  tenant_id           uuid NOT NULL,
  staff_id            uuid NOT NULL,
  kind                text NOT NULL,
  requested_on        date,
  received_on         date,
  issuer              text,
  result              text NOT NULL DEFAULT 'pending',
  valid_until         date,
  document_id         uuid,
  last_reminded_lead  int,
  last_reminded_on    date,
  recorded_by         uuid NOT NULL,
  updated_by          uuid NOT NULL,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  version             int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT staff_verifications_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT staff_verifications_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT staff_verifications_staff_fk FOREIGN KEY (tenant_id, staff_id)
    REFERENCES ops.staff_members (tenant_id, id),
  CONSTRAINT staff_verifications_document_fk FOREIGN KEY (tenant_id, document_id)
    REFERENCES kb.documents (tenant_id, id) ON DELETE SET NULL (document_id),
  CONSTRAINT staff_verifications_recorded_by_fk
    FOREIGN KEY (recorded_by) REFERENCES core.users (id),
  CONSTRAINT staff_verifications_updated_by_fk
    FOREIGN KEY (updated_by) REFERENCES core.users (id),
  CONSTRAINT staff_verifications_kind CHECK (
    kind IN ('police','character','psychometric','previous_employer')),
  CONSTRAINT staff_verifications_result CHECK (result IN ('pending','clear','adverse')),
  CONSTRAINT staff_verifications_received CHECK (result = 'pending' OR received_on IS NOT NULL),
  CONSTRAINT staff_verifications_dates CHECK (
    received_on IS NULL OR requested_on IS NULL OR received_on >= requested_on),
  CONSTRAINT staff_verifications_issuer_len CHECK (
    issuer IS NULL OR char_length(issuer) BETWEEN 2 AND 120),
  CONSTRAINT staff_verifications_reminded CHECK (
    (last_reminded_lead IS NULL) = (last_reminded_on IS NULL)
    AND (last_reminded_lead IS NULL OR last_reminded_lead BETWEEN -1 AND 365))
);
CREATE INDEX staff_verifications_staff_idx ON ops.staff_verifications (tenant_id, staff_id, kind);
CREATE INDEX staff_verifications_due_idx ON ops.staff_verifications (tenant_id, valid_until)
  WHERE valid_until IS NOT NULL;
CREATE TRIGGER staff_verifications_set_updated_at BEFORE UPDATE ON ops.staff_verifications
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE ops.staff_trainings (
  id           uuid PRIMARY KEY,
  tenant_id    uuid NOT NULL,
  held_on      date NOT NULL,
  topic        text NOT NULL,
  label        text,
  provider     text NOT NULL,
  policy_id    uuid,
  document_id  uuid,
  status       text NOT NULL DEFAULT 'recorded',
  removed_by   uuid,
  removed_at   timestamptz,
  recorded_by  uuid NOT NULL,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  version      int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT staff_trainings_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT staff_trainings_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT staff_trainings_policy_fk FOREIGN KEY (tenant_id, policy_id)
    REFERENCES ops.compliance_policies (tenant_id, id),
  CONSTRAINT staff_trainings_document_fk FOREIGN KEY (tenant_id, document_id)
    REFERENCES kb.documents (tenant_id, id) ON DELETE SET NULL (document_id),
  CONSTRAINT staff_trainings_recorded_by_fk FOREIGN KEY (recorded_by) REFERENCES core.users (id),
  CONSTRAINT staff_trainings_removed_by_fk FOREIGN KEY (removed_by) REFERENCES core.users (id),
  CONSTRAINT staff_trainings_topic_format CHECK (topic ~ '^[a-z][a-z0-9_]{1,62}$'),
  CONSTRAINT staff_trainings_label CHECK (
    (topic = 'other') = (label IS NOT NULL)
    AND (label IS NULL OR char_length(label) BETWEEN 3 AND 120)),
  CONSTRAINT staff_trainings_policy CHECK ((topic = 'policy_briefing') = (policy_id IS NOT NULL)),
  CONSTRAINT staff_trainings_provider_len CHECK (char_length(provider) BETWEEN 2 AND 120),
  CONSTRAINT staff_trainings_status CHECK (status IN ('recorded','removed')),
  CONSTRAINT staff_trainings_removed
    CHECK ((status = 'removed') = (removed_at IS NOT NULL AND removed_by IS NOT NULL))
);
CREATE INDEX staff_trainings_held_idx ON ops.staff_trainings (tenant_id, held_on DESC)
  WHERE status = 'recorded';
CREATE TRIGGER staff_trainings_set_updated_at BEFORE UPDATE ON ops.staff_trainings
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE ops.staff_training_attendees (
  id           uuid PRIMARY KEY,
  tenant_id    uuid NOT NULL,
  training_id  uuid NOT NULL,
  staff_id     uuid NOT NULL,
  created_at   timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT staff_training_attendees_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT staff_training_attendees_once UNIQUE (tenant_id, training_id, staff_id),
  CONSTRAINT staff_training_attendees_tenant_fk
    FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT staff_training_attendees_training_fk FOREIGN KEY (tenant_id, training_id)
    REFERENCES ops.staff_trainings (tenant_id, id),
  CONSTRAINT staff_training_attendees_staff_fk FOREIGN KEY (tenant_id, staff_id)
    REFERENCES ops.staff_members (tenant_id, id)
);
CREATE INDEX staff_training_attendees_staff_idx
  ON ops.staff_training_attendees (tenant_id, staff_id);
"""

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ops.staff_members FROM sos_app;
GRANT SELECT, INSERT ON ops.staff_members TO sos_app;
GRANT UPDATE (full_name, designation, category, appointment_type, gender, date_of_birth,
              joined_on, left_on, works_with_children, academic_qualification,
              professional_qualification, teaching_levels, subjects, phone_ciphertext,
              phone_last4, key_version, membership_id, updated_by, updated_at, version)
  ON ops.staff_members TO sos_app;
REVOKE UPDATE, TRUNCATE, REFERENCES, TRIGGER ON ops.staff_verifications FROM sos_app;
GRANT SELECT, INSERT, DELETE ON ops.staff_verifications TO sos_app;
GRANT UPDATE (requested_on, received_on, issuer, result, valid_until, document_id,
              last_reminded_lead, last_reminded_on, updated_by, updated_at, version)
  ON ops.staff_verifications TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ops.staff_trainings FROM sos_app;
GRANT SELECT, INSERT ON ops.staff_trainings TO sos_app;
GRANT UPDATE (status, removed_by, removed_at, updated_at, version)
  ON ops.staff_trainings TO sos_app;
REVOKE UPDATE, TRUNCATE, REFERENCES, TRIGGER ON ops.staff_training_attendees FROM sos_app;
GRANT SELECT, INSERT, DELETE ON ops.staff_training_attendees TO sos_app;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "staff.read",
        "description": "See the staff register (people who work at the school, with or "
        "without a login), its UDISE+ teacher fields and the staff training log",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "staff.manage",
        "description": "Add and correct people in the staff register, see their phone "
        "numbers, and record staff trainings with who attended",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "staff.safety.read",
        "description": "See staff police and character verification, psychometric evaluation "
        "and reference status, and who works with children without one (restricted)",
        "sensitivity": "critical",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "staff.safety.manage",
        "description": "Record and correct staff verification status, dates and evidence "
        "(restricted; never the report's content)",
        "sensitivity": "critical",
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
    for table in TABLES:
        _protect(table)
    op.execute(GRANTS_SQL)
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        bind.execute(UPSERT, row)


def downgrade() -> None:
    # Lossy: the staff register, verifications and trainings cannot exist below this revision.
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        savepoint = bind.begin_nested()
        try:
            bind.execute(sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]})
            savepoint.commit()
        except sa.exc.IntegrityError:
            savepoint.rollback()
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
