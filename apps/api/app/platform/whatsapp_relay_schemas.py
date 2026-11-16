"""Schemas of the WhatsApp relay for dedicated hosts (FP-12; ADR-0070; FR-MSG-089..110).

Nothing here carries a phone number, a message or a name: the operator sees ids, a fingerprint
and counts; a pull carries ids and sealed bytes (base64) the control plane cannot open.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

WabaId = Annotated[str, StringConstraints(pattern=r"^[0-9]{5,32}$")]
# URL-safe base64 of a raw 32-byte X25519 public key, without padding.
PublicKeyB64 = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)


class RelayActivateIn(_In):
    """The school's WhatsApp Business Account id (Meta Business Manager, not personal data)."""

    waba_id: WabaId


class RelayRouteOut(_Out):
    """One dedicated deployment's relay, for the operator (ids, counts, a fingerprint)."""

    deployment_id: uuid.UUID
    tenant_id: uuid.UUID
    enabled: bool
    waba_id: str | None = None
    # The URL the host gives Meta as the WABA's callback override
    # (SOS_WHATSAPP_RELAY_CALLBACK_URL); the path alone while SOS_WEBHOOK_BASE_URL is unset.
    callback_url: str | None = None
    host_key_fingerprint: str | None = None
    host_key_registered_at: dt.datetime | None = None
    last_pull_at: dt.datetime | None = None
    pending: int = 0
    oldest_pending_at: dt.datetime | None = None
    server_enabled: bool = False
    # FR-DED-024: enabled, and the host has not pulled for whatsapp_relay.stale_after_seconds.
    stale: bool = False


class RelayRouteListItem(RelayRouteOut):
    """One dedicated deployment in the operator's relay list (FR-DED-023)."""

    school_name: str
    tenant_code: str
    deployment_status: str


class _HostIn(BaseModel):
    """What a dedicated host sends: unknown fields (a host one release newer) are ignored and
    never stored (FR-PLT-107; ADR-0015 amendment 2026-11-17)."""

    model_config = ConfigDict(extra="ignore", frozen=True)


class RelayPullIn(_HostIn):
    """A dedicated host's signed pull (``X-SOS-*`` headers, label ``rlq``)."""

    schema_version: Literal[1]
    deployment_id: uuid.UUID
    tenant_id: uuid.UUID
    sent_at: AwareDatetime
    nonce: uuid.UUID
    public_key: PublicKeyB64
    # Envelopes the host stored since its last pull; they are deleted now.
    ack: list[uuid.UUID] = Field(default_factory=list, max_length=100)


class RelayEnvelopeOut(_Out):
    id: uuid.UUID
    received_at: dt.datetime
    expires_at: dt.datetime
    # app.core.sealed v1, URL-safe base64; opens only with the host's private key and the AAD
    # "sos-wa-relay|<deployment id>|<envelope id>".
    sealed: str


class RelayPullOut(_Out):
    """The signed answer (label ``rla``): the pending envelopes, oldest first."""

    request_nonce: uuid.UUID
    received_at: dt.datetime
    key_fingerprint: str
    acknowledged: int = Field(ge=0)
    envelopes: list[RelayEnvelopeOut] = Field(default_factory=list)
    more: bool = False


__all__ = [
    "RelayActivateIn",
    "RelayEnvelopeOut",
    "RelayPullIn",
    "RelayPullOut",
    "RelayRouteListItem",
    "RelayRouteOut",
]
