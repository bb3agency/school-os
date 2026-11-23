"""The signed update channel (ADR-0079; FR-TALLY-046..060). Synthetic files only.

Every key here is a throwaway Ed25519 key generated in the test; the release key's private half
exists only in the release pipeline's secrets.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import importlib.util
import io
import json
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from sos_edge_agent import __version__, cli, client, release_keys, sync
from sos_edge_agent import updates as U  # noqa: N812
from sos_edge_agent.config import AgentConfig
from sos_edge_agent.credentials import InsecureFileStore

from .conftest import DEVICE, SECRET, TENANT, FakeServer, FakeTally

AGENT = Path(__file__).resolve().parents[1]
REPO = AGENT.parents[1]
KEY_ID = "rel-test-1"
MSI = b"synthetic MSI bytes " * 512
NOW = dt.datetime(2026, 11, 23, 9, 0, tzinfo=dt.UTC)


def _public(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    return base64.b64encode(raw).decode()


@pytest.fixture
def key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture
def keys(key: Ed25519PrivateKey) -> dict[str, str]:
    return {KEY_ID: _public(key)}


def _manifest(**changes: Any) -> dict[str, Any]:
    manifest = {
        "product": "schoolos-tally-agent",
        "version": "0.2.0",
        "release": "2026.12.1",
        "msi_url": "https://downloads.synthetic.test/tally-agent/2026.12.1/"
        "schoolos-tally-agent-2026.12.1-x64.msi",
        "sha256": hashlib.sha256(MSI).hexdigest(),
        "size": len(MSI),
        "released_at": "2026-12-01T05:00:00+00:00",
    }
    manifest.update(changes)
    return manifest


def _envelope(
    key: Ed25519PrivateKey, manifest: Any = None, *, key_id: str = KEY_ID
) -> dict[str, str]:
    data = json.dumps(manifest if manifest is not None else _manifest()).encode()
    return {
        "format": "sos-agent-release-v1",
        "key_id": key_id,
        "manifest": base64.b64encode(data).decode(),
        "signature": base64.b64encode(key.sign(U.SIGNING_CONTEXT + data)).decode(),
    }


class _Response(io.BytesIO):
    status = 200


def _fetch(body: bytes = MSI, calls: list[str] | None = None) -> Any:
    @contextmanager
    def fetch(url: str) -> Iterator[_Response]:
        if calls is not None:
            calls.append(url)
        yield _Response(body)

    return fetch


def _updater(
    tmp_path: Path, keys: dict[str, str], *, fetch: Any = None, current: str = "0.1.0"
) -> U.Updater:
    return U.Updater(
        tmp_path / "TallyAgent",
        current,
        keys=keys,
        fetch=fetch or _fetch(),
        now=lambda: NOW,
    )


# --- verification ------------------------------------------------------------------------------


def test_FR_TALLY_047_a_signed_manifest_verifies(
    key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    manifest = U.verify_envelope(_envelope(key), keys)
    assert (manifest.version, manifest.release, manifest.size) == ("0.2.0", "2026.12.1", len(MSI))
    assert manifest.msi_name == "schoolos-tally-agent-2026.12.1-x64.msi"


def test_FR_TALLY_047_a_tampered_manifest_is_refused(
    key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    envelope = _envelope(key)
    tampered = json.dumps(
        _manifest(msi_url="https://evil.synthetic.test/x/schoolos-tally-agent-2026.12.1-x64.msi")
    )
    envelope["manifest"] = base64.b64encode(tampered.encode()).decode()
    with pytest.raises(U.UpdateError) as err:
        U.verify_envelope(envelope, keys)
    assert err.value.code == "release_signature_invalid"
    flipped = _envelope(key)
    sig = bytearray(base64.b64decode(flipped["signature"]))
    sig[0] ^= 1
    flipped["signature"] = base64.b64encode(bytes(sig)).decode()
    with pytest.raises(U.UpdateError, match="release_signature_invalid"):
        U.verify_envelope(flipped, keys)


def test_FR_TALLY_047_a_signature_by_another_key_is_refused(keys: dict[str, str]) -> None:
    other = Ed25519PrivateKey.generate()
    with pytest.raises(U.UpdateError) as err:
        U.verify_envelope(_envelope(other), keys)
    assert err.value.code == "release_signature_invalid"
    with pytest.raises(U.UpdateError) as unknown:
        U.verify_envelope(_envelope(other, key_id="rel-other"), keys)
    assert unknown.value.code == "release_key_unknown"


def test_FR_TALLY_047_no_pinned_key_means_no_release_is_trusted(key: Ed25519PrivateKey) -> None:
    with pytest.raises(U.UpdateError) as err:
        U.verify_envelope(_envelope(key), {})
    assert err.value.code == "release_channel_unconfigured"


def test_FR_TALLY_047_the_signature_covers_the_domain_separated_bytes(
    key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    data = json.dumps(_manifest()).encode()
    envelope = _envelope(key)
    envelope["signature"] = base64.b64encode(key.sign(data)).decode()  # no context prefix
    with pytest.raises(U.UpdateError, match="release_signature_invalid"):
        U.verify_envelope(envelope, keys)


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"product": "other-agent"}, "release_wrong_product"),
        ({"version": "0.2"}, "release_malformed"),
        ({"sha256": "ABC"}, "release_malformed"),
        ({"size": 0}, "release_malformed"),
        ({"size": True}, "release_malformed"),
        ({"released_at": "2026-12-01T05:00:00"}, "release_malformed"),
        (
            {"msi_url": "http://downloads.synthetic.test/t/schoolos-tally-agent-2026.12.1-x64.msi"},
            "release_url_refused",
        ),
        (
            {
                "msi_url": "https://downloads.synthetic.test/t/schoolos-tally-agent-2026.12.1-x64-unsigned.msi"
            },
            "release_url_refused",
        ),
        (
            {
                "msi_url": "https://u:p@downloads.synthetic.test/schoolos-tally-agent-2026.12.1-x64.msi"
            },
            "release_url_refused",
        ),
        ({"msi_url": "https://downloads.synthetic.test/run.exe"}, "release_url_refused"),
        ({"extra": 1}, "release_malformed"),
    ],
)
def test_FR_TALLY_047_signed_but_unacceptable_fields_are_refused(
    key: Ed25519PrivateKey, keys: dict[str, str], changes: dict[str, Any], code: str
) -> None:
    with pytest.raises(U.UpdateError) as err:
        U.verify_envelope(_envelope(key, _manifest(**changes)), keys)
    assert err.value.code == code


def test_FR_TALLY_048_never_a_downgrade_or_the_same_version() -> None:
    assert U.is_newer("0.2.0", "0.1.9")
    assert U.is_newer("0.10.0", "0.9.0")  # numeric, not text
    assert not U.is_newer("0.1.0", "0.1.0")
    assert not U.is_newer("0.0.9", "0.1.0")


# --- the service: notify only by default ------------------------------------------------------


def test_FR_TALLY_049_notify_only_by_default_downloads_nothing(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    calls: list[str] = []
    updater = _updater(tmp_path, keys, fetch=_fetch(calls=calls))
    state = updater.check({"release": _envelope(key), "auto_update": False})
    assert (state.available, state.staged, state.auto_update) == ("0.2.0", None, False)
    assert calls == []
    assert not (updater.updates_dir / U.STAGED).exists()
    assert U.load_state(updater.state_path).available == "0.2.0"
    # a missing switch is "off" too
    assert updater.check({"release": _envelope(key)}).staged is None


def test_FR_TALLY_049_a_downgrade_offer_is_not_reported(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    updater = _updater(tmp_path, keys, current="0.3.0")
    state = updater.check({"release": _envelope(key), "auto_update": True})
    assert (state.available, state.staged, state.last_error) == (None, None, None)


def test_FR_TALLY_050_automatic_updates_download_and_verify(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    calls: list[str] = []
    updater = _updater(tmp_path, keys, fetch=_fetch(calls=calls))
    state = updater.check({"release": _envelope(key), "auto_update": True})
    assert (state.available, state.staged) == ("0.2.0", "0.2.0")
    staged = updater.updates_dir / U.STAGED
    assert (staged / "schoolos-tally-agent-2026.12.1-x64.msi").read_bytes() == MSI
    assert (staged / U.ENVELOPE_NAME).is_file()
    # the next check finds it already staged and downloads nothing again
    updater.check({"release": _envelope(key), "auto_update": True})
    assert len(calls) == 1
    # switched off: the staged download is deleted, the notice stays
    off = updater.check({"release": _envelope(key), "auto_update": False})
    assert (off.available, off.staged) == ("0.2.0", None)
    assert not staged.exists()


def test_FR_TALLY_050_a_download_with_the_wrong_hash_or_size_is_deleted(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    bad = MSI[:-1] + b"X"
    updater = _updater(tmp_path, keys, fetch=_fetch(bad))
    state = updater.check({"release": _envelope(key), "auto_update": True})
    assert (state.available, state.staged, state.last_error) == (
        "0.2.0",
        None,
        "release_hash_mismatch",
    )
    assert not any((updater.updates_dir / U.STAGED).glob("*"))
    longer = _updater(tmp_path, keys, fetch=_fetch(MSI + b"more"))
    assert longer.check({"release": _envelope(key), "auto_update": True}).last_error == (
        "release_size_mismatch"
    )


def test_FR_TALLY_050_a_tampered_envelope_is_recorded_and_nothing_is_fetched(
    tmp_path: Path, keys: dict[str, str]
) -> None:
    calls: list[str] = []
    updater = _updater(tmp_path, keys, fetch=_fetch(calls=calls))
    other = Ed25519PrivateKey.generate()
    state = updater.check({"release": _envelope(other), "auto_update": True})
    assert (state.available, state.last_error) == (None, "release_signature_invalid")
    assert calls == []


# --- installing (SYSTEM task / administrator) ---------------------------------------------------


@contextmanager
def _work(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "private"
    path.mkdir()
    yield path


def _stage(tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str]) -> U.Updater:
    updater = _updater(tmp_path, keys)
    assert updater.check({"release": _envelope(key), "auto_update": True}).staged == "0.2.0"
    return updater


def test_FR_TALLY_051_apply_verifies_a_private_copy_then_runs_msiexec(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    updater = _stage(tmp_path, key, keys)
    ran: list[Sequence[str]] = []
    manifest = U.apply_staged(
        updater.updates_dir,
        "0.1.0",
        keys=keys,
        runner=ran.append,
        keep_dir=tmp_path / "apply",
        work_dir=lambda: _work(tmp_path),
    )
    assert manifest is not None
    assert manifest.version == "0.2.0"
    (command,) = ran
    assert command[0].lower().endswith("msiexec.exe")
    assert command[1:2] == ["/i"]
    assert "/qn" in command
    assert "/norestart" in command
    assert Path(command[2]).parent == tmp_path / "private"  # the verified copy, not the staged file
    assert (tmp_path / "private" / manifest.msi_name).read_bytes() == MSI
    kept = U.kept_msi(tmp_path / "apply", U.INSTALLED)
    assert kept is not None
    assert kept.read_bytes() == MSI
    assert (updater.updates_dir / U.STAGED).exists()  # only read, never changed


def test_FR_TALLY_051_a_staged_file_changed_after_download_is_refused(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    updater = _stage(tmp_path, key, keys)
    msi = updater.updates_dir / U.STAGED / "schoolos-tally-agent-2026.12.1-x64.msi"
    msi.write_bytes(MSI[:-1] + b"Y")  # same size, other bytes
    ran: list[Sequence[str]] = []
    with pytest.raises(U.UpdateError) as err:
        U.apply_staged(
            updater.updates_dir,
            "0.1.0",
            keys=keys,
            runner=ran.append,
            keep_dir=tmp_path / "apply",
            work_dir=lambda: _work(tmp_path),
        )
    assert err.value.code == "release_hash_mismatch"
    assert ran == []
    assert (updater.updates_dir / U.STAGED).exists()  # only read, never changed


def test_FR_TALLY_051_a_staged_envelope_swapped_for_another_keys_is_refused(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    updater = _stage(tmp_path, key, keys)
    other = Ed25519PrivateKey.generate()
    (updater.updates_dir / U.STAGED / U.ENVELOPE_NAME).write_text(json.dumps(_envelope(other)))
    ran: list[Sequence[str]] = []
    with pytest.raises(U.UpdateError, match="release_signature_invalid"):
        U.apply_staged(
            updater.updates_dir,
            "0.1.0",
            keys=keys,
            runner=ran.append,
            keep_dir=tmp_path / "apply",
            work_dir=lambda: _work(tmp_path),
        )
    assert ran == []


def test_FR_TALLY_051_apply_refuses_a_downgrade(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    updater = _stage(tmp_path, key, keys)
    ran: list[Sequence[str]] = []
    with pytest.raises(U.UpdateError, match="release_not_newer"):
        U.apply_staged(
            updater.updates_dir,
            "0.2.0",
            keys=keys,
            runner=ran.append,
            keep_dir=tmp_path / "apply",
            work_dir=lambda: _work(tmp_path),
        )
    assert ran == []


def test_FR_TALLY_052_the_last_two_applied_msis_are_kept_for_rollback(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    updater = _stage(tmp_path, key, keys)
    U.apply_staged(
        updater.updates_dir,
        "0.1.0",
        keys=keys,
        runner=lambda c: None,
        keep_dir=tmp_path / "apply",
        work_dir=lambda: _work(tmp_path),
    )
    newer = MSI + b" v3"
    manifest = _manifest(
        version="0.3.0",
        release="2027.1.1",
        msi_url="https://downloads.synthetic.test/tally-agent/2027.1.1/schoolos-tally-agent-2027.1.1-x64.msi",
        sha256=hashlib.sha256(newer).hexdigest(),
        size=len(newer),
    )
    second = _updater(tmp_path, keys, fetch=_fetch(newer), current="0.2.0")
    assert (
        second.check({"release": _envelope(key, manifest), "auto_update": True}).staged == "0.3.0"
    )
    (tmp_path / "private2").mkdir()

    @contextmanager
    def work2() -> Iterator[Path]:
        yield tmp_path / "private2"

    U.apply_staged(
        second.updates_dir,
        "0.2.0",
        keys=keys,
        runner=lambda c: None,
        keep_dir=tmp_path / "apply",
        work_dir=work2,
    )
    installed = U.kept_msi(tmp_path / "apply", U.INSTALLED)
    previous = U.kept_msi(tmp_path / "apply", U.PREVIOUS)
    assert installed is not None
    assert installed.read_bytes() == newer
    assert previous is not None
    assert previous.read_bytes() == MSI


def test_FR_TALLY_051_nothing_staged_is_a_quiet_no_op(tmp_path: Path, keys: dict[str, str]) -> None:
    assert (
        U.apply_staged(
            tmp_path / "none", "0.1.0", keys=keys, keep_dir=tmp_path, runner=lambda c: None
        )
        is None
    )


# --- the service loop and the command line --------------------------------------------------------


def _agent(server: FakeServer, tally: FakeTally, updater: U.Updater) -> sync.Agent:
    config = AgentConfig(
        server_url="https://school.synthetic.test",
        tenant_id=TENANT,
        device_id=DEVICE,
        key_id="tdk-abcdefghijklmnopqrst",
        key_rotated_at=NOW,
    )
    api = client.SchoolOSClient(config, lambda: SECRET, server)
    return sync.Agent(
        api,
        client.TallyClient("http://127.0.0.1:9000", tally),
        today=NOW.date,
        now=lambda: NOW,
        updater=updater,
    )


def test_FR_TALLY_053_the_service_asks_once_a_day_and_a_failure_never_stops_syncing(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str], tally: FakeTally
) -> None:
    import threading

    server = FakeServer()
    server.release = _envelope(key)
    updater = _updater(tmp_path, keys)
    agent = _agent(server, tally, updater)
    agent.run(threading.Event(), max_cycles=1)
    agent.check_updates()  # the next cycle is within the day: not asked again
    asked = [path for _, path, _ in server.calls if path.endswith("/release")]
    assert len(asked) == 1
    assert U.load_state(updater.state_path).available == "0.2.0"
    server.status_override["/release"] = 503
    updater._last_check = None
    agent.run(threading.Event(), max_cycles=1)  # the failed check is logged, never raised
    assert len(server.syncs) >= 1


def test_FR_TALLY_053_status_shows_the_update_and_apply_update_installs_nothing_unverified(
    tmp_path: Path,
    key: Ed25519PrivateKey,
    keys: dict[str, str],
    tally: FakeTally,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = FakeServer()
    server.release = _envelope(key)
    state = tmp_path / "TallyAgent"
    rt = cli.Runtime(
        state,
        transport=server,
        tally_transport=tally,
        store=InsecureFileStore(state),
        release_keys=keys,
        updater_factory=lambda d: U.Updater(
            d, __version__, keys=keys, fetch=_fetch(), now=lambda: NOW
        ),
    )
    assert (
        cli.main(
            [
                "enrol",
                "--server",
                "https://school.synthetic.test",
                "--school",
                str(TENANT),
                "--code",
                "ABCD-EFGH-JKLM",
            ],
            runtime=rt,
        )
        == cli.EXIT_OK
    )
    rt.agent().check_updates()
    assert cli.main(["status"], runtime=rt) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "updates: notify only" in out
    assert "update available: 0.2.0" in out
    assert cli.main(["apply-update"], runtime=rt) == cli.EXIT_OK
    assert "No verified update is waiting" in capsys.readouterr().out


def test_ADR_0079_this_build_pins_no_release_key_until_the_owner_creates_one() -> None:
    """Placeholder state, like pins.toml: no key pinned, so no release is trusted. When the
    owner pins one, the API's config.yaml must carry the same map (checked below)."""
    for key_id, value in release_keys.RELEASE_PUBLIC_KEYS.items():
        assert len(base64.b64decode(value, validate=True)) == 32, key_id


