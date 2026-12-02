"""Journey Q4-2: exams to parents (wave Q4, D103). Synthetic data only (invariant 11).

Q3-3 walked marks entry and the exam lock only; this journey walks the rest, one school of its
own, each step through its real route as the right role, and every worker step run eagerly
through the Celery task the outbox would have sent it to (``ops.OUTBOX_ROUTES``):

1. Subject catalogue (FR-MRK-027), a subject teacher allocated (FR-MRK-031, FR-MRK-034) and the
   class's assessment scheme (FR-MRK-042).
2. The exam (FR-MRK-048), its schedule (FR-EXM-003), a room (FR-EXM-009), the seating plan
   (FR-EXM-013) locked (FR-EXM-019), hall tickets printed with seats (FR-EXM-025) and as a PDF
   made by the print worker and downloaded (FR-EXM-030, FR-EXM-031).
3. Invigilation duties (FR-EXM-034) on the teacher's "My duties" (FR-EXM-036) and the duty chart
   (FR-EXM-038).
4. Marks entry by the allocated subject teacher (FR-MRK-034) and the class teacher, then the
   lock (FR-RC-011); the teacher cannot change marks after it.
5. Results computed from the marks (FR-MRK-047); remark drafts from the phrase bank and the
   checked AI rewrite on the offline fake provider (FR-RC-031..FR-RC-050); remarks saved.
6. Report cards generated (FR-RC-011..013), approved by the principal (FR-RC-016), one PDF per
   card made by the print worker (FR-RC-018) and downloaded (FR-RC-022). The parent link stays
   off (FR-PUB-023; owner decision pending).
7. HPC for a Class V section (ADR-0066): format, entry grid, cards, approval, the PDF worker.
8. The PTM (FR-PTM-002..030): slots for every section, attendance ticks, the section pack PDF
   (with the approved report cards) and the WhatsApp invite on the fake provider.
9. Year-end results confirmed by the principal (FR-YRE-004), the held-back list (FR-YRE-008)
   and the promotion into the next year (FR-TEN-011, FR-YRE-009).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Engine, text

from app.core import pdf
from app.knowledge import composition
from app.messaging.providers.fake import STATE
from app.messaging.sends import recheck
from app.messaging.sends import service as sends
from app.ops import service as ops

pytestmark = pytest.mark.db

_HERE = Path(__file__).resolve()
TESTS = _HERE.parents[1]
IST = ZoneInfo("Asia/Kolkata")


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


W = _load("sos_test_api_world", _HERE.with_name("world.py"))
SW = _load("sos_test_student_world", TESTS / "students" / "student_world.py")
D = _load("sos_test_documents_support", TESTS / "documents" / "support.py")
S = _load("sos_test_insights_support", TESTS / "insights" / "support.py")
MS = _load("sos_test_messaging_sends_support", TESTS / "messaging" / "sends_support.py")
M = sys.modules["sos_test_messaging_support"]
KB = _load("sos_test_ask_support", TESTS / "knowledge" / "ask_support.py")


class FakeRenderer:
    """No Chromium in tests: one blank A4 page per document (real PDF bytes, so packs that merge
    several documents work); keeps the HTML it printed."""

    def __init__(self) -> None:
        self.html: list[str] = []

    @property
    def pages(self) -> int:
        return len(self.html)

    def render(self, html: str) -> bytes:
        import io

        import pypdfium2 as pdfium

        self.html.append(html)
        doc = pdfium.PdfDocument.new()
        doc.new_page(595, 842)
        buffer = io.BytesIO()
        doc.save(buffer)
        doc.close()
        return buffer.getvalue()


def _key() -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex}


def _ifm(version: int) -> dict[str, str]:
    return {"If-Match": f'W/"{version}"'}


def today() -> dt.date:
    return dt.datetime.now(IST).date()


@pytest.fixture
def school(admin_engine: Engine) -> Iterator[Any]:
    """A school of its own (``tests/insights/support.insights_school``: 9A with a1 and a2 and
    its class teacher ``ct``; 9C with c1; 10A with x1; an exam coordinator ``exam``), plus a
    subject teacher, guardians with synthetic numbers and WhatsApp on the fake provider."""
    SW.configure_keyring()
    D.memory_store()
    s = S.insights_school(admin_engine)
    add = W.add_member
    s.people["subject_teacher"] = add(
        admin_engine, s.tenant_id, ["teacher"], display_name="Synthetic Teacher Prakash"
    )
    s.ids["mobile_a1"] = M.synthetic_mobile()
    s.ids["guardian_a1"] = SW.add_guardian(
        s, s.ids["a1"], full_name="Synthetic Parent Lakshmi", phone=s.ids["mobile_a1"]
    )
    s.ids["guardian_a2"] = SW.add_guardian(
        s, s.ids["a2"], full_name="Synthetic Parent Venkat", phone=M.synthetic_mobile()
    )
    M.connect(s)
    MS.settings(s)
    renderer = FakeRenderer()
    pdf.set_renderer(renderer)
    _rt, _transport = KB.install_runtime()
    STATE.sent.clear()
    s.renderer = renderer
    try:
        yield s
    finally:
        pdf.set_renderer(None)
        composition.set_runtime(None)
        STATE.sent.clear()


def drain(admin: Engine, tenant_id: uuid.UUID, *, may_fail: bool = False) -> list[str]:
    """Relay this school's pending outbox events to their consumers, eagerly, until none is
    left (a consumer may queue more); returns the event types in the order they ran. Other
    schools' events stay where they are (recipe 53bc44b0)."""
    import sos_worker.celery_app as worker

    worker.celery_app.loader.import_default_modules()
    ran: list[str] = []
    for _ in range(10):
        with admin.begin() as c:
            rows = list(
                c.execute(
                    text(
                        "UPDATE ops.outbox SET dispatched_at = now() WHERE id IN ("
                        "SELECT id FROM ops.outbox WHERE tenant_id = :t AND dispatched_at IS NULL "
                        "ORDER BY created_at) RETURNING id, event_type, payload, created_at"
                    ),
                    {"t": tenant_id},
                ).mappings()
            )
        if not rows:
            return ran
        for row in sorted(rows, key=lambda r: r["created_at"]):
            task = ops.OUTBOX_ROUTES.get(row["event_type"])
            assert task is not None, f"no consumer for {row['event_type']}"
            result = worker.celery_app.tasks[task].apply(
                kwargs={
                    "tenant_id": str(tenant_id),
                    "event_id": str(row["id"]),
                    "payload": dict(row["payload"]),
                }
            )
            assert may_fail or result.successful(), (row["event_type"], result.traceback)
            ran.append(row["event_type"])
    raise AssertionError(f"the outbox kept growing: {ran}")


