"""Work that runs once per family or once per school, on the large school (NFR-PERF-036..038).

A notice to 2,500 families is 2,500 sends, and each is checked again just before it goes out
(FR-MSG-120..125); ``python -m app.release check`` asks every school of the platform. Both are
measured per item: the statements one message or one school costs (counted like the hot screens,
test_query_budgets.py), and the plans of one message's statements, where a read of the school's
whole history per message would turn a minute into an hour. Synthetic data only.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import sys
import uuid
from collections import Counter
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app import release
from app.academics import service as academics
from app.academics.schemas import ExamCreate
from app.circulars import service as circulars
from app.circulars.schemas import NoticeWithdrawIn
from app.core.config import DeploymentMode, Environment, KeyWrapperKind, Settings
from app.core.db import tenant_session
from app.knowledge import backfill
from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends

pytestmark = [pytest.mark.db, pytest.mark.perf, pytest.mark.timeout(900)]

QB = sys.modules["sos_test_perf_query_budget"]
L = sys.modules["sos_test_perf_large_school"]
S, W = L.S, L.W

# Statements of one message (claim, re-check, deliver), a few above the measurement of 2026-12-02.
NOTICE_STATEMENTS = 38
REMINDER_STATEMENTS = 66
# A send to 2,500 families, as a whole (NFR-PERF-038): asking who gets it, and queueing it. One
# statement more per 500 messages and per 500 audit events, never one per family.
PREVIEW_STATEMENTS = 55
CONFIRM_STATEMENTS = 80
# Statements while the school's audit chain is locked: nobody else there can save meanwhile.
LOCKED_STATEMENTS = 20
WITHDRAW_STATEMENTS = 32
CHECKED_SCHOOL_STATEMENTS = 12
# A school whose documents must be indexed again: pages of 200 documents and of 1,000 facts.
INDEXED_DOCUMENTS = 5_000
REINDEX_STATEMENTS = 200
# Rows one message's statement may read from a table of the school's history: the daily cap
# counts the messages of the last days (one notice to every family here), never all of them.
RECENT_ROWS = 3_000
HISTORY = frozenset({"messages", "inbound_events", "optins", "guardians", "student_guardians"})


@pytest.fixture
def origin(large: Any, admin_engine: Engine) -> Iterator[None]:
    """The parent origin on; what a test leaves queued is not sent by the next one, and what it
    queued is last month's for the next one, so that each starts with an empty day."""
    STATE.sent.clear()
    with S.public_origin():
        yield
    STATE.sent.clear()
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE msg.messages SET "
                "status = CASE status WHEN 'queued' THEN 'skipped' ELSE status END, "
                "skip_reason = CASE status WHEN 'queued' THEN 'too_late' ELSE skip_reason END, "
                "queued_at = queued_at - interval '30 days', "
                "sent_at = sent_at - interval '30 days' "
                "WHERE tenant_id = :t AND queued_at > now() - interval '2 days'"
            ),
            {"t": large.tenant_id},
        )


def _send(large: Any, engine: Engine) -> tuple[Any, int]:
    """One sender run at 11:00 today: the statements it sent and how many messages went out."""
    with QB.counting(engine) as captured:
        totals = sends.send_due(large.tenant_id, now=S.at(11))
    assert set(totals) == {"sent"}, totals
    return captured, totals["sent"]


def _reads(plan: dict[str, Any]) -> Iterator[tuple[str, float]]:
    """(table, rows the node reads) of every history table in the plan."""
    if plan.get("Relation Name") in HISTORY:
        rows = float(plan["Actual Rows"]) + float(plan.get("Rows Removed by Filter", 0))
        yield plan["Relation Name"], rows * float(plan["Actual Loops"])
    for child in plan.get("Plans", []):
        yield from _reads(child)


def _whole_history_reads(large: Any, captured: Any) -> list[str]:
    """SELECTs of the run that read more than ``RECENT_ROWS`` rows of a history table."""
    problems: list[str] = []
    distinct = {" ".join(sql.split()): (sql, params) for sql, params in captured.statements}
    with tenant_session(large.tenant_id, large.people["owner"].user_id) as db:
        conn = db.connection()
        for short, (sql, params) in distinct.items():
            if not short.startswith("SELECT") or any(
                x in short for x in (" FOR ", "set_config", "advisory")
            ):
                continue
            doc: Any = conn.exec_driver_sql(
                "EXPLAIN (ANALYZE, FORMAT JSON, TIMING OFF) " + sql, params
            ).scalar_one()
            doc = doc if isinstance(doc, list) else json.loads(doc)
            problems += [
                f"{rows:.0f} rows of {table} <- {short[:300]}"
                for table, rows in _reads(doc[0]["Plan"])
                if rows > RECENT_ROWS
            ]
    return problems


