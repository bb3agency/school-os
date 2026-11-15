"""Student wellbeing guidelines bundle (Sukdeb Saha v. State of Andhra Pradesh, 2025 INSC 893;
FR-WEL-001..FR-WEL-040; ADR-0062; lead decision D89, PO to confirm; docs/05 §16.11).

School-level records in ``ops`` (owner ``compliance``; no student data):

- ``ops.wellbeing_profile`` (C1): one row per school: whether it is residential (the hostel
  duties apply), the policy-library entry that is its mental health policy (composite FK to
  ``ops.compliance_policies``) and the staff member who is the confidential grievance contact
  (composite FK to ``core.memberships``).
- ``ops.wellbeing_services`` (C1): the in-house counsellor, external counsellors, mental health
  services, hospitals and helplines the school refers to or displays: kind, the service's
  name and public phone number, the staff member who is the in-house counsellor (optional),
  the day the number was last checked and whether it goes on the helpline notice. ``active``
  or ``removed`` (kept).
- ``ops.wellbeing_sessions`` (C1): staff training sessions and parent sensitisation sessions:
  audience, date, topic key, trainer (a name or organisation, 3-120), mode, parents' head
  count (parents only; never names), a report in Documents. ``recorded`` or ``removed``.
  ``last_reminded_lead``/``_on``: the reminder job's idempotency on the latest staff session.
- ``ops.wellbeing_session_attendees`` (C1, staff personal data: who attended which training):
  signed-in staff members only (composite FK to ``core.memberships``); insert-only.
- ``ops.wellbeing_confirmations`` (C1): the school's dated confirmations of duties that
  SchoolOS cannot see (helplines displayed, no segregation by marks, annual report sent, ...),
  with an optional document and a short note: **append-only** (trigger; DELETE only by the
  offboarding purge).

The student referral register in ``sis`` (owner ``wellbeing``; ADR-0062, C3 restricted):

- ``sis.wellbeing_referral_settings``: one row per school: the switch (``enabled``, default
  **false**; the privacy review is the release gate) and the designated counsellor.
- ``sis.wellbeing_referrals``: date referred, the service (composite FK to
  ``ops.wellbeing_services``), who referred (membership), follow-up date, status ``open`` |
  ``followed_up`` | ``closed``, and an optional follow-up note of at most 200 characters stored
  only as AES-256-GCM ciphertext under the school's DEK (AAD
  ``tenant_id|sis.wellbeing_referrals|note_ciphertext|<id>``). No diagnosis, no free notes.
  ``sos_app`` may DELETE (retention: the student left more than a year ago).

Every table: ``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE with
``tenant_isolation``, the restrictive ``offboarding_purge`` policy for ``sos_purger``
(ADR-0029), no ``definer_access``, nothing for ``sos_platform``.

New permission ``wellbeing.referral.manage`` (critical; the principal by default).

Expand-only (invariant 12). Downgrade drops the tables (lossy) and the permission.

Revision ID: 0110_wellbeing
Revises: 0109_absence_replies
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0110_wellbeing"
down_revision = "0109_absence_replies"
branch_labels = None
depends_on = None

# Children before parents (the offboarding purge and the downgrade delete in this order).
TENANT_TABLES = (
    "sis.wellbeing_referrals",
    "sis.wellbeing_referral_settings",
    "ops.wellbeing_confirmations",
    "ops.wellbeing_session_attendees",
    "ops.wellbeing_sessions",
    "ops.wellbeing_services",
    "ops.wellbeing_profile",
)

UPGRADE_SQL = r"""
CREATE TABLE ops.wellbeing_profile (
  id                       uuid PRIMARY KEY,
  tenant_id                uuid NOT NULL,
  residential              boolean NOT NULL DEFAULT false,
  policy_id                uuid,
  grievance_membership_id  uuid,
  updated_by               uuid NOT NULL,
  created_at               timestamptz NOT NULL DEFAULT now(),
  updated_at               timestamptz NOT NULL DEFAULT now(),
  version                  int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT wellbeing_profile_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT wellbeing_profile_one_per_school UNIQUE (tenant_id),
  CONSTRAINT wellbeing_profile_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT wellbeing_profile_policy_fk FOREIGN KEY (tenant_id, policy_id)
    REFERENCES ops.compliance_policies (tenant_id, id),
  CONSTRAINT wellbeing_profile_grievance_fk FOREIGN KEY (tenant_id, grievance_membership_id)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT wellbeing_profile_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id)
);
CREATE TRIGGER wellbeing_profile_set_updated_at BEFORE UPDATE ON ops.wellbeing_profile
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE ops.wellbeing_services (
  id             uuid PRIMARY KEY,
  tenant_id      uuid NOT NULL,
  kind           text NOT NULL,
  name           text NOT NULL,
  phone          text,
  membership_id  uuid,
  verified_on    date,
  display        boolean NOT NULL DEFAULT false,
  status         text NOT NULL DEFAULT 'active',
  removed_by     uuid,
  removed_at     timestamptz,
  created_by     uuid NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  version        int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT wellbeing_services_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT wellbeing_services_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT wellbeing_services_membership_fk FOREIGN KEY (tenant_id, membership_id)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT wellbeing_services_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT wellbeing_services_removed_by_fk FOREIGN KEY (removed_by) REFERENCES core.users (id),
  CONSTRAINT wellbeing_services_kind CHECK (kind IN ('in_house_counsellor','external_counsellor',
    'mental_health_service','hospital','helpline','other')),
  CONSTRAINT wellbeing_services_name_len CHECK (char_length(name) BETWEEN 3 AND 120),
  CONSTRAINT wellbeing_services_phone CHECK (
    phone IS NULL OR phone ~ '^\+?[0-9][0-9 -]{1,18}[0-9]$'),
  CONSTRAINT wellbeing_services_member_kind
    CHECK (membership_id IS NULL OR kind = 'in_house_counsellor'),
  CONSTRAINT wellbeing_services_status CHECK (status IN ('active','removed')),
  CONSTRAINT wellbeing_services_removed
    CHECK ((status = 'removed') = (removed_at IS NOT NULL AND removed_by IS NOT NULL))
);
CREATE INDEX wellbeing_services_active_idx
  ON ops.wellbeing_services (tenant_id, kind) WHERE status = 'active';
