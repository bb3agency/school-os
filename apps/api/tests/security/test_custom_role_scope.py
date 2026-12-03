"""A custom role limited to no class reaches no class's data (FR-IAM-037; SEC-003, SEC-015).

System roles hold most permissions school-wide, so the authorization matrix never shows whether a
route without ``scope="school"`` (every ``require_any`` route) really applies object scope. Custom
roles are always scoped (docs/07 §6.1). Here one synthetic member holds **every** tenant permission
through a custom role, for no class at all, and sends the matrix's valid request to each of those
routes. Each must refuse (4xx) or be on the pinned ``ANSWERS`` list: school configuration and
catalogues without personal data, the caller's own things, and lists that come back empty. Answers
never name a student. A new route that answers such a member fails until somebody has decided
that it may, or gives it ``scope="school"`` or an object check.
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.authz.catalog import AUTHENTICATED, permission_catalog, system_roles

pytestmark = pytest.mark.db


def _load_matrix() -> ModuleType:
    name = "sos_test_authz_matrix"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).with_name("test_authz_matrix.py")
        )
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


M = _load_matrix()
W = M.W
world = W.world
api = W.api


class _As:
    """The matrix's api client with every call made by ``who`` instead."""

    def __init__(self, inner: Any, who: Any) -> None:
        self.inner, self.who = inner, who

    def call(self, _who: Any, *args: Any, **kw: Any) -> Any:
        return self.inner.call(self.who, *args, **kw)


def _nobody(admin: Engine, w: Any) -> Any:
    """Every tenant permission through a custom role, for no class at all."""
    if "custom_nobody" not in w.a.people:
        role_id = uuid.uuid4()
        with admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO core.roles (id, tenant_id, key, name_en, name_te, is_system) "
                    "VALUES (:r, :t, 'everything_scoped', 'Everything', 'Everything', false)"
                ),
                {"r": role_id, "t": w.a.tenant_id},
            )
            for key, pdef in permission_catalog().items():
                if pdef.is_platform or pdef.implicit:
                    continue
                c.execute(
                    text(
                        "INSERT INTO core.role_permissions (tenant_id, role_id, permission_key) "
                        "VALUES (:t, :r, :p)"
                    ),
                    {"t": w.a.tenant_id, "r": role_id, "p": key},
                )
        w.a.people["custom_nobody"] = W.add_member(admin, w.a.tenant_id, ["everything_scoped"])
    return w.a.people["custom_nobody"]


def _role_for(key: tuple[str, str]) -> str:
    guard = M.ROUTES[key]
    permissions = {guard.sos_permission, *getattr(guard, "sos_any_of", ())}
    order = ("principal", "owner", "office_admin", *system_roles())
    return next(r for r in order if permissions & system_roles()[r].permission_keys)