def ok(res: Any, status: int = 200) -> Any:
    assert res.status_code == status, res.text
    return res.json()


# --- the steps ------------------------------------------------------------------------------------


def step_1_subjects_and_scheme(s: Any, api: Any) -> None:
    owner, exam, teacher = s.people["owner"], s.people["exam"], s.people["subject_teacher"]
    year, ix = s.ids["year"], s.ids["class_ix"]
    added = ok(
        api.call(
            owner,
            "POST",
            f"/api/v1/academic-years/{year}/subjects/defaults",
            json={"class_ids": [str(ix)], "board": "BSEAP"},
        )
    )
    assert added["added"] > 0
    cat = ok(api.call(owner, "GET", f"/api/v1/academic-years/{year}/subjects?class_id={ix}"))
    for subject in cat["classes"][0]["subjects"]:
        s.ids[f"subj_{subject['code'].lower()}"] = uuid.UUID(subject["id"])
    assert {"subj_mat", "subj_eng"} <= set(s.ids)

    principal = s.people["principal"]
    teachers = ok(api.call(principal, "GET", "/api/v1/subject-allocations/teachers"))
    assert str(teacher.membership_id) in {t["membership_id"] for t in teachers["teachers"]}
    ok(
        api.call(
            principal,
            "PUT",
            f"/api/v1/sections/{s.ids['section_9a']}/subject-allocations",
            json={
                "allocations": [
                    {
                        "subject_id": str(s.ids["subj_mat"]),
                        "membership_id": str(teacher.membership_id),
                    }
                ]
            },
        )
    )
    mine = ok(api.call(teacher, "GET", "/api/v1/subject-allocations/mine"))
    assert [(a["section"]["id"], a["subject"]["code"]) for a in mine["allocations"]] == [
        (str(s.ids["section_9a"]), "MAT")
    ]

    schemes = ok(api.call(exam, "GET", "/api/v1/assessment-schemes"))
    assert "bseap-cce" in {x["key"] for x in schemes["schemes"]}
    ok(
        api.call(
            exam,
            "PUT",
            f"/api/v1/academic-years/{year}/classes/{ix}/assessment-scheme",
            json={"scheme_key": "bseap-cce"},
        )
    )
    chosen = ok(api.call(exam, "GET", f"/api/v1/academic-years/{year}/assessment-schemes"))
    row = next(c for c in chosen["classes"] if c["class_id"] == str(ix))
    assert row["scheme_key"] == "bseap-cce"


