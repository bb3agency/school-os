"""The operator's list of WhatsApp relays and stale pulls (ADR-0072; FR-DED-023..FR-DED-028).

``GET /api/v1/platform/whatsapp-relay`` lists every live dedicated deployment with its relay (on
or off, WABA id, host key fingerprint, last pull, waiting count, ``stale``) for the operator
console; the purge job logs ``fleet.whatsapp_relay.stale`` for an enabled route whose host has
stopped pulling (the CloudWatch alarm on stale pulls). Synthetic data only.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import text

from app.core.db import platform_session
from app.identity.service_token import InMemoryReplayStore
from app.platform import fleet
from app.platform import whatsapp_relay as relay
from app.platform import whatsapp_relay_client as client

from . import relay_support
from .conftest import Api, MakeOperator, Operator, provision_payload

pytestmark = pytest.mark.db
R = relay_support


@pytest.fixture(autouse=True)
def _server(monkeypatch: pytest.MonkeyPatch, api: Api) -> None:
    R.server_on(monkeypatch)
    stores = fleet.FleetStores(InMemoryReplayStore(), InMemoryReplayStore())
    api.client.app.dependency_overrides[relay.get_relay_stores] = lambda: stores  # type: ignore[attr-defined]


@pytest.fixture
def host(api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]) -> R.Host:
    body = provision_payload(make_plan(tier="dedicated"), tier="dedicated", owner=None)
    res = api.call("POST", "/tenants", owner, json=body)
    assert res.status_code == 201, res.text
    return R.host_from_provisioning(res.json())


def _all_items(api: Api, op: Operator) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        params = {"limit": 200, **({"cursor": cursor} if cursor else {})}
        res = api.call("GET", "/whatsapp-relay", op, params=params)
        assert res.status_code == 200, res.text
        body = res.json()
        items += body["data"]
        cursor = body["next_cursor"]
        if not cursor:
            return items


def _activate(api: Api, owner: Operator, host: R.Host) -> str:
    waba_id = R.waba()
    res = api.call(
        "POST", f"/deployments/{host.deployment_id}/whatsapp-relay:activate", owner,
        json={"waba_id": waba_id},
    )  # fmt: skip
    assert res.status_code == 200, res.text
    host.route_key = str(res.json()["callback_url"]).rsplit("/", 1)[-1]
    return waba_id


def _set_last_pull(host: R.Host, minutes_ago: int) -> None:
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.whatsapp_relay_routes SET last_pull_at = now() - "
                "make_interval(mins => :m) WHERE deployment_id = :d"
            ),
            {"m": minutes_ago, "d": host.deployment_id},
        )


def test_FR_DED_023_the_list_shows_dedicated_deployments_with_their_relay(
    api: Api, owner: Operator, host: R.Host, make_plan: Callable[..., uuid.UUID]
) -> None:
    shared = api.call("POST", "/tenants", owner, json=provision_payload(make_plan()))
    assert shared.status_code == 201, shared.text
    by_id = {i["deployment_id"]: i for i in _all_items(api, owner)}
    assert shared.json()["deployment_id"] not in by_id, "shared deployments have no relay"
    off = by_id[str(host.deployment_id)]
    assert (off["enabled"], off["waba_id"], off["stale"]) == (False, None, False)
    assert off["school_name"]
    assert off["tenant_code"]
    assert off["deployment_status"] != "decommissioned"

    waba_id = _activate(api, owner, host)
    on = {i["deployment_id"]: i for i in _all_items(api, owner)}[str(host.deployment_id)]
    assert (on["enabled"], on["waba_id"], on["pending"]) == (True, waba_id, 0)
    assert on["callback_url"].endswith(f"/api/v1/webhooks/meta-relay/{host.route_key}")
    assert on["host_key_fingerprint"] is None
    assert on["last_pull_at"] is None
    # Nothing the control plane cannot read is in a list row: ids, counts, a fingerprint.
    assert set(on) == {
        "deployment_id", "tenant_id", "enabled", "waba_id", "callback_url",
        "host_key_fingerprint", "host_key_registered_at", "last_pull_at", "pending",
        "oldest_pending_at", "server_enabled", "stale", "school_name", "tenant_code",
        "deployment_status",
    }  # fmt: skip


def test_FR_DED_023_reading_needs_fleet_read_and_switching_needs_fleet_manage(
    api: Api, owner: Operator, host: R.Host, make_operator: MakeOperator
) -> None:
    billing = make_operator("billing_admin")
    assert api.call("GET", "/whatsapp-relay", billing).status_code == 403
    support = make_operator("support_agent")
    assert api.call("GET", "/whatsapp-relay", support).status_code == 200
    refused = api.call(
        "POST", f"/deployments/{host.deployment_id}/whatsapp-relay:activate", support,
        json={"waba_id": R.waba()},
    )  # fmt: skip
    assert refused.status_code == 403
    assert api.call("GET", "/whatsapp-relay", None).status_code == 401


def test_FR_DED_024_a_route_whose_host_stopped_pulling_is_stale(
    api: Api, owner: Operator, host: R.Host
) -> None:
    _activate(api, owner, host)
    result = client.pull_once(host.settings(), [], client=api.client)
    assert result is not None
    fresh = {i["deployment_id"]: i for i in _all_items(api, owner)}[str(host.deployment_id)]
    assert fresh["stale"] is False
    assert fresh["host_key_fingerprint"]
    assert fresh["last_pull_at"]

    _set_last_pull(host, 20)
    item = {i["deployment_id"]: i for i in _all_items(api, owner)}[str(host.deployment_id)]
    assert item["stale"] is True
    detail = api.call("GET", f"/deployments/{host.deployment_id}/whatsapp-relay", owner)
    assert detail.json()["stale"] is True

    # Switched off: never stale (nothing is expected to pull).
    off = api.call("POST", f"/deployments/{host.deployment_id}/whatsapp-relay:deactivate", owner)
    assert off.status_code == 200, off.text
    assert off.json()["stale"] is False


def test_FR_DED_028_the_purge_job_logs_stale_routes_for_the_alarm(
    api: Api, owner: Operator, host: R.Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        relay.log, "warning", lambda event, **kw: lines.append((event, kw)), raising=False
    )
    _activate(api, owner, host)
    assert client.pull_once(host.settings(), [], client=api.client) is not None
    _set_last_pull(host, 30)
    lines.clear()
    assert relay.report_stale() >= 1
    mine = [
        kw
        for event, kw in lines
        if event == "fleet.whatsapp_relay.stale"
        and kw.get("deployment_id") == str(host.deployment_id)
    ]
    assert len(mine) == 1
    assert mine[0]["minutes"] >= 29
    assert mine[0]["never_pulled"] is False
    # Ids and minutes only: no WABA id, route key or key material in the line.
    assert set(mine[0]) == {"deployment_id", "minutes", "never_pulled", "outcome"}

    # Pulled again: no longer reported.
    assert client.pull_once(host.settings(), [], client=api.client) is not None
    lines.clear()
    relay.report_stale()
    assert not [kw for _, kw in lines if kw.get("deployment_id") == str(host.deployment_id)]


def test_FR_DED_028_the_purge_task_reports_both_counts() -> None:
    from app.platform import tasks

    out = tasks.whatsapp_relay_purge.run()
    assert set(out) == {"deleted", "stale"}
