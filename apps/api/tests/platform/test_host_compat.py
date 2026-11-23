"""Version skew between dedicated hosts and the control plane (FR-PLT-106..112; ADR-0015
amendment 2026-11-17; docs/16 §12.6).

A host one release newer may send fields the control plane does not know: they are ignored
(never stored, never a reason to drop the signed request), their names are logged without
values, and the signature still covers the exact raw body.
"""

from __future__ import annotations

import datetime as dt
import json
import types
import typing
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import BaseModel
from sqlalchemy import text
from structlog.testing import capture_logs

from app.core.db import platform_session
from app.platform import fleet, heartbeat_apply, host_compat
from app.platform import schemas as platform_schemas
from app.platform import whatsapp_relay_schemas as relay_schemas
from app.platform.schemas import HeartbeatIn, HeartbeatOut
from app.platform.whatsapp_relay_schemas import RelayPullIn, RelayPullOut

from .conftest import Api, Operator
from .test_heartbeat import URL, _dedicated, _next_minute, _payload, _post, _signed

# A value that must never appear in a log line or in storage.
SECRET_VALUE = "Ravi Kumar 9876543210"


def _models_in(model: type[BaseModel]) -> set[type[BaseModel]]:
    """``model`` and every model reachable through its fields (optional, dict and list)."""
    seen: set[type[BaseModel]] = set()

    def visit(tp: Any) -> None:
        if isinstance(tp, type) and issubclass(tp, BaseModel):
            if tp in seen:
                return
            seen.add(tp)
            for f in tp.model_fields.values():
                visit(f.annotation)
            return
        for arg in typing.get_args(tp):
            visit(arg)
        origin = typing.get_origin(tp)
        if origin is typing.Annotated or isinstance(tp, types.UnionType):
            return

    visit(model)
    return seen


# --- which models are lenient (FR-PLT-107, FR-PLT-111) ----------------------------------------


def test_FR_PLT_107_every_inbound_host_model_is_pinned_and_lenient() -> None:
    reachable = _models_in(HeartbeatIn) | _models_in(RelayPullIn)
    assert set(host_compat.LENIENT_HOST_MODELS) == reachable
    for model in host_compat.LENIENT_HOST_MODELS:
        assert model.model_config.get("extra") == "ignore", model.__name__


def test_FR_PLT_111_operator_and_school_input_models_stay_strict() -> None:
    """Only what a host sends is lenient: every other ``In`` model of the platform module
    still refuses unknown fields."""
    lenient = set(host_compat.LENIENT_HOST_MODELS)
    strict = [
        obj
        for mod in (platform_schemas, relay_schemas)
        for obj in vars(mod).values()
        if isinstance(obj, type)
        and issubclass(obj, BaseModel)
        and obj.__module__ == mod.__name__
        and obj.__name__.endswith("In")
        and not obj.__name__.startswith("_")
        and obj not in lenient
    ]
    assert relay_schemas.RelayActivateIn in strict
    assert len(strict) > 10
    for model in strict:
        assert model.model_config.get("extra") == "forbid", model.__name__


def test_FR_PLT_110_hosts_ignore_unknown_fields_in_answers() -> None:
    """Every model a host reads from the control plane ignores fields a newer control plane
    adds (pydantic's default; never ``forbid``)."""
    for model in _models_in(HeartbeatOut) | _models_in(RelayPullOut):
        assert model.model_config.get("extra", "ignore") == "ignore", model.__name__


def test_FR_PLT_110_a_newer_answer_parses_and_the_unknown_field_is_not_stored() -> None:
    now = dt.datetime.now(dt.UTC)
    answer: dict[str, Any] = {
        "received_at": now.isoformat(),
        "target_version": None,
        "min_supported_version": "0.0.0",
        "announcements": [],
        "request_nonce": str(uuid.uuid4()),
        "future_block": {"anything": 1},
        "billing": {
            "plan_code": "std",
            "plan_name": "Standard",
            "tier": "dedicated",
            "billing_period": "yearly",
            "status": "active",
            "current_period_start": "2026-04-01",
            "current_period_end": "2027-03-31",
            "future_line": SECRET_VALUE,
        },
    }
    parsed = HeartbeatOut.model_validate_json(json.dumps(answer))
    assert parsed.billing is not None
    store = heartbeat_apply.InMemoryBillingSummaryStore()
    store.put({"as_of": now.isoformat(), "summary": parsed.billing.model_dump(mode="json")})
    stored = store.get()
    assert stored is not None
    assert "future_line" not in stored["summary"]
    assert SECRET_VALUE not in json.dumps(stored)
    pull = {
        "request_nonce": str(uuid.uuid4()),
        "received_at": now.isoformat(),
        "key_fingerprint": "ab-cd",
        "acknowledged": 0,
        "envelopes": [],
        "next_hint": 5,
    }
    assert RelayPullOut.model_validate_json(json.dumps(pull)).acknowledged == 0


