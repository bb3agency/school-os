"""Incident drills, the CERT-In point of contact and restore drills, in the control plane (wave
F11-E; FR-PLT-090..109; docs/10 §9.2; docs/runbooks/drills.md; lead decisions D94, PO to confirm).

Platform schema only (no tenant table, no student data; ADR-0020):

- ``platform.incidents.is_drill`` (boolean, default false, frozen by a trigger once the record
  exists): a drill runs the same timeline and clocks as a real incident, but no school ever sees
  it (``notices_for_school`` and ``mark_notice_pulled`` skip drills, so the school-side
  ``breach_sync`` stores nothing) and the on-call clock alerts skip it.
- ``platform.incident_drill_steps``: the drill timeline, one row per step code (UNIQUE per
  incident): when it happened, ``source`` ``auto`` (recorded by the incident service) or
  ``operator`` (recorded by hand) and who recorded it. Codes come from
  ``app/platform/drills.yaml`` (format CHECK here).
- ``platform.cert_in_contacts``: SchoolOS's designated CERT-In point of contact, name and role
  only (no phone, e-mail or other number: CHECK). One current row (``ended_at IS NULL``, partial
  unique index); a new designation ends the previous one. ``sos_platform`` may update only
  ``ended_at`` and ``ended_by``.
- ``platform.restore_drills``: one row per restore drill (append-only for ``sos_platform``:
  SELECT and INSERT): environment (``local``, ``staging``, ``dedicated`` with a host label), the
  backup point, the simulated failure, the restore start and finish, the checklist results
  (JSON object of check code to ``pass``/``fail``/``skipped``), the result and the RPO/RTO targets
  it was held to (from ``drills.yaml`` when recorded).

Three operator permissions are added to the catalog: ``platform.drills.read``,
``platform.drills.manage`` (step-up) and ``platform.incidents.contact`` (step-up).

Expand-only (invariant 12). Downgrade drops the three tables, the column, the trigger and the
permissions (lossy: drill records cannot exist below this revision).

Revision ID: 0137_drills
Revises: 0136_fee_followups
Create Date: 2026-11-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0137_drills"
down_revision = "0136_fee_followups"
branch_labels = None
depends_on = None

UPGRADE_SQL = r"""
ALTER TABLE platform.incidents ADD COLUMN is_drill boolean NOT NULL DEFAULT false;

CREATE FUNCTION platform.tg_incidents_drill_frozen() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, platform AS $$
BEGIN
  IF NEW.is_drill IS DISTINCT FROM OLD.is_drill THEN
    RAISE EXCEPTION 'an incident cannot become or stop being a drill'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER incidents_drill_frozen BEFORE UPDATE OF is_drill ON platform.incidents
  FOR EACH ROW EXECUTE FUNCTION platform.tg_incidents_drill_frozen();

CREATE TABLE platform.incident_drill_steps (
  id            uuid PRIMARY KEY,
  incident_id   uuid NOT NULL REFERENCES platform.incidents (id),
  step          text NOT NULL,
  at            timestamptz NOT NULL,
  source        text NOT NULL,
  recorded_by   uuid REFERENCES platform.operators (id),
  created_at    timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT incident_drill_steps_key UNIQUE (incident_id, step),
  CONSTRAINT incident_drill_steps_step_check CHECK (step ~ '^[a-z][a-z_]{1,39}$'),
  CONSTRAINT incident_drill_steps_source_check CHECK (source IN ('auto','operator')),
  CONSTRAINT incident_drill_steps_operator CHECK (source = 'auto' OR recorded_by IS NOT NULL)
);

CREATE TABLE platform.cert_in_contacts (
  id             uuid PRIMARY KEY,
  name           text NOT NULL,
  role_title     text NOT NULL,
  designated_by  uuid NOT NULL REFERENCES platform.operators (id),
  designated_at  timestamptz NOT NULL,
  ended_at       timestamptz,
  ended_by       uuid REFERENCES platform.operators (id),
  created_at     timestamptz NOT NULL DEFAULT now(),
  -- Name and role only: no digits (phone or other numbers) and no e-mail addresses.
  CONSTRAINT cert_in_contacts_name_check CHECK (char_length(name) BETWEEN 2 AND 120
    AND name !~ '[0-9]' AND position('@' IN name) = 0),
  CONSTRAINT cert_in_contacts_role_check CHECK (char_length(role_title) BETWEEN 2 AND 80
    AND role_title !~ '[0-9]' AND position('@' IN role_title) = 0),
  CONSTRAINT cert_in_contacts_ended CHECK ((ended_at IS NULL) = (ended_by IS NULL))
);
CREATE UNIQUE INDEX cert_in_contacts_current ON platform.cert_in_contacts ((true))
  WHERE ended_at IS NULL;

