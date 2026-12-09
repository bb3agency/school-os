""" "Draft remarks" on the report-card remarks grid (ADR-0065; D90, lead default, PO to confirm;
FR-RC-031..FR-RC-050; invariants 1, 3, 5, 7, 8, 9, 13, 14).

A separate synthetic school from ``tests/insights/support.py`` with two more 9A children who have
different first names (Ravi and Lakshmi), marks in English and Mathematics for them, and the
``bseap-cce`` scheme. a1 and a2 have no marks (no result, so no draft). The knowledge runtime is
the offline fake provider. Synthetic data only (invariant 11).
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.academics import report_cards
from app.academics import scheme_service as schemes
from app.academics import service as academics
from app.academics import subject_catalogue as catalogue
from app.academics.report_card_schemas import ClassSchemeWrite, RemarkIn, RemarksWrite
from app.academics.schemas import ExamCreate, ExamUnlockIn, MarkIn, MarksWrite
from app.academics.subject_schemas import SubjectDefaultsIn
from app.core.db import tenant_session
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.knowledge import composition, remark_drafts
from app.knowledge.gateway import fake_circulars
from app.knowledge.remark_draft_schemas import RemarkDraftsIn
from app.students import service as students
from app.students.schemas import EnrollmentIn

pytestmark = pytest.mark.db

S = sys.modules["sos_test_insights_support"]
DRAFTS = "/api/v1/sections/{section}/report-card-remarks/drafts"
AT_START: dict[str, str] = {}


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


KB = _load(
    "sos_test_ask_support", Path(__file__).resolve().parents[1] / "knowledge" / "ask_support.py"
)


@pytest.fixture(autouse=True)
def runtime() -> Any:
    _rt, transport = KB.install_runtime()
    yield transport
    composition.set_runtime(None)


def _exam_ctx(school: Any) -> Any:
    return S.ctx(school, "exam_coordinator", school.people["exam"])


def _run(school: Any, actor: Any, fn: Any, *args: Any, **kw: Any) -> Any:
    with tenant_session(school.tenant_id, actor.user_id) as db:
        return fn(db, actor, *args, **kw)


def _setting(admin: Engine, school: Any, value: str) -> None:
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE core.tenants SET settings = settings || "
                "jsonb_build_object('remark_drafts', CAST(:v AS text)) WHERE id = :t"
            ),
            {"v": value, "t": school.tenant_id},
        )


def _student(school: Any, key: str, name: str, roll: str) -> None:
    sid = S.SW.create(school, name=name, section_key=None, admission_no=f"SYN-{key.upper()}")
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        students.enrol(
            db,
            S.SW.admin_ctx(school),
            sid,
            EnrollmentIn(section_id=school.ids["section_9a"], roll_no=roll),
        )
    school.ids[key] = sid


def _marks(school: Any, exam: str, subject: str, values: dict[str, tuple[float, float]]) -> None:
    entries = [
        MarkIn(
            student_id=school.ids[student],
            subject=subject,
            subject_id=school.ids[f"subj_{subject[:3].lower()}"],
            max_marks=Decimal(str(mx)),
            marks=Decimal(str(m)),
        )
        for student, (m, mx) in values.items()
    ]
    _run(
        school,
        S.principal_ctx(school),
        academics.record_marks,
        school.ids["section_9a"],
        school.ids[f"exam_{exam.lower()}"],
        MarksWrite(entries=entries),
    )


@pytest.fixture(scope="module")
def own(world: Any, admin_engine: Engine) -> Any:
    school = S.insights_school(admin_engine)
    principal = S.principal_ctx(school)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        catalogue.add_defaults(
            db,
            principal,
            school.ids["year"],
            SubjectDefaultsIn(class_ids=[school.ids["class_ix"]], board="BSEAP"),
        )
        subjects = catalogue.catalogue(db, principal, school.ids["year"], school.ids["class_ix"])
    for s in subjects.classes[0].subjects:
        school.ids[f"subj_{s.code.lower()}"] = s.id
    _student(school, "r1", "Ravi Synthetic", "3")
    _student(school, "l1", "Lakshmi Synthetic", "4")
    days = S.school_days(3)
    for i, key in enumerate(("FA1", "FA2", "SA1")):
        out = _run(
            school,
            _exam_ctx(school),
            academics.create_exam,
            ExamCreate(
                name=f"Synthetic {key} {uuid.uuid4().hex[:4]}",
                held_on=days[i],
                scheme_key="bseap-cce",
                exam_type=key,
            ),
        )
        school.ids[f"exam_{key.lower()}"] = out.id
    _run(
        school,
        _exam_ctx(school),
        schemes.set_class_scheme,
        school.ids["year"],
        school.ids["class_ix"],
        ClassSchemeWrite(scheme_key="bseap-cce"),
        expected_version=None,
    )
    for exam, mx in (("FA1", 20), ("FA2", 20), ("SA1", 80)):
        _marks(school, exam, "Mathematics", {"r1": (mx * 0.95, mx), "l1": (mx * 0.3, mx)})
        _marks(school, exam, "English", {"r1": (mx * 0.9, mx), "l1": (mx * 0.85, mx)})
    # The school's setting as provisioned, read before any test changes it (FR-QA5-135).
    AT_START["drafting"] = _run(
        school, S.ct_ctx(school), report_cards.remarks, school.ids["section_9a"], "T1"
    ).drafting
    return school


def _lock_all(school: Any) -> None:
    with tenant_session(school.tenant_id, school.people["exam"].user_id) as db:
        exams = {e.id: e for e in academics.list_exams(db, _exam_ctx(school))}
    for key in ("fa1", "fa2", "sa1"):
        if not exams[school.ids[f"exam_{key}"]].locked:
            _run(school, _exam_ctx(school), academics.lock_exam, school.ids[f"exam_{key}"])


def _draft(school: Any, actor: Any | None = None, **body: Any) -> Any:
    actor = actor or S.ct_ctx(school)
    return remark_drafts.draft_section_remarks(
        actor, school.ids["section_9a"], RemarkDraftsIn(period="T1", **body)
    )


def _by_student(out: Any, school: Any) -> dict[str, Any]:
    keys = {school.ids[k]: k for k in ("a1", "a2", "r1", "l1")}
    return {keys[d.student_id]: d for d in out.drafts}


def _calls(admin: Engine, school: Any) -> list[tuple[str, str]]:
    with admin.connect() as c:
        return [
            (r[0], r[1])
            for r in c.execute(
                text("SELECT role, feature FROM kb.llm_calls WHERE tenant_id = :t"),
                {"t": school.tenant_id},
            )
        ]


def _events(admin: Engine, school: Any, action: str) -> list[dict[str, Any]]:
    return list(S.W.audit_events(admin, school.tenant_id, action))


def _remark_rows(admin: Engine, school: Any) -> int:
    with admin.connect() as c:
        return int(
            c.execute(
                text("SELECT count(*) FROM sis.report_card_remarks WHERE tenant_id = :t"),
                {"t": school.tenant_id},
            ).scalar_one()
        )


# --- the switch, reach and locked exams ---------------------------------------------------------


def test_FR_RC_031_drafts_are_off_by_default(own: Any, admin_engine: Engine) -> None:
    assert AT_START["drafting"] == "off"
    # Off again, whatever an earlier test switched on (FR-QA5-135).
    _setting(admin_engine, own, "off")
    listed = _run(own, S.ct_ctx(own), report_cards.remarks, own.ids["section_9a"], "T1")
    assert listed.drafting == "off"
    with pytest.raises(Conflict) as err:
        _draft(own)
    assert err.value.code == "remark_drafts_off"


def test_FR_RC_032_drafts_need_every_exam_of_the_period_locked(
    own: Any, admin_engine: Engine
) -> None:
    _setting(admin_engine, own, "phrase_bank")
    # One exam of the period open, whatever an earlier test locked (FR-QA5-135).
    _lock_all(own)
    _run(
        own,
        S.principal_ctx(own),
        academics.unlock_exam,
        own.ids["exam_sa1"],
        ExamUnlockIn(reason="Synthetic re-check of one paper"),
    )
    try:
        with pytest.raises(Conflict) as err:
            _draft(own)
        assert err.value.code == "exams_not_locked"
    finally:
        _lock_all(own)


def test_FR_RC_037_only_the_class_teacher_of_the_section_drafts(
    own: Any, admin_engine: Engine
) -> None:
    _setting(admin_engine, own, "phrase_bank")
    _lock_all(own)
    with pytest.raises(NotFound):
        _draft(own, S.ct_ctx(own, "ct9c", "section_9c"))
    # D89: the principal holds report_card.remark school-wide, so it may draft any section.
    assert _draft(own, S.principal_ctx(own)).drafting == "phrase_bank"
    with pytest.raises(ValidationFailed) as err:
        _draft(own, student_ids=[own.ids["c1"]])
    assert err.value.errors[0]["code"] == "not_in_section"


# --- phrase bank (no AI) ------------------------------------------------------------------------


def test_FR_RC_033_phrase_bank_drafts_are_suggestions_only(
    own: Any, admin_engine: Engine, runtime: Any
) -> None:
    _setting(admin_engine, own, "phrase_bank")
    _lock_all(own)
    rows, calls = _remark_rows(admin_engine, own), len(_calls(admin_engine, own))
    sent_before = len(runtime.sent)
    out = _draft(own)
    drafts = _by_student(out, own)
    assert out.drafting == "phrase_bank"
    assert not out.ai_used
    assert drafts["a1"].text is None
    assert drafts["a1"].reason == "no_results"
    for key, name in (("r1", "Ravi"), ("l1", "Lakshmi")):
        d = drafts[key]
        assert d.source == "phrase_bank"
        assert d.text is not None
        assert name in d.text
        assert "[CHILD]" not in d.text
        assert len(d.text) <= 300
        assert not any(ch.isdigit() for ch in d.text)
    # FR-RC-034: the weak subject of Lakshmi is named, deterministically.
    assert "Mathematics" in drafts["l1"].text
    again = _by_student(_draft(own), own)
    assert again["l1"].text == drafts["l1"].text
    # Invariant 9: nothing saved; no model was called (FR-RC-036).
    assert _remark_rows(admin_engine, own) == rows
    assert len(_calls(admin_engine, own)) == calls
    assert len(runtime.sent) == sent_before
    # FR-RC-048: audited with counts only.
    summary = _events(admin_engine, own, "report_card.remarks_drafted")[-1]["summary"]
    assert summary["drafted"] == 2
    assert summary["skipped"] == 2
    assert summary["phrase_bank"] == 2
    assert summary["ai"] == 0
    assert "Ravi" not in str(summary)
    assert drafts["r1"].text not in str(summary)


# --- AI rewrite ---------------------------------------------------------------------------------


def test_FR_RC_046_ai_off_or_unavailable_keeps_the_phrase_bank(
    own: Any, admin_engine: Engine
) -> None:
    _setting(admin_engine, own, "ai")
    _lock_all(own)
    KB.enable_ai(admin_engine, own.tenant_id, enabled=False)
    out = _draft(own)
    assert out.fallback_reason == "ai_disabled"
    assert not out.ai_used
    drafts = _by_student(out, own)
    assert drafts["r1"].source == "phrase_bank"
    assert drafts["r1"].reason == "ai_disabled"
    # use_ai false: the phrase bank only, no model call.
    out = _draft(own, use_ai=False)
    assert out.fallback_reason == "ai_not_requested"


def test_FR_RC_041_ai_rewrite_gets_only_the_minimum_facts(
    own: Any, admin_engine: Engine, runtime: Any
) -> None:
    _setting(admin_engine, own, "ai")
    _lock_all(own)
    KB.enable_ai(admin_engine, own.tenant_id)
    before = len(_calls(admin_engine, own))
    out = _draft(own)
    assert out.ai_used
    assert out.prompt == "report_card_remark.v1"
    drafts = _by_student(out, own)
    assert drafts["r1"].source == "ai"
    assert drafts["r1"].text is not None
    assert "Ravi" in drafts["r1"].text
    assert drafts["a1"].text is None
    # FR-RC-043: no name, id, admission number or other field reached the model.
    sent = str(runtime.sent[-1])
    assert "[CHILD]" in sent
    for forbidden in (
        "Ravi",
        "Lakshmi",
        "Synthetic",
        "SYN-",
        str(own.ids["r1"]),
        str(own.ids["a1"]),
    ):
        assert forbidden not in sent, forbidden
    assert "Mathematics" in sent  # subjects and grades are the facts
    facts = sent[sent.index("Students:") :].lower()  # the user message, not the system rules
    for word in ("behaviour", "guardian", "flag", "caste", "religion", "aadhaar", "roll"):
        assert word not in facts
    # FR-RC-049: metered as remark_draft / report_cards; not a billable answer.
    calls = _calls(admin_engine, own)
    assert calls[before:] == [("remark_draft", "report_cards")]
    with admin_engine.connect() as c:
        queries: int = c.execute(
            text("SELECT count(*) FROM kb.queries WHERE tenant_id = :t"), {"t": own.tenant_id}
        ).scalar_one()
    assert queries == 0
    summary = _events(admin_engine, own, "report_card.remarks_drafted")[-1]["summary"]
    assert summary["ai"] == 2
    assert summary["calls"] == 1
    assert summary["prompt_version"] == "report_card_remark.v1"


def test_FR_RC_045_a_rewrite_with_foreign_facts_is_not_used(
    own: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setting(admin_engine, own, "ai")
    _lock_all(own)
    KB.enable_ai(admin_engine, own.tenant_id)
    bad = {
        # Ravi is S3 (roll 3) and Lakshmi S4 in roll order: a1, a2, r1, l1.
        "S3": "[CHILD] works well, unlike Lakshmi.",
        "S4": "[CHILD] scored 95% in English and behaves well.",
    }

    def reply(request_text: str) -> dict[str, Any]:
        return {"remarks": [{"ref": k, "text": v} for k, v in bad.items() if k in request_text]}

    monkeypatch.setattr(fake_circulars, "remark_drafts", reply)
    out = _draft(own)
    drafts = _by_student(out, own)
    assert not out.ai_used
    assert drafts["r1"].source == "phrase_bank"
    assert drafts["r1"].reason == "other_child_named"
    assert drafts["l1"].source == "phrase_bank"
    assert drafts["l1"].reason == "unsupported_number"
    assert "Lakshmi" not in (drafts["r1"].text or "")
    summary = _events(admin_engine, own, "report_card.remarks_drafted")[-1]["summary"]
    assert summary["refused"] == {"other_child_named": 1, "unsupported_number": 1}


# --- saving a draft -----------------------------------------------------------------------------


def test_FR_RC_040_saving_records_which_remarks_started_from_a_draft(
    own: Any, admin_engine: Engine
) -> None:
    _setting(admin_engine, own, "phrase_bank")
    _lock_all(own)
    drafts = _by_student(_draft(own), own)
    out = _run(
        own,
        S.ct_ctx(own),
        report_cards.save_remarks,
        own.ids["section_9a"],
        RemarksWrite(
            period="T1",
            entries=[
                RemarkIn(
                    student_id=own.ids["r1"],
                    remark=drafts["r1"].text,
                    from_draft="phrase_bank",
                ),
                RemarkIn(
                    student_id=own.ids["l1"],
                    remark=(drafts["l1"].text or "") + " Edited.",
                    from_draft="ai",
                ),
                RemarkIn(student_id=own.ids["a1"], remark="Typed by the teacher."),
            ],
        ),
    )
    assert out.saved == 3
    summary = _events(admin_engine, own, "report_card.remarks_saved")[-1]["summary"]
    assert summary["from_draft"] == {"phrase_bank": 1, "ai": 1}
    assert sorted(summary["drafted_student_ids"]) == sorted(
        [str(own.ids["r1"]), str(own.ids["l1"])]
    )
    assert "Ravi" not in str(summary)


# --- API (FR-RC-037, FR-RC-050) -----------------------------------------------------------------


def test_FR_RC_037_route_allows_the_class_teacher_refuses_others(
    own: Any, world: Any, api: Any, admin_engine: Engine
) -> None:
    _setting(admin_engine, own, "phrase_bank")
    _lock_all(own)
    path = DRAFTS.format(section=own.ids["section_9a"])
    res = api.call(own.people["ct"], "POST", path, json={"period": "T1"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["drafting"] == "phrase_bank"
    assert len(body["drafts"]) == 4
    # a role without report_card.remark: 403
    res = api.call(own.people["office_admin"], "POST", path, json={"period": "T1"})
    assert res.status_code == 403, res.text
    # another section's class teacher: 404 (not revealed)
    res = api.call(own.people["ct9c"], "POST", path, json={"period": "T1"})
    assert res.status_code == 404, res.text
    # another school's class teacher: 404
    res = api.call(world.a.people["class_teacher"], "POST", path, json={"period": "T1"})
    assert res.status_code == 404, res.text
    # bad period: 422
    res = api.call(own.people["ct"], "POST", path, json={"period": "T9"})
    assert res.status_code == 422, res.text


def test_FR_RC_031_the_setting_is_changed_on_the_school_and_audited_with_its_value(
    own: Any, api: Any, admin_engine: Engine
) -> None:
    owner = own.people["owner"]
    got = api.call(owner, "GET", "/api/v1/tenant")
    assert got.status_code == 200
    etag = got.headers["ETag"]
    headers = {"If-Match": etag}
    bad = api.call(owner, "PATCH", "/api/v1/tenant", json={"remark_drafts": "on"}, headers=headers)
    assert bad.status_code == 422
    denied = api.call(
        own.people["ct"], "PATCH", "/api/v1/tenant", json={"remark_drafts": "ai"}, headers=headers
    )
    assert denied.status_code == 403
    target = "off" if got.json()["settings"]["remark_drafts"] != "off" else "ai"
    res = api.call(
        owner, "PATCH", "/api/v1/tenant", json={"remark_drafts": target}, headers=headers
    )
    assert res.status_code == 200, res.text
    assert res.json()["settings"]["remark_drafts"] == target
    summary = _events(admin_engine, own, "tenant.settings_updated")[-1]["summary"]
    assert summary == {"fields": ["remark_drafts"], "remark_drafts": target}
