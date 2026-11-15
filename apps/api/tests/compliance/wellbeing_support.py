"""Test support for the student wellbeing guidelines (FR-WEL-001..030) and the referral register
(ADR-0062, FR-WEL-031..040). Synthetic data only. Row builders use the admin engine (no API
client needed; also used by the security suites)."""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import uuid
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


S = _load("sos_test_compliance_support", _HERE.with_name("support.py"))
SW = _load("sos_test_student_world", _HERE.parents[1] / "students" / "student_world.py")

BASE = "/api/v1/compliance/wellbeing"
REG = "/api/v1/wellbeing"
REFERRALS = f"{REG}/referrals"
SETTINGS = f"{REG}/referral-settings"


def service(
    admin: Engine,
    school: Any,
    *,
    kind: str = "mental_health_service",
    name: str = "District mental health programme",
    phone: str | None = "0866 2400 000",
    verified_on: dt.date | None = None,
    display: bool = False,
    membership_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """An active service of ``school`` (version 1), inserted directly."""
    sid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.wellbeing_services (id, tenant_id, kind, name, phone, "
                "membership_id, verified_on, display, created_by) VALUES (:i, :t, :k, :n, :p, "
                ":m, :v, :d, :u)"
            ),
            {
                "i": sid,
                "t": school.tenant_id,
                "k": kind,
                "n": name,
                "p": phone,
                "m": membership_id,
                "v": verified_on,
                "d": display,
                "u": school.people["owner"].user_id,
            },
        )
    return sid


def session(
    admin: Engine,
    school: Any,
    *,
    audience: str = "staff",
    held_on: dt.date | None = None,
    topic: str = "psychological_first_aid",
    attendees: list[uuid.UUID] | None = None,
) -> uuid.UUID:
    """A recorded session of ``school`` (version 1), inserted directly."""
    sid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.wellbeing_sessions (id, tenant_id, audience, held_on, topic, "
                "trainer, parents_count, recorded_by) VALUES (:i, :t, :a, :h, :tp, "
                "'District mental health team', :pc, :u)"
            ),
            {
                "i": sid,
                "t": school.tenant_id,
                "a": audience,
                "h": held_on or S.today(),
                "tp": topic,
                "pc": 40 if audience == "parents" else None,
                "u": school.people["owner"].user_id,
            },
        )
        for m in attendees or []:
            c.execute(
                text(
                    "INSERT INTO ops.wellbeing_session_attendees (id, tenant_id, session_id, "
                    "membership_id) VALUES (:i, :t, :s, :m)"
                ),
                {"i": uuid.uuid4(), "t": school.tenant_id, "s": sid, "m": m},
            )
    return sid


def switch_on(
    admin: Engine, school: Any, *, enabled: bool = True, counsellor: uuid.UUID | None = None
) -> None:
    """The referral register's switch (and designated counsellor) for ``school``."""
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO sis.wellbeing_referral_settings (id, tenant_id, enabled, "
                "counsellor_membership_id, changed_by) VALUES (:i, :t, :e, :m, :u) "
                "ON CONFLICT (tenant_id) DO UPDATE SET enabled = EXCLUDED.enabled, "
                "counsellor_membership_id = EXCLUDED.counsellor_membership_id"
            ),
            {
                "i": uuid.uuid4(),
                "t": school.tenant_id,
                "e": enabled,
                "m": counsellor,
                "u": school.people["owner"].user_id,
            },
        )


def referral(
    admin: Engine,
    school: Any,
    student_id: uuid.UUID,
    service_id: uuid.UUID,
    *,
    referred_on: dt.date | None = None,
    status: str = "open",
) -> uuid.UUID:
    """A referral of ``school`` (version 1, no note), inserted directly."""
    rid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO sis.wellbeing_referrals (id, tenant_id, student_id, service_id, "
                "referred_on, referred_by_membership_id, status, closed_on, created_by) VALUES "
                "(:i, :t, :s, :v, :r, :m, :st, :c, :u)"
            ),
            {
                "i": rid,
                "t": school.tenant_id,
                "s": student_id,
                "v": service_id,
                "r": referred_on or S.today(),
                "m": school.people["owner"].membership_id,
                "st": status,
                "c": (referred_on or S.today()) if status == "closed" else None,
                "u": school.people["owner"].user_id,
            },
        )
    return rid


def version(admin: Engine, table: str, *, tenant_id: uuid.UUID) -> int:
    """The current version of a school's one-row table (0 when none)."""
    with admin.connect() as c:
        found = c.execute(
            text(f"SELECT version FROM {table} WHERE tenant_id = :t"),
            {"t": tenant_id},
        ).scalar_one_or_none()
    return int(found or 0)


# --- security suites (authz matrix, BOLA) -----------------------------------------------------

Request = tuple[str, dict[str, Any] | None, dict[str, str]]


def _a_student(w: Any) -> uuid.UUID:
    value: uuid.UUID = SW.ensure_students(w)["s9a"]
    return value


def _a_service(w: Any, admin: Engine) -> uuid.UUID:
    if "wellbeing_service" not in w.a.ids:
        w.a.ids["wellbeing_service"] = service(admin, w.a)
    value: uuid.UUID = w.a.ids["wellbeing_service"]
    return value


