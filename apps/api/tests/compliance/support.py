"""Test support for the compliance certificate register (FC-01). Synthetic data only.

A school of its own with one member per system role, documents inserted with the documents test
support, and row builders that use the admin engine (no API client needed; also used by the
security suites).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine, text

_HERE = Path(__file__).resolve()
TESTS = _HERE.parents[1]


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


W = _load("sos_test_api_world", TESTS / "api" / "world.py")
D = _load("sos_test_documents_support", TESTS / "documents" / "support.py")

BASE = "/api/v1/compliance"
ROLES = (
    "owner",
    "principal",
    "office_admin",
    "office_staff",
    "accountant",
    "exam_coordinator",
    "class_teacher",
    "teacher",
    "auditor_readonly",
)
READERS = frozenset({"owner", "principal", "office_admin", "auditor_readonly"})
MANAGERS = frozenset({"owner", "principal", "office_admin"})


@dataclass
class ComplianceSchool:
    tenant_id: uuid.UUID
    people: dict[str, Any] = field(default_factory=dict)
    ids: dict[str, uuid.UUID] = field(default_factory=dict)


def set_boards(admin: Engine, tenant_id: uuid.UUID, boards: list[str]) -> None:
    with admin.begin() as c:
        c.execute(
            text("UPDATE core.tenants SET boards = :b WHERE id = :t"), {"b": boards, "t": tenant_id}
        )


def make_school(admin: Engine, boards: list[str] | None = None) -> ComplianceSchool:
    s = W.School(W.provision_school())
    s.people["owner"] = W.add_member(admin, s.tenant_id, ["owner"])
    W.build_structure(s, s.people["owner"])
    for role in ROLES[1:]:
        scopes: list[tuple[str, uuid.UUID | None]] = []
        if role == "class_teacher":
            scopes = [("section", s.ids["section_9a"])]
        elif role == "teacher":
            scopes = [("class", s.ids["class_x"])]
        s.people[role] = W.add_member(admin, s.tenant_id, [role], scopes=scopes)
    set_boards(admin, s.tenant_id, boards or ["BSEAP"])
    return ComplianceSchool(tenant_id=s.tenant_id, people=s.people, ids=s.ids)


def document(admin: Engine, school: Any, *, purpose: str = "other", **kw: Any) -> uuid.UUID:
    """A clean PDF school document (``other``/certificate: also publishable on Appendix IX)."""
    D.memory_store()
    doc_id: uuid.UUID = D.make_document(
        admin,
        school.tenant_id,
        school.people["owner"].user_id,
        purpose=purpose,
        doc_type="certificate" if purpose == "other" else purpose,
        sensitivity="C1",
        **kw,
    )
    return doc_id


def today() -> dt.date:
    """Today in IST (the service's calendar)."""
    return dt.datetime.now(dt.UTC).astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()


def certificate(
    admin: Engine,
    school: Any,
    *,
    kind: str = "fire_noc",
    valid_until: dt.date | None = None,
    label: str | None = None,
    owner: uuid.UUID | None = None,
) -> uuid.UUID:
    """A current certificate of ``school`` (version 1), inserted directly."""
    cid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.compliance_certificates (id, tenant_id, kind, label, valid_until, "
                "owner_membership_id, recorded_by) VALUES (:i, :t, :k, :l, :v, :o, :u)"
            ),
            {
                "i": cid,
                "t": school.tenant_id,
                "k": kind,
                "l": label if kind == "other" else None,
                "v": valid_until,
                "o": owner,
                "u": school.people["owner"].user_id,
            },
        )
    return cid


def row(admin: Engine, certificate_id: uuid.UUID) -> dict[str, Any]:
    with admin.connect() as c:
        found = c.execute(
            text("SELECT * FROM ops.compliance_certificates WHERE id = :i"), {"i": certificate_id}
        ).one()
    return dict(found._mapping)


def pack(admin: Engine, school: Any) -> uuid.UUID:
    """A generated inspection pack of ``school`` (FC-07), inserted directly."""
    pid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.inspection_packs (id, tenant_id, pack_key, pack_version, "
                "pack_label, authority, verified, items, counts, generated_by) VALUES (:i, :t, "
                "'fire_inspection', 1, 'Fire department inspection', 'State fire services "
                "department', false, '[]', '{}', :u)"
            ),
            {"i": pid, "t": school.tenant_id, "u": school.people["owner"].user_id},
        )
    return pid


# --- security suites (authz matrix, BOLA) -----------------------------------------------------

Request = tuple[str, dict[str, Any] | None, dict[str, str]]


def pack_file(admin: Engine, school: Any) -> uuid.UUID:
    """A queued combined PDF of a pack of ``school`` (FR-COMP-071), inserted directly."""
    pid = pack(admin, school)
    fid = uuid.uuid4()
    owner = school.people["owner"]
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.exports (id, tenant_id, kind, layout_version, formats, language, "
                "scope, student_ids, student_count, status, requested_by, "
                "requested_by_membership) VALUES (:i, :t, 'inspection_pack', 1, ARRAY['pdf'], "
                "'en', CAST(:s AS jsonb), '{}', 0, 'queued', :u, :m)"
            ),
            {
                "i": fid,
                "t": school.tenant_id,
                "s": f'{{"pack_id": "{pid}", "registers": []}}',
                "u": owner.user_id,
                "m": owner.membership_id,
            },
        )
    return fid