CREATE TRIGGER wellbeing_services_set_updated_at BEFORE UPDATE ON ops.wellbeing_services
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE ops.wellbeing_sessions (
  id                  uuid PRIMARY KEY,
  tenant_id           uuid NOT NULL,
  audience            text NOT NULL,
  held_on             date NOT NULL,
  topic               text NOT NULL,
  label               text,
  trainer             text NOT NULL,
  mode                text NOT NULL DEFAULT 'in_person',
  parents_count       int,
  document_id         uuid,
  status              text NOT NULL DEFAULT 'recorded',
  removed_by          uuid,
  removed_at          timestamptz,
  last_reminded_lead  int,
  last_reminded_on    date,
  recorded_by         uuid NOT NULL,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  version             int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT wellbeing_sessions_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT wellbeing_sessions_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT wellbeing_sessions_document_fk FOREIGN KEY (tenant_id, document_id)
    REFERENCES kb.documents (tenant_id, id) ON DELETE SET NULL (document_id),
  CONSTRAINT wellbeing_sessions_recorded_by_fk FOREIGN KEY (recorded_by) REFERENCES core.users (id),
  CONSTRAINT wellbeing_sessions_removed_by_fk FOREIGN KEY (removed_by) REFERENCES core.users (id),
  CONSTRAINT wellbeing_sessions_audience CHECK (audience IN ('staff','parents')),
  CONSTRAINT wellbeing_sessions_topic_format CHECK (topic ~ '^[a-z][a-z0-9_]{1,62}$'),
  CONSTRAINT wellbeing_sessions_label CHECK (
    (topic = 'other') = (label IS NOT NULL)
    AND (label IS NULL OR char_length(label) BETWEEN 3 AND 120)),
  CONSTRAINT wellbeing_sessions_trainer_len CHECK (char_length(trainer) BETWEEN 3 AND 120),
  CONSTRAINT wellbeing_sessions_mode CHECK (mode IN ('in_person','online')),
  CONSTRAINT wellbeing_sessions_parents CHECK (
    (parents_count IS NULL OR audience = 'parents')
    AND (parents_count IS NULL OR parents_count BETWEEN 0 AND 20000)),
  CONSTRAINT wellbeing_sessions_status CHECK (status IN ('recorded','removed')),
  CONSTRAINT wellbeing_sessions_removed
    CHECK ((status = 'removed') = (removed_at IS NOT NULL AND removed_by IS NOT NULL)),
  CONSTRAINT wellbeing_sessions_reminded
    CHECK ((last_reminded_lead IS NULL) = (last_reminded_on IS NULL)
      AND (last_reminded_lead IS NULL OR last_reminded_lead BETWEEN -1 AND 365))
);
CREATE INDEX wellbeing_sessions_held_idx
  ON ops.wellbeing_sessions (tenant_id, audience, held_on DESC) WHERE status = 'recorded';
