"""Parent-teacher meeting routes in the cross-module security suites (wave F7; FR-PTM-001,
FR-PTM-020; SEC-001, SEC-003, SEC-015).

Loaded by tests/security/test_authz_matrix.py (one request per route for every system role) and
tests/security/test_bola.py (school B's ids answer 404 to school A). Synthetic data only
(invariant 11).

School A's world gets one meeting held today for 9A with slots made (so ticking attendance is
allowed) and one queued pack file; school B gets a meeting of its own.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import Engine, text

from app.authz.context import Scopes, UserContext
from app.core.db import tenant_session
from app.ptm import service as ptm
from app.ptm.schemas import (
    PtmEventWrite,
    PtmPackIn,
    PtmSlotEntryIn,
    PtmSlotsGenerateIn,
    PtmSlotsWrite,
)

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]

EVENTS = "/api/v1/ptm-events"
EVENT = "/api/v1/ptm-events/{ptm_id}"
SECTION = EVENT + "/sections/{section_id}"
SLOTS = SECTION + "/slots"
ATTENDANCE = SECTION + "/attendance"
PACK = SECTION + "/pack"
PACK_FILE = "/api/v1/ptm-pack-files/{export_id}"
PACK_DOWNLOAD = PACK_FILE + "/download-url"
INVITE_PREVIEW = EVENT + "/invitations/preview"
INVITES = EVENT + "/invitations"
# Wave F9 (FR-PTM-031..038): telling invited families the meeting is cancelled.
CANCEL_PREVIEW = EVENT + "/cancellation-message/preview"
CANCEL_SEND = EVENT + "/cancellation-message"


def _sw() -> Any:
    """tests/students/student_world.py, as the security suites load it (one module instance)."""
    import importlib.util
    import sys
    from pathlib import Path

    name = "sos_test_student_world"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "students" / "student_world.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _today() -> dt.date:
    last: dt.date = _sw().W.YEAR_ENDS
    return min(ptm.today_ist(), last)


def _setup_ctx(tenant_id: uuid.UUID, person: Any) -> UserContext:
    """Set-up only: school-wide PTM and roster permissions as the given member."""
    return UserContext(
        user_id=person.user_id,
        tenant_id=tenant_id,
        membership_id=person.membership_id,
        roles=frozenset({"principal"}),
        permissions=frozenset(
            {ptm.READ, ptm.MANAGE, ptm.ATTENDANCE, "student.read_basic", "report_card.read"}
        ),
        scopes=Scopes(school=True),
        mfa=True,
        auth_time=None,
    )


def _write(section_id: uuid.UUID, *, title: str = "Synthetic matrix PTM") -> PtmEventWrite:
    return PtmEventWrite(
        title=title,
        period="T1",
        held_on=_today(),
        starts_at=dt.time(10, 0),
        ends_at=dt.time(12, 0),
        slot_minutes=10,
        section_ids=[section_id],
    )


def _meeting(school: Any) -> uuid.UUID:
    actor = _setup_ctx(school.tenant_id, school.people["owner"])
    with tenant_session(school.tenant_id, actor.user_id) as db:
        # No slot generation for the shared 9A: other suites may have passed its 120-student
        # limit; the students the matrix uses get a slot of their own (ensure_slot).
        out = ptm.create_event(db, actor, _write(school.ids["section_9a"]))
    return out.id


def world_meeting(w: Any) -> uuid.UUID:
    if "f7_ptm" not in w.a.ids:
        w.a.ids["f7_ptm"] = _meeting(w.a)
    value: uuid.UUID = w.a.ids["f7_ptm"]
    return value


def world_pack_file(w: Any) -> uuid.UUID:
    if "f7_ptm_pack" not in w.a.ids:
        ptm_id = world_meeting(w)
        actor = _setup_ctx(w.a.tenant_id, w.a.people["owner"])
        with tenant_session(w.a.tenant_id, actor.user_id) as db:
            out = ptm.request_pack(db, actor, ptm_id, w.a.ids["section_9a"], PtmPackIn())
        w.a.ids["f7_ptm_pack"] = out.export_id
    value: uuid.UUID = w.a.ids["f7_ptm_pack"]
    return value


def world_slots_section(w: Any, admin: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    """A meeting for school A's small section 9P (one student) with its slots made, so slot
    generation and attendance never meet the per-section limit however many 9A students other
    suites add (FR-PTM-008). Returns ``(ptm_id, section_id)``."""
    if "f7_ptm_slots" not in w.a.ids:
        section_id, _ = _sw().small_section(w, admin)
        actor = _setup_ctx(w.a.tenant_id, w.a.people["owner"])
        with tenant_session(w.a.tenant_id, actor.user_id) as db:
            out = ptm.create_event(db, actor, _write(section_id, title="Synthetic matrix slots"))
            ptm.generate_slots(db, actor, out.id, section_id, PtmSlotsGenerateIn())
        w.a.ids["f7_ptm_slots"] = (out.id, section_id)
    value: tuple[uuid.UUID, uuid.UUID] = w.a.ids["f7_ptm_slots"]
    return value


def ensure_slot(w: Any, student_id: uuid.UUID) -> None:
    """``student_id`` (a 9A student of school A) has a slot in the shared meeting."""
    ptm_id = world_meeting(w)
    actor = _setup_ctx(w.a.tenant_id, w.a.people["owner"])
    with tenant_session(w.a.tenant_id, actor.user_id) as db:
        ptm.assign_slots(
            db,
            actor,
            ptm_id,
            w.a.ids["section_9a"],
            PtmSlotsWrite(
                entries=[PtmSlotEntryIn(student_id=student_id, starts_at=dt.time(10, 0))]
            ),
        )


def b_meeting(w: Any) -> uuid.UUID:
    if "f7_ptm" not in w.b.ids:
        w.b.ids["f7_ptm"] = _meeting(w.b)
    value: uuid.UUID = w.b.ids["f7_ptm"]
    return value


def _version(admin: Engine, ptm_id: uuid.UUID) -> int:
    with admin.connect() as c:
        value: int = c.execute(
            text("SELECT version FROM sis.ptm_events WHERE id = :i"), {"i": ptm_id}
        ).scalar_one()
    return value


def _event_body(section_id: uuid.UUID) -> dict[str, Any]:
    return {
        "title": "Synthetic matrix PTM",
        "period": "T1",
        "held_on": _today().isoformat(),
        "starts_at": "10:00",
        "ends_at": "12:00",
        "slot_minutes": 10,
        "section_ids": [str(section_id)],
    }


_ANY_ID = str(uuid.UUID(int=7))
BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("POST", SLOTS): {},
    ("PUT", SLOTS): {"entries": [{"student_id": _ANY_ID, "starts_at": "10:00"}]},
    ("PUT", ATTENDANCE): {"entries": [{"student_id": _ANY_ID, "attended": True}]},
    ("POST", PACK): {},
    ("PUT", EVENT): {**_event_body(uuid.UUID(int=7)), "status": "planned"},
    ("POST", INVITE_PREVIEW): {},
    ("POST", INVITES): {"preview_token": "pi_" + "0" * 40},
    ("POST", CANCEL_PREVIEW): None,
    ("POST", CANCEL_SEND): {"preview_token": "pc_" + "0" * 40},
}
# Not owner permissions (docs/07 §6.2): probe as the principal.
BOLA_ACTOR: dict[tuple[str, str], str] = dict.fromkeys(
    (
        ("GET", EVENT),
        ("PUT", EVENT),
        ("GET", SECTION),
        ("POST", SLOTS),
        ("PUT", SLOTS),
        ("PUT", ATTENDANCE),
        ("POST", PACK),
        ("GET", PACK_FILE),
        ("GET", PACK_DOWNLOAD),
        ("POST", INVITE_PREVIEW),
        ("POST", INVITES),
        ("GET", INVITES),
        ("POST", CANCEL_PREVIEW),
        ("POST", CANCEL_SEND),
    ),
    "principal",
)


def matrix_specs(student: Callable[[Any], uuid.UUID]) -> dict[tuple[str, str], Builder]:
    """One builder per route (school A). ``student`` gives a 9A student of school A."""

    def meeting(w: Any) -> uuid.UUID:
        student(w)  # the shared 9A students exist before the meeting's slots are made
        return world_meeting(w)

    def pack_file(w: Any) -> uuid.UUID:
        meeting(w)
        return world_pack_file(w)

    def event(w: Any, suffix: str = "") -> str:
        return f"{EVENTS}/{meeting(w)}{suffix}"

    def section(w: Any, suffix: str = "") -> str:
        return event(w, f"/sections/{w.a.ids['section_9a']}{suffix}")

    def attendance(w: Any, r: str, a: Engine) -> Request:
        kid = student(w)
        ensure_slot(w, kid)
        return (
            section(w, "/attendance"),
            {"entries": [{"student_id": str(kid), "attended": True}]},
            {},
        )

    def put_event(w: Any, r: str, a: Engine) -> Request:
        ptm_id = meeting(w)
        return (
            f"{EVENTS}/{ptm_id}",
            {**_event_body(w.a.ids["section_9a"]), "status": "planned"},
            {"If-Match": f'W/"{_version(a, ptm_id)}"'},
        )

    return {
        ("GET", EVENTS): lambda w, r, a: (EVENTS, None, {}),
        ("POST", EVENTS): lambda w, r, a: (
            EVENTS,
            _event_body(w.a.ids["section_9a"]),
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
        ("GET", EVENT): lambda w, r, a: (event(w), None, {}),
        ("PUT", EVENT): put_event,
        ("GET", SECTION): lambda w, r, a: (section(w), None, {}),
        ("POST", SLOTS): lambda w, r, a: (
            "{}/{}/sections/{}/slots".format(EVENTS, *world_slots_section(w, a)),
            {},
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
        ("PUT", SLOTS): lambda w, r, a: (
            section(w, "/slots"),
            {"entries": [{"student_id": str(student(w)), "starts_at": "10:00"}]},
            {},
        ),
        ("PUT", ATTENDANCE): attendance,
        ("POST", PACK): lambda w, r, a: (
            section(w, "/pack"),
            {},
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
        ("GET", PACK_FILE): lambda w, r, a: (
            f"/api/v1/ptm-pack-files/{pack_file(w)}",
            None,
            {},
        ),
        ("GET", PACK_DOWNLOAD): lambda w, r, a: (
            f"/api/v1/ptm-pack-files/{pack_file(w)}/download-url",
            None,
            {},
        ),
        ("POST", INVITE_PREVIEW): lambda w, r, a: (event(w, "/invitations/preview"), {}, {}),
        ("POST", INVITES): lambda w, r, a: (
            event(w, "/invitations"),
            {"preview_token": "pi_" + "0" * 40},
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
        ("GET", INVITES): lambda w, r, a: (event(w, "/invitations"), None, {}),
        ("POST", CANCEL_PREVIEW): lambda w, r, a: (
            event(w, "/cancellation-message/preview"),
            None,
            {},
        ),
        ("POST", CANCEL_SEND): lambda w, r, a: (
            event(w, "/cancellation-message"),
            {"preview_token": "pc_" + "0" * 40},
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
    }


# Creates answer 201 / 202. Guard passed; the service refuses: the pack PDF is not made yet
# (download), the preview token is not the current one or WhatsApp is not connected in school A
# (send).
MATRIX_STATUS: dict[tuple[str, str], int] = {
    ("POST", EVENTS): 201,
    ("POST", SLOTS): 201,
    ("POST", PACK): 202,
    ("GET", PACK_DOWNLOAD): 409,
    ("POST", INVITES): 409,
    ("POST", CANCEL_SEND): 409,
}
