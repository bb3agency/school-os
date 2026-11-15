"""WhatsApp relay CLIENT for dedicated hosts (FP-12; ADR-0070; FR-MSG-096..099; SEC-053).

Outbound only, like the heartbeat: the host's beat posts a signed pull to
``SOS_CONTROL_PLANE_URL/api/v1/fleet/whatsapp-relay/pull`` with its heartbeat key (direction
label ``rlq``), its relay public key (derived from ``SOS_WHATSAPP_RELAY_PRIVATE_KEY``) and the
ids of the envelopes it stored since the last pull. The answer is accepted only when it carries
the host's key id, a timestamp within the skew, the ``rla``-labelled v2 signature over the raw
body and the nonce just sent; otherwise nothing is opened (``fleet.whatsapp_relay.answer_
rejected`` with a reason code). Each envelope is opened with the private key and its AAD
(``sos-wa-relay|<deployment>|<envelope>``); one that does not open is acknowledged and dropped
(it never will), and counted.

What an opened envelope holds (a Meta delivery: statuses, parents' replies) is handed to the
``store`` callback the caller passes in (``app.messaging.relay_sync``), which stores it in the
school's own encrypted inbox. This module never parses, logs or keeps it.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hmac
import json
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final

import httpx
from pydantic import ValidationError

from app.core import sealed
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.platform.fleet import (
    HEADER_DEPLOYMENT,
    HEADER_KEY_ID,
    HEADER_SIGNATURE_V2,
    HEADER_TIMESTAMP,
    sign_v2,
)
from app.platform.heartbeat_client import decode_key
from app.platform.whatsapp_relay import envelope_aad, relay_cfg
from app.platform.whatsapp_relay_schemas import RelayPullIn, RelayPullOut

log = get_logger(__name__)
PULL_PATH: Final = "/api/v1/fleet/whatsapp-relay/pull"
TIMEOUT = httpx.Timeout(30.0, connect=5.0)


class RelayNotConfigured(RuntimeError):
    pass


class RelayAnswerRejected(Exception):
    """The control plane's answer failed verification; ``reason`` is a code, never content."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclasses.dataclass(frozen=True, slots=True)
class OpenedEnvelope:
    id: uuid.UUID
    # None: the envelope did not open (wrong key or tampered); acknowledged and dropped.
    body: bytes | None = dataclasses.field(repr=False)


@dataclasses.dataclass(frozen=True, slots=True)
class PullResult:
    envelopes: tuple[OpenedEnvelope, ...]
    more: bool
    acknowledged: int


def _private_key(settings: Settings) -> bytes:
    if settings.whatsapp_relay_private_key is None:
        raise RelayNotConfigured("SOS_WHATSAPP_RELAY_PRIVATE_KEY is required")
    return sealed.b64decode(settings.whatsapp_relay_private_key.get_secret_value())


def _heartbeat_key(settings: Settings) -> tuple[str, bytes]:
    if settings.heartbeat_key is None or settings.heartbeat_key_id is None:
        raise RelayNotConfigured("SOS_HEARTBEAT_KEY_ID and SOS_HEARTBEAT_KEY are required")
    return settings.heartbeat_key_id, decode_key(settings.heartbeat_key.get_secret_value())


def build_request(
    settings: Settings,
    ack: Sequence[uuid.UUID] = (),
    *,
    now: float | None = None,
    nonce: uuid.UUID | None = None,
) -> tuple[dict[str, str], bytes, uuid.UUID]:
    """Headers, raw body and nonce of one signed pull."""
    if not (settings.deployment_id and settings.dedicated_tenant_id):
        raise RelayNotConfigured("SOS_DEPLOYMENT_ID and SOS_DEDICATED_TENANT_ID are required")
    key_id, key = _heartbeat_key(settings)
    public = sealed.b64encode(sealed.public_key_of(_private_key(settings)))
    current = now if now is not None else time.time()
    payload = RelayPullIn(
        schema_version=1,
        deployment_id=uuid.UUID(settings.deployment_id),
        tenant_id=uuid.UUID(settings.dedicated_tenant_id),
        sent_at=dt.datetime.fromtimestamp(current, tz=dt.UTC),
        nonce=nonce or uuid.uuid4(),
        public_key=public,
        ack=list(ack),
    )
    body = json.dumps(payload.model_dump(mode="json"), separators=(",", ":")).encode()
    timestamp = str(int(current))
    headers = {
        "Content-Type": "application/json",
        HEADER_DEPLOYMENT: settings.deployment_id,
        HEADER_KEY_ID: key_id,
        HEADER_TIMESTAMP: timestamp,
        HEADER_SIGNATURE_V2: sign_v2(key, str(relay_cfg()["request_label"]), timestamp, body),
    }
    return headers, body, payload.nonce