KEYS = sorted(
    k
    for k, g in M.ROUTES.items()
    if g.sos_permission != AUTHENTICATED and getattr(g, "sos_scope", None) != "school"
)
ANSWERS = {
    ("GET", "/api/v1/academic-years"),
    ("GET", "/api/v1/academic-years/{year_id}"),
    ("GET", "/api/v1/academic-years/{year_id}/assessment-schemes"),
    ("GET", "/api/v1/academic-years/{year_id}/attendance-eligibility/settings"),
    ("GET", "/api/v1/academic-years/{year_id}/calendar"),
    ("GET", "/api/v1/academic-years/{year_id}/calendar/month"),
    ("GET", "/api/v1/academic-years/{year_id}/hpc-formats"),
    ("GET", "/api/v1/academic-years/{year_id}/subjects"),
    ("GET", "/api/v1/apaar/consents"),
    ("GET", "/api/v1/apaar/consents/summary"),
    ("GET", "/api/v1/apaar/settings"),
    ("GET", "/api/v1/assessment-schemes"),
    ("GET", "/api/v1/attendance-condonations"),
    ("GET", "/api/v1/attendance-condonations/print"),
    ("GET", "/api/v1/attendance-eligibility"),
    ("GET", "/api/v1/attendance-letters"),
    # FR-FIT-084: the sections the caller reaches with attendance.read; for no class an empty day.
    ("GET", "/api/v1/attendance/day"),
    ("GET", "/api/v1/attributes"),
    ("GET", "/api/v1/board-candidates/schemes"),
    ("GET", "/api/v1/board-marks"),
    ("GET", "/api/v1/certificates"),
    ("GET", "/api/v1/certificates/formats"),
    # FR-FIT-028: the next number of each certificate type, no student.
    ("GET", "/api/v1/certificates/serial-numbers"),
    ("GET", "/api/v1/certificates/types"),
    ("GET", "/api/v1/change-requests"),
    ("GET", "/api/v1/circulars"),
    ("GET", "/api/v1/classes"),
    ("GET", "/api/v1/consent-purposes"),
    ("GET", "/api/v1/consents/summary"),
    ("GET", "/api/v1/documents"),
    ("POST", "/api/v1/documents/search"),
    ("POST", "/api/v1/documents/uploads"),
    ("GET", "/api/v1/dq/apaar-board"),
    ("GET", "/api/v1/dq/calendar"),
    ("GET", "/api/v1/dq/findings"),
    ("GET", "/api/v1/dq/profiles"),
    ("GET", "/api/v1/dq/readiness"),
    ("GET", "/api/v1/dq/readiness/{profile_key}"),
    ("GET", "/api/v1/dq/readiness/{profile_key}/fix-letters"),
    ("GET", "/api/v1/dq/readiness/{profile_key}/follow-ups"),
    ("POST", "/api/v1/dq/readiness/{profile_key}/runs"),
    ("GET", "/api/v1/dq/rules"),
    ("POST", "/api/v1/dq/runs"),
    ("GET", "/api/v1/dq/summary"),
    ("GET", "/api/v1/dq/udise-corrections"),
    ("GET", "/api/v1/dq/udise-corrections/candidates"),
    ("GET", "/api/v1/dq/udise-corrections/{correction_id}"),
    ("GET", "/api/v1/dq/udise-todo"),
    ("GET", "/api/v1/exam-rooms"),
    ("GET", "/api/v1/exams"),
    ("GET", "/api/v1/exams/{exam_id}/schedule"),
    ("GET", "/api/v1/export-profiles"),
    ("GET", "/api/v1/exports"),
    ("GET", "/api/v1/hpc-batches"),
    ("GET", "/api/v1/hpc/formats"),
    ("GET", "/api/v1/import-presets"),
    ("GET", "/api/v1/import-presets/template"),
    ("GET", "/api/v1/import-templates"),
    ("GET", "/api/v1/imports"),
    ("GET", "/api/v1/insights/flags"),
    ("GET", "/api/v1/insights/settings"),
    ("GET", "/api/v1/insights/summary"),
    ("GET", "/api/v1/invigilation-duties/mine"),
    ("POST", "/api/v1/knowledge/ask"),
    ("GET", "/api/v1/knowledge/conversations"),
    ("GET", "/api/v1/knowledge/data-handling"),
    ("GET", "/api/v1/knowledge/gaps"),
    ("GET", "/api/v1/knowledge/gaps/summary"),
    ("DELETE", "/api/v1/knowledge/memories"),
    ("GET", "/api/v1/knowledge/memories"),
    ("POST", "/api/v1/knowledge/memories"),
    ("GET", "/api/v1/knowledge/memory-settings"),
    ("PUT", "/api/v1/knowledge/memory-settings"),
    ("POST", "/api/v1/knowledge/search"),
    ("GET", "/api/v1/knowledge/usage"),
    ("GET", "/api/v1/knowledge/verified-answers"),
    ("GET", "/api/v1/messaging/account"),
    ("GET", "/api/v1/messaging/automatic"),
    ("GET", "/api/v1/messaging/broadcasts"),
    ("GET", "/api/v1/messaging/broadcasts/{broadcast_id}"),
    ("GET", "/api/v1/messaging/broadcasts/{broadcast_id}/follow-up"),
    ("GET", "/api/v1/messaging/contact-changes"),
    ("GET", "/api/v1/messaging/coverage"),
    ("GET", "/api/v1/messaging/numbers-to-check"),
    ("GET", "/api/v1/messaging/settings"),
    ("GET", "/api/v1/messaging/templates"),
    ("GET", "/api/v1/notices/{notice_id}/broadcasts"),
    ("GET", "/api/v1/permissions"),
    ("GET", "/api/v1/privacy/admission-notices/pending"),
    ("GET", "/api/v1/privacy/files/{export_id}"),
    ("GET", "/api/v1/privacy/files/{export_id}/download-url"),
    ("GET", "/api/v1/privacy/notices"),
    ("GET", "/api/v1/privacy/readiness"),
    ("GET", "/api/v1/privacy/record-classes"),
    ("POST", "/api/v1/privacy/requests/search"),
    ("GET", "/api/v1/privacy/templates"),
    ("POST", "/api/v1/privacy/templates/{key}/pdf"),
    ("GET", "/api/v1/privacy/templates/{key}/preview"),
    ("GET", "/api/v1/ptm-events"),
    ("GET", "/api/v1/report-card-batches"),
    ("GET", "/api/v1/report-cards/settings"),
    ("GET", "/api/v1/report-cards/settings/parent-links"),
    ("GET", "/api/v1/roles"),
    ("GET", "/api/v1/scheme-packs"),
    ("POST", "/api/v1/scheme-packs/certificates"),
    ("GET", "/api/v1/sections"),
    ("GET", "/api/v1/senior-secondary/catalogue"),
    ("GET", "/api/v1/senior-secondary/precheck"),
    ("GET", "/api/v1/senior-secondary/streams"),
    ("GET", "/api/v1/students"),
    ("POST", "/api/v1/students/search"),
    # FR-FIT-006/007: look-alikes and families among the children in reach only.
    ("POST", "/api/v1/students/entry-check"),
    ("GET", "/api/v1/subject-allocations/mine"),
    ("GET", "/api/v1/support/tickets"),
    ("POST", "/api/v1/support/tickets"),
    ("GET", "/api/v1/tally/status"),
    ("GET", "/api/v1/tasks"),
    ("GET", "/api/v1/tc-requests"),
    ("GET", "/api/v1/users"),
    ("GET", "/api/v1/users/{user_id}"),
    # FR-ACC-060..066: staff, no student. The first says why nothing may be changed, the second
    # refuses each person in the answer (role_not_grantable), the third offers a free name.
    ("GET", "/api/v1/users/{user_id}/sign-in"),
    ("POST", "/api/v1/users/batch"),
    ("POST", "/api/v1/users/sign-in-name-suggestion"),
    ("PATCH", "/api/v1/users/{user_id}"),
    ("PUT", "/api/v1/users/{user_id}/roles"),
    ("PUT", "/api/v1/users/{user_id}/scopes"),
}
# The answer repeats the student ids of the request itself, nothing else about them; a UDISE+
# request keeps its lines, those out of reach as ``unavailable`` without a name (FR-UDI-007).
ECHOES = {
    ("GET", "/api/v1/dq/udise-corrections/{correction_id}"),
    ("POST", "/api/v1/dq/runs"),
    ("POST", "/api/v1/dq/readiness/{profile_key}/runs"),
    ("POST", "/api/v1/scheme-packs/certificates"),
}
# School objects that were reachable with a class-limited grant until wave A2 (FR-IAM-037).
SCHOOL_ONLY = {
    ("GET", "/api/v1/audit/events"),
    ("GET", "/api/v1/audit/export"),
    ("GET", "/api/v1/audit/verify"),
    ("POST", "/api/v1/audit/verify"),
    ("GET", "/api/v1/breakglass/requests"),
    ("GET", "/api/v1/breakglass/requests/{request_id}"),
    ("POST", "/api/v1/breakglass/requests/{request_id}/approve"),
    ("POST", "/api/v1/breakglass/requests/{request_id}/deny"),
    ("POST", "/api/v1/breakglass/grants/{grant_id}/revoke"),
    ("PATCH", "/api/v1/tenant"),
    ("GET", "/api/v1/tenant/billing"),
    ("GET", "/api/v1/tenant/billing/invoices"),
    ("GET", "/api/v1/dq/calendar/assignees"),
    ("POST", "/api/v1/dq/calendar"),
    ("PUT", "/api/v1/dq/calendar/{event_key}"),
    ("DELETE", "/api/v1/dq/calendar/{event_key}"),
    ("POST", "/api/v1/privacy/notices"),
    ("POST", "/api/v1/privacy/readiness/marks"),
}