def _few(asked: Any, queued: Any) -> None:
    """NFR-PERF-038: the statements of a send to every family, and the audit chain locked last."""
    assert asked.total <= PREVIEW_STATEMENTS, asked.total
    assert queued.total <= CONFIRM_STATEMENTS, queued.total
    texts = [" ".join(sql.split()) for sql, _ in queued.statements]
    locked = next(i for i, t in enumerate(texts) if "audit.chain_heads" in t and "FOR UPDATE" in t)
    assert not [t for t in texts[locked:] if t.startswith("INSERT INTO msg.messages")]
    assert len(texts) - locked <= LOCKED_STATEMENTS, texts[locked:]


def _send_to_all(large: Any, api: Any, engine: Engine, path: str, body: dict[str, Any]) -> None:
    principal = large.people["principal"]
    with QB.counting(engine) as asked:
        preview = api.call(principal, "POST", f"{path}/preview", json=body)
    assert preview.status_code == 200, preview.text
    with QB.counting(engine) as queued:
        confirmed = api.call(
            principal,
            "POST",
            path,
            json={**body, "preview_token": preview.json()["preview_token"]},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )
    assert confirmed.status_code == 202, confirmed.text
    assert confirmed.json()["queued"] == preview.json()["recipients"] == len(large.guardians)
    _few(asked, queued)


def test_NFR_PERF_038_a_closure_for_the_whole_school_is_queued_at_once(
    large: Any, api: Any, app_engine: Engine, origin: None
) -> None:
    tomorrow = (S.today() + dt.timedelta(days=1)).isoformat()
    body = {"whole_school": True, "closed_from": tomorrow, "reason": "weather"}
    _send_to_all(large, api, app_engine, "/api/v1/messaging/closures", body)


def test_NFR_PERF_038_a_fee_wave_before_an_exam_is_queued_at_once(
    large: Any, api: Any, app_engine: Engine, origin: None
) -> None:
    ctx = S.ctx(large, "principal")
    with tenant_session(large.tenant_id, ctx.user_id) as db:
        held_on = S.today() + dt.timedelta(days=20)
        exam = academics.create_exam(
            db, ctx, ExamCreate(name=f"Synthetic exam {uuid.uuid4().hex[:6]}", held_on=held_on)
        )
    path = "/api/v1/fees/before-exams/reminders"
    _send_to_all(large, api, app_engine, path, {"exam": f"exam:{exam.id}"})


def test_NFR_PERF_038_withdrawing_a_notice_stops_every_familys_link_at_once(
    large: Any, app_engine: Engine, admin_engine: Engine, origin: None
) -> None:
    ctx, notice = S.ctx(large, "principal"), S.notice(large)
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.public_handles (id, tenant_id, kind, key_hash, target_type, "
                "target_id, guardian_id, expires_at) SELECT gen_random_uuid(), :t, "
                "'parent_notice', sha256(convert_to(gen_random_uuid()::text, 'UTF8')), "
                "'parent_notice', :n, g, now() + interval '20 days' "
                "FROM unnest(CAST(:g AS uuid[])) g"
            ),
            {"t": large.tenant_id, "n": notice, "g": large.guardians},
        )
    with tenant_session(large.tenant_id, ctx.user_id) as db:
        version = circulars.get_notice(db, ctx, notice).version
    with QB.counting(app_engine) as captured, tenant_session(large.tenant_id, ctx.user_id) as db:
        reason = NoticeWithdrawIn(reason="Synthetic: the date in it is wrong")
        circulars.withdraw_notice(db, ctx, notice, reason, version)
    assert captured.total <= WITHDRAW_STATEMENTS, captured.total
    with admin_engine.connect() as c:
        left, audited = c.execute(
            text(
                "SELECT (SELECT count(*) FROM core.public_handles WHERE target_id = :n "
                "AND revoked_at IS NULL), (SELECT count(*) FROM audit.events e "
                "JOIN core.public_handles h ON h.id = e.resource_id "
                "WHERE h.target_id = :n AND e.action = 'public.link.revoked')"
            ),
            {"n": notice},
        ).one()
    assert (left, audited) == (0, len(large.guardians))


def test_NFR_PERF_036_a_notice_to_every_family_costs_the_same_per_message(
    large: Any, api: Any, app_engine: Engine, origin: None
) -> None:
    notice = S.notice(large)
    sender = large.people["office_admin"]
    sections = [str(i) for (label, _, _), i in large.sections.items() if label == L.YEARS[-1][0]]
    path = f"/api/v1/notices/{notice}/broadcasts"
    with QB.counting(app_engine) as asked:
        preview = api.call(sender, "POST", f"{path}/preview", json={"section_ids": sections})
    assert preview.status_code == 200, preview.text
    assert preview.json()["recipients"] == len(large.guardians)
    with QB.counting(app_engine) as queued:
        confirmed = api.call(
            sender,
            "POST",
            path,
            json={"section_ids": sections, "preview_token": preview.json()["preview_token"]},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )
    assert confirmed.status_code == 202, confirmed.text

    _few(asked, queued)
    # The same cost with nobody reached yet and with hundreds already sent today.
    first, sent = _send(large, app_engine)
    again, sent_again = _send(large, app_engine)
    assert sent == sent_again == 300  # config.yaml sending.batch_per_run
    for captured in (first, again):
        per_message = captured.total / sent
        assert per_message <= NOTICE_STATEMENTS, (
            per_message,
            Counter(" ".join(s.split())[:120] for s, _ in captured.statements).most_common(30),
        )
    assert not (problems := _whole_history_reads(large, again)), "\n".join(problems)