def step_2_schedule_seating_hall_tickets(s: Any, api: Any, admin: Engine) -> None:
    exam, ct = s.people["exam"], s.people["ct"]
    day = today()
    created = ok(
        api.call(
            exam,
            "POST",
            "/api/v1/exams",
            json={
                "name": f"Synthetic FA1 {uuid.uuid4().hex[:4]}",
                "held_on": day.isoformat(),
                "scheme_key": "bseap-cce",
                "exam_type": "FA1",
            },
        ),
        201,
    )
    s.ids["exam"] = uuid.UUID(created["id"])
    assert created["term"] == "T1"
    sched = f"/api/v1/exams/{s.ids['exam']}/schedule"
    entries = [
        {"class_id": str(s.ids["class_ix"]), "subject_id": str(s.ids[k]),
         "sits_on": day.isoformat(), "session": sess}
        for k, sess in (("subj_mat", "FN"), ("subj_eng", "AN"))
    ]  # fmt: skip
    ok(api.call(exam, "PUT", sched, json={"entries": entries}))
    assert len(ok(api.call(ct, "GET", sched))["entries"]) == 2

    room = ok(
        api.call(
            exam,
            "POST",
            "/api/v1/exam-rooms",
            json={"name": f"Synthetic Room {uuid.uuid4().hex[:4]}", "bench_rows": 2,
                  "bench_columns": 2, "seats_per_bench": 2},
            headers=_key(),
        ),
        201,
    )  # fmt: skip
    s.ids["room"] = uuid.UUID(room["id"])
    plan = ok(
        api.call(
            exam,
            "POST",
            f"/api/v1/exams/{s.ids['exam']}/seating-plans",
            json={"sits_on": day.isoformat(), "session": "FN", "room_ids": [room["id"]]},
        ),
        201,
    )
    s.ids["plan"] = uuid.UUID(plan["id"])
    assert plan["not_seated"] == 0
    tickets = f"/api/v1/exams/{s.ids['exam']}/sections/{s.ids['section_9a']}/hall-tickets"
    draft = api.call(ct, "GET", f"{tickets}/print")
    assert draft.status_code == 200, draft.text
    assert "To be announced" in draft.text
    locked = ok(
        api.call(
            exam, "POST", f"/api/v1/seating-plans/{plan['id']}/lock", headers=_ifm(plan["version"])
        )
    )
    assert locked["status"] == "locked"
    page = api.call(ct, "GET", f"{tickets}/print")
    assert "R1-B" in page.text
    assert "Synthetica A1 Kumar" in page.text
    assert "Synthetica C1 Kumar" not in page.text

    queued = ok(api.call(ct, "POST", f"{tickets}/pdf", headers=_key()), 202)
    drain(admin, s.tenant_id)  # the print worker renders the module document
    state = ok(api.call(ct, "GET", f"/api/v1/hall-ticket-files/{queued['export_id']}"))
    assert state["status"] == "ready", state
    ok(api.call(ct, "GET", f"/api/v1/hall-ticket-files/{queued['export_id']}/download-url"))


