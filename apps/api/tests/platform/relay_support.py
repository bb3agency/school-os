"""Helpers for the WhatsApp relay tests (FP-12; ADR-0070). Synthetic data only.

Used by ``tests/platform/test_whatsapp_relay.py`` and, loaded by path, by
``tests/messaging/test_relay_host.py`` (the same database plays the control plane and the host).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text

from app.core import config as core_config
from app.core import sealed
from app.core.config import DeploymentMode, Settings
from app.core.crypto import KeyWrapper
from app.core.db import platform_session
from app.platform import whatsapp_relay as relay
from app.platform.common import Actor
from app.platform.tenants import new_heartbeat_key

APP_SECRET = b"synthetic-relay-app-secret-0123456789"
PULL_URL = "/api/v1/fleet/whatsapp-relay/pull"
WEBHOOK = "/api/v1/webhooks/meta-relay/"


def server_on(monkeypatch: pytest.MonkeyPatch, *, enabled: bool = True) -> None:
    """The control plane's relay settings (server switch and the Meta app secret)."""
    base = core_config.get_settings()
    patched = base.model_copy(
        update={
            "whatsapp_relay_server_enabled": enabled,
            "meta_app_secret": SecretStr(APP_SECRET.decode()),
        }
    )
    monkeypatch.setattr(relay, "get_settings", lambda: patched)


@dataclass
class Host:
    """One synthetic dedicated host: its deployment, heartbeat key and relay key pair."""

    deployment_id: uuid.UUID
    tenant_id: uuid.UUID
    key_id: str
    key_b64: str = field(repr=False)
    private_b64: str = field(repr=False)
    route_key: str = ""

    @property
    def private(self) -> bytes:
        return sealed.b64decode(self.private_b64)

    def settings(self, **extra: Any) -> Settings:
        values: dict[str, Any] = {
            "deployment_mode": DeploymentMode.DEDICATED,
            "control_plane_url": "http://testserver",
            "deployment_id": str(self.deployment_id),
            "dedicated_tenant_id": str(self.tenant_id),
            "heartbeat_key_id": self.key_id,
            "heartbeat_key": SecretStr(self.key_b64),
            "whatsapp_relay_enabled": True,
            "whatsapp_relay_private_key": SecretStr(self.private_b64),
            "meta_app_secret": None,
        }
        values.update(extra)
        # model_copy skips validation: tests build the host's view next to the control plane's.
        return core_config.get_settings().model_copy(update=values)


def new_private_b64() -> str:
    return sealed.b64encode(sealed.generate_private_key())


def host_from_provisioning(dep: dict[str, Any]) -> Host:
    """A host from the provisioning answer of ``POST /platform/tenants`` (dedicated tier)."""
    return Host(
        deployment_id=uuid.UUID(dep["deployment_id"]),
        tenant_id=uuid.UUID(dep["tenant_id"]),
        key_id=dep["heartbeat_key_id"],
        key_b64=dep["heartbeat_key"],
        private_b64=new_private_b64(),
    )


def make_host(wrapper: KeyWrapper) -> Host:
    """A dedicated deployment written straight into ``platform`` (no school behind it)."""
    tenant_id, deployment_id = uuid.uuid4(), uuid.uuid4()
    key_id, wrapped, key_b64 = new_heartbeat_key(tenant_id, deployment_id, wrapper)
    with platform_session() as s:
        s.execute(
            text(
                "INSERT INTO platform.deployments (id, tenant_id, tenant_code, school_name, mode, "
                "tenant_status, status, heartbeat_key_id, heartbeat_key_ciphertext) "
                "VALUES (:i, :t, :c, 'Synthetic Relay School', 'dedicated', 'active', "
                "'healthy', :k, :kc)"
            ),
            {
                "i": deployment_id,
                "t": tenant_id,
                "c": "r-" + "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz") for _ in range(12)),
                "k": key_id,
                "kc": wrapped,
            },
        )
    return Host(deployment_id, tenant_id, key_id, key_b64, new_private_b64())


def make_operator() -> uuid.UUID:
    oid = uuid.uuid4()
    with platform_session() as s:
        s.execute(
            text(
                "INSERT INTO platform.operators (id, idp_subject, email, display_name, status, "
                "mfa_enrolled) VALUES (:i, :s, :e, 'Synthetic Operator', 'active', true)"
            ),
            {"i": oid, "s": f"op-{oid}", "e": f"op-{oid.hex[:10]}@example.test"},
        )
    return oid


def activate(host: Host, waba_id: str, operator_id: uuid.UUID | None = None) -> Host:
    out = relay.activate(Actor(operator_id or make_operator()), host.deployment_id, waba_id)
    assert out.callback_url is not None
    host.route_key = out.callback_url.rsplit("/", 1)[-1]
    return host


def waba() -> str:
    return "7" + "".join(secrets.choice("0123456789") for _ in range(14))


def meta_body(waba_id: str, *, wamid: str | None = None, state: str = "delivered") -> bytes:
    status = {
        "id": wamid or "wamid.SYNTH" + secrets.token_hex(8),
        "status": state,
        "timestamp": "1763200000",
        "recipient_id": "919000000000",
    }
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": waba_id,
                "changes": [
                    {
                        "field": "messages",
                        "value": {"messaging_product": "whatsapp", "statuses": [status]},
                    }
                ],
            }
        ],
    }
    return json.dumps(payload).encode()


def meta_signature(body: bytes, secret: bytes = APP_SECRET) -> str:
    return "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()


def post_meta(
    client: httpx.Client, route_key: str, body: bytes, *, signature: str | None = None
) -> httpx.Response:
    return client.post(
        WEBHOOK + route_key,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": signature if signature is not None else meta_signature(body),
        },
    )


def envelope_rows(deployment_id: uuid.UUID) -> list[dict[str, Any]]:
    with platform_session() as s:
        return [
            dict(r._mapping)
            for r in s.execute(
                text(
                    "SELECT id, key_fp, body_sha256, sealed, received_at, expires_at "
                    "FROM platform.whatsapp_relay_envelopes WHERE deployment_id = :d "
                    "ORDER BY received_at, id"
                ),
                {"d": deployment_id},
            )
        ]


__all__ = [
    "APP_SECRET",
    "PULL_URL",
    "Host",
    "activate",
    "envelope_rows",
    "host_from_provisioning",
    "make_host",
    "meta_body",
    "meta_signature",
    "post_meta",
    "server_on",
    "waba",
]