CREATE TRIGGER wellbeing_sessions_set_updated_at BEFORE UPDATE ON ops.wellbeing_sessions
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE ops.wellbeing_session_attendees (
  id             uuid PRIMARY KEY,
  tenant_id      uuid NOT NULL,
  session_id     uuid NOT NULL,
  membership_id  uuid NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT wellbeing_session_attendees_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT wellbeing_session_attendees_once UNIQUE (tenant_id, session_id, membership_id),
  CONSTRAINT wellbeing_session_attendees_tenant_fk
    FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT wellbeing_session_attendees_session_fk FOREIGN KEY (tenant_id, session_id)
    REFERENCES ops.wellbeing_sessions (tenant_id, id),
  CONSTRAINT wellbeing_session_attendees_membership_fk FOREIGN KEY (tenant_id, membership_id)
    REFERENCES core.memberships (tenant_id, id)
);
CREATE INDEX wellbeing_session_attendees_member_idx
  ON ops.wellbeing_session_attendees (tenant_id, membership_id);

CREATE TABLE ops.wellbeing_confirmations (
  id            uuid PRIMARY KEY,
  tenant_id     uuid NOT NULL,
  duty          text NOT NULL,
  confirmed_on  date NOT NULL,
  document_id   uuid,
  note          text,
  confirmed_by  uuid NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT wellbeing_confirmations_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT wellbeing_confirmations_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT wellbeing_confirmations_document_fk FOREIGN KEY (tenant_id, document_id)
    REFERENCES kb.documents (tenant_id, id) ON DELETE SET NULL (document_id),
  CONSTRAINT wellbeing_confirmations_confirmed_by_fk
    FOREIGN KEY (confirmed_by) REFERENCES core.users (id),
  CONSTRAINT wellbeing_confirmations_duty_format CHECK (duty ~ '^[a-z][a-z0-9_]{1,62}$'),
  CONSTRAINT wellbeing_confirmations_note_len
    CHECK (note IS NULL OR char_length(note) BETWEEN 1 AND 300)
);
CREATE INDEX wellbeing_confirmations_duty_idx
  ON ops.wellbeing_confirmations (tenant_id, duty, confirmed_on DESC);

-- Append-only: UPDATE always refused; DELETE only by the offboarding purge.
CREATE FUNCTION ops.tg_wellbeing_confirmations_append_only() RETURNS trigger
  LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' AND core.tenant_purge_allowed() THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION 'wellbeing confirmations are append-only'
    USING ERRCODE = 'check_violation', CONSTRAINT = 'wellbeing_confirmations_append_only';
END;
$$;
CREATE TRIGGER wellbeing_confirmations_append_only BEFORE UPDATE OR DELETE
  ON ops.wellbeing_confirmations
  FOR EACH ROW EXECUTE FUNCTION ops.tg_wellbeing_confirmations_append_only();