def step_3_invigilation(s: Any, api: Any) -> None:
    exam, teacher = s.people["exam"], s.people["subject_teacher"]
    people = ok(api.call(exam, "GET", "/api/v1/exam-invigilators"))
    assert str(teacher.membership_id) in {p["membership_id"] for p in people["items"]}
    plan = ok(api.call(exam, "GET", f"/api/v1/seating-plans/{s.ids['plan']}"))
    ok(
        api.call(
            exam,
            "PUT",
            f"/api/v1/seating-plans/{s.ids['plan']}/invigilators",
            json={"rooms": [{"room_id": str(s.ids["room"]),
                             "membership_ids": [str(teacher.membership_id)]}]},
            headers=_ifm(plan["version"]),
        )
    )  # fmt: skip
    mine = ok(api.call(teacher, "GET", "/api/v1/invigilation-duties/mine"))
    duty = mine["items"][0]
    assert duty["exam_id"] == str(s.ids["exam"])
    assert duty["session"] == "FN"
    chart = api.call(exam, "GET", f"/api/v1/exams/{s.ids['exam']}/duty-chart/print")
    assert chart.status_code == 200, chart.text
    assert teacher.display_name in chart.text


def _mark(s: Any, student: str, subject: str, marks: str, mx: str = "20") -> dict[str, Any]:
    return {"student_id": str(s.ids[student]), "subject": subject,
            "subject_id": str(s.ids[f"subj_{subject[:3].lower()}"]),
            "max_marks": mx, "marks": marks}  # fmt: skip


def step_4_marks_and_lock(s: Any, api: Any) -> None:
    teacher, ct, exam = s.people["subject_teacher"], s.people["ct"], s.people["exam"]
    path = f"/api/v1/sections/{s.ids['section_9a']}/exams/{s.ids['exam']}/marks"
    maths = [_mark(s, "a1", "Mathematics", "18"), _mark(s, "a2", "Mathematics", "5")]
    ok(api.call(teacher, "POST", path, json={"entries": maths}))
    # Only the allocated subject: English is not the teacher's.
    english = [_mark(s, "a1", "English", "17"), _mark(s, "a2", "English", "6")]
    assert api.call(teacher, "POST", path, json={"entries": english}).status_code == 422
    ok(api.call(ct, "POST", path, json={"entries": english}))
    grid = ok(api.call(ct, "GET", path))
    assert grid["exam"]["locked"] is False

    ok(api.call(exam, "POST", f"/api/v1/exams/{s.ids['exam']}/lock"))
    assert ok(api.call(ct, "GET", path))["exam"]["locked"] is True
    late = api.call(teacher, "POST", path, json={"entries": [_mark(s, "a2", "Mathematics", "9")]})
    assert late.status_code == 409, late.text


def step_5_results_and_remarks(s: Any, api: Any, admin: Engine) -> None:
    ct, owner = s.people["ct"], s.people["owner"]
    section = s.ids["section_9a"]
    results = ok(api.call(ct, "GET", f"/api/v1/sections/{section}/results?period=T1"))
    a1 = next(r for r in results["students"] if r["student"]["student_id"] == str(s.ids["a1"]))
    assert a1["results"], results
    assert a1["overall_percent"] is not None

    remarks_path = f"/api/v1/sections/{section}/report-card-remarks"
    assert ok(api.call(ct, "GET", f"{remarks_path}?period=T1"))["drafting"] == "off"
    tenant = api.call(owner, "GET", "/api/v1/tenant")
    ok(
        api.call(
            owner,
            "PATCH",
            "/api/v1/tenant",
            json={"remark_drafts": "phrase_bank"},
            headers={"If-Match": tenant.headers["ETag"]},
        )
    )
    drafts = ok(api.call(ct, "POST", f"{remarks_path}/drafts", json={"period": "T1"}))
    assert drafts["drafting"] == "phrase_bank"
    by_student = {d["student_id"]: d for d in drafts["drafts"]}
    assert by_student[str(s.ids["a1"])]["text"], drafts

    # The checked AI rewrite on the offline fake provider (the school's AI on).
    tenant = api.call(owner, "GET", "/api/v1/tenant")
    ok(
        api.call(
            owner,
            "PATCH",
            "/api/v1/tenant",
            json={"remark_drafts": "ai"},
            headers={"If-Match": tenant.headers["ETag"]},
        )
    )
    KB.enable_ai(admin, s.tenant_id)
    ai = ok(api.call(ct, "POST", f"{remarks_path}/drafts", json={"period": "T1", "use_ai": True}))
    assert ai["drafting"] == "ai"
    ai_by = {d["student_id"]: d for d in ai["drafts"]}
    source = ai_by[str(s.ids["a1"])]["source"]
    assert source in ("ai", "phrase_bank"), ai  # a rewrite that fails the check falls back

    current = ok(api.call(ct, "GET", f"{remarks_path}?period=T1"))
    versions = {r["student"]["student_id"]: r["version"] for r in current["students"]}
    body = {
        "period": "T1",
        "entries": [
            {"student_id": sid, "remark": d["text"], "expected_version": versions[sid],
             "from_draft": d["source"]}
            for sid, d in ai_by.items() if d["text"]
        ],
    }  # fmt: skip
    saved = ok(api.call(ct, "PUT", remarks_path, json=body))
    assert saved["saved"] >= 1, saved


