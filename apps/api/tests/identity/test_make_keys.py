"""``python -m app.identity.make_keys``: the sign-in secrets are made, rotated and never shown
(FR-ACC-053; ADR-0080, SEC-009; docs/10 §11.4)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import jwt
import pytest
from sqlalchemy import text

from app.core import config
from app.identity import make_keys as mk


def _keys(raw: str) -> list[dict[str, str]]:
    found = json.loads(raw)["keys"]
    assert isinstance(found, list)
    return found


def _run(*argv: str) -> int:
    return mk.main(list(argv))


def _parts(value: str) -> list[str]:
    """Every secret piece of a value: what must never reach a screen."""
    if value.startswith("{"):
        return [k["d"] for k in _keys(value) if "d" in k]
    return value.split(",")


def test_FR_ACC_053_shared_writes_one_file_per_secret_and_shows_key_ids_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "keys"
    assert _run("shared", "--out-dir", str(out)) == mk.EXIT_OK
    files = {p.name: p.read_text("ascii") for p in out.iterdir()}
    assert set(files) == {
        "auth_secret",
        "auth_signing_keys",
        "support_assertion_keys",
        "support_public_keys",
    }
    assert len(files["auth_secret"]) >= 64
    shown = capsys.readouterr()
    assert shown.out == ""
    for name, value in files.items():
        assert "\n" not in value
        assert "'" not in value  # scripts/fetch-secrets.sh refuses a quote
        assert name == "support_public_keys" or _parts(value)
        for part in _parts(value):
            assert part not in shown.err
    assert mk.secret_key_id(files["auth_secret"]) in shown.err
    # The public file is the private one without its private halves.
    private, public = _keys(files["support_assertion_keys"]), _keys(files["support_public_keys"])
    assert [k["kid"] for k in private] == [k["kid"] for k in public]
    assert not any("d" in k for k in public)
    # Running it twice into one folder never replaces a secret that may be in use already.
    assert _run("shared", "--out-dir", str(out)) == mk.EXIT_REFUSED
    assert (out / "auth_secret").read_text("ascii") == files["auth_secret"]


def test_FR_ACC_053_signing_keys_sign_and_verify_es256_tokens() -> None:
    raw = mk.key_set([mk.new_signing_key()])
    (private,) = _keys(raw)
    (public,) = _keys(mk.public_key_set(raw))
    assert (private["kty"], private["crv"], private["alg"]) == ("EC", "P-256", "ES256")
    token = jwt.encode({"sub": "x"}, jwt.PyJWK(private).key, algorithm="ES256")
    assert jwt.decode(token, jwt.PyJWK(public).key, algorithms=["ES256"]) == {"sub": "x"}
    # RFC 7638 §3.1 (its RSA example uses other members; the canonical form is the same).
    assert private["kid"] == mk.thumbprint(public)
    assert mk.new_signing_key()["kid"] != private["kid"]


@pytest.mark.skipif(os.name == "nt", reason="file modes are POSIX")
def test_FR_ACC_053_files_are_for_this_user_only(tmp_path: Path) -> None:
    target = tmp_path / "host.json"
    assert _run("dedicated", "--out", str(target)) == mk.EXIT_OK
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_FR_ACC_053_a_hosts_secret_holds_public_support_keys_at_most(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A dedicated host checks break-glass assertions and can never make one (SEC-021)."""
    assert _run("shared", "--out-dir", str(tmp_path / "shared")) == mk.EXIT_OK
    off, on, again = (str(tmp_path / n) for n in ("off.json", "on.json", "again.json"))
    assert _run("dedicated", "--out", off) == mk.EXIT_OK
    assert "break-glass off" in capsys.readouterr().err
    host = json.loads(Path(off).read_text("ascii"))
    assert set(host) == {mk.SECRET, mk.SIGNING, mk.SUPPORT}
    assert host[mk.SUPPORT] == ""
    # Given the PRIVATE file by mistake, the private halves still never reach the host.
    private = tmp_path / "shared" / "support_assertion_keys"
    assert _run("dedicated", "--out", on, "--support-public-keys", str(private)) == mk.EXIT_OK
    pinned = json.loads(Path(on).read_text("ascii"))
    assert _keys(pinned[mk.SUPPORT])
    assert not any("d" in k for k in _keys(pinned[mk.SUPPORT]))
    # pin changes that one value.
    public = tmp_path / "shared" / "support_public_keys"
    argv = ["pin", "--in", off, "--support-public-keys", str(public), "--out", again]
    assert _run(*argv) == mk.EXIT_OK
    after = json.loads(Path(again).read_text("ascii"))
    assert after == {**host, mk.SUPPORT: pinned[mk.SUPPORT]}


