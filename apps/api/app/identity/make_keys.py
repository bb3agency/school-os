"""Make and rotate the secrets of our own sign-in (ADR-0080, FR-ACC-053; docs/10 §11.4).

    python -m app.identity.make_keys shared --out-dir DIR
    python -m app.identity.make_keys dedicated --out FILE [--support-public-keys FILE]
    python -m app.identity.make_keys add|use|drop secret|signing|support --in FILE --out FILE
    python -m app.identity.make_keys public --in FILE --out FILE
    python -m app.identity.make_keys pin --in FILE --support-public-keys FILE --out FILE
    python -m app.identity.make_keys check --in FILE
    python -m app.identity.make_keys status

No value is ever printed: they go to new files that only this user can read (an existing file is
never overwritten), and the screen shows key ids. ``--out -`` writes the one value to standard
output instead, for a pipe into ``aws secretsmanager put-secret-value --secret-string
file:///dev/stdin``; everything else goes to standard error.

``shared`` writes one file per Secrets Manager secret of the shared tier (``auth_secret``,
``auth_signing_keys``, ``support_assertion_keys``) and ``support_public_keys``, which is what
schools' own hosts get. ``dedicated`` writes the one JSON secret of a school's host; ``pin`` puts
another set of public support keys into it.

Rotation never signs anybody out, because every entry of a ring is accepted and only the first one
makes new values (the order matters, not a date): ``add`` puts a new entry last, so every running
process learns it first; ``use`` moves the last entry to the front; ``drop`` removes everything
behind the first. Set the value and restart between the steps. A signing key may be dropped 15
minutes after ``use`` (access tokens live 10). An entry of the sign-in secret may be dropped only
72 hours after ``use`` (links made with it live that long) and when ``status`` says so: each
password and authenticator moves to the first entry when its owner signs in.

``status`` (with ``SOS_AUTH_DATABASE_URL`` and ``SOS_AUTH_SECRET``, so in the api container) says
how many passwords, authenticators and recovery codes of active accounts each entry protects. Exit 1
when a password or an authenticator needs an entry this process does not have: those people cannot
sign in, and a restored database needs its old secret back.

Exit codes: 0 done, 1 ``status`` found people without their entry, 2 refused.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from cryptography.hazmat.primitives.asymmetric import ec

EXIT_OK: Final = 0
EXIT_MISSING: Final = 1
EXIT_REFUSED: Final = 2

SECRET: Final = "SOS_AUTH_SECRET"  # noqa: S105 - a setting's name
SIGNING: Final = "SOS_AUTH_SIGNING_KEYS"
SUPPORT: Final = "SOS_SUPPORT_ASSERTION_KEYS"
KINDS: Final = {"secret": SECRET, "signing": SIGNING, "support": SUPPORT}
MIN_ENTRY: Final = 32
COORDINATE_BYTES: Final = 32  # P-256

# What names the entry that protects it (migration 0146_i1_auth). Accounts that are switched off do
# not count: nobody signs in with them.
CODES: Final = "recovery codes"
PROTECTED: Final = {
    "passwords": """
SELECT p.key_id, count(*) FROM auth.credentials p
  JOIN auth.accounts a ON a.id = p.account_id AND a.status = 'active' GROUP BY p.key_id""",
    "authenticators": """
SELECT p.key_id, count(*) FROM auth.authenticators p
  JOIN auth.accounts a ON a.id = p.account_id AND a.status = 'active' GROUP BY p.key_id""",
    CODES: """
SELECT p.key_id, count(*) FROM auth.recovery_codes p
  JOIN auth.accounts a ON a.id = p.account_id AND a.status = 'active'
 WHERE p.used_at IS NULL GROUP BY p.key_id""",
}
NEEDED: Final = ("passwords", "authenticators")  # both move to the first entry at a sign-in


class Refused(Exception):
    """A message for the operator; never carries a value."""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def new_secret_entry() -> str:
    """384 random bits in URL-safe characters: no comma, quote or blank."""
    return secrets.token_urlsafe(48)


def secret_key_id(entry: str) -> str:
    """The short public id stored beside every row an entry protects (``key_id``)."""
    return hashlib.sha256(f"sos-auth-key-id:{entry}".encode()).hexdigest()[:8]


def thumbprint(jwk: Mapping[str, str]) -> str:
    """RFC 7638."""
    required = {k: jwk[k] for k in ("crv", "kty", "x", "y")}
    text = json.dumps(required, sort_keys=True, separators=(",", ":"))
    return _b64(hashlib.sha256(text.encode("ascii")).digest())


def new_signing_key() -> dict[str, str]:
    numbers = ec.generate_private_key(ec.SECP256R1()).private_numbers()
    public = numbers.public_numbers
    jwk = {
        "kty": "EC",
        "crv": "P-256",
        "x": _b64(public.x.to_bytes(COORDINATE_BYTES, "big")),
        "y": _b64(public.y.to_bytes(COORDINATE_BYTES, "big")),
        "d": _b64(numbers.private_value.to_bytes(COORDINATE_BYTES, "big")),
        "alg": "ES256",
        "use": "sig",
    }
    return {**jwk, "kid": thumbprint(jwk)}


def dump(value: object) -> str:
    """One line without blanks: safe in an env file and in a JSON string."""
    return json.dumps(value, separators=(",", ":"))


def key_set(keys: Sequence[Mapping[str, str]]) -> str:
    return dump({"keys": list(keys)})


def public_key_set(raw: str) -> str:
    """The same set without the private parts: what a school's own host gets."""
    return key_set([{k: v for k, v in jwk.items() if k != "d"} for jwk in entries(SUPPORT, raw)])


