"""Build and sign the Tally agent's release envelope (ADR-0079 §3). Release pipeline only.

    # release workflow (job edge-agent-msi), after the MSI is Authenticode-signed:
    uv run --locked --package sos-edge-agent python apps/edge-agent/installer/release_manifest.py \
        sign --msi dist/tally-agent/schoolos-tally-agent-2026.12.1-x64.msi --release 2026.12.1 \
        --base-url https://downloads.example.in/tally-agent --out dist/tally-agent/release.json

    # once, by the owner on a trusted PC (ADR-0079 "Release steps"):
    python apps/edge-agent/installer/release_manifest.py keygen --key-id rel-2026-1 --out key.txt

``sign`` reads the private key from the environment: ``SOS_RELEASE_SIGNING_KEY`` (base64 of the
raw 32-byte Ed25519 private key) and ``SOS_RELEASE_KEY_ID``. It never prints or writes the key.
It refuses an MSI whose name says unsigned, and after signing it verifies the envelope with the
keys pinned in the agent (``sos_edge_agent.release_keys``) so a manifest that agents would refuse
is never published. Exit codes: 0 ok, 1 refused (the message says why), 2 bad arguments.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from sos_edge_agent import __version__
from sos_edge_agent.release_keys import RELEASE_PUBLIC_KEYS
from sos_edge_agent.updates import (
    PRODUCT,
    RELEASE_FORMAT,
    SIGNING_CONTEXT,
    UpdateError,
    verify_envelope,
)

ENV_KEY = "SOS_RELEASE_SIGNING_KEY"
ENV_KEY_ID = "SOS_RELEASE_KEY_ID"


class Refused(Exception):
    pass


def _digest(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def manifest_bytes(
    *, msi: Path, release: str, base_url: str, version: str, released_at: dt.datetime
) -> bytes:
    if "unsigned" in msi.name:
        raise Refused("the MSI is not Authenticode-signed; schools are never offered it")
    if not base_url.startswith("https://") or base_url.endswith("/"):
        raise Refused("--base-url must be https://... without a trailing slash")
    sha256, size = _digest(msi)
    manifest = {
        "product": PRODUCT,
        "version": version,
        "release": release,
        "msi_url": f"{base_url}/{release}/{msi.name}",
        "sha256": sha256,
        "size": size,
        "released_at": released_at.isoformat(),
    }
    return json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode("utf-8")


def private_key(encoded: str) -> Ed25519PrivateKey:
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError as err:
        raise Refused(f"{ENV_KEY} is not base64") from err
    if len(raw) != 32:
        raise Refused(f"{ENV_KEY} must be the raw 32-byte Ed25519 private key, base64")
    return Ed25519PrivateKey.from_private_bytes(raw)


def sign(manifest: bytes, key: Ed25519PrivateKey, key_id: str) -> dict[str, str]:
    signature = key.sign(SIGNING_CONTEXT + manifest)
    return {
        "format": RELEASE_FORMAT,
        "key_id": key_id,
        "manifest": base64.b64encode(manifest).decode("ascii"),
        "signature": base64.b64encode(signature).decode("ascii"),
    }


def public_key_b64(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    return base64.b64encode(raw).decode("ascii")


def cmd_sign(
    args: argparse.Namespace, env: Mapping[str, str], pinned: Mapping[str, str]
) -> dict[str, str]:
    encoded, key_id = env.get(ENV_KEY, ""), env.get(ENV_KEY_ID, "")
    if not encoded or not key_id:
        raise Refused(f"{ENV_KEY} and {ENV_KEY_ID} must both be set")
    manifest = manifest_bytes(
        msi=args.msi,
        release=args.release,
        base_url=args.base_url,
        version=args.version or __version__,
        released_at=dt.datetime.now(dt.UTC).replace(microsecond=0),
    )
    envelope = sign(manifest, private_key(encoded), key_id)
    try:
        verify_envelope(envelope, pinned)
    except UpdateError as err:
        raise Refused(f"agents would refuse this manifest ({err.code})") from err
    return envelope


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="release_manifest.py")
    commands = parser.add_subparsers(dest="command", required=True)
    s = commands.add_parser("sign", help="sign the release envelope of a built MSI")
    s.add_argument("--msi", type=Path, required=True)
    s.add_argument("--release", required=True, help="the CalVer tag, e.g. 2026.12.1")
    s.add_argument("--base-url", required=True, help="https://<release storage>/tally-agent")
    s.add_argument("--version", default=None, help="default: the agent's own version")
    s.add_argument("--out", type=Path, required=True)
    k = commands.add_parser("keygen", help="create a release key pair (owner, once)")
    k.add_argument("--key-id", required=True)
    k.add_argument("--out", type=Path, required=True, help="private key file (keep it secret)")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    pinned: Mapping[str, str] | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "sign":
            envelope = cmd_sign(
                args,
                # The release tool on our own machine; the agent does not ship it.
                os.environ if env is None else env,  # nosemgrep: sos-env-outside-config
                RELEASE_PUBLIC_KEYS if pinned is None else pinned,
            )
            args.out.write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
            sys.stdout.write(f"Signed the release envelope for {args.msi.name}.\n")
            return 0
        key = Ed25519PrivateKey.generate()
        raw = key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        descriptor = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="ascii") as handle:
            handle.write(base64.b64encode(raw).decode("ascii") + "\n")
        sys.stdout.write(
            f"Private key written to {args.out} (put it in the {ENV_KEY} secret, then delete "
            f"the file). Pin this public key as {args.key_id!r}: {public_key_b64(key)}\n"
        )
        return 0
    except (Refused, OSError) as err:
        sys.stderr.write(f"release_manifest.py: {err}\n")
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