CREATE TABLE sis.wellbeing_referral_settings (
  id                        uuid PRIMARY KEY,
  tenant_id                 uuid NOT NULL,
  enabled                   boolean NOT NULL DEFAULT false,
  counsellor_membership_id  uuid,
  changed_by                uuid NOT NULL,
  created_at                timestamptz NOT NULL DEFAULT now(),
  updated_at                timestamptz NOT NULL DEFAULT now(),
  version                   int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT wellbeing_referral_settings_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT wellbeing_referral_settings_one_per_school UNIQUE (tenant_id),
  CONSTRAINT wellbeing_referral_settings_tenant_fk
    FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT wellbeing_referral_settings_counsellor_fk
    FOREIGN KEY (tenant_id, counsellor_membership_id) REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT wellbeing_referral_settings_changed_by_fk
    FOREIGN KEY (changed_by) REFERENCES core.users (id)
);
CREATE TRIGGER wellbeing_referral_settings_set_updated_at
  BEFORE UPDATE ON sis.wellbeing_referral_settings
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.wellbeing_referrals (
  id                         uuid PRIMARY KEY,
  tenant_id                  uuid NOT NULL,
  student_id                 uuid NOT NULL,
  service_id                 uuid NOT NULL,
  referred_on                date NOT NULL,
  referred_by_membership_id  uuid NOT NULL,
  follow_up_on               date,
  status                     text NOT NULL DEFAULT 'open',
  note_ciphertext            bytea,
  key_version                int,
  closed_on                  date,
  created_by                 uuid NOT NULL,
  created_at                 timestamptz NOT NULL DEFAULT now(),
  updated_at                 timestamptz NOT NULL DEFAULT now(),
  version                    int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT wellbeing_referrals_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT wellbeing_referrals_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT wellbeing_referrals_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT wellbeing_referrals_service_fk FOREIGN KEY (tenant_id, service_id)
    REFERENCES ops.wellbeing_services (tenant_id, id),
  CONSTRAINT wellbeing_referrals_referred_by_fk FOREIGN KEY (tenant_id, referred_by_membership_id)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT wellbeing_referrals_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT wellbeing_referrals_status CHECK (status IN ('open','followed_up','closed')),
  CONSTRAINT wellbeing_referrals_follow_up CHECK (follow_up_on IS NULL OR follow_up_on >= referred_on),
  CONSTRAINT wellbeing_referrals_closed
    CHECK ((status = 'closed') = (closed_on IS NOT NULL)
      AND (closed_on IS NULL OR closed_on >= referred_on)),
  CONSTRAINT wellbeing_referrals_key_version
    CHECK ((note_ciphertext IS NULL) = (key_version IS NULL))
);
CREATE INDEX wellbeing_referrals_student_idx ON sis.wellbeing_referrals (tenant_id, student_id);
CREATE INDEX wellbeing_referrals_service_idx ON sis.wellbeing_referrals (tenant_id, service_id);
CREATE INDEX wellbeing_referrals_open_idx
  ON sis.wellbeing_referrals (tenant_id, follow_up_on) WHERE status <> 'closed';
CREATE TRIGGER wellbeing_referrals_set_updated_at BEFORE UPDATE ON sis.wellbeing_referrals
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();
"""

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ops.wellbeing_profile FROM sos_app;
GRANT UPDATE (residential, policy_id, grievance_membership_id, updated_by, updated_at, version)
  ON ops.wellbeing_profile TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ops.wellbeing_services FROM sos_app;
GRANT UPDATE (name, phone, membership_id, verified_on, display, status, removed_by, removed_at,
  updated_at, version) ON ops.wellbeing_services TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ops.wellbeing_sessions FROM sos_app;
GRANT UPDATE (status, removed_by, removed_at, last_reminded_lead, last_reminded_on, updated_at,
  version) ON ops.wellbeing_sessions TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ops.wellbeing_session_attendees FROM sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ops.wellbeing_confirmations FROM sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.wellbeing_referral_settings FROM sos_app;
GRANT UPDATE (enabled, counsellor_membership_id, changed_by, updated_at, version)
  ON sis.wellbeing_referral_settings TO sos_app;
REVOKE UPDATE, TRUNCATE, REFERENCES, TRIGGER ON sis.wellbeing_referrals FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.wellbeing_referrals TO sos_app;
GRANT UPDATE (service_id, follow_up_on, status, note_ciphertext, key_version, closed_on,
  updated_at, version) ON sis.wellbeing_referrals TO sos_app;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "wellbeing.referral.manage",
        "description": (
            "See and keep the student wellbeing referral register (restricted; only when the "
            "school has switched it on, and only the principal and the designated counsellor)"
        ),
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


def upgrade() -> None:
    op.execute(UPGRADE_SQL)
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            "USING (tenant_id = core.current_tenant()) "
            "WITH CHECK (tenant_id = core.current_tenant())"
        )
        # ADR-0029: the offboarding purge deletes these rows as sos_purger, only while the
        # school is offboarding and the transaction-local purge flag names it.
        op.execute(f"GRANT SELECT, DELETE ON {table} TO sos_purger")
        op.execute(
            f"CREATE POLICY offboarding_purge ON {table} AS RESTRICTIVE FOR ALL TO sos_purger "
            "USING (core.tenant_purge_allowed())"
        )
    op.execute(GRANTS_SQL)
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        bind.execute(UPSERT, row)


def downgrade() -> None:
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        savepoint = bind.begin_nested()
        try:
            # Kept when a school's role still grants it (the system-role sync removes grants).
            bind.execute(sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]})
            savepoint.commit()
        except sa.exc.IntegrityError:
            savepoint.rollback()
    for table in TENANT_TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table}")
    op.execute("DROP FUNCTION IF EXISTS ops.tg_wellbeing_confirmations_append_only()")