def b_pack_file(admin: Engine, w: Any) -> uuid.UUID:
    """A pack PDF of school B (BOLA: school A's callers get 404)."""
    if "bola_inspection_pack_file" not in w.b.ids:
        w.b.ids["bola_inspection_pack_file"] = pack_file(admin, w.b)
    value: uuid.UUID = w.b.ids["bola_inspection_pack_file"]
    return value


def b_certificate(admin: Engine, w: Any) -> uuid.UUID:
    """A certificate of school B (BOLA: school A's callers get 404)."""
    if "bola_compliance_certificate" not in w.b.ids:
        w.b.ids["bola_compliance_certificate"] = certificate(
            admin, w.b, kind="other", label="School B certificate"
        )
    value: uuid.UUID = w.b.ids["bola_compliance_certificate"]
    return value


def b_pack(admin: Engine, w: Any) -> uuid.UUID:
    """An inspection pack of school B (FC-07; BOLA: school A's callers get 404)."""
    if "bola_inspection_pack" not in w.b.ids:
        w.b.ids["bola_inspection_pack"] = pack(admin, w.b)
    value: uuid.UUID = w.b.ids["bola_inspection_pack"]
    return value


def b_object(admin: Engine, w: Any, template: str) -> uuid.UUID:
    """School B's object for a compliance route: a pack on the pack routes, a pack PDF on the
    pack file routes, else a certificate."""
    if "{pack_id}" in template:
        return b_pack(admin, w)
    if "{export_id}" in template:
        return b_pack_file(admin, w)
    return b_certificate(admin, w)


def matrix_specs() -> dict[tuple[str, str], Any]:
    """Valid requests for the generated authz matrix (school A; FR-COMP-017)."""

    def on_new(suffix: str) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            cid = certificate(a, w.a, kind="other", label="Matrix certificate")
            return f"{BASE}/certificates/{cid}{suffix}", None, {"If-Match": 'W/"1"'}

        return build

    def put(w: Any, r: str, a: Engine) -> Request:
        path, _body, headers = on_new("")(w, r, a)
        return path, {"label": "Matrix certificate", "valid_until": None}, headers

    return {
        ("GET", f"{BASE}/certificates"): lambda w, r, a: (f"{BASE}/certificates", None, {}),
        ("GET", f"{BASE}/summary"): lambda w, r, a: (f"{BASE}/summary", None, {}),
        ("POST", f"{BASE}/certificates"): lambda w, r, a: (
            f"{BASE}/certificates",
            {"kind": "other", "label": f"Matrix {uuid.uuid4().hex[:6]}"},
            {},
        ),
        ("GET", f"{BASE}/certificates/{{certificate_id}}"): on_new(""),
        ("PUT", f"{BASE}/certificates/{{certificate_id}}"): put,
        ("POST", f"{BASE}/certificates/{{certificate_id}}:remove"): on_new(":remove"),
        # FC-07 / FO-12 inspection readiness packs (FR-COMP-044).
        ("GET", f"{BASE}/inspection-readiness"): lambda w, r, a: (
            f"{BASE}/inspection-readiness",
            None,
            {},
        ),
        ("GET", f"{BASE}/inspection-packs"): lambda w, r, a: (f"{BASE}/inspection-packs", None, {}),
        ("POST", f"{BASE}/inspection-packs"): lambda w, r, a: (
            f"{BASE}/inspection-packs",
            {"pack_key": "fire_inspection"},
            {},
        ),
        ("GET", f"{BASE}/inspection-packs/{{pack_id}}"): lambda w, r, a: (
            f"{BASE}/inspection-packs/{pack(a, w.a)}",
            None,
            {},
        ),
        ("GET", f"{BASE}/inspection-packs/{{pack_id}}/index"): lambda w, r, a: (
            f"{BASE}/inspection-packs/{pack(a, w.a)}/index",
            None,
            {},
        ),
        # FR-COMP-071..073 (D88): the pack as one PDF (a pack without registers).
        ("POST", f"{BASE}/inspection-packs/{{pack_id}}/pdf"): lambda w, r, a: (
            f"{BASE}/inspection-packs/{pack(a, w.a)}/pdf",
            None,
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
        ("GET", f"{BASE}/inspection-pack-files/{{export_id}}"): lambda w, r, a: (
            f"{BASE}/inspection-pack-files/{pack_file(a, w.a)}",
            None,
            {},
        ),
        ("GET", f"{BASE}/inspection-pack-files/{{export_id}}/download-url"): lambda w, r, a: (
            f"{BASE}/inspection-pack-files/{pack_file(a, w.a)}/download-url",
            None,
            {},
        ),
    }


MATRIX_CREATES = frozenset({f"{BASE}/certificates", f"{BASE}/inspection-packs"})
# Accepted (202): the combined pack PDF is made in the background.
MATRIX_ACCEPTED = frozenset({f"{BASE}/inspection-packs/{{pack_id}}/pdf"})
# Guard passed: the file is still queued (409 export_not_ready).
MATRIX_STATUS: dict[tuple[str, str], int] = {
    ("GET", f"{BASE}/inspection-pack-files/{{export_id}}/download-url"): 409,
}

# BOLA: valid bodies for the writes on school B's certificate (FR-COMP-018).
BOLA_PREFIX = f"{BASE}/"
BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PUT", f"{BASE}/certificates/{{certificate_id}}"): {"label": "Changed by A"},
    ("POST", f"{BASE}/certificates/{{certificate_id}}:remove"): None,
    ("POST", f"{BASE}/inspection-packs/{{pack_id}}/pdf"): None,
}
