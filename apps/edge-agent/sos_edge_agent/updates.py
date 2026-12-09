"""The signed update channel (ADR-0079; FR-TALLY-046..060).

Notify only by default; install only when the school switched on automatic updates for this PC.

**Release envelope** (served by SchoolOS on the signed route ``GET /api/v1/edge/tally/release``,
copied there from the release pipeline; SchoolOS cannot forge one)::

    {"format": "sos-agent-release-v1", "key_id": "...",
     "manifest": base64(manifest bytes), "signature": base64(Ed25519 signature)}

The signature covers ``SIGNING_CONTEXT + manifest bytes``. The manifest is JSON with ``product``
(``schoolos-tally-agent``), ``version`` (the agent's ``MAJOR.MINOR.PATCH``), ``release`` (the
CalVer tag), ``msi_url`` (HTTPS, our release storage), ``sha256`` and ``size`` of the MSI and
``released_at``. The JSON is parsed only after the signature verifies with a key pinned in
:mod:`.release_keys`.

Steps, each refusing with a code that is safe to log (``UpdateError.code``):

1. :func:`verify_envelope`: format, pinned key id, Ed25519 signature, then the manifest's fields.
2. :func:`is_newer`: never a downgrade and never the same version again.
3. The service (:class:`Updater`, as the agent's own account) records "update available" in
   ``update.toml``; with automatic updates on it downloads the MSI into the updates folder
   (:func:`download`: HTTPS, no redirects, size cap, SHA-256 on the fly) and keeps it only when
   the size and the hash match the signed manifest. With automatic updates off it deletes any
   staged download.
4. :func:`apply_staged` (``tally-agent.cmd apply-update``, run by the MSI's scheduled task as
   SYSTEM, or by an administrator): copies the staged MSI and envelope into a fresh private
   folder, verifies the signature, the version and the hash AGAIN on that copy (the folder the
   service writes is not trusted), then starts ``msiexec /i <copy> /qn /norestart`` detached and
   exits, so the installer can replace this program's files. It only reads the updates folder.
   The MSI applied last and the one before it are kept (``installed`` and ``previous`` in the
   SYSTEM-only apply folder) for a manual rollback (README).

Nothing personal is involved: the manifest names a version and a file. Logs carry codes only.
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
import hashlib
import json
import logging
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Final, Protocol
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from sos_edge_agent.client import USER_AGENT, AgentError
from sos_edge_agent.config import quote, write_atomic

log = logging.getLogger("sos_edge_agent")

RELEASE_FORMAT: Final = "sos-agent-release-v1"
SIGNING_CONTEXT: Final = b"SOS-AGENT-RELEASE-V1\n"
"""Domain separation: a signature over these bytes can never be mistaken for another use."""
PRODUCT: Final = "schoolos-tally-agent"
MAX_ENVELOPE_BYTES: Final = 16 * 1024
MAX_MSI_BYTES: Final = 200 * 1024 * 1024
DOWNLOAD_TIMEOUT_S: Final = 120.0
CHUNK_BYTES: Final = 64 * 1024
STATE_NAME: Final = "update.toml"
ENVELOPE_NAME: Final = "release.json"
STAGED: Final = "staged"
INSTALLED: Final = "installed"
PREVIOUS: Final = "previous"
DEFAULT_CHECK_HOURS: Final = 24
_VERSION = re.compile(r"^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,6}$")
_RELEASE = re.compile(r"^20[0-9]{2}\.(1[0-2]|[1-9])\.[0-9]{1,3}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_KEY_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_MSI_NAME = re.compile(r"^schoolos-tally-agent-[0-9][0-9.]{4,14}-x64\.msi$")


class UpdateError(AgentError):
    """A release was refused; ``code`` names why (never data from the release itself)."""

    code = "update_refused"

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class ReleaseManifest:
    product: str
    version: str
    release: str
    msi_url: str
    sha256: str
    size: int
    released_at: dt.datetime

    @property
    def msi_name(self) -> str:
        return urlsplit(self.msi_url).path.rsplit("/", 1)[-1]


def version_tuple(value: str) -> tuple[int, int, int]:
    if not _VERSION.match(value):
        raise UpdateError("release_malformed")
    major, minor, patch = (int(p) for p in value.split("."))
    return major, minor, patch


def is_newer(candidate: str, current: str) -> bool:
    """Strictly newer: an equal or older version is never installed (no downgrade)."""
    return version_tuple(candidate) > version_tuple(current)


# --- 1. signature, then fields -----------------------------------------------------------------


def _b64(value: object) -> bytes:
    if not isinstance(value, str) or not value:
        raise UpdateError("release_malformed")
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as err:
        raise UpdateError("release_malformed") from err


def _public_key(key_id: str, keys: Mapping[str, str]) -> Ed25519PublicKey:
    if not keys:
        raise UpdateError("release_channel_unconfigured")
    raw = keys.get(key_id)
    if raw is None:
        raise UpdateError("release_key_unknown")
    data = _b64(raw)
    if len(data) != 32:  # a mistake in the pinned map, never in the release
        raise UpdateError("release_key_invalid")
    return Ed25519PublicKey.from_public_bytes(data)


def verify_envelope(envelope: object, keys: Mapping[str, str]) -> ReleaseManifest:
    """The manifest inside ``envelope``, or :class:`UpdateError`. The signature is checked
    before any byte of the manifest is parsed."""
    if not isinstance(envelope, Mapping):
        raise UpdateError("release_malformed")
    if envelope.get("format") != RELEASE_FORMAT:
        raise UpdateError("release_format_unknown")
    key_id = envelope.get("key_id")
    if not isinstance(key_id, str) or not _KEY_ID.match(key_id):
        raise UpdateError("release_malformed")
    public = _public_key(key_id, keys)
    manifest = _b64(envelope.get("manifest"))
    signature = _b64(envelope.get("signature"))
    if len(manifest) > MAX_ENVELOPE_BYTES or len(signature) != 64:
        raise UpdateError("release_signature_invalid")
    try:
        public.verify(signature, SIGNING_CONTEXT + manifest)
    except InvalidSignature as err:
        raise UpdateError("release_signature_invalid") from err
    return parse_manifest(manifest)


def parse_manifest(data: bytes) -> ReleaseManifest:
    """Fields of a manifest whose signature already verified (strict: unknown keys refused, so
    a field the agent does not understand is never silently ignored)."""
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as err:
        raise UpdateError("release_malformed") from err
    expected = {"product", "version", "release", "msi_url", "sha256", "size", "released_at"}
    if not isinstance(raw, dict) or set(raw) != expected:
        raise UpdateError("release_malformed")
    if raw["product"] != PRODUCT:
        raise UpdateError("release_wrong_product")
    version, release, url = raw["version"], raw["release"], raw["msi_url"]
    sha256, size, released = raw["sha256"], raw["size"], raw["released_at"]
    if not isinstance(version, str) or not _VERSION.match(version):
        raise UpdateError("release_malformed")
    if not isinstance(release, str) or not _RELEASE.match(release):
        raise UpdateError("release_malformed")
    if not isinstance(sha256, str) or not _SHA256.match(sha256):
        raise UpdateError("release_malformed")
    if type(size) is not int or not 0 < size <= MAX_MSI_BYTES:
        raise UpdateError("release_malformed")
    if not isinstance(url, str):
        raise UpdateError("release_malformed")
    parts = urlsplit(url)
    name = parts.path.rsplit("/", 1)[-1]
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or not _MSI_NAME.match(name)
    ):
        raise UpdateError("release_url_refused")
    try:
        at = dt.datetime.fromisoformat(str(released))
    except ValueError as err:
        raise UpdateError("release_malformed") from err
    if at.tzinfo is None:
        raise UpdateError("release_malformed")
    return ReleaseManifest(PRODUCT, version, release, url, sha256, size, at)


# --- 3. download and staging (the service) ----------------------------------------------------


class Fetch(Protocol):
    def __call__(self, url: str) -> Any:
        """A context manager yielding a readable binary response (``read(n)``)."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def urllib_fetch(url: str) -> Any:
    """HTTPS GET with the system trust store, no redirects, a timeout."""
    if urlsplit(url).scheme != "https":
        raise UpdateError("release_url_refused")
    opener = urllib.request.build_opener(
        _NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context())
    )
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    return opener.open(request, timeout=DOWNLOAD_TIMEOUT_S)