def step_6_report_cards(s: Any, api: Any, admin: Engine) -> None:
    exam, principal, ct = s.people["exam"], s.people["principal"], s.people["ct"]
    section = s.ids["section_9a"]
    ready = ok(
        api.call(exam, "GET", f"/api/v1/sections/{section}/report-cards/readiness?period=T1")
    )
    assert ready["ready"] is True, ready
    assert ready["remarks_written"] >= 1
    batch = ok(
        api.call(
            exam, "POST", f"/api/v1/sections/{section}/report-cards", json={"period": "T1"},
            headers=_key(),
        )
    )  # fmt: skip
    assert batch["status"] == "pending_approval", batch
    s.ids["rc_batch"] = uuid.UUID(batch["id"])
    listed = ok(api.call(principal, "GET", "/api/v1/report-card-batches"))
    assert batch["id"] in {b["id"] for b in listed["batches"]}
    # A draft print before approval.
    page = api.call(principal, "GET", f"/api/v1/report-card-batches/{batch['id']}/print")
    assert page.status_code == 200, page.text
    # Only the principal approves.
    assert (
        api.call(ct, "POST", f"/api/v1/report-card-batches/{batch['id']}/approve").status_code
        == 403
    )
    approved = ok(
        api.call(
            principal,
            "POST",
            f"/api/v1/report-card-batches/{batch['id']}/approve",
            headers=_ifm(batch["version"]),
        )
    )
    assert approved["status"] == "approved"
    before = s.renderer.pages
    assert "academics.report_card.render_requested" in drain(admin, s.tenant_id)
    assert s.renderer.pages > before
    detail = ok(api.call(ct, "GET", f"/api/v1/report-card-batches/{batch['id']}"))
    assert {c["pdf_status"] for c in detail["items"]} == {"ready"}, detail
    assert detail["pdfs_ready"] == detail["cards"] == 2
    card = next(c["id"] for c in detail["items"] if c["student"]["student_id"] == str(s.ids["a1"]))
    url = ok(api.call(ct, "GET", f"/api/v1/report-cards/{card}/download-url"))
    assert url["filename"].endswith(".pdf")

    # The parent link waits on an owner decision: it stays off and nothing can be shared.
    links = ok(api.call(principal, "GET", "/api/v1/report-cards/settings/parent-links"))
    assert links["enabled"] is False, links
    share = ok(api.call(principal, "GET", f"/api/v1/report-cards/{card}/parent-links"))
    assert share["shareable"] is False, share
    assert share["blocked_reason"] == "links_off", share
    issued = api.call(
        principal,
        "POST",
        f"/api/v1/report-cards/{card}/parent-links",
        json={"guardian_id": str(s.ids["guardian_a1"])},
    )
    assert issued.status_code == 409, issued.text
    assert issued.json()["code"] == "links_off"