# --- rings ----------------------------------------------------------------------------------------


def entries(name: str, raw: str) -> list[Any]:
    """The entries of a ring, checked. The message never repeats the value."""
    raw = raw.strip()
    if name == SECRET:
        parts = [p.strip() for p in raw.split(",")]
        if any(len(p) < MIN_ENTRY for p in parts):
            raise Refused(f"{SECRET}: every entry needs at least {MIN_ENTRY} characters")
        ids = [secret_key_id(p) for p in parts]
    else:
        try:
            parts = json.loads(raw)["keys"]
            ids = [k["kid"] for k in parts]
            right = all(k["kty"] == "EC" and k["crv"] == "P-256" for k in parts)
            right = right and all(k["kid"] == thumbprint(k) for k in parts)
        except (ValueError, KeyError, TypeError):
            right, ids = False, []
        if not right or not ids:
            raise Refused(f"{name}: not a JWK Set of ES256 keys made by this command") from None
    if len(set(ids)) != len(ids):
        raise Refused(f"{name}: the same entry is listed twice")
    return list(parts)


def key_ids(name: str, raw: str) -> list[str]:
    if name == SECRET:
        return [secret_key_id(e) for e in entries(name, raw)]
    return [str(jwk["kid"]) for jwk in entries(name, raw)]


def join(name: str, parts: Sequence[Any]) -> str:
    return ",".join(parts) if name == SECRET else key_set(parts)


def rotate(name: str, raw: str, step: str) -> str:
    parts = entries(name, raw)
    if step == "add":
        if name != SECRET and any("d" not in k for k in parts):
            raise Refused(f"{name}: these are public keys; rotate the private set they come from")
        parts.append(new_secret_entry() if name == SECRET else new_signing_key())
    elif len(parts) == 1:
        raise Refused(f"{name}: there is only one entry; run add first")
    elif step == "use":
        parts.insert(0, parts.pop())
    else:
        parts = parts[:1]
    return join(name, parts)


# --- files ----------------------------------------------------------------------------------------


def write_new(target: str, value: str) -> None:
    """Into a file that did not exist and that only this user can read, or to stdout for a pipe."""
    if target == "-":
        sys.stdout.write(value)
        return
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise Refused(f"{target} exists already: choose another name") from None
    except OSError as exc:
        raise Refused(f"cannot write {target}: {exc.strerror}") from None
    with os.fdopen(fd, "w", encoding="ascii", newline="") as f:
        f.write(value)


def read_value(source: str) -> str:
    try:
        return Path(source).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise Refused(f"cannot read {source}: {exc.strerror}") from None


def host_secret(raw: str) -> dict[str, str] | None:
    """The JSON secret of a dedicated host, or None for a single value."""
    try:
        found = json.loads(raw)
    except ValueError:
        return None
    if isinstance(found, dict) and SECRET in found and SIGNING in found:
        return {str(k): str(v) for k, v in found.items()}
    return None


def say(line: str) -> None:
    sys.stderr.write(line + "\n")


def describe(name: str, raw: str) -> None:
    ids = key_ids(name, raw)
    say(f"{name}: {ids[0]} makes new values; accepted: {', '.join(ids)}")


# --- commands -------------------------------------------------------------------------------------


def make_shared(out_dir: str) -> None:
    folder = Path(out_dir)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    support = key_set([new_signing_key()])
    values = {
        "auth_secret": (SECRET, new_secret_entry()),
        "auth_signing_keys": (SIGNING, key_set([new_signing_key()])),
        "support_assertion_keys": (SUPPORT, support),
        "support_public_keys": (SUPPORT, public_key_set(support)),
    }
    taken = [n for n in values if (folder / n).exists()]
    if taken:
        raise Refused(f"{folder} already has {', '.join(taken)}: choose an empty folder")
    for file_name, (name, value) in values.items():
        write_new(str(folder / file_name), value)
        describe(name, value)
    say(f"written to {folder}: set the secrets, store the sealed copy, delete the files (docs/10)")


def make_dedicated(out: str, support_public_keys: str | None) -> None:
    pinned = public_key_set(read_value(support_public_keys)) if support_public_keys else ""
    values = {SECRET: new_secret_entry(), SIGNING: key_set([new_signing_key()]), SUPPORT: pinned}
    write_new(out, dump(values))
    describe(SECRET, values[SECRET])
    describe(SIGNING, values[SIGNING])
    if pinned:
        describe(SUPPORT, pinned)
    else:
        say(f"{SUPPORT} is empty: SchoolOS support cannot sign in to this school (break-glass off)")


