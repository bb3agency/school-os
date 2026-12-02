"""Finding and deleting a document on the large school (NFR-PERF-035; FR-IAM-038, FR-DOC-007).

Opening a restricted file asks which students it is linked to (``documents.repository.
student_links``), and deleting one makes PostgreSQL look for rows that still point at it (the
foreign keys). ``sis.attribute_values`` is the largest table of a school, so both must reach it
through the document's own index, never by reading every value the school has.

The large school keeps few attribute values, so this module adds what a school of 2,500 students
holds after a year (40 values each, 1 in 20 backed by a document, and 2,000 change requests) in a
transaction that is rolled back. The plans are checked, not the time. Synthetic data only.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.orm import Session

from app.documents import repository as documents

pytestmark = [pytest.mark.db, pytest.mark.perf, pytest.mark.timeout(900)]

TABLES = ("attribute_values", "change_requests")

_FILL = """
SET LOCAL session_replication_role = replica;
INSERT INTO sis.attribute_values (id, tenant_id, student_id, attribute_key, source, value_text,
  evidence_document_id, recorded_by)
SELECT gen_random_uuid(), s.tenant_id, s.id, 'synthetic_' || n, 'manual_entry', 'Synthetic ' || n,
  CASE WHEN mod(n, 20) = 0 THEN (SELECT d.id FROM kb.documents d WHERE d.tenant_id = s.tenant_id
    ORDER BY d.id OFFSET (hashtext(s.id::text) & 255) LIMIT 1) END, gen_random_uuid()
FROM sis.students s CROSS JOIN generate_series(1, 40) n WHERE s.tenant_id = '{tenant}';
INSERT INTO sis.change_requests (id, tenant_id, student_id, attribute_key, new_value_text, reason,
  evidence_document_id, status, requested_by, requested_at, decided_at, expires_at)
SELECT gen_random_uuid(), s.tenant_id, s.id, 'synthetic_1', 'Synthetic', 'Synthetic reason text',
  (SELECT d.id FROM kb.documents d WHERE d.tenant_id = s.tenant_id
    ORDER BY d.id OFFSET (hashtext(s.id::text) & 255) LIMIT 1),
  'cancelled', gen_random_uuid(), now(), now(), now() + interval '30 days'
FROM sis.students s WHERE s.tenant_id = '{tenant}' LIMIT 2000;
ANALYZE sis.attribute_values;
ANALYZE sis.change_requests;
"""


@pytest.fixture(scope="module")
def dense(large: Any, admin_engine: Engine) -> Iterator[Connection]:
    with admin_engine.connect() as conn:
        tx = conn.begin()
        conn.exec_driver_sql(_FILL.format(tenant=large.tenant_id))
        yield conn
        tx.rollback()


def _nodes(plan: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield plan
    for child in plan.get("Plans", []):
        yield from _nodes(child)


def _reads_by_document(doc: Any, table: str) -> bool:
    """Every read of ``table`` goes through an index on its evidence document."""
    reads = [n for n in _nodes(doc[0]["Plan"]) if n.get("Relation Name") == table]
    assert reads, f"the plan does not read {table}"
    return all(
        any("evidence_document_id" in str(x.get("Index Cond", "")) for x in _nodes(n))
        for n in reads
    )


def test_NFR_PERF_035_the_filled_school_is_realistic(dense: Connection, large: Any) -> None:
    rows: int = dense.execute(
        text("SELECT count(*) FROM sis.attribute_values WHERE tenant_id = :t"),
        {"t": large.tenant_id},
    ).scalar_one()
    assert rows >= 100_000


@pytest.mark.parametrize("table", TABLES)
def test_NFR_PERF_035_deleting_a_document_checks_its_links_by_the_document(
    dense: Connection, large: Any, table: str
) -> None:
    """The statement the foreign key's trigger runs for each deleted document."""
    plan: Any = dense.execute(
        text(
            f"EXPLAIN (FORMAT JSON) SELECT 1 FROM ONLY sis.{table} x "
            "WHERE tenant_id = :t AND evidence_document_id = :d FOR KEY SHARE OF x"
        ),
        {"t": large.tenant_id, "d": uuid.uuid4()},
    ).scalar_one()
    assert _reads_by_document(plan, table), json.dumps(plan)


def test_NFR_PERF_035_the_students_of_a_document_are_found_by_the_document(
    dense: Connection, large: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``student_links`` (opening a restricted file), with the school filter that RLS adds."""
    sent: list[Any] = []

    class _Catch(Session):
        def execute(self, statement: Any, *args: Any, **kw: Any) -> Any:
            sent.append(statement)
            return []

    documents.student_links(_Catch(), [uuid.uuid4()], reader=[uuid.uuid4()])
    sql = str(sent[0].compile(dense.engine, compile_kwargs={"literal_binds": True}))
    for table in TABLES:
        sql = sql.replace(
            f"FROM sis.{table} \nWHERE ",
            f"FROM sis.{table} \nWHERE sis.{table}.tenant_id = '{large.tenant_id}' AND ",
        )
        assert f"sis.{table}.tenant_id = " in sql
    plan: Any = dense.exec_driver_sql(
        "EXPLAIN (FORMAT JSON) " + sql.replace("%", "%%")
    ).scalar_one()
    for table in TABLES:
        assert _reads_by_document(plan, table), json.dumps(plan)