def verify_answer(
    settings: Settings,
    headers: Mapping[str, str],
    body: bytes,
    *,
    request_nonce: uuid.UUID,
    now: float | None = None,
) -> RelayPullOut:
    """The control plane's answer, verified; :class:`RelayAnswerRejected` otherwise."""
    key_id, key = _heartbeat_key(settings)
    lower = {str(k).lower(): str(v) for k, v in headers.items()}
    signature = lower.get(HEADER_SIGNATURE_V2.lower(), "")
    timestamp = lower.get(HEADER_TIMESTAMP.lower(), "")
    if not signature:
        raise RelayAnswerRejected("unsigned")
    if lower.get(HEADER_KEY_ID.lower(), "") != key_id:
        raise RelayAnswerRejected("unknown_key")
    if not timestamp.isdigit() or len(timestamp) > 12:
        raise RelayAnswerRejected("bad_timestamp")
    current = now if now is not None else time.time()
    if abs(current - int(timestamp)) > int(relay_cfg()["skew_seconds"]):
        raise RelayAnswerRejected("stale")
    expected = sign_v2(key, str(relay_cfg()["answer_label"]), timestamp, body)
    if not hmac.compare_digest(expected, signature):
        raise RelayAnswerRejected("bad_signature")
    try:
        answer = RelayPullOut.model_validate_json(body)
    except ValidationError:
        raise RelayAnswerRejected("schema") from None
    if answer.request_nonce != request_nonce:
        raise RelayAnswerRejected("nonce_mismatch")
    return answer


def open_envelopes(settings: Settings, answer: RelayPullOut) -> tuple[OpenedEnvelope, ...]:
    if settings.deployment_id is None:
        raise RelayNotConfigured("SOS_DEPLOYMENT_ID is required")
    private = _private_key(settings)
    deployment_id = uuid.UUID(settings.deployment_id)
    out: list[OpenedEnvelope] = []
    failed = 0
    for env in answer.envelopes:
        try:
            body: bytes | None = sealed.open_sealed(
                private, sealed.b64decode(env.sealed), envelope_aad(deployment_id, env.id)
            )
        except sealed.SealedError:
            body = None
            failed += 1
        out.append(OpenedEnvelope(env.id, body))
    if failed:
        log.warning("fleet.whatsapp_relay.unopened", count=failed, outcome="dropped")
    return tuple(out)


def pull_once(
    settings: Settings,
    ack: Sequence[uuid.UUID] = (),
    *,
    client: httpx.Client | None = None,
) -> PullResult | None:
    """One signed pull; ``None`` when the control plane refused it or the answer failed
    verification (logged with codes only; the next run retries)."""
    if not settings.control_plane_url:
        raise RelayNotConfigured("SOS_CONTROL_PLANE_URL is required on dedicated hosts")
    headers, body, nonce = build_request(settings, ack)
    url = settings.control_plane_url.rstrip("/") + PULL_PATH
    owned = client is None
    http = client or httpx.Client(timeout=TIMEOUT, follow_redirects=False)
    try:
        response = http.post(url, content=body, headers=headers)
    except httpx.HTTPError as exc:
        log.warning("fleet.whatsapp_relay.pull_failed", error_type=type(exc).__name__)
        return None
    finally:
        if owned:
            http.close()
    if response.status_code != 200:
        log.warning(
            "fleet.whatsapp_relay.pull_failed", status=response.status_code, outcome="rejected"
        )
        return None
    try:
        answer = verify_answer(settings, response.headers, response.content, request_nonce=nonce)
    except RelayAnswerRejected as exc:
        log.warning(
            "fleet.whatsapp_relay.answer_rejected", error_code=exc.reason, outcome="rejected"
        )
        return None
    return PullResult(open_envelopes(settings, answer), answer.more, answer.acknowledged)


def pull_and_store(
    store: Callable[[bytes], Any],
    *,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
) -> dict[str, int]:
    """Pull until nothing is pending (at most ``max_rounds`` requests): each opened delivery
    goes to ``store`` and is acknowledged in the next request once ``store`` returned. A
    delivery whose ``store`` raises is not acknowledged (it comes back next run) and ends this
    run. Returns counts only."""
    settings = settings or get_settings()
    totals = {"rounds": 0, "received": 0, "stored": 0, "unopened": 0, "failed": 0}
    ack: list[uuid.UUID] = []
    for _ in range(int(relay_cfg()["max_rounds"])):
        result = pull_once(settings, ack, client=client)
        totals["rounds"] += 1
        if result is None:
            ack = []  # not delivered; those envelopes come again and are deduplicated
            break
        ack = []
        stop = False
        for env in result.envelopes:
            totals["received"] += 1
            if env.body is None:
                totals["unopened"] += 1
                ack.append(env.id)
                continue
            try:
                store(env.body)
            except Exception as exc:  # the envelope stays pending; the next run retries
                totals["failed"] += 1
                log.warning("fleet.whatsapp_relay.store_failed", error_type=type(exc).__name__)
                stop = True
                break
            totals["stored"] += 1
            ack.append(env.id)
        if stop:
            break
        if not result.envelopes:
            break
    if ack:
        # Acknowledge the last batch (best effort; if this fails the envelopes come again and
        # the school's inbox deduplicates them by event key).
        pull_once(settings, ack, client=client)
        totals["rounds"] += 1
    return totals


__all__ = [
    "PULL_PATH",
    "OpenedEnvelope",
    "PullResult",
    "RelayAnswerRejected",
    "RelayNotConfigured",
    "build_request",
    "open_envelopes",
    "pull_and_store",
    "pull_once",
    "verify_answer",
]
