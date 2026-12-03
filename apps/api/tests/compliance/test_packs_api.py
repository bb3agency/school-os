"""Inspection readiness packs over HTTP (FC-07, FO-12; FR-COMP-024..FR-COMP-045). Real
database (RLS), synthetic data only.

The office sees, per authority, which items SchoolOS holds (certificates from the FC-01
register, registers, the Appendix IX page, the privacy notice, the DPDP checklist) and which it
does not track yet, then makes a pack: the states are frozen, the registers chosen are listed,
the index prints, and making it is audited in the same transaction.
"""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.audit import service as audit_service
from app.compliance import packs
from app.compliance.packs_page import STYLE_CSP

pytestmark = pytest.mark.db
S = sys.modules["sos_test_compliance_support"]
W = S.W
BASE = S.BASE


def _readiness(api: Any, who: Any) -> dict[str, Any]:
    res = api.call(who, "GET", f"{BASE}/inspection-readiness")
    assert res.status_code == 200, res.text
    out: dict[str, Any] = res.json()
    return out


def _pack(readiness: dict[str, Any], key: str) -> dict[str, Any]:
    (found,) = [p for p in readiness["packs"] if p["key"] == key]
    out: dict[str, Any] = found
    return out


def _items(pack: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {i["key"]: i for i in pack["items"]}


def _generate(api: Any, who: Any, **body: Any) -> dict[str, Any]:
    res = api.call(who, "POST", f"{BASE}/inspection-packs", json=body)
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    return out


def _codes(res: Any) -> set[str]:
    return {e["code"] for e in res.json().get("errors", [])}


def _pack_rows(admin: Engine, tenant_id: uuid.UUID) -> int:
    with admin.connect() as c:
        n: int = c.execute(
            text("SELECT count(*) FROM ops.inspection_packs WHERE tenant_id = :t"),
            {"t": tenant_id},
        ).scalar_one()
    return n


# --- authorization (FR-COMP-044) --------------------------------------------------------------


def test_FR_COMP_044_read_and_make_by_role(api: Any, school: Any) -> None:
    for role in S.ROLES:
        who = school.people[role]
        res = api.call(who, "GET", f"{BASE}/inspection-readiness")
        assert res.status_code == (200 if role in S.READERS else 403), (role, res.text)
        res = api.call(who, "GET", f"{BASE}/inspection-packs")
        assert res.status_code == (200 if role in S.READERS else 403), (role, res.text)
        res = api.call(
            who, "POST", f"{BASE}/inspection-packs", json={"pack_key": "fire_inspection"}
        )
        assert res.status_code == (201 if role in S.MANAGERS else 403), (role, res.text)


def test_FR_COMP_042_other_school_pack_is_404(api: Any, school: Any, admin_engine: Engine) -> None:
    other = S.make_school(admin_engine)
    made = _generate(api, other.people["owner"], pack_key="fire_inspection")
    owner = school.people["owner"]
    for suffix in ("", "/index"):
        res = api.call(owner, "GET", f"{BASE}/inspection-packs/{made['id']}{suffix}")
        assert res.status_code == 404, (suffix, res.text)
        random = api.call(owner, "GET", f"{BASE}/inspection-packs/{uuid.uuid4()}{suffix}")
        assert random.status_code == 404
    assert api.call(owner, "GET", f"{BASE}/inspection-packs").json() == []


# --- readiness (FR-COMP-025..FR-COMP-031) -------------------------------------------------------


def test_FR_COMP_026_readiness_states_per_source(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    today = S.today()
    S.certificate(admin_engine, school, kind="fire_noc", valid_until=today - dt.timedelta(days=3))
    S.certificate(admin_engine, school, kind="building_safety", valid_until=None)  # no copy
    doc = S.document(admin_engine, school)
    cid = S.certificate(
        admin_engine, school, kind="state_recognition", valid_until=today + dt.timedelta(days=30)
    )
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE ops.compliance_certificates SET document_id = :d WHERE id = :i"),
            {"d": doc, "i": cid},
        )
    out = _readiness(api, school.people["auditor_readonly"])
    assert out["verified"] is False
    keys = {p["key"] for p in out["packs"]}
    assert "cbse_inspection" not in keys  # AP State Board school
    assert {"deo_inspection", "apsermc_inspection", "fire_inspection"} <= keys
    deo = _items(_pack(out, "deo_inspection"))
    assert deo["fire_noc"]["state"] == "expired"
    assert deo["building_safety"]["state"] == "no_copy"
    assert deo["state_recognition"]["state"] == "expiring"
    assert deo["state_recognition"]["has_copy"] is True
    assert deo["state_recognition"]["certificate_id"] == str(cid)
    assert deo["trust_registration"]["state"] == "missing"
    assert deo["admission_register"]["state"] == "ready"
    assert deo["admission_register"]["included"] is None
    assert deo["privacy_notice"]["state"] == "missing"
    assert deo["committees"]["state"] == "incomplete"  # FC-05: no committee constituted yet
    assert deo["committees"]["applicable"] >= 5
    apsermc = _items(_pack(out, "apsermc_inspection"))
    assert "cbse_affiliation" not in apsermc
    assert apsermc["dpdp_readiness"]["state"] == "incomplete"
    assert apsermc["dpdp_readiness"]["applicable"] >= 1
    counts = _pack(out, "deo_inspection")["counts"]
    assert counts["missing"] >= 2  # expired fire NOC + missing papers
    # no copy + expiring + the wellbeing checklist (FR-WEL-023) + committees (FC-05)
    assert counts["attention"] == 4
    assert deo["student_wellbeing"]["state"] == "incomplete"
    assert counts["not_tracked"] == 6  # papers kept in the school's own files


def test_FR_COMP_025_cbse_school_gets_the_cbse_pack(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    S.set_boards(admin_engine, school.tenant_id, ["CBSE"])
    out = _readiness(api, school.people["principal"])
    cbse = _items(_pack(out, "cbse_inspection"))
    assert cbse["disclosure"]["state"] == "missing"  # nothing published yet
    assert cbse["cbse_affiliation"]["state"] == "missing"
    assert cbse["safety_drills"]["state"] == "missing"  # nothing logged yet (FR-FIT-107)
    assert "state_recognition" not in _items(_pack(out, "deo_inspection"))


# --- making a pack (FR-COMP-032..FR-COMP-037) ---------------------------------------------------


def test_FR_COMP_032_generate_freezes_states_and_audits(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    office = school.people["office_admin"]
    made = _generate(
        api,
        office,
        pack_key="deo_inspection",
        visit_on="2026-12-01",
        registers=["admission_register"],
    )
    items = {i["key"]: i for i in made["items"]}
    assert items["admission_register"]["state"] == "ready"
    assert items["admission_register"]["included"] is True
    assert items["tc_register"]["state"] == "left_out"
    assert made["counts"]["left_out"] == 2
    assert made["registers"] == ["admission_register"]
    assert made["academic_year_id"] == str(school.ids["year"])  # the current year
    assert made["academic_year_label"] == W.YEAR_LABEL
    assert made["verified"] is False
    assert made["generated_by_name"]
    # Frozen: a certificate recorded later does not change the pack.
    S.certificate(admin_engine, school, kind="trust_registration")
    again = api.call(office, "GET", f"{BASE}/inspection-packs/{made['id']}").json()
    assert {i["key"]: i for i in again["items"]}["trust_registration"]["state"] == "missing"
    live = _items(_pack(_readiness(api, office), "deo_inspection"))
    assert live["trust_registration"]["state"] == "no_copy"
    (event,) = W.audit_events(admin_engine, school.tenant_id, packs.ACTION)
    assert event["resource_type"] == "inspection_pack"
    assert str(event["resource_id"]) == made["id"]
    summary = event["summary"]
    assert summary["pack_key"] == "deo_inspection"
    assert summary["registers"] == ["admission_register"]
    assert summary["left_out"] == 2
    listed = api.call(school.people["auditor_readonly"], "GET", f"{BASE}/inspection-packs").json()
    assert [p["id"] for p in listed] == [made["id"]]


def test_FR_COMP_035_audit_failure_rolls_back_the_pack(
    api: Any, school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("audit down")

    monkeypatch.setattr(audit_service, "record", boom)
    try:
        res = api.call(
            school.people["owner"],
            "POST",
            f"{BASE}/inspection-packs",
            json={"pack_key": "fire_inspection"},
        )
        assert res.status_code >= 500
    except RuntimeError:
        pass
    assert _pack_rows(admin_engine, school.tenant_id) == 0


def test_FR_COMP_033_errors(api: Any, school: Any, admin_engine: Engine) -> None:
    owner = school.people["owner"]
    res = api.call(owner, "POST", f"{BASE}/inspection-packs", json={"pack_key": "cbse_inspection"})
    assert res.status_code == 422  # not a CBSE school
    assert _codes(res) == {"unknown_pack"}
    res = api.call(
        owner,
        "POST",
        f"{BASE}/inspection-packs",
        json={"pack_key": "fire_inspection", "registers": ["admission_register"]},
    )
    assert res.status_code == 422
    assert _codes(res) == {"unknown_register"}
    other = S.make_school(admin_engine)
    with admin_engine.connect() as c:
        year: uuid.UUID = c.execute(
            text("SELECT id FROM core.academic_years WHERE tenant_id = :t LIMIT 1"),
            {"t": other.tenant_id},
        ).scalar_one()
    res = api.call(
        owner,
        "POST",
        f"{BASE}/inspection-packs",
        json={"pack_key": "fire_inspection", "academic_year_id": str(year)},
    )
    assert res.status_code == 422
    assert _codes(res) == {"academic_year_not_found"}
    res = api.call(owner, "POST", f"{BASE}/inspection-packs", json={"pack_key": "x", "extra": 1})
    assert res.status_code == 422
    assert _pack_rows(admin_engine, school.tenant_id) == 0


def test_FR_COMP_034_registers_need_register_read(
    api: Any, school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every manager holds register.read today; a permission no one holds stands in for a
    # manager without it.
    monkeypatch.setattr(packs, "REGISTER_READ", "register.read.nobody")
    office = school.people["office_admin"]
    res = api.call(
        office,
        "POST",
        f"{BASE}/inspection-packs",
        json={"pack_key": "deo_inspection", "registers": ["tc_register"]},
    )
    assert res.status_code == 403, res.text
    assert _generate(api, office, pack_key="deo_inspection")["counts"]["left_out"] == 3


# --- index (FR-COMP-038..FR-COMP-040) -----------------------------------------------------------


def test_FR_COMP_038_index_prints_with_its_own_csp(api: Any, school: Any) -> None:
    made = _generate(api, school.people["principal"], pack_key="fire_inspection")
    res = api.call(
        school.people["auditor_readonly"], "GET", f"{BASE}/inspection-packs/{made['id']}/index"
    )
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/html")
    assert res.headers["content-security-policy"] == STYLE_CSP
    assert res.headers["cache-control"] == "no-store"
    body = res.text
    assert "Inspection pack: Fire department inspection" in body
    assert "Synthetic Model School" in body
    assert "Own files" in body
    assert "<script" not in body.lower()
    res = api.call(school.people["teacher"], "GET", f"{BASE}/inspection-packs/{made['id']}/index")
    assert res.status_code == 403


# --- one PDF (FR-COMP-071..073; D88) -------------------------------------------------------------


class PagesRenderer:
    """One real (blank) PDF page per HTML page, so the parts can be joined."""

    def __init__(self) -> None:
        self.pages: list[str] = []

    def render(self, html: str) -> bytes:
        import io

        import pypdfium2 as pdfium

        self.pages.append(html)
        doc = pdfium.PdfDocument.new()
        doc.new_page(595, 842)
        buffer = io.BytesIO()
        doc.save(buffer)
        doc.close()
        return buffer.getvalue()


def _post_pdf(api: Any, who: Any, pack_id: str, **kw: Any) -> Any:
    return api.call(
        who,
        "POST",
        f"{BASE}/inspection-packs/{pack_id}/pdf",
        headers={"Idempotency-Key": uuid.uuid4().hex},
        **kw,
    )


def test_FR_COMP_071_072_pack_as_one_pdf_with_its_registers(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    import pypdfium2 as pdfium

    from app.exports import service as exports

    office = school.people["office_admin"]
    made = _generate(
        api, office, pack_key="deo_inspection", registers=["admission_register", "tc_register"]
    )
    stale = _post_pdf(api, office, made["id"], auth_age_s=3600)
    assert stale.status_code == 428  # registers list students: a recent MFA sign-in
    res = _post_pdf(api, office, made["id"])
    assert res.status_code == 202, res.text
    file = res.json()
    assert file["status"] == "queued"
    export_id = uuid.UUID(file["export_id"])
    renderer = PagesRenderer()
    assert exports.run_export(school.tenant_id, export_id, renderer=renderer) == "ready"
    # The index first, then the two registers chosen, each printed on its own, then the student
    # wellbeing guidelines checklist (FR-WEL-023; school-level, no student data), then the
    # drills and checks register (FR-FIT-107).
    assert len(renderer.pages) == 5
    assert "Inspection pack:" in renderer.pages[0]
    assert "register" in renderer.pages[1].lower()
    assert "register" in renderer.pages[2].lower()
    assert "Student wellbeing guidelines" in renderer.pages[3]
    assert "Register of safety drills and checks" in renderer.pages[4]
    viewed = W.audit_events(admin_engine, school.tenant_id, "register.viewed")
    assert len(viewed) == 2  # audited like the separate print views
    state = api.call(office, "GET", f"{BASE}/inspection-pack-files/{export_id}")
    assert state.status_code == 200, state.text
    assert state.json()["status"] == "ready"
    link = api.call(office, "GET", f"{BASE}/inspection-pack-files/{export_id}/download-url")
    assert link.status_code == 200, link.text
    assert link.json()["filename"].startswith("schoolos-inspection-pack-")
    stale_link = api.call(
        office,
        "GET",
        f"{BASE}/inspection-pack-files/{export_id}/download-url",
        auth_age_s=3600,
    )
    assert stale_link.status_code == 428
    stored = [
        o.data
        for k, o in S.D.memory_store().objects.items()
        if f"/exports/{export_id}/" in k and k.endswith(".pdf")
    ]
    assert len(stored) == 1
    assert len(pdfium.PdfDocument(stored[0])) == 5  # index, two registers, the wellbeing checklist
    with admin_engine.connect() as c:
        actions: list[str] = list(
            c.execute(
                text(
                    "SELECT action FROM audit.events WHERE tenant_id = :t "
                    "AND resource_type = 'export' AND resource_id = :r ORDER BY seq"
                ),
                {"t": school.tenant_id, "r": export_id},
            ).scalars()
        )
    assert actions == ["export.requested", "export.completed", "export.downloaded"]


def test_FR_COMP_073_pack_pdf_access(api: Any, school: Any, world: Any) -> None:
    made = _generate(api, school.people["principal"], pack_key="fire_inspection")
    # No registers: compliance.read is enough (the auditor reads packs).
    auditor = school.people["auditor_readonly"]
    res = _post_pdf(api, auditor, made["id"])
    assert res.status_code == 202, res.text
    export_id = res.json()["export_id"]
    assert _post_pdf(api, school.people["teacher"], made["id"]).status_code == 403
    assert _post_pdf(api, auditor, str(uuid.uuid4())).status_code == 404
    assert (
        api.call(school.people["teacher"], "GET", f"{BASE}/inspection-pack-files/{export_id}")
    ).status_code == 403
    # A file id that is not an inspection pack's (or another school's) is 404.
    missing = api.call(auditor, "GET", f"{BASE}/inspection-pack-files/{uuid.uuid4()}")
    assert missing.status_code == 404
    not_ready = api.call(auditor, "GET", f"{BASE}/inspection-pack-files/{export_id}/download-url")
    assert (not_ready.status_code, not_ready.json()["code"]) == (409, "export_not_ready")


def test_FR_COMP_071_render_budget_caps_the_parts() -> None:
    from app.core import pdf

    assert pdf.load_config().max_combined_parts == 12
    docs = [pdf.PrintDocument(html="<p>x</p>")] * 13
    with pytest.raises(pdf.RenderError):
        pdf.render_documents(docs, PagesRenderer())
    joined = pdf.render_documents(docs[:3], PagesRenderer())
    import pypdfium2 as pdfium

    assert len(pdfium.PdfDocument(joined)) == 3