def step_7_hpc(s: Any, api: Any, admin: Engine) -> None:
    owner, principal = s.people["owner"], s.people["principal"]
    # A Class V section with two children (HPC is for Classes I-VIII). No Telugu name while
    # Telugu is off (ADR-0036, FR-TEN-003; F15 checked the Q4 note: already optional).
    klass = ok(
        api.call(
            owner,
            "POST",
            "/api/v1/classes",
            json={"code": "V", "display_en": "Class V", "sort_order": 50},
        ),
        201,
    )
    s.ids["class_v"] = uuid.UUID(klass["id"])
    sec = ok(
        api.call(
            owner,
            "POST",
            "/api/v1/sections",
            json={"academic_year_id": str(s.ids["year"]), "class_id": klass["id"], "name": "A"},
        ),
        201,
    )
    s.ids["section_5a"] = uuid.UUID(sec["id"])
    ct5 = W.add_member(
        admin, s.tenant_id, ["class_teacher"], scopes=[("section", s.ids["section_5a"])],
        display_name="Synthetic Teacher Swathi",
    )  # fmt: skip
    s.people["ct5"] = ct5
    for key in ("v1", "v2"):
        s.ids[key] = SW.create(
            s, name=f"Synthetica {key.upper()} Rao", section_key="section_5a",
            admission_no=f"SYN-{key.upper()}-{uuid.uuid4().hex[:4]}",
        )  # fmt: skip

    tenant = api.call(owner, "GET", "/api/v1/tenant")
    ok(
        api.call(
            owner,
            "PATCH",
            "/api/v1/tenant",
            json={"hpc_enabled": True},
            headers={"If-Match": tenant.headers["ETag"]},
        )
    )
    formats = ok(api.call(principal, "GET", "/api/v1/hpc/formats"))
    fmt = next(f for f in formats["formats"] if f["key"] == "parakh-preparatory")
    ok(
        api.call(
            principal,
            "PUT",
            f"/api/v1/academic-years/{s.ids['year']}/classes/{klass['id']}/hpc-format",
            json={"format_key": fmt["key"]},
        )
    )
    part = next(p for p in fmt["parts"] if p["key"] == "teacher")
    domain = part["domains"][0]
    entries = f"/api/v1/sections/{s.ids['section_5a']}/hpc/entries"
    grid = api.call(
        ct5, "GET", entries, params={"term": "T1", "part": part["key"], "domain": domain["key"]}
    )
    assert grid.status_code == 200, grid.text
    level = part["levels"][1]["value"]
    cells = [
        {"student_id": str(s.ids[k]), "item_key": item["key"], "level": level,
         "expected_version": 0}
        for k in ("v1", "v2") for item in domain["items"] if item["type"] == "level"
    ]  # fmt: skip
    saved = ok(
        api.call(
            ct5,
            "PUT",
            entries,
            json={"term": "T1", "part": part["key"], "domain": domain["key"], "entries": cells},
        )
    )
    assert saved["saved"] == len(cells)
    progress = ok(
        api.call(ct5, "GET", f"/api/v1/sections/{s.ids['section_5a']}/hpc/progress?term=T1")
    )
    assert any(d["filled"] for d in progress["domains"])

    batch = ok(
        api.call(
            principal,
            "POST",
            f"/api/v1/sections/{s.ids['section_5a']}/hpc-cards",
            json={"term": "T1"},
            headers=_key(),
        )
    )
    assert batch["status"] == "pending_approval", batch
    approved = ok(
        api.call(
            principal,
            "POST",
            f"/api/v1/hpc-batches/{batch['id']}/approve",
            headers=_ifm(batch["version"]),
        )
    )
    assert approved["status"] == "approved"
    assert "hpc.card.render_requested" in drain(admin, s.tenant_id)
    detail = ok(api.call(ct5, "GET", f"/api/v1/hpc-batches/{batch['id']}"))
    assert {c["pdf_status"] for c in detail["items"]} == {"ready"}, detail
    ok(api.call(ct5, "GET", f"/api/v1/hpc-cards/{detail['items'][0]['id']}/download-url"))
    after = ok(api.call(ct5, "GET", f"/api/v1/sections/{s.ids['section_5a']}/hpc/progress?term=T1"))
    assert after["batch_status"] == "approved", after


