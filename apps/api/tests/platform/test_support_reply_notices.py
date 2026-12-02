"""A SchoolOS answer to a support ticket reaches the school's bell (FR-WALK-006): pulled by the
school side from the control plane, never written by it (ADR-0020). Synthetic data only."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.notifications import support_sync
from app.platform import service as control_plane
from app.platform import support
from app.platform.schemas import TicketCreateSchool

from .conftest import Api, MakeOperator, Operator
from .test_school_ai_bundle import _add_member, _live_school

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def shared_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(support_sync, "control_plane_here", lambda settings=None: True)


def _user(admin: Engine, subject: str) -> uuid.UUID:
    with admin.connect() as c:
        found: Any = c.execute(
            text("SELECT id FROM core.users WHERE idp_subject = :s"), {"s": subject}
        ).scalar_one()
    return uuid.UUID(str(found))


def _open(tid: uuid.UUID, user: uuid.UUID) -> Any:
    return support.open_ticket_from_tenant(
        tid,
        user,
        TicketCreateSchool(
            category="import", priority="p3", subject="Import stuck", body="It does not finish."
        ),
    )


def _notices(admin: Engine, tid: uuid.UUID) -> list[tuple[str, dict[str, Any]]]:
    """(IdP subject of the reader, params) of every ticket notice of the school."""
    with admin.connect() as c:
        rows = c.execute(
            text(
                "SELECT u.idp_subject, n.params, n.resource_type, n.resource_id "
                "FROM ops.notifications n "
                "JOIN core.memberships m ON m.id = n.recipient_membership_id "
                "JOIN core.users u ON u.id = m.user_id "
                "WHERE n.tenant_id = :t AND n.template_key = :k"
            ),
            {"t": tid, "k": support_sync.TEMPLATE},
        ).all()
    return [(r[0], {**r[1], "opens": (r[2], str(r[3]))}) for r in rows]


def test_FR_WALK_006_an_answer_reaches_the_opener_and_the_managers_once(
    api: Api,
    owner: Operator,
    make_operator: MakeOperator,
    make_plan: Callable[..., uuid.UUID],
    admin_engine: Engine,
) -> None:
    agent = make_operator("support_agent")
    tid, _, school_owner = _live_school(api, owner, make_plan(), admin_engine)
    other, _, other_owner = _live_school(api, owner, make_plan(), admin_engine)
    teacher = _add_member(admin_engine, tid, "class_teacher")
    _add_member(admin_engine, tid, "class_teacher")  # reads only their own tickets
    ticket = _open(tid, _user(admin_engine, teacher))
    _open(other, _user(admin_engine, other_owner))

    def say(body: str, *, internal: bool) -> None:
        res = api.call(
            "POST",
            f"/support/tickets/{ticket.id}/messages",
            agent,
            json={"body": body, "internal_note": internal},
        )
        assert res.status_code in (200, 201), res.text

    say("Check the worker first", internal=True)
    support_sync.sweep_all()
    assert _notices(admin_engine, tid) == []  # an internal note is not an answer

    say("Please upload the file again", internal=False)
    assert support_sync.sweep_all()["failed"] == 0
    support_sync.sweep_all()
    opens = ("support_ticket", str(ticket.id))
    number = int(ticket.number.removeprefix("T-"))
    assert sorted(_notices(admin_engine, tid), key=lambda n: n[0]) == sorted(
        [(s, {"ticket": number, "opens": opens}) for s in (school_owner, teacher)],
        key=lambda n: n[0],
    )
    assert _notices(admin_engine, other) == []

    say("It works now", internal=False)
    support_sync.sweep_all()
    assert len(_notices(admin_engine, tid)) == 4  # the next answer is a notice of its own


def test_FR_WALK_006_someone_who_lost_access_is_not_told(
    api: Api,
    owner: Operator,
    make_operator: MakeOperator,
    make_plan: Callable[..., uuid.UUID],
    admin_engine: Engine,
) -> None:
    agent = make_operator("support_agent")
    tid, _, school_owner = _live_school(api, owner, make_plan(), admin_engine)
    clerk = _add_member(admin_engine, tid, "class_teacher")
    user = _user(admin_engine, clerk)
    ticket = _open(tid, user)
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE core.memberships SET status = 'suspended' WHERE user_id = :u"),
            {"u": user},
        )
    api.call("POST", f"/support/tickets/{ticket.id}/messages", agent, json={"body": "Done"})
    support_sync.sweep_all()
    assert [s for s, _ in _notices(admin_engine, tid)] == [school_owner]


def test_FR_WALK_006_a_dedicated_host_reads_no_control_plane(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(support_sync, "control_plane_here", lambda settings=None: False)
    monkeypatch.setattr(control_plane, "ticket_replies_since", lambda since: pytest.fail("read"))
    assert support_sync.sweep_all() == {"tenants": 0, "sent": 0, "failed": 0}