# --- names, not values (FR-PLT-108) -----------------------------------------------------------


def _base() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "deployment_id": str(uuid.uuid4()),
        "tenant_id": str(uuid.uuid4()),
        "sent_at": "2026-09-26T04:35:00Z",
        "nonce": str(uuid.uuid4()),
        "app_version": "2026.10.1",
        "health": dict.fromkeys(("api", "worker", "beat", "db", "valkey", "s3"), "ok"),
        "queues": {"ingest": {"depth": 0, "oldest_s": 0}},
    }


def test_FR_PLT_108_ignored_field_names_are_dotted_and_shape_checked() -> None:
    body = _base()
    body["new_block"] = {"x": 1}
    body["health"]["mail"] = "ok"
    body["queues"]["ingest"]["p95_s"] = 3
    body[SECRET_VALUE] = 1
    raw = json.dumps(body).encode()
    model = HeartbeatIn.model_validate_json(raw)
    assert host_compat.ignored_field_names(raw, model) == [
        "health.mail",
        "queues.ingest.p95_s",
        "new_block",
        "?",
    ]
    assert host_compat.ignored_field_names(json.dumps(_base()).encode(), model) == []
    assert host_compat.ignored_field_names(b"not json", model) == []


def test_FR_PLT_108_the_log_line_has_names_and_a_count_never_values() -> None:
    body = _base()
    body["note"] = SECRET_VALUE
    for i in range(12):
        body[f"f{i:02d}"] = SECRET_VALUE
    raw = json.dumps(body).encode()
    model = HeartbeatIn.model_validate_json(raw)
    with capture_logs() as logs:
        n = host_compat.log_ignored_fields(
            "fleet.heartbeat.unknown_fields", raw, model, tenant_id=str(model.tenant_id)
        )
    assert n == 13
    [line] = [e for e in logs if e["event"] == "fleet.heartbeat.unknown_fields"]
    assert line["count"] == 13
    assert line["action"].startswith("note,f00,")
    assert line["action"].endswith(",+3")
    assert SECRET_VALUE not in json.dumps(line, default=str)
    with capture_logs() as quiet:
        host_compat.log_ignored_fields(
            "fleet.heartbeat.unknown_fields",
            json.dumps(_base()).encode(),
            model,
            tenant_id=str(model.tenant_id),
        )
    assert quiet == []


# --- the control plane over HTTP (FR-PLT-106, FR-PLT-107, FR-PLT-109) -------------------------


def _newer(dep: dict[str, Any]) -> dict[str, Any]:
    """A heartbeat from a host one release newer: unknown fields at every level."""
    body = _payload(dep, future_metric=7, future_block={"note": SECRET_VALUE})
    body["health"] = {**body["health"], "mail": "ok"}
    body["queues"]["ingest"] = {**body["queues"]["ingest"], "p95_s": 3}
    body["usage"] = {**body["usage"], "generated_file_bytes": 10, "next_meter": 5}
    return body