def step_8_ptm(s: Any, api: Any, admin: Engine) -> None:
    principal, ct, office = s.people["principal"], s.people["ct"], s.people["office_admin"]
    sections = [s.ids[k] for k in ("section_9a", "section_9c", "section_10a", "section_5a")]
    event = ok(
        api.call(
            principal,
            "POST",
            "/api/v1/ptm-events",
            json={"title": "Synthetic Term 1 PTM", "period": "T1",
                  "held_on": today().isoformat(), "starts_at": "10:00", "ends_at": "13:00",
                  "slot_minutes": 10, "section_ids": [str(x) for x in sections]},
            headers=_key(),
        ),
        201,
    )  # fmt: skip
    base = f"/api/v1/ptm-events/{event['id']}"
    for section in sections:
        out = ok(
            api.call(principal, "POST", f"{base}/sections/{section}/slots", json={},
                     headers=_key()),
            201,
        )  # fmt: skip
        assert all(st["slot_id"] is not None for st in out["students"]), out
    listed = ok(api.call(principal, "GET", "/api/v1/ptm-events"))
    mine = next(e for e in listed["items"] if e["id"] == event["id"])
    assert len(mine["sections"]) == 4

    sec = ok(api.call(ct, "GET", f"{base}/sections/{s.ids['section_9a']}"))
    ticks = [
        {"student_id": st["student_id"], "attended": st["student_id"] == str(s.ids["a1"]),
         "expected_version": st["slot_version"]}
        for st in sec["students"]
    ]  # fmt: skip
    ticked = ok(
        api.call(ct, "PUT", f"{base}/sections/{s.ids['section_9a']}/attendance",
                 json={"entries": ticks})
    )  # fmt: skip
    assert {st["attended"] for st in ticked["students"]} == {True, False}

    pack = ok(
        api.call(
            ct,
            "POST",
            f"{base}/sections/{s.ids['section_9a']}/pack",
            json={"include_report_cards": True},
            headers=_key(),
        ),
        202,
    )
    drain(admin, s.tenant_id)  # the print worker renders the module document
    state = ok(api.call(ct, "GET", f"/api/v1/ptm-pack-files/{pack['export_id']}"))
    assert state["status"] == "ready", state
    ok(api.call(ct, "GET", f"/api/v1/ptm-pack-files/{pack['export_id']}/download-url"))

    # The WhatsApp invitation on the fake provider: a1's guardian opted in for notices.
    res = M.opt_in(api, office, s.ids["guardian_a1"], "notices")
    assert res.status_code == 201, res.text
    # The meeting is today (its attendance was ticked above); the families' times may be over when
    # this runs, which is tested in tests/messaging/test_delivery_rechecks.py (FR-PTM-041).
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recheck, "slot_passed", lambda *_: False)
        preview = ok(api.call(principal, "POST", f"{base}/invitations/preview", json={}))
        assert preview["blocked_reason"] is None, preview
        assert preview["recipients"] == 1, preview
        sent = ok(
            api.call(
                principal,
                "POST",
                f"{base}/invitations",
                json={"preview_token": preview["preview_token"]},
                headers=_key(),
            ),
            202,
        )
        assert sent["queued"] == 1
        now = dt.datetime.now(IST)
        sends.send_due(s.tenant_id, now=now.replace(hour=12, minute=0))
    out = [m for m in STATE.sent if m["to"] == "91" + str(s.ids["mobile_a1"])]
    assert len(out) == 1, STATE.sent
    assert out[0]["name"].startswith("sos_ptm_invitation_v1_")
    log = ok(api.call(principal, "GET", f"{base}/invitations"))
    assert log["total"] == 1


