"""WhatsApp relay for dedicated-tier schools: the control-plane side (FP-12; ADR-0070;
FR-MSG-089..110; SEC-053).

Meta has one callback per app and its app secret cannot leave the shared deployment (ADR-0043
decision 12). A dedicated school's WABA is therefore subscribed with Meta's per-WABA callback
override pointing at ``/api/v1/webhooks/meta-relay/{route}`` here, and its host **pulls** what
arrived (outbound only, like the heartbeat; the host may sit behind NAT and accepts no inbound
call from the control plane):

1. **Receive** (``require_webhook_signature("meta_relay")``, :class:`MetaRelayVerifier`): 404
   unless ``SOS_WHATSAPP_RELAY_SERVER_ENABLED``, the Meta app secret is set and ``route`` names an
   enabled route whose host registered a key; ``X-Hub-Signature-256`` checked in constant time
   (401 without detail); the guard drops an exact replay by body hash. Entries whose WABA id is
   not the route's are dropped. The delivery is then **sealed** to the host's X25519 public key
   (``app.core.sealed``, AAD ``sos-wa-relay|<deployment>|<envelope>``) and only the sealed bytes
   are stored. The plaintext exists in this request's memory only; it is never logged, parsed
   beyond ``object`` and ``entry[].id`` or kept.
2. **Pull** (``POST /api/v1/fleet/whatsapp-relay/pull``, :func:`require_relay_signature`): the
   heartbeat's per-deployment key and headers, with the direction labels ``rlq`` / ``rla`` (a
   heartbeat or its answer is never a valid pull, nor the reverse); v2 signatures only; ±300 s;
   strict schema; ids must match the registry; a nonce is accepted once (409 ``replay``); the
   per-IP machine rate limit applies (429). The body carries the host's public key (registered, or
   replaced: envelopes sealed to an older key are discarded, they cannot be opened) and the ids
   it stored (deleted now). The signed answer returns the pending envelopes, oldest first.
3. **Purge**: envelopes are deleted on acknowledgement, when the operator switches the relay
   off, or at ``expires_at`` (``whatsapp_relay.ttl_hours``) by :func:`purge_expired`.

Operators (``platform.fleet.read`` / ``platform.fleet.manage`` with step-up) activate a route
for one dedicated deployment with the school's WABA id and switch it off; both are audited. The
control plane never reads a message, a phone number or a name: it has no key to open them.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import secrets
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Annotated, Any, Final

import redis
from fastapi import Depends, Request
from pydantic import ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core import sealed
from app.core.config import get_settings
from app.core.crypto import CryptoError, KeyWrapper, unwrap_bound
from app.core.db import platform_session
from app.core.errors import (
    Conflict,
    NotFound,
    ServiceUnavailable,
    Unauthenticated,
    ValidationFailed,
)
from app.core.ids import new_id
from app.core.logging import get_logger
from app.identity.service_token import InMemoryReplayStore, RedisReplayStore
from app.platform import host_compat
from app.platform import models as m
from app.platform import repository as repo
from app.platform.common import Actor, audit_platform, clamp_limit, config, now, parse_cursor
from app.platform.fleet import (
    HEADER_DEPLOYMENT,
    HEADER_KEY_ID,
    HEADER_SIGNATURE_V2,
    HEADER_TIMESTAMP,
    FleetStores,
    deployment_keys,
    get_fleet_key_wrapper,
    sign_v2,
)
from app.platform.tenants import heartbeat_key_resource
from app.platform.whatsapp_relay_schemas import (
    RelayEnvelopeOut,
    RelayPullIn,
    RelayPullOut,
    RelayRouteListItem,
    RelayRouteOut,
)
from app.public.config import WebhookProvider
from app.public.webhooks import (
    VerifiedWebhook,
    WebhookRejected,
    WebhookRequest,
    WebhookUnknownRoute,
    register_webhook_verifier,
    webhook_verifier,
)

log = get_logger(__name__)

PROVIDER: Final[WebhookProvider] = "meta_relay"
WEBHOOK_PREFIX: Final = "/api/v1/webhooks/meta-relay/"
ROUTE_PATTERN: Final = r"^[A-Za-z0-9_-]{22,64}$"
SIGNATURE_HEADER: Final = "x-hub-signature-256"
_SIG_PREFIX: Final = "sha256="
_AAD_PREFIX: Final = b"sos-wa-relay|"
_MAX_ENTRIES: Final = 200
_REJECTED: Final = "Relay pull rejected"


def relay_cfg() -> dict[str, Any]:
    section: dict[str, Any] = config()["whatsapp_relay"]
    return section


def server_enabled() -> bool:
    return bool(get_settings().whatsapp_relay_server_enabled)


def envelope_aad(deployment_id: uuid.UUID, envelope_id: uuid.UUID) -> bytes:
    """Associated data of one envelope: opened anywhere else (another host, another row) it
    fails (ADR-0070 decision 3)."""
    return _AAD_PREFIX + str(deployment_id).encode() + b"|" + str(envelope_id).encode()


def new_route_key() -> str:
    return secrets.token_urlsafe(24)  # 32 characters


def callback_url(route_key: str) -> str:
    base = get_settings().webhook_base_url
    path = WEBHOOK_PREFIX + route_key
    return base.rstrip("/") + path if base else path


def _deleted(session: Any, *conditions: Any) -> int:
    """Delete envelopes matching ``conditions``; how many."""
    e = m.whatsapp_relay_envelopes
    return len(session.execute(delete(e).where(*conditions).returning(e.c.id)).all())


# --- operator: activate, switch off, read ---------------------------------------------------


def _dedicated(session: Any, deployment_id: uuid.UUID) -> Mapping[Any, Any]:
    dep = repo.get(session, m.deployments, deployment_id)
    if dep is None:
        raise NotFound("Deployment not found.")
    if dep["mode"] != "dedicated" or dep["status"] == "decommissioned":
        raise Conflict(
            "The WhatsApp relay is for live dedicated deployments only.",
            code="not_dedicated",
        )
    return dep


def _route_of(session: Any, deployment_id: uuid.UUID, *, lock: bool = False) -> Any:
    t = m.whatsapp_relay_routes
    return repo.get_by(session, t, t.c.deployment_id == deployment_id, for_update=lock)


def _stale(route: Mapping[Any, Any], current: dt.datetime) -> bool:
    """An enabled route whose host has not pulled for ``stale_after_seconds`` (counted from the
    last pull, or from the switch-on while it never pulled; FR-DED-024, FR-DED-028)."""
    if not route["enabled"]:
        return False
    since = route["last_pull_at"] or route["updated_at"]
    if since is None:
        return False
    limit = dt.timedelta(seconds=int(relay_cfg()["stale_after_seconds"]))
    return bool(current - since > limit)


def _route_out(session: Any, dep: Mapping[Any, Any], route: Any) -> RelayRouteOut:
    if route is None:
        return RelayRouteOut(
            deployment_id=dep["id"],
            tenant_id=dep["tenant_id"],
            enabled=False,
            server_enabled=server_enabled(),
        )
    e = m.whatsapp_relay_envelopes
    pending, oldest = session.execute(
        select(func.count(), func.min(e.c.received_at)).where(e.c.route_id == route["id"])
    ).one()
    return RelayRouteOut(
        deployment_id=dep["id"],
        tenant_id=dep["tenant_id"],
        enabled=route["enabled"],
        waba_id=route["waba_id"],
        callback_url=callback_url(route["route_key"]),
        host_key_fingerprint=(
            sealed.display_fingerprint(route["host_key_fp"]) if route["host_key_fp"] else None
        ),
        host_key_registered_at=route["host_key_registered_at"],
        last_pull_at=route["last_pull_at"],
        pending=int(pending),
        oldest_pending_at=oldest,
        server_enabled=server_enabled(),
        stale=_stale(route, now()),
    )


def list_routes(
    *, limit: int = 50, cursor: str | None = None
) -> tuple[list[RelayRouteListItem], str | None]:
    """Every dedicated deployment that is not decommissioned, newest first, with its relay
    (FR-DED-023): on or off, WABA id, host key fingerprint, last pull, waiting count, stale.
    Business routing data and counts only; the control plane cannot read a delivery."""
    limit = clamp_limit(limit)
    d = m.deployments
    with platform_session() as s:
        rows = repo.list_rows(
            s,
            d,
            d.c.mode == "dedicated",
            d.c.status != "decommissioned",
            limit=limit,
            cursor=parse_cursor(cursor),
        )
        items = [
            RelayRouteListItem(
                **_route_out(s, dep, _route_of(s, dep["id"])).model_dump(),
                school_name=dep["school_name"],
                tenant_code=dep["tenant_code"],
                deployment_status=dep["status"],
            )
            for dep in rows[:limit]
        ]
    return items, (str(rows[limit - 1]["id"]) if len(rows) > limit else None)


def get_route(deployment_id: uuid.UUID) -> RelayRouteOut:
    with platform_session() as s:
        dep = repo.get(s, m.deployments, deployment_id)
        if dep is None:
            raise NotFound("Deployment not found.")
        return _route_out(s, dep, _route_of(s, deployment_id))


def activate(actor: Actor, deployment_id: uuid.UUID, waba_id: str) -> RelayRouteOut:
    """Switch the relay on for one dedicated deployment (FR-MSG-094). The route key is made
    once and kept (the WABA's callback override names it); a new WABA id replaces the old one.
    A WABA id already routed to another deployment is refused (409 ``waba_in_use``)."""
    t = m.whatsapp_relay_routes
    with platform_session() as s:
        dep = _dedicated(s, deployment_id)
        other = repo.get_by(s, t, t.c.waba_id == waba_id, t.c.deployment_id != deployment_id)
        if other is not None:
            raise Conflict(
                "This WhatsApp Business Account is routed to another deployment.",
                code="waba_in_use",
            )
        route = _route_of(s, deployment_id, lock=True)
        if route is None:
            route = repo.insert_row(
                s,
                t,
                {
                    "id": new_id(),
                    "deployment_id": deployment_id,
                    "tenant_id": dep["tenant_id"],
                    "route_key": new_route_key(),
                    "waba_id": waba_id,
                    "enabled": True,
                    "created_by": actor.operator_id,
                },
            )
        else:
            route = repo.update_row(s, t, route["id"], {"enabled": True, "waba_id": waba_id})
        audit_platform(
            s,
            actor,
            "deployment.whatsapp_relay_activated",
            "deployment",
            deployment_id,
            {"waba_last4": waba_id[-4:], "route_id": str(route["id"])},
            tenant_id=dep["tenant_id"],
        )
        return _route_out(s, dep, route)


def deactivate(actor: Actor, deployment_id: uuid.UUID) -> RelayRouteOut:
    """Switch the relay off (FR-MSG-095): pending envelopes are deleted unread, deliveries for
    the route answer 404 and pulls 404 ``whatsapp_relay_off``. The route key is kept, so
    switching on again needs no new callback override."""
    t, e = m.whatsapp_relay_routes, m.whatsapp_relay_envelopes
    with platform_session() as s:
        dep = repo.get(s, m.deployments, deployment_id)
        if dep is None:
            raise NotFound("Deployment not found.")
        route = _route_of(s, deployment_id, lock=True)
        if route is None or not route["enabled"]:
            return _route_out(s, dep, route)
        purged = _deleted(s, e.c.route_id == route["id"])
        route = repo.update_row(s, t, route["id"], {"enabled": False})
        audit_platform(
            s,
            actor,
            "deployment.whatsapp_relay_deactivated",
            "deployment",
            deployment_id,
            {"route_id": str(route["id"]), "purged": int(purged)},
            tenant_id=dep["tenant_id"],
        )
        return _route_out(s, dep, route)


# --- receive: Meta -> relay ------------------------------------------------------------------


def live_route(route_key: str) -> Mapping[Any, Any] | None:
    """An enabled route of a live dedicated deployment (callers check that the host has
    registered its key before sealing anything for it)."""
    t, d = m.whatsapp_relay_routes, m.deployments
    with platform_session() as s:
        row = (
            s.execute(
                select(t)
                .join(d, d.c.id == t.c.deployment_id)
                .where(
                    t.c.route_key == route_key,
                    t.c.enabled.is_(True),
                    d.c.mode == "dedicated",
                    d.c.status != "decommissioned",
                )
            )
            .mappings()
            .one_or_none()
        )
    return row


def meta_signature(secret: bytes, body: bytes) -> str:
    return _SIG_PREFIX + hmac.new(secret, body, hashlib.sha256).hexdigest()


class MetaRelayVerifier:
    """The ``meta_relay`` verifier (see the module docstring). Route first (404 for anything
    that is not a live route), then Meta's signature with the app secret (401)."""

    provider: WebhookProvider = PROVIDER

    def verify(self, request: WebhookRequest) -> VerifiedWebhook:
        secret = get_settings().meta_app_secret
        if not server_enabled() or secret is None:
            raise WebhookUnknownRoute()
        route_key = request.path_params.get("route", "")
        if len(route_key) > 64 or not route_key:
            raise WebhookUnknownRoute()
        route = live_route(route_key)
        if route is None or route["host_public_key"] is None:
            raise WebhookUnknownRoute()
        given = (request.headers.get(SIGNATURE_HEADER) or "").strip().lower()
        if not given.startswith(_SIG_PREFIX):
            raise WebhookRejected("signature_missing")
        expected = meta_signature(secret.get_secret_value().encode(), request.body)
        if not hmac.compare_digest(given.encode(), expected.encode()):
            raise WebhookRejected("signature_mismatch")
        return VerifiedWebhook(event_id="relay:" + hashlib.sha256(request.body).hexdigest())


def install() -> None:
    """Register :class:`MetaRelayVerifier` once per process (shared deployment only)."""
    if webhook_verifier(PROVIDER) is None:
        register_webhook_verifier(MetaRelayVerifier())


def _for_route(body: bytes, waba_id: str) -> tuple[bytes | None, int]:
    """The delivery to forward and how many entries were dropped: only entries of the route's
    WABA (Meta's override is per WABA, so normally all of them). The body is forwarded as
    received when every entry matches; otherwise the matching entries are re-serialised."""
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None, 0
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return None, 0
    entries = payload.get("entry")
    if not isinstance(entries, list):
        return None, 0
    entries = entries[:_MAX_ENTRIES]
    kept = [e for e in entries if isinstance(e, dict) and e.get("id") == waba_id]
    dropped = len(entries) - len(kept)
    if not kept:
        return None, dropped
    if not dropped and len(payload["entry"]) == len(kept):
        return body, 0
    filtered = {"object": "whatsapp_business_account", "entry": kept}
    return json.dumps(filtered, ensure_ascii=False, separators=(",", ":")).encode(), dropped


def receive(route_key: str, body: bytes, *, at: dt.datetime | None = None) -> bool:
    """Seal one verified delivery for the route's host and store it (FR-MSG-092, FR-MSG-093).
    True when a new envelope was stored; False for a duplicate or nothing to forward. 503
    while the host has ``max_pending`` envelopes waiting (Meta retries)."""
    cfg = relay_cfg()
    current = at or now()
    route = live_route(route_key)
    if route is None or route["host_public_key"] is None:
        raise NotFound()
    forward, dropped = _for_route(body, str(route["waba_id"]))
    if dropped:
        log.warning(
            "fleet.whatsapp_relay.foreign_entries",
            deployment_id=str(route["deployment_id"]),
            count=dropped,
            outcome="dropped",
        )
    if forward is None:
        return False
    e = m.whatsapp_relay_envelopes
    with platform_session() as s:
        pending = s.execute(
            select(func.count()).select_from(e).where(e.c.route_id == route["id"])
        ).scalar_one()
        if int(pending) >= int(cfg["max_pending"]):
            log.warning(
                "fleet.whatsapp_relay.backlog_full",
                deployment_id=str(route["deployment_id"]),
                outcome="retry_later",
            )
            raise ServiceUnavailable("The school's host has too many undelivered events.")
        envelope_id = new_id()
        blob = sealed.seal(
            bytes(route["host_public_key"]),
            forward,
            envelope_aad(route["deployment_id"], envelope_id),
        )
        stmt = (
            pg_insert(e)
            .values(
                id=envelope_id,
                route_id=route["id"],
                deployment_id=route["deployment_id"],
                key_fp=route["host_key_fp"],
                body_sha256=hashlib.sha256(forward).hexdigest(),
                sealed=blob,
                received_at=current,
                expires_at=current + dt.timedelta(hours=int(cfg["ttl_hours"])),
            )
            .on_conflict_do_nothing(index_elements=[e.c.route_id, e.c.body_sha256])
            .returning(e.c.id)
        )
        stored = s.execute(stmt).scalar_one_or_none() is not None
    log.info(
        "fleet.whatsapp_relay.received",
        deployment_id=str(route["deployment_id"]),
        outcome="stored" if stored else "duplicate",
    )
    return stored


# --- pull: host -> relay --------------------------------------------------------------------


@lru_cache(maxsize=1)
def get_relay_stores() -> FleetStores:
    settings = get_settings()
    if settings.is_production_like:
        client = redis.Redis.from_url(
            settings.redis_url.get_secret_value(), socket_timeout=0.5, socket_connect_timeout=0.5
        )
        return FleetStores(
            RedisReplayStore(client, prefix="sos:rly-nonce:"),
            RedisReplayStore(client, prefix="sos:rly-rate:"),
        )
    return FleetStores(InMemoryReplayStore(), InMemoryReplayStore())


@dataclass(frozen=True, slots=True)
class VerifiedPull:
    deployment: Mapping[Any, Any]
    payload: RelayPullIn
    key_id: str = ""
    key: bytes = field(default=b"", repr=False)


def _reject(reason: str) -> Unauthenticated:
    log.warning("fleet.whatsapp_relay.rejected", error_code=reason, outcome="rejected")
    return Unauthenticated(_REJECTED)


def verify_pull(
    headers: Mapping[str, str],
    body: bytes,
    *,
    wrapper: KeyWrapper,
    stores: FleetStores,
    at: dt.datetime | None = None,
) -> VerifiedPull:
    cfg = relay_cfg()
    current = at or now()
    if not server_enabled():
        raise NotFound()
    try:
        deployment_id = uuid.UUID(headers.get(HEADER_DEPLOYMENT, ""))
    except ValueError:
        raise _reject("bad_deployment_header") from None
    key_id = headers.get(HEADER_KEY_ID, "")
    timestamp = headers.get(HEADER_TIMESTAMP, "")
    signature = headers.get(HEADER_SIGNATURE_V2, "")
    with platform_session() as s:
        dep = repo.get(s, m.deployments, deployment_id)
    if dep is None or dep["mode"] != "dedicated" or dep["status"] == "decommissioned":
        raise _reject("unknown_deployment")
    wrapped = deployment_keys(dep, current).get(key_id)
    if wrapped is None:
        raise _reject("unknown_key")
    if not timestamp.isdigit() or len(timestamp) > 12:
        raise _reject("bad_timestamp")
    if abs(current.timestamp() - int(timestamp)) > int(cfg["skew_seconds"]):
        raise _reject("clock_skew")
    if len(body) > int(cfg["max_pull_bytes"]):
        raise ValidationFailed(
            [{"field": "body", "code": "too_large", "message_key": "errors.too_large"}]
        )
    try:
        key = unwrap_bound(
            wrapper, wrapped, tenant_id=dep["tenant_id"], resource=heartbeat_key_resource(dep["id"])
        )
    except CryptoError:
        raise _reject("key_unwrap_failed") from None
    # v2 only, with the relay's own label: a heartbeat (``req``) never passes as a pull.
    expected = sign_v2(key, str(cfg["request_label"]), timestamp, body)
    if not signature or not hmac.compare_digest(expected, signature):
        raise _reject("bad_signature")
    try:
        payload = RelayPullIn.model_validate_json(body)
    except ValidationError as exc:
        log.warning("fleet.whatsapp_relay.rejected", error_code="schema", outcome="rejected")
        raise ValidationFailed(
            [
                {
                    "field": ".".join(str(p) for p in err["loc"]) or "body",
                    "code": err["type"],
                    "message_key": f"errors.{err['type']}",
                }
                for err in exc.errors()
            ]
        ) from None
    if payload.deployment_id != dep["id"] or payload.tenant_id != dep["tenant_id"]:
        raise _reject("id_mismatch")
    # FR-PLT-107, FR-PLT-108: fields of a newer host were ignored (names logged, never values).
    host_compat.log_ignored_fields(
        "fleet.whatsapp_relay.unknown_fields", body, payload, tenant_id=str(dep["tenant_id"])
    )
    if not stores.nonces.claim(
        "rly:" + str(payload.nonce), dt.timedelta(seconds=int(cfg["nonce_ttl_seconds"]))
    ):
        log.warning("fleet.whatsapp_relay.rejected", error_code="replay", outcome="rejected")
        raise Conflict("This pull was already received.", code="replay")
    return VerifiedPull(dep, payload, key_id=key_id, key=key)


class RequireRelaySignature:
    """Dependency of ``POST /api/v1/fleet/whatsapp-relay/pull`` (machine auth, no user)."""

    # Machine authentication, not a catalog permission: the route-enumeration test accepts
    # exactly this guard on exactly that route (CLAUDE.md §6.2; ADR-0070).
    sos_permission = "fleet.whatsapp_relay"
    sos_fleet_signature = True
    sos_step_up = False
    sos_scope = None

    async def __call__(
        self,
        request: Request,
        wrapper: Annotated[KeyWrapper, Depends(get_fleet_key_wrapper)],
        stores: Annotated[FleetStores, Depends(get_relay_stores)],
    ) -> VerifiedPull:
        body = await request.body()
        return verify_pull(request.headers, body, wrapper=wrapper, stores=stores)


def require_relay_signature() -> RequireRelaySignature:
    return RequireRelaySignature()


def pull(verified: VerifiedPull, *, at: dt.datetime | None = None) -> RelayPullOut:
    """Register the host's key, delete what it acknowledged and hand out what is pending
    (FR-MSG-096..098). 404 ``whatsapp_relay_off`` while the relay is off for the deployment."""
    cfg = relay_cfg()
    current = at or now()
    dep, payload = verified.deployment, verified.payload
    public_raw = sealed.b64decode(payload.public_key)
    if len(public_raw) != sealed.KEY_BYTES:
        raise ValidationFailed(
            [{"field": "public_key", "code": "invalid", "message_key": "errors.invalid"}]
        )
    fp = sealed.fingerprint(public_raw)
    t, e = m.whatsapp_relay_routes, m.whatsapp_relay_envelopes
    with platform_session() as s:
        route = _route_of(s, dep["id"], lock=True)
        if route is None or not route["enabled"]:
            raise NotFound(
                "The WhatsApp relay is off for this deployment.", code="whatsapp_relay_off"
            )
        values: dict[str, Any] = {"last_pull_at": current}
        if route["host_key_fp"] != fp:
            discarded = _deleted(s, e.c.route_id == route["id"], e.c.key_fp != fp)
            values |= {
                "host_public_key": public_raw,
                "host_key_fp": fp,
                "host_key_registered_at": current,
            }
            audit_platform(
                s,
                Actor(None),
                "deployment.whatsapp_relay_key_registered",
                "deployment",
                dep["id"],
                {
                    "key_fingerprint": sealed.display_fingerprint(fp),
                    "previous": (
                        sealed.display_fingerprint(route["host_key_fp"])
                        if route["host_key_fp"]
                        else None
                    ),
                    "discarded": int(discarded),
                },
                tenant_id=dep["tenant_id"],
            )
        s.execute(update(t).where(t.c.id == route["id"]).values(**values))
        acknowledged = 0
        if payload.ack:
            acknowledged = _deleted(s, e.c.route_id == route["id"], e.c.id.in_(payload.ack))
        limit = int(cfg["max_items"])
        rows = list(
            s.execute(
                select(e.c.id, e.c.received_at, e.c.expires_at, e.c.sealed)
                .where(e.c.route_id == route["id"], e.c.key_fp == fp, e.c.expires_at > current)
                .order_by(e.c.received_at, e.c.id)
                .limit(limit + 1)
            ).all()
        )
    more = len(rows) > limit
    budget = int(cfg["max_answer_bytes"])
    envelopes: list[RelayEnvelopeOut] = []
    used = 0
    for row in rows[:limit]:
        encoded = sealed.b64encode(bytes(row.sealed))
        if envelopes and used + len(encoded) > budget:
            more = True
            break
        used += len(encoded)
        envelopes.append(
            RelayEnvelopeOut(
                id=row.id, received_at=row.received_at, expires_at=row.expires_at, sealed=encoded
            )
        )
    log.info(
        "fleet.whatsapp_relay.pulled",
        deployment_id=str(dep["id"]),
        count=len(envelopes),
        outcome=f"acknowledged:{acknowledged}",
    )
    return RelayPullOut(
        request_nonce=payload.nonce,
        received_at=current,
        key_fingerprint=sealed.display_fingerprint(fp),
        acknowledged=int(acknowledged),
        envelopes=envelopes,
        more=more,
    )


def signed_answer(
    verified: VerifiedPull, answer: RelayPullOut, *, now_s: float | None = None
) -> tuple[bytes, dict[str, str]]:
    """The answer's raw JSON and its headers: the request's key id, a fresh timestamp and the
    ``rla``-labelled v2 signature (ADR-0058 amendment, CP-03)."""
    body = answer.model_dump_json().encode()
    timestamp = str(int(now_s if now_s is not None else now().timestamp()))
    label = str(relay_cfg()["answer_label"])
    return body, {
        HEADER_KEY_ID: verified.key_id,
        HEADER_TIMESTAMP: timestamp,
        HEADER_SIGNATURE_V2: sign_v2(verified.key, label, timestamp, body),
    }


# --- purge ----------------------------------------------------------------------------------


def purge_expired(*, at: dt.datetime | None = None) -> int:
    """Delete envelopes past ``expires_at`` unread (FR-MSG-100); counts per deployment logged
    so the operator sees a host that missed events."""
    e = m.whatsapp_relay_envelopes
    current = at or now()
    with platform_session() as s:
        rows = list(
            s.execute(delete(e).where(e.c.expires_at <= current).returning(e.c.deployment_id))
        )
    per: dict[uuid.UUID, int] = {}
    for (deployment_id,) in rows:
        per[deployment_id] = per.get(deployment_id, 0) + 1
    for deployment_id, count in per.items():
        log.warning(
            "fleet.whatsapp_relay.expired",
            deployment_id=str(deployment_id),
            count=count,
            outcome="deleted_unread",
        )
    return len(rows)


def report_stale(*, at: dt.datetime | None = None) -> int:
    """One ``fleet.whatsapp_relay.stale`` line per enabled route whose host has not pulled for
    ``stale_after_seconds`` (FR-DED-028): the CloudWatch alarm on stale pulls counts them
    (modules/observability). Ids and minutes only."""
    t = m.whatsapp_relay_routes
    current = at or now()
    with platform_session() as s:
        routes = list(s.execute(select(t).where(t.c.enabled.is_(True))).mappings())
    stale = [r for r in routes if _stale(r, current)]
    for route in stale:
        since = route["last_pull_at"] or route["updated_at"]
        log.warning(
            "fleet.whatsapp_relay.stale",
            deployment_id=str(route["deployment_id"]),
            minutes=int((current - since).total_seconds() // 60),
            never_pulled=route["last_pull_at"] is None,
            outcome="stale",
        )
    return len(stale)


__all__ = [
    "PROVIDER",
    "ROUTE_PATTERN",
    "WEBHOOK_PREFIX",
    "MetaRelayVerifier",
    "RequireRelaySignature",
    "VerifiedPull",
    "activate",
    "callback_url",
    "deactivate",
    "envelope_aad",
    "get_relay_stores",
    "get_route",
    "install",
    "list_routes",
    "live_route",
    "meta_signature",
    "pull",
    "purge_expired",
    "receive",
    "relay_cfg",
    "report_stale",
    "require_relay_signature",
    "server_enabled",
    "signed_answer",
    "verify_pull",
]
