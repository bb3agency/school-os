"""The agent release SchoolOS offers to edge agents (ADR-0079; FR-TALLY-046..060). Pure.

``agent_release.json`` (next to this file) holds ``{"envelope": null}`` or the signed envelope the
release pipeline produced (``apps/edge-agent/installer/release_manifest.py``), copied in by a
reviewed change: offering a release to schools is a person's decision, not a side effect of a
tag. SchoolOS relays the envelope unchanged; the agent verifies it with the keys pinned in its
own code, so SchoolOS (or anyone who controls it) cannot make an agent install anything else.

SchoolOS checks it too, with the same keys (``config.yaml`` ``updates.public_keys``), only so it
never offers an envelope that agents would refuse and can show "update available" on the Tally
connector screen. An envelope that does not verify is not offered (and a test fails).
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any, Final

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.tally.config import rules, version_tuple

RELEASE_FORMAT: Final = "sos-agent-release-v1"
SIGNING_CONTEXT: Final = b"SOS-AGENT-RELEASE-V1\n"
"""Must match ``sos_edge_agent.updates.SIGNING_CONTEXT`` (a test pins both)."""
PRODUCT: Final = "schoolos-tally-agent"
_VERSION = re.compile(r"^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,6}$")


@dataclass(frozen=True, slots=True)
class OfferedRelease:
    version: str
    release: str
    envelope: Mapping[str, str]


def _b64(value: object) -> bytes | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return None


def verify(envelope: object, keys: Mapping[str, str]) -> OfferedRelease | None:
    """The release in ``envelope`` when its signature verifies with a pinned key, else None."""
    if not isinstance(envelope, Mapping) or envelope.get("format") != RELEASE_FORMAT:
        return None
    raw_key = keys.get(str(envelope.get("key_id")))
    public = _b64(raw_key)
    manifest = _b64(envelope.get("manifest"))
    signature = _b64(envelope.get("signature"))
    if public is None or len(public) != 32 or manifest is None or signature is None:
        return None
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, SIGNING_CONTEXT + manifest)
        data: Any = json.loads(manifest.decode("utf-8"))
    except (InvalidSignature, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("product") != PRODUCT:
        return None
    version, release = data.get("version"), data.get("release")
    if not isinstance(version, str) or not _VERSION.match(version) or not isinstance(release, str):
        return None
    clean = {k: str(envelope[k]) for k in ("format", "key_id", "manifest", "signature")}
    return OfferedRelease(version=version, release=release, envelope=clean)


def load_envelope() -> object:
    text = resources.files("app.tally").joinpath("agent_release.json").read_text("utf-8")
    raw = json.loads(text)
    return raw.get("envelope") if isinstance(raw, dict) else None


@lru_cache(maxsize=1)
def offered() -> OfferedRelease | None:
    """The release offered to agents, or None (no envelope, no key pinned, or it does not
    verify)."""
    return verify(load_envelope(), rules().updates.public_keys)


def update_available(agent_version: str | None) -> str | None:
    """The offered version when it is newer than ``agent_version`` (never a downgrade)."""
    release = offered()
    if release is None or agent_version is None or not _VERSION.match(agent_version):
        return None
    if version_tuple(release.version) <= version_tuple(agent_version):
        return None
    return release.version


__all__ = [
    "PRODUCT",
    "RELEASE_FORMAT",
    "SIGNING_CONTEXT",
    "OfferedRelease",
    "load_envelope",
    "offered",
    "update_available",
    "verify",
]