def test_NFR_PERF_036_a_fee_reminder_is_checked_against_todays_dues_at_a_fixed_cost(
    large: Any, api: Any, app_engine: Engine, origin: None
) -> None:
    principal = large.people["principal"]
    chosen = {"account_ids": [str(a) for a in large.accounts]}
    preview = api.call(principal, "POST", "/api/v1/fees/reminders/preview", json=chosen)
    assert preview.status_code == 200, preview.text
    confirmed = api.call(
        principal,
        "POST",
        "/api/v1/fees/reminders",
        json={**chosen, "preview_token": preview.json()["preview_token"]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert confirmed.status_code == 202, confirmed.text
    captured, sent = _send(large, app_engine)
    assert sent == preview.json()["recipients"] > 20
    assert captured.total / sent <= REMINDER_STATEMENTS
    assert not (problems := _whole_history_reads(large, captured)), "\n".join(problems)


def test_NFR_PERF_037_a_release_check_asks_each_school_a_few_questions(
    large: Any, test_database: Any, app_engine: Engine
) -> None:
    """FR-REL-001: adding schools adds the same few statements each."""
    settings = Settings(
        env=Environment.CI,
        deployment_mode=DeploymentMode.SHARED,
        key_wrapper=KeyWrapperKind.LOCAL_DEV,
        local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
        migrator_database_url=SecretStr(test_database.migrator_url),
    )

    def check() -> int:
        out = io.StringIO()
        with QB.counting(app_engine) as captured:
            code = release.run(apply=False, settings=settings, out=out)
        assert code in (release.EXIT_OK, release.EXIT_TO_DO), out.getvalue()
        return int(captured.total)

    before = check()
    added = 10
    for _ in range(added):
        W.provision_school()
    assert (check() - before) / added <= CHECKED_SCHOOL_STATEMENTS


def _indexed_school(admin: Engine) -> uuid.UUID:
    """A school with 5,000 indexed documents; one in 250 was made restricted since."""
    school: uuid.UUID = W.provision_school()
    owner = W.add_member(admin, school, ["owner"])
    ids = {"t": school, "u": owner.user_id, "n": INDEXED_DOCUMENTS}
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO kb.documents (id, tenant_id, purpose, doc_type, title, sensitivity, "
                "created_by) SELECT gen_random_uuid(), :t, 'circular', 'circular', "
                "'Synthetic notice ' || n, CASE WHEN mod(n, 250) = 0 THEN 'C3' ELSE 'C1' END, :u "
                "FROM generate_series(1, :n) n"
            ),
            ids,
        )
        c.execute(
            text(
                "INSERT INTO kb.document_versions (id, tenant_id, document_id, version_no, "
                "object_key, sha256, mime_type, size_bytes, status, created_by) "
                "SELECT gen_random_uuid(), tenant_id, id, 1, "
                "'t/' || tenant_id || '/docs/' || id || '/v1/original.pdf', "
                "decode(md5(id::text) || md5(id::text), 'hex'), 'application/pdf', 10, 'ready', :u "
                "FROM kb.documents WHERE tenant_id = :t"
            ),
            ids,
        )
        c.execute(
            text(
                "UPDATE kb.documents d SET current_version_id = v.id FROM kb.document_versions v "
                "WHERE v.tenant_id = d.tenant_id AND v.document_id = d.id AND d.tenant_id = :t"
            ),
            ids,
        )
        c.execute(
            text(
                "INSERT INTO kb.document_chunks (id, tenant_id, document_id, version_id, "
                "chunk_no, content, token_count, embedding, embedding_model, doc_type, "
                "sensitivity, is_latest) SELECT gen_random_uuid(), tenant_id, document_id, id, 0, "
                "'Synthetic passage', 2, CAST(('[' || repeat('0.1,', 1023) || "
                "(abs(hashtext(id::text)) % 1000 + 1) || ']') AS halfvec(1024)), 'fake', "
                "'circular', 'C1', true FROM kb.document_versions WHERE tenant_id = :t"
            ),
            ids,
        )
    return school


def test_NFR_PERF_039_a_school_to_index_again_is_read_in_pages(
    large: Any, admin_engine: Engine, app_engine: Engine
) -> None:
    """Every document used to be read on its own: 5,000 documents were 25,000 statements in the
    transaction of one school, while the release waits."""
    school = _indexed_school(admin_engine)
    with QB.counting(app_engine) as captured:
        found = backfill.reindex_school(school, apply=False)
    restricted = INDEXED_DOCUMENTS // 250
    assert (found.in_line, found.documents) == (False, INDEXED_DOCUMENTS - restricted)
    assert found.pruned == restricted
    assert captured.total <= REINDEX_STATEMENTS, Counter(
        " ".join(s.split())[:120] for s, _ in captured.statements
    ).most_common(10)
