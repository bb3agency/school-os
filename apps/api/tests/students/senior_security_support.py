"""CBSE senior secondary requests for the security suites (wave F9; ADR-0071; FR-SNR-040).

Loaded by path from tests/security/test_authz_matrix.py and test_bola.py. School A's class XI
section comes from ``student_world.senior_section``; streams are written straight to the
database (synthetic names only) so a repeat by the next role never conflicts.
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import Engine, text

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]

CATALOGUE = "/api/v1/senior-secondary/catalogue"
STREAMS = "/api/v1/senior-secondary/streams"
STREAM = "/api/v1/senior-secondary/streams/{stream_id}"
GRID = "/api/v1/sections/{section_id}/senior-subjects"
PRECHECK = "/api/v1/senior-secondary/precheck"


def _sw() -> Any:
    return sys.modules["sos_test_student_world"]


def add_stream(admin: Engine, school: Any, name: str | None = None) -> uuid.UUID:
    """A stream of ``school`` (version 1) with one subject."""
    stream_id = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO sis.senior_streams (id, tenant_id, name, created_by, updated_by) "
                "VALUES (:i, :t, :n, :u, :u)"
            ),
            {
                "i": stream_id,
                "t": school.tenant_id,
                "n": name or f"Synthetic stream {uuid.uuid4().hex[:8]}",
                "u": school.people["owner"].user_id,
            },
        )
        c.execute(
            text(
                "INSERT INTO sis.senior_stream_subjects (id, tenant_id, stream_id, code) "
                "VALUES (:i, :t, :s, '042')"
            ),
            {"i": uuid.uuid4(), "t": school.tenant_id, "s": stream_id},
        )
    return stream_id


def b_stream(admin: Engine, w: Any) -> uuid.UUID:
    if "f9_senior_stream" not in w.b.ids:
        w.b.ids["f9_senior_stream"] = add_stream(admin, w.b)
    value: uuid.UUID = w.b.ids["f9_senior_stream"]
    return value


def _grid_section(w: Any, role: str, admin: Engine) -> uuid.UUID:
    """11A for school-wide readers; the scoped roles read their own section (a class that is
    not XI: ``applies`` false, still 200)."""
    if role == "class_teacher":
        value: uuid.UUID = w.a.ids["section_9a"]
        return value
    if role == "teacher":
        value = w.a.ids["section_10a"]
        return value
    section_id: uuid.UUID = _sw().senior_section(w, admin)[0]
    return section_id


def matrix_specs() -> dict[tuple[str, str], Builder]:
    def put_grid(w: Any, r: str, a: Engine) -> Request:
        section_id, student_id = _sw().senior_section(w, a)
        return (
            GRID.format(section_id=section_id),
            {"rows": [{"student_id": str(student_id), "exam_medium": "english"}]},
            {},
        )

    def put_stream(w: Any, r: str, a: Engine) -> Request:
        stream_id = add_stream(a, w.a)
        return (
            STREAM.format(stream_id=stream_id),
            {"name": f"Synthetic {uuid.uuid4().hex[:8]}", "subjects": []},
            {"If-Match": 'W/"1"'},
        )

    return {
        ("GET", CATALOGUE): lambda w, r, a: (CATALOGUE, None, {}),
        ("GET", STREAMS): lambda w, r, a: (STREAMS, None, {}),
        ("POST", STREAMS): lambda w, r, a: (
            STREAMS,
            {"name": f"Synthetic {uuid.uuid4().hex[:8]}", "subjects": [{"code": "042"}]},
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
        ("PUT", STREAM): put_stream,
        ("GET", GRID): lambda w, r, a: (
            GRID.format(section_id=_grid_section(w, r, a)),
            None,
            {},
        ),
        ("PUT", GRID): put_grid,
        ("GET", PRECHECK): lambda w, r, a: (f"{PRECHECK}?class_code=XI", None, {}),
    }


MATRIX_STATUS: dict[tuple[str, str], int] = {("POST", STREAMS): 201}

# BOLA: school B's stream and section. student.update_nonidentity is the office's and the
# principal's, not the owner's (docs/07 §6.2).
BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PUT", STREAM): {"name": "Synthetic takeover", "subjects": []},
    ("PUT", GRID): {"rows": [{"student_id": str(uuid.UUID(int=11)), "exam_medium": "english"}]},
}
BOLA_ACTOR: dict[tuple[str, str], str] = {("PUT", GRID): "principal"}