def step_9_year_end_and_promotion(s: Any, api: Any) -> None:
    principal, owner = s.people["principal"], s.people["owner"]
    section = s.ids["section_9a"]
    yr = ok(api.call(principal, "GET", f"/api/v1/sections/{section}/year-results"))
    assert yr["counts"]["students"] == 2
    body = {
        "entries": [
            {"student_id": str(s.ids["a1"]), "result": "promoted", "expected_version": 0},
            {"student_id": str(s.ids["a2"]), "result": "detained", "expected_version": 0,
             "reason": "Synthetic reason: attendance and marks below the bar"},
        ]
    }  # fmt: skip
    written = ok(api.call(principal, "POST", f"/api/v1/sections/{section}/year-results", json=body))
    assert written["written"] == 2
    held = ok(
        api.call(principal, "GET", f"/api/v1/academic-years/{s.ids['year']}/year-results/held-back")
    )
    assert held["held_back_student_ids"] == [str(s.ids["a2"])]

    # The next year with its sections, then the promotion with the held-back list.
    nxt = ok(
        api.call(
            owner,
            "POST",
            "/api/v1/academic-years",
            json={"label": "2027-28", "starts_on": "2027-06-01", "ends_on": "2028-03-31"},
        ),
        201,
    )
    vi = ok(
        api.call(
            owner,
            "POST",
            "/api/v1/classes",
            json={"code": "VI", "display_en": "Class VI", "display_te": "Class VI",
                  "sort_order": 60},
        ),
        201,
    )  # fmt: skip
    targets: dict[str, str] = {}
    for key, class_id, name in (
        ("9a", s.ids["class_ix"], "A"),
        ("10c", s.ids["class_x"], "C"),
        ("10a", s.ids["class_x"], "A"),
        ("6a", vi["id"], "A"),
    ):
        made = ok(
            api.call(
                owner,
                "POST",
                "/api/v1/sections",
                json={"academic_year_id": nxt["id"], "class_id": str(class_id), "name": name},
            ),
            201,
        )
        targets[key] = made["id"]
    promo = f"/api/v1/academic-years/{s.ids['year']}/promotions"
    plan_in = {
        "to_academic_year_id": nxt["id"],
        "held_back_student_ids": held["held_back_student_ids"],
    }
    preview = ok(api.call(owner, "POST", f"{promo}:preview", json=plan_in))
    assert preview["can_commit"] is True, preview["problems"]
    moves = {m["student_id"]: m for m in preview["students"]}
    assert moves[str(s.ids["a1"])]["outcome"] == "promoted", preview
    assert moves[str(s.ids["a1"])]["to_section_id"] == targets["10a"]
    assert moves[str(s.ids["a2"])]["outcome"] == "held_back", preview
    assert moves[str(s.ids["a2"])]["to_section_id"] == targets["9a"]
    assert moves[str(s.ids["v1"])]["to_section_id"] == targets["6a"]
    assert moves[str(s.ids["x1"])]["outcome"] == "graduated"
    run = ok(
        api.call(
            owner,
            "POST",
            f"{promo}:commit",
            json={**plan_in, "plan_fingerprint": preview["plan_fingerprint"]},
            headers=_key(),
        ),
        201,
    )
    assert run["status"] == "committed"
    # The confirmed results stay readable on the old year's section after the promotion.
    after = ok(api.call(principal, "GET", f"/api/v1/sections/{section}/year-results"))
    assert after["counts"]["confirmed"] == 2


def test_Q4_2_exams_to_parents(  # one journey, step by step
    school: Any, api: Any, admin_engine: Engine
) -> None:
    step_1_subjects_and_scheme(school, api)
    step_2_schedule_seating_hall_tickets(school, api, admin_engine)
    step_3_invigilation(school, api)
    step_4_marks_and_lock(school, api)
    step_5_results_and_remarks(school, api, admin_engine)
    step_6_report_cards(school, api, admin_engine)
    step_7_hpc(school, api, admin_engine)
    step_8_ptm(school, api, admin_engine)
    step_9_year_end_and_promotion(school, api)


class BrokenRenderer:
    """The print worker's Chromium fails every time."""

    def render(self, html: str) -> bytes:
        raise RuntimeError("synthetic renderer failure")


def test_Q4_2_a_failed_hall_ticket_pdf_leaves_no_dead_notification(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    """A failed module document (hall tickets here; the PTM pack the same) is shown failed on
    its own screen; no ``export.failed`` notification points at /exports/{id}, where module
    documents are 404 (D103)."""
    step_1_subjects_and_scheme(school, api)
    step_2_schedule_seating_hall_tickets(school, api, admin_engine)
    ct = school.people["ct"]
    tickets = f"/api/v1/exams/{school.ids['exam']}/sections/{school.ids['section_9a']}"
    pdf.set_renderer(BrokenRenderer())
    queued = ok(api.call(ct, "POST", f"{tickets}/hall-tickets/pdf", headers=_key()), 202)
    drain(admin_engine, school.tenant_id, may_fail=True)
    state = ok(api.call(ct, "GET", f"/api/v1/hall-ticket-files/{queued['export_id']}"))
    assert state["status"] == "failed", state
    assert api.call(ct, "GET", f"/api/v1/exports/{queued['export_id']}").status_code == 404
    bell = ok(api.call(ct, "GET", "/api/v1/notifications"))
    assert [n for n in bell["data"] if n["resource_type"] == "export"] == [], bell
