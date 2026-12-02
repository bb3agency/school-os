"""Wave P1 findings (lead decision D108).

- ``msg.messages``: ``sos_app`` may also correct ``phone_bidx``, ``phone_key_version`` and
  ``phone_last4`` (FR-MSG-125), so the delivery log names the number a message was really sent
  to when the guardian's mobile changed while it waited. Still a blind index and four digits,
  never the number. RLS unchanged.
- Indexes on the evidence document of ``sis.attribute_values`` and ``sis.change_requests``
  (NFR-PERF-035). Opening a restricted file looks up the students it is linked to (FR-IAM-038)
  and deleting a document makes the foreign keys look for rows that still name it; both read
  every value of the school (``tests/perf/test_evidence_lookup_plans.py``). Plain
  ``CREATE INDEX`` in the transaction, as docs/05 says while tables are pilot-sized (D95).

Expand only (invariant 12): no column, constraint or row changes. The previous release works
unchanged.

Revision ID: 0143_p1_findings
Revises: 0142_f16_edge
Create Date: 2026-12-02
"""

from __future__ import annotations

from alembic import op

revision = "0143_p1_findings"
down_revision = "0142_f16_edge"
branch_labels = None
depends_on = None


INDEXES = (
    "CREATE INDEX IF NOT EXISTS av_evidence ON sis.attribute_values "
    "(tenant_id, evidence_document_id) WHERE evidence_document_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS change_requests_evidence_idx ON sis.change_requests "
    "(tenant_id, evidence_document_id)",
)


def upgrade() -> None:
    for statement in INDEXES:
        op.execute(statement)
    op.execute(
        "GRANT UPDATE (phone_bidx, phone_key_version, phone_last4) ON msg.messages TO sos_app"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS sis.change_requests_evidence_idx")
    op.execute("DROP INDEX IF EXISTS sis.av_evidence")
    op.execute(
        "REVOKE UPDATE (phone_bidx, phone_key_version, phone_last4) ON msg.messages FROM sos_app"
    )
