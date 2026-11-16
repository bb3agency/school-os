"""FC-05 committees register: committees, their members and meetings (FR-CMT-001..FR-CMT-030;
ADR-0068; docs/05 §16.13).

Three tenant tables in ``ops`` (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE +
FORCE with ``tenant_isolation``, composite FKs, the restrictive ``offboarding_purge`` policy with
SELECT and DELETE for ``sos_purger``; ADR-0013, ADR-0029):

- ``ops.committees`` (C1): one statutory or board-required committee of the school. ``kind`` is
  a key of ``app/compliance/committees.yaml`` (``other`` carries the school's ``name``; other
  kinds may carry a name too). ``term_start``/``term_end`` (NULL: no end), ``status``
  ``active`` | ``dissolved``, ``list_document_id`` (the signed list of members the school keeps
  in Documents; composite FK, ``ON DELETE SET NULL``), the reminder job's idempotency columns
  for the term (``term_reminded_*``) and the next meeting (``meeting_reminded_*``). One active
  committee per catalogue kind (partial unique index).
- ``ops.committee_members`` (C2, adults' names): a staff member (``category = 'staff'``,
  ``membership_id`` composite FK to ``core.memberships``, no typed name, no phone) or a typed
  parent or external member (``name`` 2-120, optional ``phone_ciphertext`` under the school's
  DEK with ``key_version``, both or neither). ``role`` a role key of the catalogue,
  ``is_woman`` only where the kind has a women rule (checked by the service), ``from_on`` /
  ``left_on`` and ``status`` ``active`` | ``left``; the phone is erased when the member leaves.
- ``ops.committee_meetings`` (C2): ``held_on``, ``attendee_ids`` (member ids of the same
  committee, checked by the service; at most 100), optional ``minutes_ciphertext`` (typed
  minutes under the school's DEK, Aadhaar-masked before encryption) with ``key_version``,
  optional ``minutes_document_id`` (composite FK, ``ON DELETE SET NULL``), ``action_points``
  (jsonb array, at most 30), ``status`` ``recorded`` | ``removed`` (logged by mistake).

No student data: members are adults; minutes are typed by staff. Two permissions:
``committees.read`` and ``committees.manage``. ``sos_app`` never DELETEs.

Expand-only (invariant 12). Downgrade drops the tables (lossy: the register) and removes the
permissions when no role holds them.

Revision ID: 0123_committees
Revises: 0122_ptm_pack
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0123_committees"
down_revision = "0122_ptm_pack"
branch_labels = None
depends_on = None

# Children before parents (the offboarding purge deletes in this order).
TENANT_TABLES = (
    "ops.committee_meetings",
    "ops.committee_members",
    "ops.committees",
)

UPGRADE_SQL = r"""
CREATE TABLE ops.committees (
  id                       uuid PRIMARY KEY,
  tenant_id                uuid NOT NULL,
  kind                     text NOT NULL,
  name                     text,
  term_start               date NOT NULL,
  term_end                 date,
  status                   text NOT NULL DEFAULT 'active',
  dissolved_by             uuid,
  dissolved_at             timestamptz,
  list_document_id         uuid,
  term_reminded_lead       int,
  term_reminded_on         date,
  meeting_reminded_lead    int,
  meeting_reminded_on      date,
  created_by               uuid NOT NULL,
  created_at               timestamptz NOT NULL DEFAULT now(),
  updated_at               timestamptz NOT NULL DEFAULT now(),
  version                  int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT committees_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT committees_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT committees_list_document_fk FOREIGN KEY (tenant_id, list_document_id)
    REFERENCES kb.documents (tenant_id, id) ON DELETE SET NULL (list_document_id),
  CONSTRAINT committees_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT committees_dissolved_by_fk FOREIGN KEY (dissolved_by) REFERENCES core.users (id),
  CONSTRAINT committees_kind_format CHECK (kind ~ '^[a-z][a-z0-9_]{1,62}$'),
  CONSTRAINT committees_name CHECK (
    (kind <> 'other' OR name IS NOT NULL)
    AND (name IS NULL OR char_length(name) BETWEEN 3 AND 120)),
  CONSTRAINT committees_term CHECK (term_end IS NULL OR term_end >= term_start),
  CONSTRAINT committees_status CHECK (status IN ('active','dissolved')),
  CONSTRAINT committees_dissolved
    CHECK ((status = 'dissolved') = (dissolved_at IS NOT NULL AND dissolved_by IS NOT NULL)),
  CONSTRAINT committees_term_reminded
    CHECK ((term_reminded_lead IS NULL) = (term_reminded_on IS NULL)
      AND (term_reminded_lead IS NULL OR term_reminded_lead BETWEEN -1 AND 365)),
  CONSTRAINT committees_meeting_reminded
    CHECK ((meeting_reminded_lead IS NULL) = (meeting_reminded_on IS NULL)
      AND (meeting_reminded_lead IS NULL OR meeting_reminded_lead BETWEEN -1 AND 365))
);
CREATE UNIQUE INDEX committees_one_active
  ON ops.committees (tenant_id, kind) WHERE status = 'active' AND kind <> 'other';
