"""Routes of the WhatsApp relay for dedicated hosts (FP-12; ADR-0070; FR-MSG-089..110).

Mounted with the control plane only (shared deployment; ``app.main``):

- operator routes under ``/api/v1/platform/deployments/{deployment_id}/whatsapp-relay``
  (``platform.fleet.read``; switching needs ``platform.fleet.manage`` with step-up);
- ``POST /api/v1/fleet/whatsapp-relay/pull`` for the dedicated host (``require_relay_signature``,
  the heartbeat key with the relay's own direction labels);
- ``GET`` / ``POST /api/v1/webhooks/meta-relay/{route}`` for Meta (``require_meta_verify_token``
  for the subscription challenge of the WABA's callback override; ``require_webhook_signature
  ("meta_relay")`` for deliveries), pinned in ``app/public/public_routes.yaml``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response
from fastapi.responses import PlainTextResponse

from app.core.errors import NotFound
from app.platform import whatsapp_relay as relay
from app.platform.auth import OperatorContext, require_platform
from app.platform.common import Actor
from app.platform.schemas import Page
from app.platform.whatsapp_relay_schemas import (
    RelayActivateIn,
    RelayPullOut,
    RelayRouteListItem,
    RelayRouteOut,
)
from app.public.guards import (
    WebhookCaller,
    forget_event,
    require_meta_verify_token,
    require_webhook_signature,
)

operator_router = APIRouter(prefix="/api/v1/platform", tags=["platform"])
fleet_router = APIRouter(prefix="/api/v1/fleet", tags=["fleet"])
webhook_router = APIRouter(prefix="/api/v1", tags=["webhooks"])

FleetRead = Depends(require_platform("platform.fleet.read"))
FleetManage = Depends(require_platform("platform.fleet.manage"))
RouteKey = Annotated[str, Path(min_length=22, max_length=64, pattern=relay.ROUTE_PATTERN)]
Challenge = Annotated[str, Depends(require_meta_verify_token())]
RelayDelivery = Annotated[WebhookCaller, Depends(require_webhook_signature(relay.PROVIDER))]


def _actor(ctx: OperatorContext) -> Actor:
    return Actor(ctx.operator_id, ctx.request_id)


# --- operators -------------------------------------------------------------------------------


@operator_router.get("/whatsapp-relay", response_model=Page[RelayRouteListItem])
def list_whatsapp_relays(
    *,
    ctx: Annotated[OperatorContext, FleetRead],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=64)] = None,
) -> Page[RelayRouteListItem]:
    """Every live dedicated deployment with its WhatsApp relay (FR-DED-023, FR-DED-024): on or
    off, WABA id, host key fingerprint, last pull, waiting deliveries and whether the host
    stopped pulling (``stale``). Newest deployment first, keyset-paged."""
    items, nxt = relay.list_routes(limit=limit, cursor=cursor)
    return Page[RelayRouteListItem](data=items, next_cursor=nxt)


@operator_router.get("/deployments/{deployment_id}/whatsapp-relay", response_model=RelayRouteOut)
def get_whatsapp_relay(
    *, deployment_id: uuid.UUID, ctx: Annotated[OperatorContext, FleetRead]
) -> RelayRouteOut:
    """The dedicated deployment's WhatsApp relay (FR-MSG-094): on or off, the WABA id, the
    callback URL to give the host, the host key fingerprint, the last pull and how many sealed
    deliveries wait (counts only; the control plane cannot read them)."""
    return relay.get_route(deployment_id)


@operator_router.post(
    "/deployments/{deployment_id}/whatsapp-relay:activate", response_model=RelayRouteOut
)
def activate_whatsapp_relay(
    *, deployment_id: uuid.UUID, data: RelayActivateIn, ctx: Annotated[OperatorContext, FleetManage]
) -> RelayRouteOut:
    """Switch the relay on for one live dedicated deployment with its school's WABA id
    (FR-MSG-094; step-up; audited ``deployment.whatsapp_relay_activated``). 409
    ``not_dedicated`` / ``waba_in_use``. A repeat with the same WABA changes nothing new."""
    return relay.activate(_actor(ctx), deployment_id, data.waba_id)


@operator_router.post(
    "/deployments/{deployment_id}/whatsapp-relay:deactivate", response_model=RelayRouteOut
)
def deactivate_whatsapp_relay(
    *, deployment_id: uuid.UUID, ctx: Annotated[OperatorContext, FleetManage]
) -> RelayRouteOut:
    """Switch the relay off (FR-MSG-095; step-up; audited): waiting deliveries are deleted
    unread, Meta's deliveries for the route answer 404 and the host's pulls 404."""
    return relay.deactivate(_actor(ctx), deployment_id)


# --- dedicated host --------------------------------------------------------------------------


@fleet_router.post("/whatsapp-relay/pull", response_model=RelayPullOut)
def whatsapp_relay_pull(
    *, verified: Annotated[relay.VerifiedPull, Depends(relay.require_relay_signature())]
) -> Response:
    """A dedicated host's signed pull (FR-MSG-096..098, SEC-053): registers its public key,
    deletes the envelopes it acknowledged and answers the pending ones, oldest first, signed
    with the same key (label ``rla``). 401 without detail for a bad signature, key, clock or
    deployment; 409 ``replay``; 404 while the relay is off."""
    body, headers = relay.signed_answer(verified, relay.pull(verified))
    return Response(content=body, media_type="application/json", headers=headers)


# --- Meta ------------------------------------------------------------------------------------


def _relay_server_on() -> None:
    """FR-DED-017: while the relay server is off the route answers 404 before the token check,
    like every other webhook route whose switch is off (declared before the guard, so it runs
    first). Whether a route exists is still only answered after the token matched."""
    if not relay.server_enabled():
        raise NotFound()


@webhook_router.get(
    "/webhooks/meta-relay/{route}",
    response_class=PlainTextResponse,
    responses={
        200: {"content": {"text/plain": {}}},
        403: {"description": "Token mismatch"},
        404: {"description": "Relay server off, or not an enabled relay route."},
    },
)
def meta_relay_challenge(
    _server_on: Annotated[None, Depends(_relay_server_on)], route: RouteKey, challenge: Challenge
) -> PlainTextResponse:
    """Meta's check of the WABA's callback override: ``hub.challenge`` back when the verify
    token matches and ``route`` is an enabled relay route (404 otherwise)."""
    if relay.live_route(route) is None:
        raise NotFound()
    return PlainTextResponse(challenge)


@webhook_router.post(
    "/webhooks/meta-relay/{route}",
    status_code=200,
    responses={
        401: {"description": "Bad or missing X-Hub-Signature-256 (no detail)."},
        404: {"description": "Unknown or switched-off relay route."},
        413: {"description": "Larger than Meta's 3 MB."},
        503: {"description": "The school's host has too many undelivered events; Meta retries."},
    },
)
def meta_relay_webhook(route: RouteKey, delivery: RelayDelivery) -> Response:
    """Meta's events for one dedicated school (FR-MSG-092, FR-MSG-093). The signature (the app
    secret over the raw body) was checked by the guard; the delivery is sealed to the school's
    host and kept until the host pulls it. A replayed delivery is acknowledged without effect."""
    if delivery.duplicate:
        return Response(status_code=200)
    try:
        relay.receive(route, delivery.body)
    except Exception:
        # Not stored: Meta's retry of this body must pass the replay check again.
        if delivery.event_id is not None:
            forget_event(relay.PROVIDER, delivery.event_id)
        raise
    return Response(status_code=200)


__all__ = ["fleet_router", "operator_router", "webhook_router"]
