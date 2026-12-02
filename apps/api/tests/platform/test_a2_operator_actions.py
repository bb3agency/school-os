"""Wave A2 findings on the control plane (lead decision D107; docs/03 §3.90, FR-PLT-140..145).

Stale operator actions, decommissioned deployments, two-person requests that blocked each other,
half-up rupees, tickets that close by themselves and the P1 alert. Synthetic data only.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import uuid
from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core import logging as core_logging
from app.core.config import get_settings
from app.core.db import platform_session
from app.platform import support, usage
from app.platform.common import support_cfg
from app.platform.permissions import catalog
from app.platform.schemas import HbUsage
from app.platform.tasks import beat_schedule

from .conftest import (
    Api,
    MakeOperator,
    Operator,
    billing_account_payload,
    letters,
    provision_payload,
)

pytestmark = pytest.mark.db

TTL = dt.timedelta(hours=catalog().two_person_request_ttl_hours)
SUBJECT = "Synthetic ticket subject nobody may log"


def _school(api: Api, op: Operator, plan_id: uuid.UUID) -> dict[str, Any]:
    body = provision_payload(plan_id, start_as="active")
    body["billing_account"] = billing_account_payload()
    res = api.call("POST", "/tenants", op, json=body)
    assert res.status_code == 201, res.text
    return dict(res.json())


def _deployment(mode: str = "shared", status: str = "healthy") -> tuple[uuid.UUID, uuid.UUID]:
    """A bare fleet row: (deployment id, tenant id)."""
    dep_id, tenant_id = uuid.uuid4(), uuid.uuid4()
    with platform_session() as s:
        s.execute(
            text(
                "INSERT INTO platform.deployments (id, tenant_id, tenant_code, school_name, mode, "
                "tenant_status, status, heartbeat_key_id, heartbeat_key_ciphertext) "
                "VALUES (:i, :t, :c, 'Synthetic A2 School', :m, 'active', :s, :k, :kc)"
            ),
            {
                "i": dep_id,
                "t": tenant_id,
                "c": f"t-{letters(12)}",
                "m": mode,
                "s": status,
                "k": "hb-1" if mode == "dedicated" else None,
                "kc": b"\x01" * 16 if mode == "dedicated" else None,
            },
        )
    return dep_id, tenant_id


def _events(action: str, resource_id: Any) -> list[dict[str, Any]]:
    with platform_session() as s:
        return [
            dict(r)
            for r in s.execute(
                text(
                    "SELECT summary, actor_id FROM platform.audit_events "
                    "WHERE action = :a AND resource_id = :r ORDER BY seq"
                ),
                {"a": action, "r": str(resource_id)},
            ).mappings()
        ]


def _missing(res: Any) -> None:
    assert (res.status_code, res.json()["code"]) == (400, "if_match_required"), res.text


def _stale(res: Any) -> None:
    assert (res.status_code, res.json()["code"]) == (412, "precondition_failed"), res.text


# --- FR-PLT-140: the actions that still overwrote a change made meanwhile ------------------------


def test_FR_PLT_140_change_plan_and_manual_draft_need_the_subscription_etag(
    api: Api, owner: Operator, make_operator: MakeOperator, make_plan: Callable[..., uuid.UUID]
) -> None:
    admin = make_operator("billing_admin")
    sub = _school(api, owner, make_plan())["subscription_id"]
    plans = [str(make_plan(base_price_inr="9000.00")), str(make_plan(base_price_inr="7000.00"))]
    got = api.call("GET", f"/subscriptions/{sub}", admin)
    tag = {"If-Match": got.headers["ETag"]}
    url = f"/subscriptions/{sub}/change-plan"
    _missing(api.call("POST", url, admin, json={"plan_id": plans[0]}))
    ok = api.call("POST", url, admin, json={"plan_id": plans[0]}, headers=tag)
    assert ok.status_code == 200, ok.text
    assert ok.headers["ETag"] == f'"{ok.json()["version"]}"'
    # A second operator who read the subscription before that cannot replace the chosen plan.
    _stale(api.call("POST", url, admin, json={"plan_id": plans[1]}, headers=tag))
    now_ = api.call("GET", f"/subscriptions/{sub}", admin).json()
    assert now_["pending_plan_id"] == plans[0]

    body = {"subscription_id": sub, "period_start": now_["current_period_end"]}
    _missing(api.call("POST", "/invoices", admin, json=body))
    _stale(api.call("POST", "/invoices", admin, json=body, headers=tag))
    made = api.call("POST", "/invoices", admin, json=body, headers={"If-Match": ok.headers["ETag"]})
    assert made.status_code == 201, made.text

    # Issuing uses a number for good: only the draft the operator read is issued or discarded.
    inv = f"/invoices/{made.json()['id']}"
    seen = {"If-Match": f'"{made.json()["version"]}"'}
    edited = api.call("PATCH", inv, admin, json={"notes": "Synthetic note"}, headers=seen)
    assert edited.status_code == 200, edited.text
    for method, path in (("POST", f"{inv}/issue"), ("DELETE", inv)):
        _missing(api.call(method, path, admin))
        _stale(api.call(method, path, admin, headers=seen))
    assert api.call("GET", inv, admin).json()["status"] == "draft"
    issued = api.call("POST", f"{inv}/issue", admin, headers={"If-Match": edited.headers["ETag"]})
    assert issued.status_code == 200, issued.text
    assert issued.headers["ETag"] == f'"{issued.json()["version"]}"'


def test_FR_PLT_140_a_flag_override_is_removed_only_as_it_was_read(
    api: Api, owner: Operator, make_operator: MakeOperator
) -> None:
    engineer = make_operator("platform_engineer")
    _, tid = _deployment()
    key = f"synthetic.flag_{uuid.uuid4().hex[:6]}"
    url = f"/flags/{key}/tenants/{tid}"
    first = api.call("PUT", url, engineer, json={"enabled": True})
    assert first.status_code == 200, first.text
    second = api.call(
        "PUT", url, engineer, json={"enabled": False}, headers={"If-Match": first.headers["ETag"]}
    )
    assert second.status_code == 200, second.text
    _missing(api.call("DELETE", url, engineer))
    _stale(api.call("DELETE", url, engineer, headers={"If-Match": first.headers["ETag"]}))
    rows = api.call("GET", "/flags", engineer).json()["data"]
    assert [r["enabled"] for r in rows if r["key"] == key] == [False]
    gone = api.call("DELETE", url, engineer, headers={"If-Match": second.headers["ETag"]})
    assert gone.status_code == 204, gone.text


# --- FR-PLT-141: fleet rows that no longer change ------------------------------------------------


def test_FR_PLT_141_a_decommissioned_deployment_cannot_be_edited(
    api: Api, make_operator: MakeOperator
) -> None:
    engineer = make_operator("platform_engineer")
    dep_id, _ = _deployment("dedicated", "decommissioned")
    got = api.call("GET", f"/deployments/{dep_id}", engineer)
    res = api.call(
        "PATCH",
        f"/deployments/{dep_id}",
        engineer,
        json={"target_version": "9.0.0"},
        headers={"If-Match": got.headers["ETag"]},
    )
    assert (res.status_code, res.json()["code"]) == (409, "deployment_decommissioned"), res.text
    assert api.call("GET", f"/deployments/{dep_id}", engineer).json() == got.json()


def test_FR_PLT_141_a_shared_school_has_no_hostname(api: Api, make_operator: MakeOperator) -> None:
    engineer = make_operator("platform_engineer")
    dep_id, _ = _deployment("shared")
    tag = {"If-Match": api.call("GET", f"/deployments/{dep_id}", engineer).headers["ETag"]}
    for body in (
        {"hostname": "school.example.test"},
        {"custom_domain": "school.example.test"},
        {"host_ref": "i-0123456789abcdef0"},
    ):
        res = api.call("PATCH", f"/deployments/{dep_id}", engineer, json=body, headers=tag)
        assert (res.status_code, res.json()["code"]) == (409, "shared_tier"), res.text
    ok = api.call(
        "PATCH", f"/deployments/{dep_id}", engineer, json={"target_version": "2.0.0"}, headers=tag
    )
    assert ok.status_code == 200, ok.text


# --- FR-PLT-142: two-person requests can be withdrawn; an expired one blocks nothing -------------


def _incident(api: Api, op: Operator) -> str:
    res = api.call(
        "POST",
        "/incidents",
        op,
        json={
            "opened_at": (dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)).isoformat(),
            "severity": "P2",
            "summary": "Attendance records of one school exposed for about one hour",
            "cert_in_required": False,
        },
    )
    assert res.status_code == 201, res.text
    return str(res.json()["id"])


def _with_school(api: Api, op: Operator) -> str:
    iid = _incident(api, op)
    _, tid = _deployment()
    res = api.call(
        "POST",
        f"/incidents/{iid}/schools",
        op,
        json={"tenant_id": str(tid), "categories": ["attendance"], "approx_people": 12},
    )
    assert res.status_code in (200, 201), res.text
    return iid


def _age(admin: Engine, column: str, table: str, row_id: str) -> None:
    with admin.begin() as c:
        c.execute(
            text(f"UPDATE platform.{table} SET {column} = {column} - :d WHERE id = :i"),
            {"d": TTL + dt.timedelta(minutes=1), "i": uuid.UUID(row_id)},
        )


def test_FR_PLT_142_an_expired_first_confirmation_does_not_block_a_new_one(
    api: Api, make_operator: MakeOperator, admin_engine: Engine
) -> None:
    first, second = make_operator("platform_owner"), make_operator("platform_engineer")
    iid = _with_school(api, first)
    assert api.call("POST", f"/incidents/{iid}/confirm", first).status_code == 200
    _age(admin_engine, "first_confirmed_at", "incidents", iid)
    # The expired confirmation never becomes half of a pair: the next one starts again.
    again = api.call("POST", f"/incidents/{iid}/confirm", second)
    assert again.status_code == 200, again.text
    assert (again.json()["confirmed_by"], again.json()["confirmed_at"]) == (str(second.id), None)
    done = api.call("POST", f"/incidents/{iid}/confirm", first)
    assert done.status_code == 200, done.text
    assert done.json()["confirmed_at"] is not None
    steps = [e["summary"] for e in _events("incident.confirmed", iid)]
    assert [s["confirmation"] for s in steps] == [1, 1, 2]
    assert steps[1]["replaced_expired"] is True


def test_FR_PLT_142_the_first_confirmer_can_withdraw(
    api: Api, make_operator: MakeOperator, admin_engine: Engine
) -> None:
    first, second = make_operator("platform_owner"), make_operator("platform_engineer")
    iid = _with_school(api, first)
    url = f"/incidents/{iid}/confirm:withdraw"
    none = api.call("POST", url, first)
    assert (none.status_code, none.json()["code"]) == (409, "no_confirmation")
    assert api.call("POST", f"/incidents/{iid}/confirm", first).status_code == 200
    other = api.call("POST", url, second)
    assert (other.status_code, other.json()["code"]) == (409, "not_requester")
    assert api.call("POST", url, make_operator("support_agent")).status_code == 403
    gone = api.call("POST", url, first)
    assert gone.status_code == 200, gone.text
    assert (gone.json()["confirmed_by"], gone.json()["confirm_by"]) == (None, None)
    (event,) = _events("incident.confirmation_withdrawn", iid)
    assert event["actor_id"] == first.id
    # Expired: still withdrawn by the same person, and nothing of it is left.
    assert api.call("POST", f"/incidents/{iid}/confirm", first).status_code == 200
    _age(admin_engine, "first_confirmed_at", "incidents", iid)
    assert api.call("POST", url, first).status_code == 200
    # After the second confirmation there is nothing to take back.
    assert api.call("POST", f"/incidents/{iid}/confirm", first).status_code == 200
    assert api.call("POST", f"/incidents/{iid}/confirm", second).status_code == 200
    late = api.call("POST", url, first)
    assert (late.status_code, late.json()["code"]) == (409, "incident_confirmed")


def test_FR_PLT_142_an_expired_reopen_request_is_replaced(
    api: Api, make_operator: MakeOperator, admin_engine: Engine
) -> None:
    first, second = make_operator("platform_owner"), make_operator("platform_engineer")
    iid = _incident(api, first)
    tag = {"If-Match": api.call("GET", f"/incidents/{iid}", first).headers["ETag"]}
    shut = api.call("PATCH", f"/incidents/{iid}", first, json={"status": "closed"}, headers=tag)
    assert shut.status_code == 200, shut.text
    ask = {"reason": "Another school reported the same records"}
    assert api.call("POST", f"/incidents/{iid}/reopen", first, json=ask).status_code == 200
    live = api.call("POST", f"/incidents/{iid}/reopen", second, json=ask)
    assert (live.status_code, live.json()["code"]) == (409, "reopen_requested")
    _age(admin_engine, "reopen_requested_at", "incidents", iid)
    new = api.call("POST", f"/incidents/{iid}/reopen", second, json=ask)
    assert new.status_code == 200, new.text
    assert new.json()["reopen_requested_by"] == str(second.id)


# --- FR-PLT-143: rupees round half up ------------------------------------------------------------


def test_FR_PLT_143_a_hosts_ai_cost_rounds_half_up(monkeypatch: pytest.MonkeyPatch) -> None:
    _, tid = _deployment("dedicated")
    monkeypatch.setattr(usage, "billing_cfg", lambda: {"usd_inr_rate": "1"})
    day = dt.date(2026, 3, 4)
    sent = HbUsage.model_validate(
        {
            "date": day,
            "active_users": 1,
            "staff_users": 1,
            "students_active": 1,
            "storage_bytes": 1,
            "documents": 1,
            "ai_queries": 1,
            "ai_answers": 1,
            "ai_input_tokens": 1,
            "ai_output_tokens": 1,
            "ai_cost_usd": "0.125",  # half even would give 0.12
        }
    )
    with platform_session() as s:
        usage.ingest_heartbeat(s, tid, sent)
    with platform_session() as s:
        got: Any = s.execute(
            text("SELECT ai_cost_inr FROM platform.usage_daily WHERE tenant_id = :t"), {"t": tid}
        ).scalar_one()
    assert got == Decimal("0.13")


# --- FR-PLT-144, FR-PLT-145: tickets -------------------------------------------------------------


@pytest.fixture
def lines() -> Iterator[Callable[[], list[dict[str, Any]]]]:
    stream = io.StringIO()
    core_logging.setup_logging(get_settings(), stream=stream)

    def read() -> list[dict[str, Any]]:
        out = [json.loads(x) for x in stream.getvalue().splitlines() if x.startswith("{")]
        return [x for x in out if x.get("event") == "platform.support.p1_ticket"]

    yield read
    core_logging.setup_logging(get_settings())


def _ticket(api: Api, op: Operator, tid: uuid.UUID, priority: str = "p3") -> dict[str, Any]:
    res = api.call(
        "POST",
        "/support/tickets",
        op,
        json={
            "tenant_id": str(tid),
            "channel": "phone",
            "category": "other",
            "priority": priority,
            "subject": SUBJECT,
            "body": "Synthetic body",
        },
    )
    assert res.status_code == 201, res.text
    return dict(res.json())


def _set(api: Api, op: Operator, ticket: dict[str, Any], **body: Any) -> dict[str, Any]:
    res = api.call(
        "PATCH",
        f"/support/tickets/{ticket['id']}",
        op,
        json=body,
        headers={"If-Match": f'"{ticket["version"]}"'},
    )
    assert res.status_code == 200, res.text
    return dict(res.json())


def _backdate(admin: Engine, ticket_id: str, days: float) -> None:
    """Everything that happened on the ticket, ``days`` earlier."""
    shift = {"d": dt.timedelta(days=days), "i": uuid.UUID(ticket_id)}
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE platform.support_tickets SET created_at = created_at - :d, "
                "resolved_at = resolved_at - :d WHERE id = :i"
            ),
            shift,
        )
        c.execute(
            text(
                "UPDATE platform.support_messages SET created_at = created_at - :d "
                "WHERE ticket_id = :i"
            ),
            shift,
        )


def _status(api: Api, op: Operator, ticket: dict[str, Any]) -> str:
    return str(api.call("GET", f"/support/tickets/{ticket['id']}", op).json()["status"])


def test_FR_PLT_144_resolved_tickets_close_after_seven_quiet_days(
    api: Api, make_operator: MakeOperator, admin_engine: Engine
) -> None:
    assert support_cfg()["auto_close_days_after_resolved"] == 7
    agent = make_operator("support_agent")
    _, tid = _deployment()
    quiet, recent, answered, noted, reopened, open_ = (_ticket(api, agent, tid) for _ in range(6))
    for t in (quiet, recent, answered, noted, reopened):
        _set(api, agent, t, status="resolved")
    for t in (quiet, answered, noted, reopened, open_):
        _backdate(admin_engine, t["id"], 7.1)
    _backdate(admin_engine, recent["id"], 6.9)
    for t, internal in ((answered, False), (noted, True)):
        res = api.call(
            "POST",
            f"/support/tickets/{t['id']}/messages",
            agent,
            json={"body": "Synthetic follow-up", "internal_note": internal},
        )
        assert res.status_code in (200, 201), res.text
    # The school's answer reopens a resolved ticket: it is not closed under them.
    back = support.reply_from_tenant(
        tid, uuid.uuid4(), uuid.UUID(reopened["id"]), "Still wrong", manager=True
    )
    assert back.status == "in_progress"

    assert support.auto_close_resolved() >= 2
    assert [_status(api, agent, t) for t in (quiet, recent, answered, noted, reopened, open_)] == [
        "closed",
        "resolved",
        "resolved",
        "closed",
        "in_progress",
        "open",
    ]
    (event,) = [e for e in _events("support.ticket_updated", quiet["id"]) if e["actor_id"] is None]
    assert event["summary"]["status"] == "closed"
    assert event["summary"]["reason"] == "auto_close"
    got = api.call("GET", f"/support/tickets/{quiet['id']}", agent).json()
    # A second run changes and audits nothing more; a closed ticket stays closed.
    support.auto_close_resolved()
    assert api.call("GET", f"/support/tickets/{quiet['id']}", agent).json() == got
    assert len(_events("support.ticket_updated", quiet["id"])) == 2  # resolved, closed
    late = api.call(
        "POST",
        f"/support/tickets/{quiet['id']}/messages",
        agent,
        json={"body": "Too late", "internal_note": False},
    )
    assert (late.status_code, late.json()["code"]) == (409, "ticket_closed")


def test_FR_PLT_144_the_job_runs_daily_on_the_control_plane_only() -> None:
    shared = beat_schedule(get_settings().model_copy(update={"deployment_mode": "shared"}))
    assert shared["support-auto-close"]["task"] == "support.auto_close"
    from app.core.config import DeploymentMode

    dedicated = beat_schedule(
        get_settings().model_copy(update={"deployment_mode": DeploymentMode.DEDICATED})
    )
    assert "support-auto-close" not in dedicated


def test_FR_PLT_145_a_p1_ticket_alerts_once_with_ids_only(
    api: Api,
    make_operator: MakeOperator,
    lines: Callable[[], list[dict[str, Any]]],
) -> None:
    agent = make_operator("support_agent")
    _, tid = _deployment()
    _ticket(api, agent, tid, "p2")
    assert lines() == []
    opened = _ticket(api, agent, tid, "p1")
    (line,) = lines()
    assert line["resource_id"] == opened["id"]
    assert (line["tenant_id"], line["outcome"], line["level"]) == (str(tid), "opened", "ERROR")
    assert SUBJECT not in json.dumps(line)
    assert "Synthetic body" not in json.dumps(line)
    # Working on it does not page again; raising another ticket to P1 does, once.
    _set(api, agent, opened, status="in_progress", priority="p1")
    assert len(lines()) == 1
    other = _ticket(api, agent, tid, "p3")
    other = _set(api, agent, other, priority="p1")
    assert [x["outcome"] for x in lines()] == ["opened", "raised"]
    _set(api, agent, other, status="in_progress")
    assert len(lines()) == 2


def test_FR_PLT_148_raising_a_ticket_moves_its_targets_closer_never_later(
    api: Api, make_operator: MakeOperator
) -> None:
    agent = make_operator("support_agent")
    _, tid = _deployment()

    def due(ticket: dict[str, Any], field: str) -> dt.datetime:
        return dt.datetime.fromisoformat(ticket[field])

    first, whole = "first_response_due_at", "resolution_due_at"
    opened = _ticket(api, agent, tid, "p3")
    before = dt.datetime.now(dt.UTC)
    raised = _set(api, agent, opened, priority="p1")
    after = dt.datetime.now(dt.UTC)
    # Counted from the change (billing.yaml: P1 answers in 1 hour, resolves in 8).
    assert before <= due(raised, first) - dt.timedelta(hours=1) <= after
    assert before <= due(raised, whole) - dt.timedelta(hours=8) <= after
    changed = _events("support.ticket_updated", opened["id"])[-1]["summary"]
    assert changed["fields"] == [first, "priority", whole]
    assert changed["priority"] == "p1"
    # Down again, or down and up: never later than it was.
    lowered = _set(api, agent, raised, priority="p4")
    assert (lowered[first], lowered[whole]) == (raised[first], raised[whole])
    again = _set(api, agent, lowered, priority="p2")
    assert (again[first], again[whole]) == (raised[first], raised[whole])
    # Once answered, the first response's target is history; the resolution's still moves.
    other = _ticket(api, agent, tid, "p3")
    res = api.call(
        "POST",
        f"/support/tickets/{other['id']}/messages",
        agent,
        json={"body": "We are looking into it", "internal_note": False},
    )
    assert res.status_code in (200, 201), res.text
    answered = api.call("GET", f"/support/tickets/{other['id']}", agent).json()
    up = _set(api, agent, answered, priority="p1")
    assert up[first] == other[first]
    assert due(up, whole) < due(other, whole)


def test_FR_PLT_145_a_schools_own_p1_ticket_alerts(
    lines: Callable[[], list[dict[str, Any]]],
) -> None:
    from app.platform.schemas import TicketCreateSchool

    _, tid = _deployment()
    ticket = support.open_ticket_from_tenant(
        tid,
        uuid.uuid4(),
        TicketCreateSchool(category="other", priority="p1", subject=SUBJECT, body="Nobody can"),
    )
    assert [x["resource_id"] for x in lines()] == [str(ticket.id)]