def matrix_specs() -> dict[tuple[str, str], Any]:
    """Valid requests for the generated authz matrix (school A). The referral register is
    switched on for school A while the request is built."""

    def profile(w: Any, r: str, a: Engine) -> Request:
        v = version(a, "ops.wellbeing_profile", tenant_id=w.a.tenant_id)
        return f"{BASE}/profile", {"residential": False}, {"If-Match": f'W/"{v}"'}

    def new_service(suffix: str, body: dict[str, Any] | None) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            sid = service(a, w.a)
            return f"{BASE}/services/{sid}{suffix}", body, {"If-Match": 'W/"1"'}

        return build

    def new_session(w: Any, r: str, a: Engine) -> Request:
        sid = session(a, w.a)
        return f"{BASE}/sessions/{sid}:remove", None, {"If-Match": 'W/"1"'}

    def settings_put(w: Any, r: str, a: Engine) -> Request:
        switch_on(a, w.a)
        v = version(a, "sis.wellbeing_referral_settings", tenant_id=w.a.tenant_id)
        return SETTINGS, {"enabled": True}, {"If-Match": f'W/"{v}"'}

    def referrals_list(w: Any, r: str, a: Engine) -> Request:
        switch_on(a, w.a)
        return REFERRALS, None, {}

    def referral_create(w: Any, r: str, a: Engine) -> Request:
        switch_on(a, w.a)
        body = {
            "student_id": str(_a_student(w)),
            "service_id": str(_a_service(w, a)),
            "referred_on": S.today().isoformat(),
        }
        return REFERRALS, body, {}

    def one_referral(method: str) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            switch_on(a, w.a)
            svc = _a_service(w, a)
            rid = referral(a, w.a, _a_student(w), svc)
            body = {"service_id": str(svc), "status": "followed_up"} if method == "PUT" else None
            return f"{REFERRALS}/{rid}", body, {"If-Match": 'W/"1"'}

        return build

    service_body = {"kind": "helpline", "name": "Tele-MANAS", "phone": "14416", "display": True}
    session_body = {
        "audience": "parents",
        "held_on": S.today().isoformat(),
        "topic": "parent_sensitisation",
        "trainer": "School counsellor",
        "parents_count": 60,
    }
    return {
        ("GET", BASE): lambda w, r, a: (BASE, None, {}),
        ("PUT", f"{BASE}/profile"): profile,
        ("POST", f"{BASE}/services"): lambda w, r, a: (f"{BASE}/services", service_body, {}),
        ("PUT", f"{BASE}/services/{{service_id}}"): new_service(
            "", {"name": "Changed name", "phone": "14416"}
        ),
        ("POST", f"{BASE}/services/{{service_id}}:remove"): new_service(":remove", None),
        ("GET", f"{BASE}/sessions"): lambda w, r, a: (f"{BASE}/sessions", None, {}),
        ("POST", f"{BASE}/sessions"): lambda w, r, a: (f"{BASE}/sessions", session_body, {}),
        ("POST", f"{BASE}/sessions/{{session_id}}:remove"): new_session,
        ("POST", f"{BASE}/confirmations"): lambda w, r, a: (
            f"{BASE}/confirmations",
            {"duty": "no_segregation", "confirmed_on": S.today().isoformat()},
            {},
        ),
        ("GET", f"{BASE}/print"): lambda w, r, a: (f"{BASE}/print", None, {}),
        ("GET", f"{BASE}/helplines/print"): lambda w, r, a: (f"{BASE}/helplines/print", None, {}),
        ("GET", f"{BASE}/policy-template"): lambda w, r, a: (f"{BASE}/policy-template", None, {}),
        ("GET", SETTINGS): lambda w, r, a: (SETTINGS, None, {}),
        ("PUT", SETTINGS): settings_put,
        ("GET", REFERRALS): referrals_list,
        ("POST", REFERRALS): referral_create,
        ("GET", f"{REFERRALS}/{{referral_id}}"): one_referral("GET"),
        ("PUT", f"{REFERRALS}/{{referral_id}}"): one_referral("PUT"),
    }


MATRIX_CREATES = frozenset(
    {f"{BASE}/services", f"{BASE}/sessions", f"{BASE}/confirmations", REFERRALS}
)

# BOLA: school B's objects on these routes. School A's register is switched on first, so the
# 404 comes from the lookup, not from the switch.
BOLA_PREFIXES = (f"{BASE}/services/", f"{BASE}/sessions/", f"{REFERRALS}/")
BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PUT", f"{BASE}/services/{{service_id}}"): {"name": "Changed by A", "phone": "14416"},
    ("POST", f"{BASE}/services/{{service_id}}:remove"): None,
    ("POST", f"{BASE}/sessions/{{session_id}}:remove"): None,
    ("PUT", f"{REFERRALS}/{{referral_id}}"): {
        "service_id": str(uuid.uuid4()),
        "status": "followed_up",
    },
}
# The referral routes need wellbeing.referral.manage: the principal's, not the owner's.
BOLA_PRINCIPAL = frozenset(
    {("GET", f"{REFERRALS}/{{referral_id}}"), ("PUT", f"{REFERRALS}/{{referral_id}}")}
)


def b_id(admin: Engine, w: Any, template: str) -> uuid.UUID:
    """School B's service, session or referral (BOLA: school A's callers get 404)."""
    if template.startswith(f"{BASE}/services/"):
        if "bola_wellbeing_service" not in w.b.ids:
            w.b.ids["bola_wellbeing_service"] = service(admin, w.b)
        found: uuid.UUID = w.b.ids["bola_wellbeing_service"]
        return found
    if template.startswith(f"{BASE}/sessions/"):
        if "bola_wellbeing_session" not in w.b.ids:
            w.b.ids["bola_wellbeing_session"] = session(admin, w.b)
        found = w.b.ids["bola_wellbeing_session"]
        return found
    switch_on(admin, w.a)
    switch_on(admin, w.b)
    if "bola_wellbeing_referral" not in w.b.ids:
        students = SW.ensure_students(w)
        svc = service(admin, w.b)
        w.b.ids["bola_wellbeing_referral"] = referral(admin, w.b, students["b_sb"], svc)
    found = w.b.ids["bola_wellbeing_referral"]
    return found