def _students(admin: Engine, w: Any) -> list[str]:
    with admin.connect() as c:
        rows = c.execute(
            text("SELECT id::text FROM sis.students WHERE tenant_id = :t"), {"t": w.a.tenant_id}
        )
        return [r[0] for r in rows]


@pytest.mark.parametrize("key", KEYS, ids=lambda k: f"{k[0]} {k[1]}")
def test_FR_IAM_037_custom_role_for_no_class_reaches_nothing(
    world: Any, api: Any, admin_engine: Engine, key: tuple[str, str]
) -> None:
    who = _nobody(admin_engine, world)
    res = M._call(_As(api, who), world, admin_engine, _role_for(key), key)
    assert res.status_code < 500, res.text
    if key not in ANSWERS:
        assert res.status_code >= 400, f"{key} answers a role limited to no class: {res.text[:500]}"
        return
    assert res.status_code < 300, f"{key}: {res.status_code} {res.text[:500]}"
    if key not in ECHOES:
        named = [s for s in _students(admin_engine, world) if s in res.text]
        assert named == [], f"{key} names students outside the caller's classes"


@pytest.mark.parametrize("key", sorted(SCHOOL_ONLY), ids=lambda k: f"{k[0]} {k[1]}")
def test_FR_IAM_037_school_objects_need_a_school_wide_grant(
    world: Any, api: Any, admin_engine: Engine, key: tuple[str, str]
) -> None:
    who = _nobody(admin_engine, world)
    res = M._call(_As(api, who), world, admin_engine, _role_for(key), key)
    assert (res.status_code, res.json()["code"]) == (403, "forbidden"), res.text


