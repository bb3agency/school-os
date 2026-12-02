"""Queueing many messages at once (NFR-PERF-038, FR-MSG-126; lead decision D110): the promises of a
confirmed send hold for the batch path as they did one by one. Synthetic data only."""

from __future__ import annotations

import sys
import threading
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.audit.service import verify_chain
from app.core.db import tenant_session
from app.core.errors import Conflict
from app.messaging import repository as repo
from app.messaging import service as messaging
from app.messaging.sends import service as sends
from app.messaging.sends.schemas import BroadcastConfirmIn, BroadcastPreviewIn
from app.ops import service as ops

pytestmark = pytest.mark.db
S = sys.modules["sos_test_messaging_sends_support"]


def _item(source: uuid.UUID, guardian: uuid.UUID, key: str = "manual:1") -> messaging.MessageItem:
    return messaging.MessageItem(
        guardian, None, source, key, {"school_name": "Synthetic School", "date": "1 Dec 2026"}
    )


def _queue(school: Any, items: list[messaging.MessageItem]) -> list[uuid.UUID]:
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        return messaging.queue_messages(
            db,
            purpose="ptm_cancelled",
            source_type="ptm_event",
            items=items,
            created_by=school.people["owner"].user_id,
        )


def _audited(admin: Engine, school: Any, ids: list[uuid.UUID]) -> int:
    with admin.connect() as c:
        return int(
            c.execute(
                text(
                    "SELECT count(*) FROM audit.events WHERE tenant_id = :t "
                    "AND action = 'messaging.message.queued' AND resource_id = ANY(:i)"
                ),
                {"t": school.tenant_id, "i": ids},
            ).scalar_one()
        )


def test_NFR_PERF_038_a_batch_writes_what_one_by_one_wrote(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any, monkeypatch: Any
) -> None:
    """Each message once, whole batches and the rest, with its own audit event; asking again (a
    double click, a retry after a crash) adds only who is missing."""
    school = send_school
    monkeypatch.setattr(repo, "INSERT_BATCH", 2)
    guardians = [S.opted_guardian(api, school, "notices")[1] for _ in range(5)]
    source = uuid.uuid4()
    items = [_item(source, g) for g in guardians]
    first = _queue(school, [*items[:3], items[0]])
    assert len(set(first)) == 3
    rest = _queue(school, items)
    assert len(rest) == 2
    assert _queue(school, items) == []

    rows = {r["guardian_id"]: r for r in S.message_rows(admin_engine, source_id=source)}
    assert set(rows) == set(guardians)
    assert [rows[g]["id"] for g in guardians] == [*first, *rest]  # sent in the order asked for
    assert all(r["phone_bidx"] and r["phone_last4"] and r["vars_ciphertext"] for r in rows.values())
    assert _audited(admin_engine, school, [*first, *rest]) == 5
    with tenant_session(school.tenant_id) as db:
        assert verify_chain(db, school.tenant_id).ok
        message = repo.get_message(db, first[0])
        assert message is not None
        assert messaging.message_variable(db, message, "date") == "1 Dec 2026"


def _previewed(school: Any, ctx: Any) -> tuple[uuid.UUID, BroadcastConfirmIn]:
    notice_id = S.notice(school)
    sections = [school.ids["section_9a"]]
    with tenant_session(school.tenant_id, ctx.user_id) as db:
        preview = sends.preview_broadcast(
            db, ctx, notice_id, BroadcastPreviewIn(section_ids=sections)
        )
    assert preview.recipients >= 2
    return notice_id, BroadcastConfirmIn(preview_token=preview.preview_token, section_ids=sections)


def test_FR_MSG_126_a_confirmation_that_dies_leaves_nothing_and_can_be_repeated(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any, monkeypatch: Any
) -> None:
    """All or nothing: nobody is told twice and nobody is missed after a crash at the very end."""
    school, ctx = send_school, S.ctx(send_school, "office_admin")
    for _ in range(2):
        S.opted_guardian(api, school, "notices")
    notice_id, confirm = _previewed(school, ctx)

    def crash(*_: Any, **__: Any) -> None:
        raise RuntimeError("the process died")

    with monkeypatch.context() as patch:
        patch.setattr(ops, "enqueue_event", crash)
        with (
            pytest.raises(RuntimeError, match="died"),
            tenant_session(school.tenant_id, ctx.user_id) as db,
        ):
            sends.confirm_broadcast(db, ctx, notice_id, confirm)
    assert S.message_rows(admin_engine, source_id=notice_id) == []

    with tenant_session(school.tenant_id, ctx.user_id) as db:
        done = sends.confirm_broadcast(db, ctx, notice_id, confirm)
    rows = S.message_rows(admin_engine, source_id=notice_id)
    assert len(rows) == len({r["guardian_id"] for r in rows}) == done.queued == done.recipients
    assert _audited(admin_engine, school, [r["id"] for r in rows]) == len(rows)


def test_FR_MSG_126_two_confirmations_at_once_send_once(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school, ctx = send_school, S.ctx(send_school, "office_admin")
    for _ in range(2):
        S.opted_guardian(api, school, "notices")
    notice_id, confirm = _previewed(school, ctx)
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def run() -> None:
        barrier.wait()
        try:
            with tenant_session(school.tenant_id, ctx.user_id) as db:
                sends.confirm_broadcast(db, ctx, notice_id, confirm)
            outcomes.append("sent")
        except Conflict as exc:
            outcomes.append(exc.code)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert sorted(outcomes) == ["preview_invalid", "sent"]
    rows = S.message_rows(admin_engine, source_id=notice_id)
    assert len(rows) == len({r["guardian_id"] for r in rows}) >= 2


def test_FR_MSG_127_a_parent_whose_number_was_removed_does_not_stop_the_send(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    """Left out and counted (``no_mobile_number``); the audit event names the count ``no_number``
    because the audit log refuses the word. The whole confirmation failed before."""
    school, ctx = send_school, S.ctx(send_school, "office_admin")
    good = S.opted_guardian(api, school, "notices")[1]
    removed = S.opted_guardian(api, school, "notices")[1]
    fees_only = S.opted_guardian(api, school, "fees")[1]
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE sis.guardians SET phone_ciphertext = NULL, phone_blind_index = NULL "
                "WHERE id = :g"
            ),
            {"g": removed},
        )
    with tenant_session(school.tenant_id) as db:
        optins = sends.guardian_optins(db, [good, removed, fees_only], "notices")
        assert optins.reason(good, has_phone=True) is None
        assert optins.reason(removed, has_phone=False) == "no_mobile_number"
        assert optins.reason(removed, has_phone=True) == "optin_for_other_number"
        assert optins.reason(fees_only, has_phone=True) == "no_optin"
    notice_id, confirm = _previewed(school, ctx)
    with tenant_session(school.tenant_id, ctx.user_id) as db:
        done = sends.confirm_broadcast(db, ctx, notice_id, confirm)
    assert done.skipped["no_mobile_number"] >= 1
    told = {r["guardian_id"] for r in S.message_rows(admin_engine, source_id=notice_id)}
    assert good in told
    assert removed not in told
    with admin_engine.connect() as c:
        summary: dict[str, Any] = c.execute(
            text(
                "SELECT summary FROM audit.events WHERE tenant_id = :t "
                "AND action = 'messaging.broadcast.sent' AND resource_id = :n"
            ),
            {"t": school.tenant_id, "n": notice_id},
        ).scalar_one()
    assert summary["skipped"]["no_number"] == done.skipped["no_mobile_number"]
