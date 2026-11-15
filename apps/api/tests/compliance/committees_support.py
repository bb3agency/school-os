"""Test support for the committees register (FC-05; ADR-0068). Synthetic data only. Row builders
use the admin engine (no API client needed; also used by the security suites)."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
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

BASE = "/api/v1/compliance"
COMMITTEES = f"{BASE}/committees"
MEMBERS = f"{BASE}/committee-members"
MEETINGS = f"{BASE}/committee-meetings"
READERS = frozenset({"owner", "principal", "office_admin", "auditor_readonly"})
MANAGERS = frozenset({"owner", "principal", "office_admin"})


def committee(
    admin: Engine,
    school: Any,
    *,
    kind: str = "other",
    name: str | None = "Library committee",
    term_start: dt.date | None = None,
    term_end: dt.date | None = None,
) -> uuid.UUID:
    """An active committee of ``school`` (version 1), inserted directly."""
    cid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.committees (id, tenant_id, kind, name, term_start, term_end, "
                "created_by) VALUES (:i, :t, :k, :n, :s, :e, :u)"
            ),
            {
                "i": cid,
                "t": school.tenant_id,
                "k": kind,
                "n": name,
                "s": term_start or S.today() - dt.timedelta(days=30),
                "e": term_end,
                "u": school.people["owner"].user_id,
            },
        )
    return cid


def member(
    admin: Engine,
    school: Any,
    committee_id: uuid.UUID,
    *,
    role: str = "member",
    category: str = "parent",
    name: str | None = "Lakshmi Devi",
    membership_id: uuid.UUID | None = None,
    is_woman: bool | None = None,
) -> uuid.UUID:
    """An active member (version 1), inserted directly (no phone)."""
    mid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.committee_members (id, tenant_id, committee_id, category, "
                "membership_id, name, role, is_woman, from_on, created_by) VALUES (:i, :t, :c, "
                ":cat, :m, :n, :r, :w, :f, :u)"
            ),
            {
                "i": mid,
                "t": school.tenant_id,
                "c": committee_id,
                "cat": category,
                "m": membership_id if category == "staff" else None,
                "n": None if category == "staff" else name,
                "r": role,
                "w": is_woman,
                "f": S.today() - dt.timedelta(days=20),
                "u": school.people["owner"].user_id,
            },
        )
    return mid


def meeting(
    admin: Engine, school: Any, committee_id: uuid.UUID, *, held_on: dt.date | None = None
) -> uuid.UUID:
    """A recorded meeting without minutes (version 1), inserted directly."""
    mid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.committee_meetings (id, tenant_id, committee_id, held_on, "
                "action_points, recorded_by) VALUES (:i, :t, :c, :h, CAST(:a AS jsonb), :u)"
            ),
            {
                "i": mid,
                "t": school.tenant_id,
                "c": committee_id,
                "h": held_on or S.today() - dt.timedelta(days=5),
                "a": json.dumps([]),
                "u": school.people["owner"].user_id,
            },
        )
    return mid


def row(admin: Engine, table: str, row_id: uuid.UUID) -> dict[str, Any]:
    assert table in {"committees", "committee_members", "committee_meetings"}
    with admin.connect() as c:
        found = c.execute(
            text(f"SELECT * FROM ops.{table} WHERE id = :i"),
            {"i": row_id},
        ).one()
    return dict(found._mapping)


# --- security suites (authz matrix, BOLA) -----------------------------------------------------

Request = tuple[str, dict[str, Any] | None, dict[str, str]]


def matrix_specs() -> dict[tuple[str, str], Any]:
    """Valid requests for the generated authz matrix (school A)."""
    today = S.today().isoformat()

    def on_committee(suffix: str, body: Any, if_match: bool) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            cid = committee(a, w.a, name=f"Matrix committee {r}")
            headers = {"If-Match": 'W/"1"'} if if_match else {}
            payload = body(cid) if callable(body) else body
            return f"{COMMITTEES}/{cid}{suffix}", payload, headers

        return build

    def on_member(suffix: str, body: dict[str, Any]) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            mid = member(a, w.a, committee(a, w.a, name=f"Matrix members {r}"))
            return f"{MEMBERS}/{mid}{suffix}", body, {"If-Match": 'W/"1"'}

        return build

    def on_meeting(suffix: str, body: dict[str, Any] | None, if_match: bool) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            mid = meeting(a, w.a, committee(a, w.a, name=f"Matrix meetings {r}"))
            headers = {"If-Match": 'W/"1"'} if if_match else {}
            return f"{MEETINGS}/{mid}{suffix}", body, headers

        return build

    meeting_body = {"held_on": today, "attendee_ids": [], "action_points": []}
    return {
        ("GET", COMMITTEES): lambda w, r, a: (COMMITTEES, None, {}),
        ("POST", COMMITTEES): lambda w, r, a: (
            COMMITTEES,
            {"kind": "other", "name": f"Matrix new {r}", "term_start": today},
            {},
        ),
        ("GET", f"{COMMITTEES}/{{committee_id}}"): on_committee("", None, False),
        ("PUT", f"{COMMITTEES}/{{committee_id}}"): on_committee(
            "", {"name": "Matrix renamed", "term_start": today}, True
        ),
        ("POST", f"{COMMITTEES}/{{committee_id}}:dissolve"): on_committee(":dissolve", None, True),
        ("POST", f"{COMMITTEES}/{{committee_id}}/members"): on_committee(
            "/members",
            {"category": "external", "name": "Asha Rao", "role": "external_member"},
            False,
        ),
        ("POST", f"{COMMITTEES}/{{committee_id}}/meetings"): on_committee(
            "/meetings", meeting_body, False
        ),
        ("PUT", f"{MEMBERS}/{{member_id}}"): on_member(
            "", {"name": "Lakshmi D", "role": "chairperson", "from_on": today}
        ),
        ("POST", f"{MEMBERS}/{{member_id}}:remove"): on_member(":remove", {}),
        ("GET", f"{MEETINGS}/{{meeting_id}}"): on_meeting("", None, False),
        ("PUT", f"{MEETINGS}/{{meeting_id}}"): on_meeting("", meeting_body, True),
        ("POST", f"{MEETINGS}/{{meeting_id}}:remove"): on_meeting(":remove", None, True),
    }


MATRIX_CREATES = frozenset(
    {
        COMMITTEES,
        f"{COMMITTEES}/{{committee_id}}/members",
        f"{COMMITTEES}/{{committee_id}}/meetings",
    }
)

# BOLA: school B's objects on these routes.
BOLA_PREFIXES = (f"{COMMITTEES}/", f"{MEMBERS}/", f"{MEETINGS}/")
BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PUT", f"{COMMITTEES}/{{committee_id}}"): {"name": "Changed by A", "term_start": "2026-06-01"},
    ("POST", f"{COMMITTEES}/{{committee_id}}:dissolve"): None,
    ("POST", f"{COMMITTEES}/{{committee_id}}/members"): {
        "category": "parent",
        "name": "Added by A",
        "role": "member",
    },
    ("POST", f"{COMMITTEES}/{{committee_id}}/meetings"): {
        "held_on": "2026-06-02",
        "attendee_ids": [],
        "action_points": [],
    },
    ("PUT", f"{MEMBERS}/{{member_id}}"): {
        "name": "Changed by A",
        "role": "member",
        "from_on": "2026-06-01",
    },
    ("POST", f"{MEMBERS}/{{member_id}}:remove"): {},
    ("PUT", f"{MEETINGS}/{{meeting_id}}"): {
        "held_on": "2026-06-02",
        "attendee_ids": [],
        "action_points": [],
    },
    ("POST", f"{MEETINGS}/{{meeting_id}}:remove"): None,
}


def b_id(admin: Engine, w: Any, template: str) -> uuid.UUID:
    """School B's committee, member or meeting (BOLA: school A's callers get 404)."""
    if "bola_committee" not in w.b.ids:
        cid = committee(admin, w.b, name="School B committee")
        w.b.ids["bola_committee"] = cid
        w.b.ids["bola_committee_member"] = member(admin, w.b, cid)
        w.b.ids["bola_committee_meeting"] = meeting(admin, w.b, cid)
    key = "bola_committee"
    if template.startswith(f"{MEMBERS}/"):
        key = "bola_committee_member"
    elif template.startswith(f"{MEETINGS}/"):
        key = "bola_committee_meeting"
    value: uuid.UUID = w.b.ids[key]
    return value