@pytest.mark.parametrize("kind", ["secret", "signing", "support"])
def test_FR_ACC_056_rotation_adds_uses_and_drops_without_losing_an_entry(
    kind: str, tmp_path: Path
) -> None:
    """Every entry of a ring is accepted and the first makes new values, so no step between add
    and drop can sign anybody out."""
    name = mk.KINDS[kind]
    first = mk.new_secret_entry() if kind == "secret" else mk.key_set([mk.new_signing_key()])
    files = [tmp_path / f"{i}" for i in range(4)]
    files[0].write_text(first, encoding="ascii")
    for step, source, out in zip(("add", "use", "drop"), files, files[1:], strict=False):
        assert _run(step, kind, "--in", str(source), "--out", str(out)) == mk.EXIT_OK
    ids = [mk.key_ids(name, f.read_text("ascii")) for f in files]
    old, new = ids[1]
    assert ids[0] == [old]
    assert ids[2] == [new, old]
    assert ids[3] == [new]
    assert (  # nothing to fall back to: use and drop are refused
        _run("drop", kind, "--in", str(files[3]), "--out", str(tmp_path / "x")) == mk.EXIT_REFUSED
    )


def test_FR_ACC_056_a_hosts_json_rotates_one_value_and_keeps_the_others(tmp_path: Path) -> None:
    source, out = tmp_path / "host.json", tmp_path / "next.json"
    assert _run("dedicated", "--out", str(source)) == mk.EXIT_OK
    assert _run("add", "signing", "--in", str(source), "--out", str(out)) == mk.EXIT_OK
    before, after = (json.loads(p.read_text("ascii")) for p in (source, out))
    assert len(_keys(after[mk.SIGNING])) == 2
    assert _keys(after[mk.SIGNING])[0] == _keys(before[mk.SIGNING])[0]
    assert {k: v for k, v in after.items() if k != mk.SIGNING} == {
        k: v for k, v in before.items() if k != mk.SIGNING
    }