# --- two roles at once (FR-IAM-038) ---------------------------------------------------------------

READER = "accountant"
"""A system role with school-wide student and document reads, and no student permission beyond."""


def _mixed(admin: Engine, w: Any) -> Any:
    """Every tenant permission for no class at all, AND an ordinary school-wide reader's role."""
    if "mixed_nobody" not in w.a.people:
        _nobody(admin, w)
        w.a.people["mixed_nobody"] = W.add_member(
            admin, w.a.tenant_id, ["everything_scoped", READER]
        )
    return w.a.people["mixed_nobody"]


def _school_wide(key: tuple[str, str]) -> bool:
    """Whether the reader's role alone opens the route (then it may answer)."""
    guard = M.ROUTES[key]
    held = system_roles()[READER].permission_keys
    return bool({guard.sos_permission, *getattr(guard, "sos_any_of", ())} & held)


MIXED_KEYS = [k for k in KEYS if not _school_wide(k)]
# About a document the reader's role opens, never about a student: a verified answer quotes
# documents the caller can see, and is shown only to people who can see them.
MIXED_ANSWERS = ANSWERS | {
    ("POST", "/api/v1/knowledge/verified-answers"),
    ("POST", "/api/v1/knowledge/verified-answers/{answer_id}/review"),
    ("POST", "/api/v1/knowledge/verified-answers/{answer_id}/retire"),
}


@pytest.mark.parametrize("key", MIXED_KEYS, ids=lambda k: f"{k[0]} {k[1]}")
def test_FR_IAM_040_another_roles_reach_does_not_widen_a_scoped_permission(
    world: Any, api: Any, admin_engine: Engine, key: tuple[str, str]
) -> None:
    """The route's own permission is held for no class; the student and document reads for the
    whole school come from another role and must not let the route answer about a student."""
    who = _mixed(admin_engine, world)
    res = M._call(_As(api, who), world, admin_engine, _role_for(key), key)
    assert res.status_code < 500, res.text
    if key not in MIXED_ANSWERS:
        assert res.status_code >= 400, f"{key} answers outside its own scope: {res.text[:500]}"
    elif res.status_code < 300 and key not in ECHOES:
        named = [s for s in _students(admin_engine, world) if s in res.text]
        assert named == [], f"{key} names students its permission does not reach"


def test_FR_IAM_037_the_list_of_answering_routes_is_current() -> None:
    assert set(KEYS) >= ANSWERS
    assert not ANSWERS & SCHOOL_ONLY
    assert set(MIXED_KEYS) >= MIXED_ANSWERS - ANSWERS