def change(kind: str, step: str, source: str, out: str) -> None:
    name = KINDS[kind]
    raw = read_value(source)
    host = host_secret(raw)
    value = rotate(name, raw if host is None else host.get(name, ""), step)
    write_new(out, value if host is None else dump({**host, name: value}))
    describe(name, value)


def pin(source: str, support_public_keys: str, out: str) -> None:
    host = host_secret(read_value(source))
    if host is None:
        raise Refused(f"{source} is not the secret of a school's host")
    pinned = public_key_set(read_value(support_public_keys))
    write_new(out, dump({**host, SUPPORT: pinned}))
    describe(SUPPORT, pinned)


def check(source: str) -> None:
    raw = read_value(source)
    host = host_secret(raw)
    if host is not None:
        for name in KINDS.values():
            if host.get(name):
                describe(name, host[name])
        return
    name = SECRET if not raw.startswith("{") else "JWK Set"
    describe(name, raw)


def protected_rows() -> dict[str, Counter[str]]:
    """Key id -> how many passwords, authenticators and unused recovery codes of active accounts it
    protects; as ``sos_auth``."""
    from sqlalchemy import create_engine, pool, text  # noqa: PLC0415 - only for status

    from app.core.config import get_settings  # noqa: PLC0415

    engine = create_engine(get_settings().checked_auth_database_url(), poolclass=pool.NullPool)
    found: dict[str, Counter[str]] = {}
    try:
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            for what, statement in PROTECTED.items():
                for key_id, count in conn.execute(text(statement)):
                    found.setdefault(str(key_id), Counter())[what] = int(count)
    finally:
        engine.dispose()
    return found


def _count(rows: Counter[str]) -> str:
    return ", ".join(f"{rows[what]} {what}" for what in PROTECTED)


def status() -> int:
    from app.core.config import get_settings  # noqa: PLC0415

    ring = [secret_key_id(e) for e in get_settings().checked_auth_secret()]
    rows = protected_rows()
    for position, key_id in enumerate(ring):
        mine = rows.get(key_id, Counter())
        use = "makes new values" if position == 0 else "accepted only"
        line = f"{key_id}: {use}; protects {_count(mine)}"
        if position > 0 and not any(mine[what] for what in NEEDED):
            line += "; may be dropped"
            if mine[CODES]:
                line += f" ({mine[CODES]} {CODES} then stop working)"
        sys.stdout.write(line + "\n")
    missing = {k: n for k, n in rows.items() if k not in ring}
    for key_id, lost in sorted(missing.items()):
        sys.stdout.write(f"{key_id}: NOT in {SECRET}; was used for {_count(lost)}\n")
    unusable = any(lost[what] for lost in missing.values() for what in NEEDED)
    return EXIT_MISSING if unusable else EXIT_OK


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m app.identity.make_keys", description="Sign-in secrets (docs/10 §11.4)."
    )
    sub = p.add_subparsers(dest="command", required=True)
    shared = sub.add_parser("shared", help="new values for staging or production")
    shared.add_argument("--out-dir", required=True)
    dedicated = sub.add_parser("dedicated", help="the new secret of one school's host")
    dedicated.add_argument("--out", required=True)
    dedicated.add_argument("--support-public-keys", help="support_public_keys of the control plane")
    for step, text in (
        ("add", "add a new entry, last: accepted, not used yet"),
        ("use", "move the last entry to the front: it makes new values"),
        ("drop", "keep only the first entry"),
    ):
        command = sub.add_parser(step, help=text)
        command.add_argument("kind", choices=sorted(KINDS))
        command.add_argument("--in", dest="source", required=True)
        command.add_argument("--out", required=True)
    public = sub.add_parser("public", help="the public half of the support keys, for hosts")
    public.add_argument("--in", dest="source", required=True)
    public.add_argument("--out", required=True)
    pinned = sub.add_parser("pin", help="give a host's secret another set of public support keys")
    pinned.add_argument("--in", dest="source", required=True)
    pinned.add_argument("--support-public-keys", required=True)
    pinned.add_argument("--out", required=True)
    checked = sub.add_parser("check", help="check a value and say its key ids")
    checked.add_argument("--in", dest="source", required=True)
    sub.add_parser("status", help="which entry protects how many rows (exit 1: one is missing)")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "shared":
            make_shared(args.out_dir)
        elif args.command == "dedicated":
            make_dedicated(args.out, args.support_public_keys)
        elif args.command == "public":
            write_new(args.out, public_key_set(read_value(args.source)))
        elif args.command == "pin":
            pin(args.source, args.support_public_keys, args.out)
        elif args.command == "check":
            check(args.source)
        elif args.command == "status":
            return status()
        else:
            change(args.kind, args.command, args.source, args.out)
    except Refused as exc:
        say(f"refused: {exc}")
        return EXIT_REFUSED
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