def file_digest(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_BYTES):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def check_file(path: Path, manifest: ReleaseManifest) -> None:
    sha256, size = file_digest(path)
    if size != manifest.size:
        raise UpdateError("release_size_mismatch")
    if sha256 != manifest.sha256:
        raise UpdateError("release_hash_mismatch")


def download(manifest: ReleaseManifest, target: Path, fetch: Fetch = urllib_fetch) -> None:
    """Download the MSI to ``target``; keep it only when size and SHA-256 match the manifest."""
    partial = target.with_name(target.name + ".partial")
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    try:
        with fetch(manifest.msi_url) as response, partial.open("wb") as out:
            status = getattr(response, "status", 200)
            if status != 200:
                raise UpdateError("release_download_failed")
            while chunk := response.read(CHUNK_BYTES):
                size += len(chunk)
                if size > manifest.size:
                    raise UpdateError("release_size_mismatch")
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if size != manifest.size:
            raise UpdateError("release_size_mismatch")
        if digest.hexdigest() != manifest.sha256:
            raise UpdateError("release_hash_mismatch")
        os.replace(partial, target)
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        partial.unlink(missing_ok=True)
        raise UpdateError("release_download_failed") from err
    except UpdateError:
        partial.unlink(missing_ok=True)
        raise


@dataclass(frozen=True, slots=True)
class UpdateState:
    """``update.toml`` in the state folder: what ``status`` shows. No secrets, no personal data."""

    checked_at: dt.datetime | None = None
    available: str | None = None
    staged: str | None = None
    auto_update: bool = False
    last_error: str | None = None


