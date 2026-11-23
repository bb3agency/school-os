"""The release-signing public keys this agent trusts (ADR-0079 §2). Pinned in the code.

``key id -> base64 of the raw 32-byte Ed25519 public key``. The matching private key exists only
in the release pipeline's secrets (GitHub environment ``production``, secret
``TALLY_AGENT_RELEASE_SIGNING_KEY``); it is never in this repository. The same map is in
``apps/api/app/tally/config.yaml`` (``updates.public_keys``) and a test keeps the two equal.

**Empty until the owner creates the release key pair** (ADR-0079 "Release steps"). With no key
pinned the agent trusts no release: it never reports an update as available and never downloads
or installs anything. Adding or replacing a key is a reviewed change shipped in a new MSI, which
schools install by hand the first time.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

RELEASE_PUBLIC_KEYS: Final[Mapping[str, str]] = {}

__all__ = ["RELEASE_PUBLIC_KEYS"]