CREATE TRIGGER committees_set_updated_at BEFORE UPDATE ON ops.committees
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE ops.committee_members (
  id                       uuid PRIMARY KEY,
  tenant_id                uuid NOT NULL,
  committee_id             uuid NOT NULL,
  category                 text NOT NULL,
  membership_id            uuid,
  name                     text,
  role                     text NOT NULL,
  is_woman                 boolean,
  phone_ciphertext         bytea,
  key_version              int,
  from_on                  date NOT NULL,
  left_on                  date,
  status                   text NOT NULL DEFAULT 'active',
  created_by               uuid NOT NULL,
  created_at               timestamptz NOT NULL DEFAULT now(),
  updated_at               timestamptz NOT NULL DEFAULT now(),
  version                  int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT committee_members_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT committee_members_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT committee_members_committee_fk FOREIGN KEY (tenant_id, committee_id)
    REFERENCES ops.committees (tenant_id, id),
  CONSTRAINT committee_members_membership_fk FOREIGN KEY (tenant_id, membership_id)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT committee_members_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT committee_members_category CHECK (category IN ('staff','parent','external')),
  CONSTRAINT committee_members_who CHECK (
    (category = 'staff') = (membership_id IS NOT NULL)
    AND (category = 'staff') = (name IS NULL)
    AND (name IS NULL OR char_length(name) BETWEEN 2 AND 120)),
  CONSTRAINT committee_members_phone CHECK (
    (phone_ciphertext IS NULL) = (key_version IS NULL)
    AND (phone_ciphertext IS NULL OR category <> 'staff')),
  CONSTRAINT committee_members_role_format CHECK (role ~ '^[a-z][a-z0-9_]{1,62}$'),
  CONSTRAINT committee_members_dates CHECK (left_on IS NULL OR left_on >= from_on),
  CONSTRAINT committee_members_status CHECK (status IN ('active','left')),
  CONSTRAINT committee_members_left CHECK (
    (status = 'left') = (left_on IS NOT NULL)
    AND (status = 'active' OR phone_ciphertext IS NULL))
);
CREATE INDEX committee_members_committee_idx
  ON ops.committee_members (tenant_id, committee_id, status);
CREATE UNIQUE INDEX committee_members_one_seat
  ON ops.committee_members (tenant_id, committee_id, membership_id)
  WHERE status = 'active' AND membership_id IS NOT NULL;
CREATE INDEX committee_members_membership_idx
  ON ops.committee_members (tenant_id, membership_id) WHERE membership_id IS NOT NULL;
CREATE TRIGGER committee_members_set_updated_at BEFORE UPDATE ON ops.committee_members
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE ops.committee_meetings (
  id                       uuid PRIMARY KEY,
  tenant_id                uuid NOT NULL,
  committee_id             uuid NOT NULL,
  held_on                  date NOT NULL,
  attendee_ids             uuid[] NOT NULL DEFAULT '{}',
  minutes_ciphertext       bytea,
  key_version              int,
  minutes_document_id      uuid,
  action_points            jsonb NOT NULL DEFAULT '[]'::jsonb,
  status                   text NOT NULL DEFAULT 'recorded',
  removed_by               uuid,
  removed_at               timestamptz,
  recorded_by              uuid NOT NULL,
  created_at               timestamptz NOT NULL DEFAULT now(),
  updated_at               timestamptz NOT NULL DEFAULT now(),
  version                  int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT committee_meetings_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT committee_meetings_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT committee_meetings_committee_fk FOREIGN KEY (tenant_id, committee_id)
    REFERENCES ops.committees (tenant_id, id),
  CONSTRAINT committee_meetings_document_fk FOREIGN KEY (tenant_id, minutes_document_id)
    REFERENCES kb.documents (tenant_id, id) ON DELETE SET NULL (minutes_document_id),
  CONSTRAINT committee_meetings_recorded_by_fk FOREIGN KEY (recorded_by)
    REFERENCES core.users (id),
  CONSTRAINT committee_meetings_removed_by_fk FOREIGN KEY (removed_by) REFERENCES core.users (id),
  CONSTRAINT committee_meetings_attendees CHECK (cardinality(attendee_ids) <= 100),
  CONSTRAINT committee_meetings_minutes CHECK ((minutes_ciphertext IS NULL) = (key_version IS NULL)),
  CONSTRAINT committee_meetings_actions CHECK (
    jsonb_typeof(action_points) = 'array' AND jsonb_array_length(action_points) <= 30),
  CONSTRAINT committee_meetings_status CHECK (status IN ('recorded','removed')),
  CONSTRAINT committee_meetings_removed
    CHECK ((status = 'removed') = (removed_at IS NOT NULL AND removed_by IS NOT NULL))
);
CREATE INDEX committee_meetings_committee_idx
  ON ops.committee_meetings (tenant_id, committee_id, held_on DESC) WHERE status = 'recorded';
CREATE TRIGGER committee_meetings_set_updated_at BEFORE UPDATE ON ops.committee_meetings
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();
"""

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ops.committees FROM sos_app;
GRANT UPDATE (name, term_start, term_end, status, dissolved_by, dissolved_at, list_document_id,
  term_reminded_lead, term_reminded_on, meeting_reminded_lead, meeting_reminded_on, updated_at,
  version) ON ops.committees TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ops.committee_members FROM sos_app;
GRANT UPDATE (name, role, is_woman, phone_ciphertext, key_version, from_on, left_on, status,
  updated_at, version) ON ops.committee_members TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ops.committee_meetings FROM sos_app;
GRANT UPDATE (held_on, attendee_ids, minutes_ciphertext, key_version, minutes_document_id,
  action_points, status, removed_by, removed_at, updated_at, version)
  ON ops.committee_meetings TO sos_app;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "committees.read",
        "description": "See the school's committees (safety, child protection, POSH, SMC, PTA, "
        "anti-bullying, grievance): members, terms, meeting dates, composition hints and "
        "typed minutes of committees that are not confidential",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "committees.manage",
        "description": "Set up the school's committees, add and remove members (with their "
        "phone numbers), record meetings, minutes and action points",
        "sensitivity": "sensitive",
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
    # Lossy: the committees register cannot exist below this revision.
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        savepoint = bind.begin_nested()
        try:
            bind.execute(sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]})
            savepoint.commit()
        except sa.exc.IntegrityError:
            savepoint.rollback()
    for table in TENANT_TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table}")
