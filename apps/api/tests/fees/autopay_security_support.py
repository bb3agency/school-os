"""UPI Autopay routes for the security suites (authorization matrix, BOLA): request builders for
school A and a mandate of school B (ADR-0064; FR-FEE-180..199; synthetic data only).

Loaded by path from ``tests/security/test_authz_matrix.py`` and ``tests/security/test_bola.py``.
Fees are switched on for a school only around each call, as for the other fee routes. Mandates
are written as the test superuser (setup only): a fresh one per call, any earlier live mandate of
the matrix account set to ``expired`` first (one live mandate per account).
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine, text

_HERE = Path(__file__).resolve()


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


F = _load("sos_test_fees_support", _HERE.with_name("support.py"))
P = _load("sos_test_fees_online_support", _HERE.with_name("online_support.py"))
FS = _load("sos_test_fees_security_support", _HERE.with_name("security_support.py"))

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]

SETTINGS = "/api/v1/fees/autopay/settings"
MANDATES = "/api/v1/fees/autopay/mandates"
INVITE = "/api/v1/fees/accounts/{account_id}/autopay/invite"


def _connection(admin: Engine, tenant_id: uuid.UUID) -> uuid.UUID:
    value = F.scalar(
        admin,
        "SELECT id FROM fin.payment_connections WHERE tenant_id = :t ORDER BY connected_at DESC "
        "LIMIT 1",
        t=tenant_id,
    )
    assert value is not None
    return uuid.UUID(str(value))


def insert_mandate(
    admin: Engine, tenant_id: uuid.UUID, account_id: uuid.UUID, *, status: str = "active"
) -> tuple[uuid.UUID, int]:
    """A mandate of ``account_id`` in ``status`` (``active``, ``paused`` by the school, or
    ``created``); any other live mandate of the account is set to ``expired`` first. Returns
    ``(id, version)``."""
    conn = _connection(admin, tenant_id)
    mandate_id = uuid.uuid4()
    code = mandate_id.hex[-8:].upper()
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE fin.autopay_mandates SET status = 'expired', paused_at = NULL, "
                "pause_source = NULL, paused_by = NULL WHERE tenant_id = :t AND account_id = :a "
                "AND status IN ('created','active','paused')"
            ),
            {"t": tenant_id, "a": account_id},
        )
        active = status in ("active", "paused")
        c.execute(
            text(
                "INSERT INTO fin.autopay_mandates (id, tenant_id, account_id, connection_id, "
                "mandate_code, status, max_amount, provider_link_id, provider_customer_id, "
                "provider_token_id, short_url, link_expires_at, mandate_expires_at, "
                "activated_at, paused_at, pause_source) VALUES (:i, :t, :a, :c, :code, :s, "
                "15000, :link, :cust, :tok, 'https://rzp.example.test/fake/autopay/matrix', "
                "now() + interval '7 days', now() + interval '400 days', "
                "CASE WHEN :active THEN now() END, CASE WHEN :paused THEN now() END, :ps)"
            ),
            {
                "i": mandate_id,
                "t": tenant_id,
                "a": account_id,
                "c": conn,
                "code": code,
                "s": status,
                "link": f"inv_SYNTH{code}",
                "cust": f"cust_SYNTH{code}",
                "tok": f"token_SYNTH{code}" if active else None,
                "active": active,
                "paused": status == "paused",
                "ps": "school" if status == "paused" else None,
            },
        )
    return mandate_id, 1


def _ifm(version: int) -> dict[str, str]:
    return {"If-Match": f'W/"{version}"'}


def _settings_version(admin: Engine, tenant_id: uuid.UUID) -> int | None:
    value = F.scalar(
        admin, "SELECT version FROM fin.autopay_settings WHERE tenant_id = :t", t=tenant_id
    )
    return int(value) if value is not None else None


def _mandate(status: str, action: str) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        FS._connected(w, a)
        mandate_id, version = insert_mandate(a, w.a.tenant_id, FS._account(w), status=status)
        body: dict[str, Any] | None = {"reason": "other"} if action == "cancel" else None
        return f"{MANDATES}/{mandate_id}/{action}", body, _ifm(version)

    return build


def _detail(w: Any, r: str, a: Engine) -> Request:
    FS._connected(w, a)
    mandate_id, _ = insert_mandate(a, w.a.tenant_id, FS._account(w), status="active")
    return f"{MANDATES}/{mandate_id}", None, {}


def _settings_put(w: Any, r: str, a: Engine) -> Request:
    version = _settings_version(a, w.a.tenant_id)
    return SETTINGS, {"enabled": False}, _ifm(version) if version is not None else {}


def _plan_put(w: Any, r: str, a: Engine) -> Request:
    plan_id = F.ensure_setup(w.a).plan_id
    return f"/api/v1/fees/plans/{plan_id}/autopay", {"enabled": False}, {}


def _invite(w: Any, r: str, a: Engine) -> Request:
    # Refused before the guardian matters (Autopay is off for school A).
    return INVITE.format(account_id=FS._account(w)), {"guardian_id": str(uuid.uuid4())}, {}


def matrix_specs() -> dict[tuple[str, str], Builder]:
    """One builder per Autopay staff route (school A)."""
    return {
        ("GET", SETTINGS): lambda w, r, a: (SETTINGS, None, {}),
        ("PUT", SETTINGS): _settings_put,
        ("PUT", "/api/v1/fees/plans/{plan_id}/autopay"): _plan_put,
        ("GET", MANDATES): lambda w, r, a: (MANDATES, None, {}),
        ("GET", MANDATES + "/{mandate_id}"): _detail,
        ("POST", MANDATES + "/{mandate_id}/pause"): _mandate("active", "pause"),
        ("POST", MANDATES + "/{mandate_id}/resume"): _mandate("paused", "resume"),
        ("POST", MANDATES + "/{mandate_id}/cancel"): _mandate("active", "cancel"),
        ("GET", "/api/v1/fees/accounts/{account_id}/autopay"): lambda w, r, a: (
            f"/api/v1/fees/accounts/{FS._account(w)}/autopay",
            None,
            {},
        ),
        ("POST", INVITE): _invite,
    }


# Guard passed; the service refuses: Autopay is off for school A (409 autopay_off).
MATRIX_STATUS: dict[tuple[str, str], int] = {("POST", INVITE): 409}


# --- BOLA: a mandate of school B ------------------------------------------------------------------

_B: dict[uuid.UUID, uuid.UUID] = {}


def b_mandate(admin: Engine, w: Any) -> uuid.UUID:
    found = _B.get(w.b.tenant_id)
    if found is not None:
        return found
    account_id = FS.b_objects(admin, w)["account_id"]  # also connects school B
    mandate_id, _ = insert_mandate(admin, w.b.tenant_id, account_id, status="active")
    _B[w.b.tenant_id] = mandate_id
    return mandate_id


BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("POST", MANDATES + "/{mandate_id}/pause"): None,
    ("POST", MANDATES + "/{mandate_id}/resume"): None,
    ("POST", MANDATES + "/{mandate_id}/cancel"): {"reason": "other"},
    ("PUT", "/api/v1/fees/plans/{plan_id}/autopay"): {"enabled": True},
    ("POST", INVITE): {"guardian_id": str(uuid.UUID(int=1))},
}