def test_ADR_0079_agent_and_api_pin_the_same_release_keys() -> None:
    yaml = pytest.importorskip("yaml")  # the workspace environment has it (API dependency)

    raw = yaml.safe_load((REPO / "apps/api/app/tally/config.yaml").read_text(encoding="utf-8"))
    assert dict(raw["updates"]["public_keys"] or {}) == dict(release_keys.RELEASE_PUBLIC_KEYS)


# --- the release pipeline's signing tool --------------------------------------------------------


def _tool() -> ModuleType:
    name = "sos_test_release_manifest"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, AGENT / "installer" / "release_manifest.py"
        )
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _raw(key: Ed25519PrivateKey) -> str:
    raw = key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return base64.b64encode(raw).decode()


def test_FR_TALLY_054_the_pipeline_signs_an_envelope_the_agent_accepts(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    tool = _tool()
    msi = tmp_path / "schoolos-tally-agent-2026.12.1-x64.msi"
    msi.write_bytes(MSI)
    out = tmp_path / "release.json"
    env = {"SOS_RELEASE_SIGNING_KEY": _raw(key), "SOS_RELEASE_KEY_ID": KEY_ID}
    args = [
        "sign",
        "--msi",
        str(msi),
        "--release",
        "2026.12.1",
        "--version",
        "0.2.0",
        "--base-url",
        "https://downloads.synthetic.test/tally-agent",
        "--out",
        str(out),
    ]
    assert tool.main(args, env=env, pinned=keys) == 0
    manifest = U.verify_envelope(json.loads(out.read_text()), keys)
    assert manifest.sha256 == hashlib.sha256(MSI).hexdigest()
    assert manifest.msi_url.endswith(
        "/tally-agent/2026.12.1/schoolos-tally-agent-2026.12.1-x64.msi"
    )
    printed = capsys.readouterr()
    assert env["SOS_RELEASE_SIGNING_KEY"] not in printed.out + printed.err + out.read_text()


def test_FR_TALLY_054_the_pipeline_refuses_unsigned_msis_missing_keys_and_unpinned_keys(
    tmp_path: Path, key: Ed25519PrivateKey, keys: dict[str, str]
) -> None:
    tool = _tool()
    unsigned = tmp_path / "schoolos-tally-agent-2026.12.1-x64-unsigned.msi"
    unsigned.write_bytes(MSI)
    signed = tmp_path / "schoolos-tally-agent-2026.12.1-x64.msi"
    signed.write_bytes(MSI)
    env = {"SOS_RELEASE_SIGNING_KEY": _raw(key), "SOS_RELEASE_KEY_ID": KEY_ID}

    def run(msi: Path, env: dict[str, str], pinned: dict[str, str]) -> int:
        args = [
            "sign",
            "--msi",
            str(msi),
            "--release",
            "2026.12.1",
            "--version",
            "0.2.0",
            "--base-url",
            "https://downloads.synthetic.test/tally-agent",
            "--out",
            str(tmp_path / "r.json"),
        ]
        code: int = tool.main(args, env=env, pinned=pinned)
        return code

    assert run(unsigned, env, keys) == 1
    assert run(signed, {}, keys) == 1
    assert run(signed, env, {}) == 1  # the agent would refuse it: never published
    assert not (tmp_path / "r.json").exists()


def test_FR_TALLY_054_keygen_writes_an_owner_only_private_key_and_prints_the_public_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tool = _tool()
    out = tmp_path / "key.txt"
    assert tool.main(["keygen", "--key-id", "rel-2026-1", "--out", str(out)]) == 0
    private = Ed25519PrivateKey.from_private_bytes(base64.b64decode(out.read_text().strip()))
    assert _public(private) in capsys.readouterr().out
    assert (
        tool.main(["keygen", "--key-id", "rel-2026-1", "--out", str(out)]) == 1
    )  # never overwrites