def save_state(path: Path, state: UpdateState) -> None:
    lines = ["# SchoolOS Tally agent update check (ADR-0079). Written by the service."]
    if state.checked_at is not None:
        lines.append(f"checked_at = {quote(state.checked_at.isoformat())}")
    if state.available is not None:
        lines.append(f"available = {quote(state.available)}")
    if state.staged is not None:
        lines.append(f"staged = {quote(state.staged)}")
    lines.append(f"auto_update = {'true' if state.auto_update else 'false'}")
    if state.last_error is not None:
        lines.append(f"last_error = {quote(state.last_error)}")
    write_atomic(path, ("\n".join(lines) + "\n").encode("utf-8"))


def load_state(path: Path) -> UpdateState:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        checked = raw.get("checked_at")
        return UpdateState(
            checked_at=dt.datetime.fromisoformat(str(checked)) if checked else None,
            available=str(raw["available"]) if raw.get("available") else None,
            staged=str(raw["staged"]) if raw.get("staged") else None,
            auto_update=raw.get("auto_update") is True,
            last_error=str(raw["last_error"])[:64] if raw.get("last_error") else None,
        )
    except (OSError, ValueError, tomllib.TOMLDecodeError):
        return UpdateState()


def default_updates_dir(state_dir: Path) -> Path:
    """``ProgramData\\SchoolOS\\TallyAgent-updates`` next to the state folder: the service writes
    it, the SYSTEM task reads it; the state folder (device key) stays closed to SYSTEM."""
    return state_dir.parent / f"{state_dir.name}-updates"


def _clear(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)


class Updater:
    """The service side: ask, verify, record, and (automatic updates on) download and stage."""

    def __init__(
        self,
        state_dir: Path,
        current_version: str,
        *,
        keys: Mapping[str, str],
        updates_dir: Path | None = None,
        fetch: Fetch = urllib_fetch,
        now: Callable[[], dt.datetime] | None = None,
    ) -> None:
        self.state_path = state_dir / STATE_NAME
        self.updates_dir = updates_dir or default_updates_dir(state_dir)
        self.current = current_version
        self.keys = keys
        self.fetch = fetch
        self._now = now or (lambda: dt.datetime.now(dt.UTC))
        self.check_every = dt.timedelta(hours=DEFAULT_CHECK_HOURS)
        self._last_check: dt.datetime | None = None

    def due(self) -> bool:
        return self._last_check is None or self._now() - self._last_check >= self.check_every

    def check(self, answer: Mapping[str, Any]) -> UpdateState:
        """Act on the server's answer to ``GET /release``. Never raises for a refused release:
        the refusal is recorded (``last_error``) and syncing goes on."""
        now = self._now()
        self._last_check = now
        hours = answer.get("check_interval_hours")
        if type(hours) is int and 1 <= hours <= 168:
            self.check_every = dt.timedelta(hours=hours)
        auto = answer.get("auto_update") is True
        envelope = answer.get("release")
        staged_dir = self.updates_dir / STAGED
        state = UpdateState(checked_at=now, auto_update=auto)
        if not auto:
            _clear(staged_dir)  # switched off: nothing waits to be installed
        if envelope is None:
            _clear(staged_dir)
            save_state(self.state_path, state)
            return state
        try:
            manifest = verify_envelope(envelope, self.keys)
            if not is_newer(manifest.version, self.current):
                _clear(staged_dir)
                save_state(self.state_path, state)
                return state
            state = UpdateState(checked_at=now, available=manifest.version, auto_update=auto)
            if auto:
                self._stage(manifest, envelope)
                state = UpdateState(
                    checked_at=now,
                    available=manifest.version,
                    staged=manifest.version,
                    auto_update=True,
                )
        except UpdateError as err:
            log.warning("tally.update.refused", extra={"code": err.code})
            state = UpdateState(
                checked_at=now,
                available=state.available,
                auto_update=auto,
                last_error=err.code,
            )
        save_state(self.state_path, state)
        if state.available:
            code = "staged" if state.staged else "available"
            log.info("tally.update.found", extra={"code": code})
        return state

    def _stage(self, manifest: ReleaseManifest, envelope: object) -> None:
        staged = self.updates_dir / STAGED
        msi = staged / manifest.msi_name
        existing = staged / ENVELOPE_NAME
        if msi.is_file() and existing.is_file():
            try:
                same = verify_envelope(json.loads(existing.read_bytes()), self.keys) == manifest
                if same:
                    check_file(msi, manifest)
                    return
            except (UpdateError, ValueError, OSError):
                pass
        _clear(staged)
        download(manifest, msi, self.fetch)
        write_atomic(staged / ENVELOPE_NAME, json.dumps(envelope).encode("utf-8"))