@pytest.mark.db
def test_FR_PLT_106_a_newer_heartbeat_is_accepted_and_unknown_fields_are_not_stored(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    dep = _dedicated(api, owner, make_plan)
    with capture_logs() as logs:
        res = _post(api, dep, _newer(dep))
    assert res.status_code == 200, res.text
    with platform_session() as s:
        stored: Any = s.execute(
            text("SELECT last_heartbeat, app_version FROM platform.deployments WHERE id = :d"),
            {"d": dep["deployment_id"]},
        ).one()
    kept = stored.last_heartbeat
    assert stored.app_version == "2026.10.1"
    assert kept["schema_version"] == 1  # FR-PLT-112: the host's version and schema are kept
    assert "future_metric" not in kept
    assert "future_block" not in kept
    assert "mail" not in kept["health"]
    assert "p95_s" not in kept["queues"]["ingest"]
    assert "next_meter" not in kept["usage"]
    assert kept["usage"]["generated_file_bytes"] == 10
    assert SECRET_VALUE not in json.dumps(kept)
    [line] = [e for e in logs if e["event"] == "fleet.heartbeat.unknown_fields"]
    assert line["count"] == 5
    assert line["outcome"] == "ignored"
    assert SECRET_VALUE not in json.dumps(logs, default=str)


@pytest.mark.db
def test_FR_PLT_109_the_signature_still_covers_the_raw_body_with_unknown_fields(
    api: Api,
    owner: Operator,
    make_plan: Callable[..., uuid.UUID],
    fleet_stores: fleet.FleetStores,
) -> None:
    dep = _dedicated(api, owner, make_plan)
    raw, headers = _signed(dep, _payload(dep))
    # An unknown field added after signing changes the raw bytes: refused, nothing stored.
    tampered = json.loads(raw)
    tampered["future_metric"] = 1
    res = api.client.post(URL, content=json.dumps(tampered).encode(), headers=headers)
    assert res.status_code == 401
    # Whitespace alone also changes the signed bytes.
    assert api.client.post(URL, content=raw + b" ", headers=headers).status_code == 401
    with platform_session() as s:
        seen: Any = s.execute(
            text("SELECT last_heartbeat_at FROM platform.deployments WHERE id = :d"),
            {"d": dep["deployment_id"]},
        ).scalar_one()
    assert seen is None
    # Signed by the host, the same unknown field is accepted, and a replay is still refused.
    raw2, headers2 = _signed(dep, tampered)
    assert api.client.post(URL, content=raw2, headers=headers2).status_code == 200
    _next_minute(fleet_stores)
    replay = api.client.post(URL, content=raw2, headers=headers2)
    assert (replay.status_code, replay.json()["code"]) == (409, "replay")


@pytest.mark.db
def test_FR_PLT_111_a_changed_known_field_or_a_new_schema_version_is_still_refused(
    api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    """Lenient means unknown names only: known fields stay typed, and a breaking change (a new
    ``schema_version``) needs the control plane to support it first."""
    dep = _dedicated(api, owner, make_plan)
    bad_value = _payload(dep)
    bad_value["health"] = {**bad_value["health"], "api": "sleeping"}
    assert _post(api, dep, bad_value).status_code == 422
    assert _post(api, dep, _payload(dep, schema_version=2)).status_code == 422


# --- the per-deployment count (FR-PLT-130..132; lead decision D104) ---------------------------


@pytest.mark.db
def test_FR_PLT_130_131_the_deployment_shows_how_many_fields_the_last_heartbeat_had_ignored(
    api: Api,
    owner: Operator,
    make_plan: Callable[..., uuid.UUID],
    fleet_stores: fleet.FleetStores,
) -> None:
    dep = _dedicated(api, owner, make_plan)
    path = f"/deployments/{dep['deployment_id']}"
    before = api.call("GET", path, owner)
    assert before.status_code == 200, before.text
    assert before.json()["ignored_field_count"] is None  # no heartbeat yet

    assert _post(api, dep, _newer(dep)).status_code == 200
    seen = api.call("GET", path, owner).json()
    assert seen["ignored_field_count"] == 5
    listed = api.call("GET", "/deployments", owner, params={"tenant_id": dep["tenant_id"]})
    assert [d["ignored_field_count"] for d in listed.json()["data"]] == [5]
    # FR-PLT-131: the count only, never a field name or value.
    with platform_session() as s:
        kept: Any = s.execute(
            text("SELECT last_heartbeat FROM platform.deployments WHERE id = :d"),
            {"d": dep["deployment_id"]},
        ).scalar_one()
    assert kept[fleet.IGNORED_COUNT_KEY] == 5
    for name in ("future_metric", "future_block", "mail", "p95_s", "next_meter", SECRET_VALUE):
        assert name not in json.dumps(kept)
        assert name not in json.dumps(seen)

    # The next heartbeat from a host at the same release replaces it with 0.
    _next_minute(fleet_stores)
    assert _post(api, dep, _payload(dep)).status_code == 200
    assert api.call("GET", path, owner).json()["ignored_field_count"] == 0


def test_FR_PLT_131_a_host_field_can_never_be_mistaken_for_the_count() -> None:
    """The count is kept under a name no host field can have: pydantic fields never start with
    an underscore, and a host sending that name has it ignored like any other unknown name."""
    assert fleet.IGNORED_COUNT_KEY.startswith("_")
    assert all(not name.startswith("_") for name in HeartbeatIn.model_fields)
    dep = {"deployment_id": str(uuid.uuid4()), "tenant_id": str(uuid.uuid4())}
    body = _payload(dep)
    body[fleet.IGNORED_COUNT_KEY] = 0
    raw = json.dumps(body).encode()
    model = HeartbeatIn.model_validate_json(raw)
    assert fleet.IGNORED_COUNT_KEY not in model.model_dump()
    assert host_compat.ignored_field_names(raw, model) == ["?"]
    assert fleet.ignored_count_of(None) is None
    assert fleet.ignored_count_of({"schema_version": 1}) is None
    assert fleet.ignored_count_of({fleet.IGNORED_COUNT_KEY: 3}) == 3
    assert fleet.ignored_count_of({fleet.IGNORED_COUNT_KEY: "3"}) is None
    assert fleet.ignored_count_of({fleet.IGNORED_COUNT_KEY: True}) is None