@pytest.mark.parametrize(
    "bad",
    [
        "__SET_ME__",
        "short,also-short",
        "",
        '{"keys":[]}',
        '{"keys":[{"kty":"EC","crv":"P-256","kid":"made-up","x":"AA","y":"AA"}]}',
        "S" * 40 + "," + "S" * 40,
    ],
)
def test_FR_ACC_053_a_broken_value_is_refused_without_repeating_it(
    bad: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "v"
    source.write_text(bad, encoding="ascii")
    assert _run("check", "--in", str(source)) == mk.EXIT_REFUSED
    shown = capsys.readouterr()
    assert shown.err.startswith("refused: ")
    assert not bad or bad not in shown.err + shown.out


def test_FR_ACC_053_a_pipe_gets_the_value_once_and_nothing_else(tmp_path: Path) -> None:
    source = tmp_path / "v"
    source.write_text(mk.new_secret_entry(), encoding="ascii")
    argv = [sys.executable, "-m", "app.identity.make_keys", "add", "secret"]
    done = subprocess.run(
        [*argv, "--in", str(source), "--out", "-"], capture_output=True, text=True, check=True
    )
    assert len(mk.entries(mk.SECRET, done.stdout)) == 2
    assert not any(part in done.stderr for part in done.stdout.split(","))


def _status(
    monkeypatch: pytest.MonkeyPatch, ring: list[str], rows: dict[str, dict[str, int]]
) -> int:
    class Fake:
        @staticmethod
        def checked_auth_secret() -> tuple[str, ...]:
            return tuple(ring)

    fake: Any = Fake
    monkeypatch.setattr(config, "get_settings", lambda: fake)
    monkeypatch.setattr(mk, "protected_rows", lambda: {k: Counter(n) for k, n in rows.items()})
    return mk.status()


def test_FR_ACC_056_status_says_when_an_old_entry_may_go(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    new, old = mk.new_secret_entry(), mk.new_secret_entry()
    new_id, old_id = mk.secret_key_id(new), mk.secret_key_id(old)
    rows = {new_id: {"passwords": 3}, old_id: {"passwords": 1, "authenticators": 1}}
    assert _status(monkeypatch, [new, old], rows) == mk.EXIT_OK
    out = capsys.readouterr().out
    assert (
        f"{old_id}: accepted only; protects 1 passwords, 1 authenticators, 0 recovery codes" in out
    )
    assert "may be dropped" not in out
    # Recovery codes cannot move to another entry: they do not hold the old one back for ever.
    rows = {new_id: {"passwords": 4}, old_id: {"recovery codes": 10}}
    assert _status(monkeypatch, [new, old], rows) == mk.EXIT_OK
    out = capsys.readouterr().out
    assert "may be dropped (10 recovery codes then stop working)" in out
    assert new not in out
    assert old not in out


def test_FR_ACC_057_status_fails_when_a_restored_database_needs_another_secret(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The restore drill runs it on the copy (deploy/dedicated/scripts/restore.sh): a backup whose
    secret is lost is a school that cannot sign in."""
    ring = [mk.new_secret_entry()]
    assert _status(monkeypatch, ring, {"deadbeef": {"passwords": 4}}) == mk.EXIT_MISSING
    assert "deadbeef: NOT in SOS_AUTH_SECRET; was used for 4 passwords" in capsys.readouterr().out
    # Codes of an entry that was dropped on purpose are no alarm.
    assert _status(monkeypatch, ring, {"deadbeef": {"recovery codes": 4}}) == mk.EXIT_OK


def test_FR_ACC_053_the_api_reads_what_this_command_makes() -> None:
    auth_keys = pytest.importorskip("app.identity.auth_keys")
    entry = mk.new_secret_entry()
    assert auth_keys.key_id(entry) == mk.secret_key_id(entry)
    raw = mk.key_set([mk.new_signing_key(), mk.new_signing_key()])
    kids = mk.key_ids(mk.SIGNING, raw)
    token = auth_keys.parse_signing_keys(raw).sign({"sub": "x"})
    assert jwt.get_unverified_header(token)["kid"] == kids[0]  # the first one signs
    assert config.auth_secret_entries(f"{entry},{mk.new_secret_entry()}")[0] == entry


_ROWS = (
    """INSERT INTO auth.accounts (id, realm, sign_in_name, display_name, status)
       VALUES (:a, 'staff', :name, 'Synthetic Person', :status)""",
    """INSERT INTO auth.credentials (account_id, password_hash, key_id)
       VALUES (:a, '$argon2id$synthetic', :key)""",
    """INSERT INTO auth.recovery_codes (id, account_id, digest, key_id)
       VALUES (:c, :a, decode(repeat('00', 32), 'hex'), :key)""",
)


@pytest.mark.db
def test_FR_ACC_056_status_counts_the_rows_of_active_accounts_as_sos_auth(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("app.identity.auth_models")  # migration 0146_i1_auth
    engine = request.getfixturevalue("auth_engine")
    database = request.getfixturevalue("test_database")
    key = mk.secret_key_id(mk.new_secret_entry())
    people = [(uuid.uuid4(), "active"), (uuid.uuid4(), "active"), (uuid.uuid4(), "disabled")]
    with engine.begin() as conn:
        for account, state in people:
            values = {"a": account, "name": f"mk-{account}", "status": state, "key": key}
            for statement in _ROWS:
                conn.execute(text(statement), {**values, "c": uuid.uuid4()})

    class Fake:
        @staticmethod
        def checked_auth_database_url() -> str:
            return str(database.auth_url)

    fake: Any = Fake
    monkeypatch.setattr(config, "get_settings", lambda: fake)
    try:
        assert mk.protected_rows()[key] == Counter({"passwords": 2, "recovery codes": 2})
    finally:
        with engine.begin() as conn:
            for account, _ in people:
                conn.execute(text("DELETE FROM auth.accounts WHERE id = :a"), {"a": account})
