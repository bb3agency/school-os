"""Ended sessions stop on the next request (ADR-0080 "Relation to ADR-0030"; FR-ACC-022; SEC-056).

An access token is checked with public keys alone and lives 10 minutes. When its session ends
(sign out, sign out everywhere, a new password, two-step reset, account switched off, a refresh
token that came back) its ``sid`` goes into Valkey for as long as any of its tokens could still be
accepted, and every principal dependency refuses it (401 ``session_ended``).

**Valkey down.** Reading fails closed (503), like the service token's replay store every request
passes first. Writing fails closed too: the change that ends sessions is refused (503) and rolled
back, so it never looks done while a token still works. One exception: a reused refresh token ends
its session in the database in any case (:func:`mark` with ``required=False``).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Final

from app.authz.kv import KVUnavailable, kv_store
from app.core.errors import ServiceUnavailable, Unauthenticated
from app.core.logging import get_logger
from app.identity.auth_config import auth_config

log = get_logger(__name__)

_PREFIX: Final = "sos:auth:ended:"
# The verifier's clock leeway (tokens.DEFAULT_LEEWAY) on both sides, and a margin.
_MARGIN_S: Final = 90


class SessionEnded(Unauthenticated):
    code, title = "session_ended", "Sign in again"

    def __init__(self) -> None:
        super().__init__("Your session has ended. Sign in again.")


def mark(session_ids: Iterable[uuid.UUID], *, required: bool = True) -> None:
    """Refuse the access tokens of these sessions from now on. Called before the commit that ends
    them (see the module docstring)."""
    ttl = auth_config().tokens.access_s + _MARGIN_S
    try:
        for session_id in session_ids:
            kv_store().set(f"{_PREFIX}{session_id}", b"1", ttl_s=ttl)
    except KVUnavailable:
        log.error("identity.ended_sessions.unavailable", outcome="write")
        if required:
            raise ServiceUnavailable() from None


def refuse_ended(session_id: str | None) -> None:
    """401 ``session_ended`` when the token's session was ended."""
    if session_id is None:
        return
    try:
        ended = kv_store().get(f"{_PREFIX}{session_id}") is not None
    except KVUnavailable:
        log.error("identity.ended_sessions.unavailable", outcome="read")
        raise ServiceUnavailable() from None
    if ended:
        raise SessionEnded()


__all__ = ["SessionEnded", "mark", "refuse_ended"]