CREATE TABLE platform.restore_drills (
  id                    uuid PRIMARY KEY,
  environment           text NOT NULL,
  host_label            text,
  backup_point_at       timestamptz NOT NULL,
  failure_at            timestamptz NOT NULL,
  restore_started_at    timestamptz NOT NULL,
  restore_finished_at   timestamptz NOT NULL,
  checks                jsonb NOT NULL,
  result                text NOT NULL,
  rpo_target_minutes    int NOT NULL CHECK (rpo_target_minutes > 0),
  rto_target_minutes    int NOT NULL CHECK (rto_target_minutes > 0),
  recorded_by           uuid NOT NULL REFERENCES platform.operators (id),
  created_at            timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT restore_drills_environment_check
    CHECK (environment IN ('local','staging','dedicated')),
  CONSTRAINT restore_drills_host_label_check
    CHECK (host_label IS NULL OR host_label ~ '^[a-z0-9][a-z0-9-]{1,62}$'),
  CONSTRAINT restore_drills_dedicated_label
    CHECK (environment <> 'dedicated' OR host_label IS NOT NULL),
  CONSTRAINT restore_drills_order CHECK (backup_point_at <= failure_at
    AND failure_at <= restore_started_at AND restore_started_at <= restore_finished_at),
  CONSTRAINT restore_drills_checks_object CHECK (jsonb_typeof(checks) = 'object'),
  CONSTRAINT restore_drills_result_check CHECK (result IN ('passed','failed'))
);
CREATE INDEX restore_drills_recent_idx ON platform.restore_drills (id DESC);

REVOKE ALL ON platform.incident_drill_steps, platform.cert_in_contacts, platform.restore_drills
  FROM PUBLIC;
REVOKE ALL ON platform.incident_drill_steps, platform.cert_in_contacts, platform.restore_drills
  FROM sos_app, sos_readonly;
-- The schema default privileges give sos_platform UPDATE and DELETE too: take them back.
REVOKE ALL ON platform.incident_drill_steps, platform.cert_in_contacts, platform.restore_drills
  FROM sos_platform;
GRANT SELECT, INSERT ON platform.incident_drill_steps TO sos_platform;
GRANT SELECT, INSERT ON platform.cert_in_contacts TO sos_platform;
GRANT UPDATE (ended_at, ended_by) ON platform.cert_in_contacts TO sos_platform;
GRANT SELECT, INSERT ON platform.restore_drills TO sos_platform;
"""

DOWNGRADE_SQL = r"""
DROP TABLE IF EXISTS platform.restore_drills;
DROP TABLE IF EXISTS platform.cert_in_contacts;
DROP TABLE IF EXISTS platform.incident_drill_steps;
DROP TRIGGER IF EXISTS incidents_drill_frozen ON platform.incidents;
DROP FUNCTION IF EXISTS platform.tg_incidents_drill_frozen();
ALTER TABLE platform.incidents DROP COLUMN IF EXISTS is_drill;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "platform.drills.read",
        "description": "See restore drill records with their RPO and RTO against the targets",
        "sensitivity": "normal",
        "step_up": False,
        "is_platform": True,
    },
    {
        "key": "platform.drills.manage",
        "description": "Record restore drills: backup point, restore times, checks and result",
        "sensitivity": "sensitive",
        "step_up": True,
        "is_platform": True,
    },
    {
        "key": "platform.incidents.contact",
        "description": "Designate SchoolOS's CERT-In point of contact (name and role only)",
        "sensitivity": "sensitive",
        "step_up": True,
        "is_platform": True,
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
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        bind.execute(UPSERT, row)


def downgrade() -> None:
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        savepoint = bind.begin_nested()
        try:
            bind.execute(sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]})
            savepoint.commit()
        except sa.exc.IntegrityError:
            savepoint.rollback()
    op.execute(DOWNGRADE_SQL)