# --- 4. installing (SYSTEM task or an administrator) ------------------------------------------


Runner = Callable[[Sequence[str]], None]


def _detached(command: Sequence[str]) -> None:  # pragma: no cover - Windows only
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(  # noqa: S603 - fixed program, arguments from a verified manifest
        list(command), creationflags=flags, close_fds=True
    )


def msiexec_path() -> str:
    # Windows' own variable; the agent has no app.core.config (ADR-0032).
    root = os.environ.get("SYSTEMROOT") or r"C:\Windows"  # nosemgrep: sos-env-outside-config
    return str(Path(root) / "System32" / "msiexec.exe")


@contextmanager
def _private_dir() -> Iterator[Path]:
    path = Path(tempfile.mkdtemp(prefix="sos-tally-update-"))
    try:
        yield path
    except BaseException:
        shutil.rmtree(path, ignore_errors=True)
        raise


def _copy(source: Path, target: Path, limit: int) -> None:
    with source.open("rb") as src, target.open("wb") as dst:
        copied = 0
        while chunk := src.read(CHUNK_BYTES):
            copied += len(chunk)
            if copied > limit:
                raise UpdateError("release_size_mismatch")
            dst.write(chunk)


def _read_limited(handle: IO[bytes], limit: int) -> bytes:
    data = handle.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("release_malformed")
    return data


def apply_staged(
    updates_dir: Path,
    current_version: str,
    *,
    keys: Mapping[str, str],
    keep_dir: Path,
    runner: Runner = _detached,
    work_dir: Callable[[], Any] = _private_dir,
) -> ReleaseManifest | None:
    r"""Install the staged release, verified again on a private copy. ``None`` when nothing is
    staged; :class:`UpdateError` when the staged files do not verify.

    ``updates_dir`` is written by the service's account, so this (SYSTEM or administrator) code
    only READS it, with bounded reads into a private folder: it never deletes, moves or writes
    there (a link planted there must not turn into a privileged write or delete). The service
    clears a refused or installed download at its next check. The verified copy is also kept in
    ``keep_dir`` (``installed``, and the one before it as ``previous``) for a manual rollback;
    ``keep_dir`` must be a folder only SYSTEM and administrators can write
    (``ProgramData\SchoolOS\TallyAgent-apply``, created by the MSI)."""
    staged = updates_dir / STAGED
    envelope_path = staged / ENVELOPE_NAME
    if not envelope_path.is_file():
        return None
    with work_dir() as private:
        with envelope_path.open("rb") as handle:
            raw = _read_limited(handle, MAX_ENVELOPE_BYTES * 2)
        try:
            envelope = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as err:
            raise UpdateError("release_malformed") from err
        manifest = verify_envelope(envelope, keys)
        if not is_newer(manifest.version, current_version):
            raise UpdateError("release_not_newer")
        source = staged / manifest.msi_name
        if not source.is_file():
            raise UpdateError("release_not_staged")
        copy = private / manifest.msi_name
        _copy(source, copy, manifest.size)
        check_file(copy, manifest)
        _keep_for_rollback(keep_dir, copy)
        log_path = private / "msiexec.log"
        runner([msiexec_path(), "/i", str(copy), "/qn", "/norestart", "/l*v", str(log_path)])
        log.info("tally.update.installing", extra={"code": manifest.version})
        return manifest


def _keep_for_rollback(keep_dir: Path, verified: Path) -> None:
    """``installed`` (the MSI being applied) and ``previous`` (the one before) are kept."""
    installed = keep_dir / INSTALLED
    previous = keep_dir / PREVIOUS
    if installed.exists():
        _clear(previous)
        os.replace(installed, previous)
    installed.mkdir(parents=True)
    shutil.copyfile(verified, installed / verified.name)


def kept_msi(keep_dir: Path, which: str) -> Path | None:
    folder = keep_dir / which
    if not folder.is_dir():
        return None
    found = sorted(p for p in folder.glob("*.msi") if p.is_file())
    return found[-1] if found else None


__all__ = [
    "PRODUCT",
    "RELEASE_FORMAT",
    "SIGNING_CONTEXT",
    "ReleaseManifest",
    "UpdateError",
    "UpdateState",
    "Updater",
    "apply_staged",
    "check_file",
    "default_updates_dir",
    "download",
    "is_newer",
    "kept_msi",
    "load_state",
    "parse_manifest",
    "save_state",
    "verify_envelope",
]
