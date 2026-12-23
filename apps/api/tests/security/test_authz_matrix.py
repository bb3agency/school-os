"""Generated authorization matrix (SEC-003, SEC-005, FR-IAM-002, FR-IAM-010, docs/12 §4.2).

For every (system role, tenant route) pair a synthetic member holding only that role calls the
route with a valid request: 2xx when roles.yaml grants the route's permission, 403 otherwise.
Also: 428 for step-up routes with a stale sign-in, 403 ``mfa_required`` for privileged roles
without MFA. Expectations come from roles.yaml (itself pinned to docs/07 §6.2) and the live
route table, so a new route without a matrix entry fails the suite.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import itertools
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy import Engine, text

from app.authz.catalog import AUTHENTICATED, system_roles
from app.main import create_app

pytestmark = pytest.mark.db


def _load_world() -> ModuleType:
    name = "sos_test_api_world"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "api" / "world.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


W = _load_world()
world = W.world
api = W.api


def _load_students() -> ModuleType:
    """Shared synthetic students (tests/students/student_world.py)."""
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


def _load_documents_support() -> ModuleType:
    name = "sos_test_documents_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "documents" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _load_imports_support() -> ModuleType:
    """tests/imports/support.py (synthetic spreadsheets and import batches)."""
    name = "sos_test_imports_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "imports" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _load_dq_support() -> ModuleType:
    """DQ helpers (tests/dq/dq_support.py): findings created through the real engine."""
    name = "sos_test_dq_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "dq" / "dq_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SW = _load_students()


@pytest.fixture(autouse=True, scope="module")
def _spread_birthdays() -> Iterator[None]:
    """The matrix makes hundreds of students in school A: give them the birthdays of a school,
    not one for all (student_world.spread_birthdays)."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(SW, "BIRTHDAYS", SW.spread_birthdays())
        yield


D = _load_documents_support()
IM = _load_imports_support()
DQ = _load_dq_support()


def _load_extraction_support() -> ModuleType:
    """tests/extraction/support.py (register pages, batches and items via the real services)."""
    name = "sos_test_extraction_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "extraction" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


X = _load_extraction_support()


def _load_ask_support() -> ModuleType:
    """tests/knowledge/ask_support.py (indexed documents and logged questions)."""
    name = "sos_test_ask_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "knowledge" / "ask_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


KB = _load_ask_support()


def _kb_ask(w: Any, r: str, a: Engine) -> Request:
    SW.configure_keyring()
    KB.shared_document(a, w.a)
    return (
        "/api/v1/knowledge/ask",
        {"question": "When is the parent-teacher meeting?", "session_id": str(uuid.uuid4())},
        {},
    )


def _kb_feedback(w: Any, r: str, a: Engine) -> Request:
    query_id = KB.query_row(a, w.a, w.person(r))
    return f"/api/v1/knowledge/queries/{query_id}/feedback", {"feedback": "helpful"}, {}


def _kb_verified(w: Any, r: str, a: Engine) -> Request:
    doc = KB.shared_document(a, w.a)
    body = {
        "question": f"When is the parent-teacher meeting? {uuid.uuid4().hex[:6]}",
        "language": "en",
        "answer_text": "On 18/10/2026 at 10:00.",
        "citations": [{"source": f"sos://doc/{doc}/v1#p1", "cited_text": "18/10/2026 at 10:00"}],
    }
    return "/api/v1/knowledge/verified-answers", body, {}


def _kb_verified_row(w: Any, a: Engine) -> uuid.UUID:
    """A fresh active verified answer of school A citing the shared circular (FR-KB-030)."""
    doc = KB.shared_document(a, w.a)
    answer_id = uuid.uuid4()
    with a.begin() as c:
        c.execute(
            text(
                "INSERT INTO kb.verified_answers (id, tenant_id, question_canonical, language, "
                "answer_text, citations, verified_by, verified_at) VALUES (:i, :t, "
                "'When is the parent-teacher meeting?', 'en', 'On 18/10/2026 at 10:00.', "
                "CAST(:c AS jsonb), :m, now())"
            ),
            {
                "i": answer_id,
                "t": w.a.tenant_id,
                "c": '[{"source": "sos://doc/' + str(doc) + '/v1#p1", '
                '"cited_text": "18/10/2026 at 10:00"}]',
                "m": w.a.people["owner"].membership_id,
            },
        )
    return answer_id


def _kb_manage(action: str) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        answer_id = _kb_verified_row(w, a)
        body: dict[str, Any] | None = {} if action == "review" else None
        path = f"/api/v1/knowledge/verified-answers/{answer_id}/{action}"
        return path, body, _if_match(1)

    return build


def _kb_ai_runtime(w: Any) -> None:
    """Memory items are screened by the memory_screen role (ADR-0034): the offline fake
    provider with AI on for school A, so an allowed call can succeed."""
    KB.install_runtime()
    KB.enable_ai(_ADMIN_ENGINE[0], w.a.tenant_id)


_ADMIN_ENGINE: list[Engine] = []


def _kb_conversation(action: str) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        cid = KB.conversation_row(w.a, w.person(r))
        path = f"/api/v1/knowledge/conversations/{cid}"
        if action == "patch":
            return path, {"pinned": True}, _if_match(1)
        return path, None, {}

    return build


def _kb_usage(w: Any, r: str, a: Engine) -> Request:
    _ADMIN_ENGINE[:] = [a]
    _kb_ai_runtime(w)
    return "/api/v1/knowledge/usage", None, {}


def _kb_resolve(w: Any, r: str, a: Engine) -> Request:
    """A page of the circular every role reads: kb.ask and document.read holders both open it
    (require_any; FR-KB-042)."""
    _ADMIN_ENGINE[:] = [a]
    _kb_ai_runtime(w)
    source = f"sos://doc/{KB.shared_document(a, w.a)}/v1#p1"
    return f"/api/v1/knowledge/resolve?source={quote(source, safe='')}", None, {}


def _kb_memory_create(w: Any, r: str, a: Engine) -> Request:
    _ADMIN_ENGINE[:] = [a]
    _kb_ai_runtime(w)
    return "/api/v1/knowledge/memories", {"text": f"Keep answers short {r}"}, {}


def _kb_memory(action: str) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        _ADMIN_ENGINE[:] = [a]
        status = "pending" if action == "confirm" else "active"
        item = KB.memory_row(w.a, w.person(r), status=status)
        path = f"/api/v1/knowledge/memories/{item}"
        if action == "patch":
            _kb_ai_runtime(w)
            return path, {"text": "Keep answers in bullet lists"}, _if_match(1)
        if action == "confirm":
            return f"{path}/confirm", None, {}
        return path, None, {}

    return build


def _load_promotion_support() -> ModuleType:
    """tests/students/promotion_support.py (fresh year pairs and promotions, real services)."""
    name = "sos_test_promotion_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "students" / "promotion_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


PR = _load_promotion_support()


def _load_circulars_support() -> ModuleType:
    """tests/circulars/support.py (circulars, tasks and notices through the real services)."""
    name = "sos_test_circulars_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "circulars" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


CI = _load_circulars_support()


def _circular_read(w: Any, r: str, a: Engine) -> Request:
    document_id, _, _ = CI.fresh_circular(a, w.a)
    return f"/api/v1/circulars/{document_id}/read", {}, {}


def _circular_review(w: Any, r: str, a: Engine) -> Request:
    document_id, _, _ = CI.fresh_circular(a, w.a, reading="needs_review")
    return f"/api/v1/circulars/{document_id}/review", {}, _if_match(1)


def _suggestion(action: str) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        _, _, suggestion_id = CI.fresh_circular(a, w.a, reading="ready", suggestion=True)
        body: dict[str, Any] = {}
        if action == "confirm":
            body = {"owner_membership_id": str(w.person(r).membership_id)}
        path = f"/api/v1/circular-suggestions/{suggestion_id}/{action}"
        return path, body, _if_match(1)

    return build


def _own_task(w: Any, r: str) -> uuid.UUID:
    task_id: uuid.UUID = CI.task(w.a, owner=w.person(r), by="owner")
    return task_id


def _notice(state: str) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        if state == "draft":
            notice_id, version = CI.complete_notice(w.a)
            return (
                f"/api/v1/notices/{notice_id}",
                {"title_en": "Sports day 2026"},
                _if_match(version),
            )
        if state == "approve":
            notice_id, version = CI.complete_notice(w.a)
            return f"/api/v1/notices/{notice_id}/approve", {}, _if_match(version)
        if state == "render":
            notice_id, version = CI.rendered_notice(a, w.a, state="failed")
            return f"/api/v1/notices/{notice_id}/render", {}, _if_match(version)
        if state == "redraft":
            notice_id, version = CI.failed_notice(a, w.a)
            return f"/api/v1/notices/{notice_id}/draft", {}, _if_match(version)
        if state == "ai_draft":
            _ADMIN_ENGINE[:] = [a]
            _kb_ai_runtime(w)
            notice_id, _version = CI.complete_notice(w.a)
            body = {"source": "brief", "brief": "Sports day is on 14/11/2026 at 9 a.m."}
            return f"/api/v1/notices/{notice_id}/ai-draft", body, {}
        notice_id, _version = CI.rendered_notice(a, w.a)
        return f"/api/v1/notices/{notice_id}/download-url?format=png", None, {}

    return build


def _load_insights_support() -> ModuleType:
    """tests/insights/support.py (M5 attendance, marks, notes and flags via the services)."""
    name = "sos_test_insights_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "insights" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


IN = _load_insights_support()


def _m5_day() -> str:
    day: str = IN.school_days(1)[0].isoformat()
    return day


def _m5_s9a(w: Any) -> uuid.UUID:
    value: uuid.UUID = SW.ensure_students(w)["s9a"]
    return value


def _m5_section(w: Any, suffix: str = "") -> str:
    return f"/api/v1/sections/{w.a.ids['section_9a']}{suffix}"


def _m5_marks(w: Any, suffix: str = "", role: str | None = None) -> str:
    """The exam's marks of 9A; for the subject teacher (FT-02, ADR-0060) the marks of 10A,
    where the world's teacher is allocated the class X subject ``Maths``."""
    if role == "teacher":
        _subjects().world_subject(w)
        section = w.a.ids["section_10a"]
        return f"/api/v1/sections/{section}/exams/{IN.world_exam(w)}/marks{suffix}"
    return _m5_section(w, f"/exams/{IN.world_exam(w)}/marks{suffix}")


def _subjects() -> ModuleType:
    """tests/academics/subjects_security_support.py (FT-02 subject catalogue and allocations)."""
    name = "sos_test_subjects_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "academics" / "subjects_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _m5_sheet(kind: str) -> Builder:
    """A fresh scanned import file visible to 9A's staff, uploaded by the caller (the preview
    reads and deletes only the caller's own upload, audit DL-04)."""

    def build(w: Any, r: str, a: Engine) -> Request:
        if kind == "attendance":
            data = f"Adm No,{IN.school_days(1)[0].strftime('%d/%m/%Y')}\n".encode()
            path = _m5_section(w, "/attendance/sheet")
        else:
            data = b"Adm No,Maths\nMax marks,50\n"
            path = _m5_marks(w, "/sheet", r)
        section = _subjects().marks_section_key(r) if kind != "attendance" else "section_9a"
        doc = D.make_document(
            a,
            w.a.tenant_id,
            w.a.people[r].user_id,
            acl=[("section", str(w.a.ids[section]))],
            purpose="import_file",
            doc_type="import_file",
            data=data,
            mime_type="text/csv",
            ext="csv",
        )
        return path, {"document_id": str(doc)}, {}

    return build


def _m5_shared_flag(w: Any) -> uuid.UUID:
    """One open manual flag on s9a (for reads and actions; created once)."""
    if "m5_flag" not in w.a.ids:
        w.a.ids["m5_flag"] = IN.world_manual_flag(w).id
    value: uuid.UUID = w.a.ids["m5_flag"]
    return value


def _m5_fresh_flag(action: str) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        flag = IN.world_manual_flag(w)
        path = f"/api/v1/insights/flags/{flag.id}/{action}"
        if action == "close":
            return path, {"reason": "no_concern"}, _if_match(flag.version)
        if action == "assign":
            owner = str(w.a.people["class_teacher"].membership_id)
            return path, {"owner_membership_id": owner}, _if_match(flag.version)
        return path, {"reason": "entered_in_error"}, {}

    return build


def _m5_settings(w: Any, r: str, a: Engine) -> Request:
    with a.connect() as c:
        version = c.execute(
            text("SELECT version FROM sis.insight_settings WHERE tenant_id = :t"),
            {"t": w.a.tenant_id},
        ).scalar_one_or_none()
    return "/api/v1/insights/settings", {"rules": {}}, _if_match(int(version or 0))


def _m5_note_erase(w: Any, r: str, a: Engine) -> Request:
    note = IN.world_note(w)
    return f"/api/v1/behaviour-notes/{note.id}/erase", {"reason": "parent_request"}, {}


Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]
_years = itertools.count(2100)


def _ct(role: str, w: Any, scoped: str, default: str) -> uuid.UUID:
    value: uuid.UUID = w.a.ids[scoped] if role == "teacher" else w.a.ids[default]
    return value


def _marks_section_for(w: Any, role: str) -> uuid.UUID:
    """FT-10: class X (10A) for school-wide marks readers, 9A for the class teacher's scope."""
    value: uuid.UUID = w.a.ids["section_9a" if role == "class_teacher" else "section_10a"]
    return value


# FT-10 (FR-EXP-038): the board marks check sheet is guarded by export.board; the service also
# needs marks.read (403 marks_read_required), so the sheet never widens what the caller sees.
BOARD_MARKS_ALSO_NEEDS = {("GET", "/api/v1/exports/board-marks/{profile_key}/sheet"): "marks.read"}


def _if_match(version: int) -> dict[str, str]:
    return {"If-Match": f'W/"{version}"'}


def _new_year(w: Any, role: str, admin: Engine) -> Request:
    y = next(_years)
    body = {
        "label": f"{y}-{(y + 1) % 100:02d}",
        "starts_on": f"{y}-06-01",
        "ends_on": f"{y + 1}-03-31",
    }
    return "/api/v1/academic-years", body, {}


_STRUCTURE_TABLES = {
    "academic-years": "core.academic_years",
    "classes": "core.classes",
    "sections": "core.sections",
}


def _fresh_structure(w: Any, kind: str, *, archived: bool) -> uuid.UUID:
    """A new school A year/class/section (optionally archived) so archiving never touches the
    shared world (US-202, 0023_api_gaps)."""
    owner = w.a.people["owner"]
    with W.tenant_session(w.a.tenant_id, owner.user_id) as db:
        if kind == "academic-years":
            y = next(_years)
            row: Any = W.tenancy.create_academic_year(
                db,
                W.AcademicYearCreate(
                    label=f"{y}-{(y + 1) % 100:02d}",
                    starts_on=f"{y}-06-01",
                    ends_on=f"{y + 1}-03-31",
                ),
            )
            archive: Any = W.tenancy.archive_academic_year
        elif kind == "classes":
            row = W.tenancy.create_class(
                db,
                W.ClassCreate(
                    code=W.unique("A")[:12],
                    display_en="Matrix archive class",
                    display_te="తరగతి",
                    sort_order=950,
                ),
            )
            archive = W.tenancy.archive_class
        else:
            row = W.tenancy.create_section(
                db,
                W.SectionCreate(
                    academic_year_id=w.a.ids["year"],
                    class_id=w.a.ids["class_ix"],
                    name=W.unique("R")[:10],
                ),
            )
            archive = W.tenancy.archive_section
        if archived:
            archive(db, row.id, archived=True, expected_version=row.version)
    value: uuid.UUID = row.id
    return value


def _archive(kind: str, action: str) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        rid = _fresh_structure(w, kind, archived=action == "unarchive")
        version = W.version_of(a, _STRUCTURE_TABLES[kind], rid)
        return f"/api/v1/{kind}/{rid}/{action}", None, _if_match(version)

    return build


def _target(w: Any) -> Any:
    return w.a.people["target"]


def _signs_in(w: Any, admin: Engine) -> uuid.UUID:
    """A teacher with a sign-in account of their own (made for this request)."""
    person = W.add_member(admin, w.a.tenant_id, ["teacher"])
    W.give_sign_in(admin, person)
    user_id: uuid.UUID = person.user_id
    return user_id


def _student(w: Any, role: str) -> uuid.UUID:
    """A student inside the role's scope: 9A for the class teacher, class X for the teacher."""
    ids = SW.ensure_students(w)
    value: uuid.UUID = ids["s10a"] if role == "teacher" else ids["s9a"]
    return value


def _st(w: Any, role: str, suffix: str = "") -> str:
    return f"/api/v1/students/{_student(w, role)}{suffix}"


def _apaar_settings(w: Any, r: str, a: Engine) -> Request:
    """PUT the school's parent-form language with its current version (0 before the first)."""
    with a.connect() as c:
        version = c.execute(
            text("SELECT version FROM sis.apaar_consent_settings WHERE tenant_id = :t"),
            {"t": w.a.tenant_id},
        ).scalar_one_or_none()
    return "/api/v1/apaar/settings", {"form_language": "en"}, _if_match(int(version or 0))


def _student_patch(w: Any, r: str, a: Engine) -> Request:
    sid = _student(w, r)
    return _st(w, r), {"status": "active"}, _if_match(SW.version(a, "sis.students", sid))


def _student_details(w: Any, r: str, a: Engine) -> Request:
    body = {
        "values": [{"attribute_key": "village", "source": "parent_form", "value": "Synthapuram"}]
    }
    version = SW.version(a, "sis.students", _student(w, r))
    return _st(w, r, "/details"), body, _if_match(version)


def _verify(w: Any, r: str, a: Engine) -> Request:
    value_id = SW.current_value_id(a, _student(w, r), "mother_tongue", "parent_form")
    return _st(w, r, f"/values/{value_id}/verify"), {"status": "verified"}, {}


def _guardian_patch(w: Any, r: str, a: Engine) -> Request:
    ids = SW.ensure_students(w)
    path = f"/api/v1/students/{ids['s9a']}/guardians/{ids['g9a']}"
    return path, {"relationship": "father"}, _if_match(SW.version(a, "sis.guardians", ids["g9a"]))


def _fresh_enrolment(w: Any, r: str, a: Engine) -> tuple[uuid.UUID, uuid.UUID, int]:
    """A new student in the role's scope (9A / class X) and its enrolment (id, version)."""
    section = "section_10a" if r == "teacher" else "section_9a"
    sid: uuid.UUID = SW.create(w.a, name="Synthetica Matrix Enrolment", section_key=section)
    with a.connect() as c:
        row = c.execute(
            text("SELECT id, version FROM sis.enrollments WHERE student_id = :s"), {"s": sid}
        ).one()
    return sid, row.id, int(row.version)


def _enrolment_patch(w: Any, r: str, a: Engine) -> Request:
    sid, eid, version = _fresh_enrolment(w, r, a)
    return f"/api/v1/students/{sid}/enrollments/{eid}", {"roll_no": "5"}, _if_match(version)


def _enrolment_end(w: Any, r: str, a: Engine) -> Request:
    sid, eid, version = _fresh_enrolment(w, r, a)
    return f"/api/v1/students/{sid}/enrollments/{eid}/end", {}, _if_match(version)


def _guardian_delete(w: Any, r: str, a: Engine) -> Request:
    sid, _, _ = _fresh_enrolment(w, r, a)
    gid = SW.add_guardian(w.a, sid, full_name="Synthetica Matrix Unlinked Guardian")
    return f"/api/v1/students/{sid}/guardians/{gid}", None, _if_match(1)


# --- promotions (FR-TEN-011): tenant.structure.manage, fresh year pairs per request ---------


def _promotion_pair(w: Any, *, committed: bool) -> Any:
    PR.SW.configure_keyring()
    if committed:
        return PR.committed(w.a)
    pair = PR.year_pair(w.a)
    PR.enrolled(w.a, pair.section("from", "IX"))
    return pair


def _promotion(action: str, *, committed: bool = False) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        pair = _promotion_pair(w, committed=committed)
        path = f"/api/v1/academic-years/{pair.from_year}/promotions:{action}"
        body = None if action == "undo" else PR.body(pair)
        return path, body, {}

    return build


def _promotion_list(w: Any, r: str, a: Engine) -> Request:
    pair = _promotion_pair(w, committed=False)
    return f"/api/v1/academic-years/{pair.from_year}/promotions", None, {}


def _enrol(w: Any, r: str, a: Engine) -> Request:
    mover = SW.ensure_students(w)["mover"]
    current = SW.active_section(a, mover)
    target = w.a.ids["section_9c"] if current == w.a.ids["section_9a"] else w.a.ids["section_9a"]
    return f"/api/v1/students/{mover}/enrollments", {"section_id": str(target)}, {}


# --- documents (FR-DOC-*): every reader role sees these; class teacher via 9A, teacher via X --


def _doc_acl(w: Any) -> list[dict[str, str]]:
    return [
        {"principal_type": "section", "principal_ref": str(w.a.ids["section_9a"])},
        {"principal_type": "class", "principal_ref": str(w.a.ids["class_x"])},
    ]


def _shared_doc(w: Any, admin: Engine, slot: str) -> uuid.UUID:
    """A ready (scanned) school A document visible to every document.read holder."""
    key = f"matrix_doc_{slot}"
    if key not in w.a.ids:
        w.a.ids[key] = D.make_document(
            admin,
            w.a.tenant_id,
            w.a.people["owner"].user_id,
            acl=[(e["principal_type"], e["principal_ref"]) for e in _doc_acl(w)],
        )
    value: uuid.UUID = w.a.ids[key]
    return value


def _own_doc(w: Any, admin: Engine, role: str) -> uuid.UUID:
    """A ready document uploaded by ``role`` itself: since AA-10 only the uploader (or a
    ``document.manage_acl`` holder) may add versions or edit metadata, so the matrix proves the
    route guard with the caller's own document (the 403 for others' documents is proved in
    tests/documents/test_document_writers.py). Scoped uploaders share with their section."""
    doc: uuid.UUID = D.make_document(
        admin,
        w.a.tenant_id,
        w.person(role).user_id,
        acl=[(e["principal_type"], e["principal_ref"]) for e in _doc_acl(w)[:1]],
    )
    return doc


def _doc_register(w: Any, r: str, a: Engine) -> Request:
    intent = D.make_intent(a, w.a.tenant_id, w.person(r).user_id, D.pdf())
    # Scoped uploaders (class teacher) may only share with their own sections.
    body = {"upload_id": str(intent), "title": "Matrix circular", "acl": _doc_acl(w)[:1]}
    return "/api/v1/documents", body, {}


def _doc_version(w: Any, r: str, a: Engine) -> Request:
    doc = _own_doc(w, a, r)
    intent = D.make_intent(a, w.a.tenant_id, w.person(r).user_id, D.pdf(), document_id=doc)
    return f"/api/v1/documents/{doc}/versions", {"upload_id": str(intent)}, {}


def _doc_acl_put(w: Any, r: str, a: Engine) -> Request:
    doc = _shared_doc(w, a, "acl")
    return (
        f"/api/v1/documents/{doc}/acl",
        {"acl": _doc_acl(w)},
        _if_match(D.document_version(a, doc)),
    )


def _doc_patch(w: Any, r: str, a: Engine) -> Request:
    doc = _own_doc(w, a, r)
    return (
        f"/api/v1/documents/{doc}",
        {"title": "Matrix circular"},
        _if_match(D.document_version(a, doc)),
    )


def _doc_archive(action: str) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        doc = D.make_document(
            a,
            w.a.tenant_id,
            w.a.people["owner"].user_id,
            acl=[(e["principal_type"], e["principal_ref"]) for e in _doc_acl(w)],
        )
        if action == "unarchive":
            with W.tenant_session(w.a.tenant_id) as db:
                db.execute(
                    text("UPDATE kb.documents SET status = 'archived' WHERE id = :d"), {"d": doc}
                )
        return f"/api/v1/documents/{doc}/{action}", None, _if_match(D.document_version(a, doc))

    return build


def _doc_delete(w: Any, r: str, a: Engine) -> Request:
    doc = D.make_document(a, w.a.tenant_id, w.a.people["owner"].user_id)
    return f"/api/v1/documents/{doc}", None, {}


_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _sheet_doc(w: Any, admin: Engine, uploader: Any = None) -> uuid.UUID:
    """A ready single-sheet XLSX document (C2) of school A that every reader role sees
    (FR-DOC-009..011); ``uploader`` (default the owner) uploaded it."""
    rows = [["Receipt", "Name", "Amount"], ["R-001", "Synthetica Matrix", 1200]]
    who = uploader or w.a.people["owner"]
    acl = [(e["principal_type"], e["principal_ref"]) for e in _doc_acl(w)]
    doc: uuid.UUID = D.make_document(
        admin,
        w.a.tenant_id,
        who.user_id,
        acl=acl if uploader is None else acl[:1],
        data=IM.xlsx_bytes(rows),
        mime_type=_XLSX_MIME,
        ext="xlsx",
    )
    return doc


def _shared_sheet_doc(w: Any, admin: Engine) -> uuid.UUID:
    if "matrix_sheet_doc" not in w.a.ids:
        w.a.ids["matrix_sheet_doc"] = _sheet_doc(w, admin)
    value: uuid.UUID = w.a.ids["matrix_sheet_doc"]
    return value


def _doc_sheet_save(w: Any, r: str, a: Engine) -> Request:
    # A fresh one per call (each save adds a version), uploaded by the caller (AA-10).
    doc = _sheet_doc(w, a, w.person(r))
    body = {"base_version_no": 1, "edits": [{"row_no": 2, "column": 1, "value": "Matrix edit"}]}
    return f"/api/v1/documents/{doc}/sheet/versions", body, _if_match(D.document_version(a, doc))


# --- imports (US-401, FR-IMP-*): office roles and the exam coordinator ----------------------


def _shared_import(w: Any, admin: Engine) -> uuid.UUID:
    """A validated school A batch (started by the office admin) readable by import.run holders."""
    if "matrix_import" not in w.a.ids:
        w.a.ids["matrix_import"] = IM.start(admin, w.a, IM.xlsx_bytes(IM.class_list(1)[0]))
    value: uuid.UUID = w.a.ids["matrix_import"]
    return value


def _fresh_import(w: Any, admin: Engine) -> uuid.UUID:
    batch_id: uuid.UUID = IM.start(admin, w.a, IM.xlsx_bytes(IM.class_list(1)[0]))
    return batch_id


def _import_create(w: Any, r: str, a: Engine) -> Request:
    doc = IM.import_document(
        a, w.a.tenant_id, w.person(r).user_id, IM.xlsx_bytes(IM.class_list(1)[0])
    )
    return "/api/v1/imports", {"document_id": str(doc), "source": "admission_register"}, {}


def _import_mapping(w: Any, r: str, a: Engine) -> Request:
    batch_id = _fresh_import(w, a)
    batch = IM.batch(a, batch_id)
    columns = [{"index": int(k), "target": v} for k, v in batch["mapping"].items()]
    return (
        f"/api/v1/imports/{batch_id}/mapping",
        {"columns": columns},
        _if_match(batch["version"]),
    )


def _import_committed(w: Any, r: str, a: Engine) -> Request:
    batch_id = IM.imported(a, w.a, IM.xlsx_bytes(IM.class_list(1)[0]))
    return f"/api/v1/imports/{batch_id}/revert", None, {}


def _import_sheet_edit(w: Any, r: str, a: Engine) -> Request:
    """FR-IMP-008: edit a cell of a fresh checked batch (the father's name, column C)."""
    batch_id = _fresh_import(w, a)
    return (
        f"/api/v1/imports/{batch_id}/sheet/rows/2",
        {"cells": [{"column": 2, "value": "Synthetic Matrix Father"}]},
        _if_match(IM.batch(a, batch_id)["version"]),
    )


# --- data quality (FR-DQ-*, US-501, US-502): class teacher reaches 9A findings only ---------------


def _dq_run(w: Any, r: str, a: Engine) -> Request:
    """A run requested by the role itself (scoped holders see only their own runs)."""
    SW.configure_keyring()
    run = DQ.call(w.a, DQ.dq.run_checks, student_ids=[_student(w, r)], as_ctx=DQ.ctx(w.a, r))
    return f"/api/v1/dq/runs/{run.id}", None, {}


def _dq_finding(w: Any, slot: str) -> uuid.UUID:
    """A school A finding in 9A (visible to every dq.findings.read holder)."""
    key = f"matrix_dq_{slot}"
    if key not in w.a.ids:
        SW.configure_keyring()
        w.a.ids[key] = DQ.high_finding(w.a)
    value: uuid.UUID = w.a.ids[key]
    return value


def _dq_fresh(w: Any, r: str, a: Engine) -> uuid.UUID:
    SW.configure_keyring()
    finding: uuid.UUID = DQ.high_finding(w.a)
    return finding


# --- change requests (US-601, FR-CR-*) ------------------------------------------------


def _cr() -> ModuleType:
    """tests/changes/objects.py (change requests through the real services)."""
    name = "sos_test_changes_objects"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "changes" / "objects.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


_MAKERS = ("principal", "office_admin", "office_staff", "exam_coordinator")


def _cr_submit(w: Any, role: str, admin: Engine) -> Request:
    """A fresh student and an evidence document the role can open (identity correction)."""
    student = _cr().student(w.a)
    doc = _cr().evidence(admin, w.a, w.a.people["owner"])
    body = {
        "student_id": str(student),
        "attribute_key": "dob",
        "new_value": "2012-03-15",
        "reason": "Synthetic matrix correction reason",
        "evidence_document_id": str(doc),
    }
    return "/api/v1/change-requests", body, {}


def _cr_pending(w: Any, admin: Engine, role: str | None = None) -> uuid.UUID:
    """A fresh pending request: submitted by ``role`` when it is a maker (cancel), otherwise by
    the office admin (so approvers are never the requester)."""
    maker = role if role in _MAKERS else "office_admin"
    out = _cr().submit(admin, w.a, w.person(maker), maker)
    value: uuid.UUID = out.id
    return value


def _cr_shared(w: Any, admin: Engine) -> uuid.UUID:
    if "matrix_change_request" not in w.a.ids:
        w.a.ids["matrix_change_request"] = _cr_pending(w, admin)
    value: uuid.UUID = w.a.ids["matrix_change_request"]
    return value


# --- register-photo extraction (US-402): import.run / import.commit, school-wide roles only ---


def _x_page(w: Any, a: Engine) -> uuid.UUID:
    page = X.page_png([X.register_row(f"Synthetica Matrix {W.unique()}")])
    doc: uuid.UUID = X.register_scan(a, w.a.tenant_id, w.a.people["owner"].user_id, page)
    return doc


def _x_batch(w: Any, a: Engine) -> uuid.UUID:
    """A processed school A batch with pending rows (created once)."""
    if "matrix_extraction_batch" not in w.a.ids:
        batch_id, items = X.processed_batch(a, w.a, [X.page_png([X.register_row("Synthetica M")])])
        w.a.ids["matrix_extraction_batch"] = batch_id
        w.a.ids["matrix_extraction_item"] = items[0]
    value: uuid.UUID = w.a.ids["matrix_extraction_batch"]
    return value


def _x_item(w: Any, a: Engine) -> uuid.UUID:
    _x_batch(w, a)
    value: uuid.UUID = w.a.ids["matrix_extraction_item"]
    return value


def _x_create(w: Any, r: str, a: Engine) -> Request:
    return "/api/v1/extraction-batches", {"document_ids": [str(_x_page(w, a))]}, {}


def _x_confirm(w: Any, r: str, a: Engine) -> Request:
    item = X.pending_item(a, w.a)
    body = {"fields": {"full_name": f"Synthetica Matrix Confirm {W.unique()}"}}
    return f"/api/v1/extraction-items/{item}/confirm", body, {}


def _x_reject(w: Any, r: str, a: Engine) -> Request:
    item = X.pending_item(a, w.a)
    return f"/api/v1/extraction-items/{item}/reject", {"reason": "other"}, {}


# --- exports (US-501 AC4, US-901, FR-EXP-*): export.board/portal, student.export (step-up) ------


def _ex() -> ModuleType:
    """tests/exports/objects.py (exports through the real services; fake PDF renderer)."""
    name = "sos_test_exports_objects"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "exports" / "objects.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# Every permission that makes (and so lists and downloads) one's own exports: the pre-checks and
# student lists, and the print jobs (slips: dq.readiness.read; consent forms: apaar.consent.*).
_EXPORT_PERMISSIONS = (
    "export.board",
    "export.portal",
    "student.export",
    "dq.readiness.read",
    "apaar.consent.read",
    "apaar.consent.record",
    # R3-1B (FR-DPDP-023): consent forms for optional purposes.
    "consent.read",
    "consent.record",
)


def _exporter(role: str) -> bool:
    held = system_roles()[role].permission_keys
    return any(p in held for p in _EXPORT_PERMISSIONS)


def _export_id(w: Any, role: str, *, ready: bool) -> uuid.UUID:
    """The role's own export in school A (someone else's export is covered by the ADR-0021
    tests at the end); a random id for roles without export permissions (403 first)."""
    if not _exporter(role):
        return uuid.uuid4()
    SW.ensure_students(w)
    ex = _ex()
    value: uuid.UUID = (ex.ready_export if ready else ex.queued_export)(w.a, role)
    return value


def _precheck_body(w: Any) -> dict[str, Any]:
    SW.ensure_students(w)
    return {
        "profile_key": "cisce-registration-2026",
        "scope": {"section_ids": [str(w.a.ids["section_9a"])]},
        "format": ["xlsx"],
    }


def _list_body(w: Any) -> dict[str, Any]:
    SW.ensure_students(w)
    return {
        "columns": ["admission_no", "full_name"],
        "scope": {"section_ids": [str(w.a.ids["section_9a"])]},
        "format": "csv",
    }


# --- admin console (US-1201, FR-ADM-001/002): tenant.export_all (owner, step-up), settings ------


def _ad() -> ModuleType:
    """tests/admin/support.py (full exports through the real services; in-memory store)."""
    name = "sos_test_admin_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "admin" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _tenant_export_id(w: Any, role: str, a: Engine) -> uuid.UUID:
    """A ready full export of school A (made by its owner); a random id for roles without
    tenant.export_all (403 at the guard first)."""
    if "tenant.export_all" not in system_roles()[role].permission_keys:
        return uuid.uuid4()
    if "matrix_tenant_export" not in w.a.ids:
        w.a.ids["matrix_tenant_export"] = _ad().ready_export(a, w.a)
    value: uuid.UUID = w.a.ids["matrix_tenant_export"]
    return value


def _tenant_export_request(w: Any, r: str, a: Engine) -> Request:
    _ad().settle(a, w.a)  # one full export at a time per school
    return "/api/v1/admin/tenant-export", {}, {}


def _retention_put(w: Any, r: str, a: Engine) -> Request:
    with a.connect() as c:
        version = c.execute(
            text("SELECT version FROM ops.retention_settings WHERE tenant_id = :t"),
            {"t": w.a.tenant_id},
        ).scalar_one_or_none()
    return "/api/v1/admin/retention", {"rules": {}}, {"If-Match": f'W/"{version or 0}"'}


# --- certificates and registers (US-1101..US-1106): issue, approve (step-up), read, registers --


def _cert() -> ModuleType:
    """tests/certificates/support.py (certificates through the real services)."""
    name = "sos_test_certificates_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "certificates" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


_SERIAL_STARTS = itertools.count(1000)
_CERT_ISSUERS = ("principal", "office_admin", "office_staff")


def _cert_student(w: Any) -> uuid.UUID:
    """A fresh school A student in 9A with an admission number (no blockers)."""
    value: uuid.UUID = _cert().student(w.a)
    return value


def _cert_issued(w: Any, admin: Engine, *, fresh: bool = False) -> Any:
    """An issued bonafide certificate of school A (shared unless ``fresh``), with its PDF stored
    and scanned so downloads succeed."""
    if fresh or "matrix_certificate" not in w.a.ids:
        out = _cert().issue(w.a, _cert_student(w), "bonafide")
        if fresh:
            return out
        _cert().render(w.a, out)
        _cert().mark_document_ready(admin, _cert().row(admin, out.id)["document_id"])
        w.a.ids["matrix_certificate"] = out
    return w.a.ids["matrix_certificate"]


def _cert_pending(w: Any, role: str | None = None) -> Any:
    """A fresh pending TC prepared by ``role`` when it may issue (withdraw), otherwise by the
    office admin (so approvers are never the requester)."""
    maker = role if role in _CERT_ISSUERS else "office_admin"
    return _cert().issue(w.a, _cert_student(w), "transfer", role=maker)


def _cert_decide(action: str) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        tc = _cert_pending(w, r if action == "withdraw" else None)
        body: dict[str, Any] | None
        if action == "approve":
            # A-11: the approval carries the draft fingerprint it was read with.
            body = {"draft_sha256": _cert().draft_hash(w.a, tc.id)}
        elif action == "withdraw":
            body = None
        else:
            body = {"reason": "Synthetic matrix reason for this decision"}
        return (
            f"/api/v1/certificates/{tc.id}/{action}",
            body,
            {"If-Match": f'W/"{tc.version}"'},
        )

    return build


def _cert_cancel(w: Any, r: str, a: Engine) -> Request:
    cert = _cert_issued(w, a, fresh=True)
    return (
        f"/api/v1/certificates/{cert.id}/cancel",
        {"reason": "Synthetic matrix cancellation reason"},
        {"If-Match": f'W/"{cert.version}"'},
    )


def _cert_path(suffix: str = "") -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        return f"/api/v1/certificates/{_cert_issued(w, a).id}{suffix}", None, {}

    return build


# --- FO-09: the TC request log (FR-CERT-026..FR-CERT-045) ---------------------------------


def _tc_request(w: Any, *, fresh: bool = False) -> Any:
    """A TC request of school A logged by the office admin (shared unless ``fresh``)."""
    if fresh or "matrix_tc_request" not in w.a.ids:
        from app.certificates import tc_requests
        from app.certificates.schemas import TcRequestIn

        cert = _cert()
        out = cert.call(
            w.a,
            w.a.people["office_admin"],
            "office_admin",
            tc_requests.log_request,
            TcRequestIn(student_id=_cert_student(w), received_on=cert.today(), channel="paper"),
        )
        if fresh:
            return out
        w.a.ids["matrix_tc_request"] = out
    return w.a.ids["matrix_tc_request"]


def _tc_request_log(w: Any, r: str, a: Engine) -> Request:
    body = {
        "student_id": str(_cert_student(w)),
        "received_on": _cert().today().isoformat(),
        "channel": "phone",
    }
    return "/api/v1/tc-requests", body, {}


def _tc_request_move(w: Any, r: str, a: Engine) -> Request:
    out = _tc_request(w, fresh=True)
    return (
        f"/api/v1/tc-requests/{out.id}/status",
        {"status": "in_preparation"},
        {"If-Match": f'W/"{out.version}"'},
    )


# --- R2-1A: verification codes (ADR-0045; FR-CERT-023): add needs a certificate without one ---

_VERIFY_REASON = {"reason": "Synthetic matrix verification reason"}


def _cert_without_code(w: Any, r: str, a: Engine) -> Request:
    """A fresh certificate issued as before R2 (no code), so the add succeeds."""
    from unittest import mock

    from app.certificates import service as certificates

    with mock.patch.object(certificates, "_create_verification", return_value=None):
        cert = _cert_issued(w, a, fresh=True)
    return f"/api/v1/certificates/{cert.id}/verification", _VERIFY_REASON, {}


def _cert_withdraw_code(w: Any, r: str, a: Engine) -> Request:
    cert = _cert_issued(w, a, fresh=True)
    return (
        f"/api/v1/certificates/{cert.id}/verification/withdraw",
        _VERIFY_REASON,
        {"If-Match": 'W/"1"'},
    )


# --- R3-1D portal calendar (ADR-0053) ---------------------------------------------------------


def _calendar_body(w: Any) -> dict[str, Any]:
    return {
        "academic_year_id": str(w.a.ids["year"]),
        "opens_on": "2027-03-01",
        "closes_on": "2027-03-02",
        "source_kind": "other",
    }


def _calendar_own_event(w: Any, a: Engine) -> str:
    """A fresh own event of school A (version 1), confirmed by its owner."""
    key = f"school:matrix-{uuid.uuid4().hex[:8]}"
    owner = w.person("owner")
    with a.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.portal_calendar_dates (id, tenant_id, academic_year_id, "
                "event_key, label, opens_on, closes_on, source_kind, confirmed_by, "
                "confirmed_by_membership) VALUES (:i, :t, :y, :k, 'Synthetic matrix event', "
                "'2027-03-01', '2027-03-02', 'other', :u, :m)"
            ),
            {
                "i": uuid.uuid4(),
                "t": w.a.tenant_id,
                "y": w.a.ids["year"],
                "k": key,
                "u": owner.user_id,
                "m": owner.membership_id,
            },
        )
    return key


def _parent_fix_student(w: Any) -> uuid.UUID:
    """FO-01: a fresh Class IX student in 9A whose Aadhaar-as-printed name differs."""
    from app.students.schemas import ValueIn

    name = f"Kommineni Matrix {uuid.uuid4().hex[:8].capitalize()} Sai Kumar"
    extra = [
        ValueIn(
            attribute_key="aadhaar_name_as_printed",
            source="aadhaar_as_printed",
            value=name.replace(" Sai Kumar", " Saikumar"),
        ),
        ValueIn(
            attribute_key="aadhaar_dob_as_printed", source="aadhaar_as_printed", value="2012-03-14"
        ),
        ValueIn(
            attribute_key="aadhaar_gender_as_printed", source="aadhaar_as_printed", value="male"
        ),
        ValueIn(attribute_key="full_name", source="udise_plus", value=name),
        ValueIn(attribute_key="dob", source="udise_plus", value="2012-03-14"),
        ValueIn(attribute_key="gender", source="udise_plus", value="male"),
    ]
    sid: uuid.UUID = SW.create(w.a, name=name, section_key="section_9a", extra=extra)
    return sid


def _followup_record(w: Any, r: str, a: Engine) -> Request:
    body = {
        "student_ids": [str(_parent_fix_student(w))],
        "fix_owner": "parent_aadhaar",
        "event": "slip_given",
    }
    return "/api/v1/dq/readiness/bseap-ssc-2027/follow-ups", body, {}


def _todo_student(w: Any) -> uuid.UUID:
    """FO-03: a fresh admission in 9A (admission date in the current year's window)."""
    from app.students.schemas import ValueIn

    admitted = (dt.datetime.now(dt.UTC).date() - dt.timedelta(days=14)).isoformat()
    extra = [ValueIn(attribute_key="admission_date", source="admission_register", value=admitted)]
    name = f"Kommineni Todo {uuid.uuid4().hex[:8].capitalize()}"
    sid: uuid.UUID = SW.create(w.a, name=name, section_key="section_9a", extra=extra)
    return sid


def _todo_mark(w: Any, r: str, a: Engine) -> Request:
    return f"/api/v1/dq/udise-todo/admission:{_todo_student(w)}", {"state": "done"}, {}


def _todo_reopen(w: Any, r: str, a: Engine) -> Request:
    sid = _todo_student(w)
    owner = w.person("owner")
    with a.begin() as c:
        c.execute(
            text(
                "INSERT INTO sis.udise_movement_marks (id, tenant_id, item_key, kind, student_id, "
                "state, marked_by, marked_by_membership) VALUES (:i, :t, :k, 'admission', :s, "
                "'done', :u, :m)"
            ),
            {
                "i": uuid.uuid4(),
                "t": w.a.tenant_id,
                "k": f"admission:{sid}",
                "s": sid,
                "u": owner.user_id,
                "m": owner.membership_id,
            },
        )
    return f"/api/v1/dq/udise-todo/admission:{sid}", None, {"If-Match": 'W/"1"'}


def _calendar_confirm(w: Any, r: str, a: Engine) -> Request:
    return (
        f"/api/v1/dq/calendar/{_calendar_own_event(w, a)}",
        _calendar_body(w),
        {"If-Match": 'W/"1"'},
    )


def _calendar_delete(w: Any, r: str, a: Engine) -> Request:
    return (
        f"/api/v1/dq/calendar/{_calendar_own_event(w, a)}?academic_year_id={w.a.ids['year']}",
        None,
        {"If-Match": 'W/"1"'},
    )


def _calendar_link(w: Any, r: str, a: Engine) -> Request:
    """A task confirmed from a circular (it keeps its citation), linked to a fresh own event."""
    task = uuid.uuid4()
    owner = w.person("owner")
    citation = '{"source": "sos://doc/' + str(uuid.uuid4()) + '/v1#p1", "quote": "synthetic"}'
    with a.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.tasks (id, tenant_id, title, owner_membership_id, due_on, source, "
                "citation, created_by, created_by_membership) VALUES (:i, :t, 'Synthetic matrix "
                "task', :m, '2027-03-02', 'circular', CAST(:c AS jsonb), :u, :m)"
            ),
            {
                "i": task,
                "t": w.a.tenant_id,
                "m": owner.membership_id,
                "c": citation,
                "u": owner.user_id,
            },
        )
    return (
        f"/api/v1/tasks/{task}/portal-event",
        {"event_key": _calendar_own_event(w, a), "academic_year_id": str(w.a.ids["year"])},
        {},
    )


SPECS: dict[tuple[str, str], Builder] = {
    ("GET", "/api/v1/me"): lambda w, r, a: ("/api/v1/me", None, {}),
    ("GET", "/api/v1/me/schools"): lambda w, r, a: ("/api/v1/me/schools", None, {}),
    ("POST", "/api/v1/me/accept-invitations"): lambda w, r, a: (
        "/api/v1/me/accept-invitations",
        None,
        {},
    ),
    ("GET", "/api/v1/me/invitations"): lambda w, r, a: ("/api/v1/me/invitations", None, {}),
    # DL-09: an invitation that is not the caller's own is 404 for every role (guard passed).
    ("POST", "/api/v1/me/invitations/{membership_id}/accept"): lambda w, r, a: (
        f"/api/v1/me/invitations/{uuid.uuid4()}/accept",
        None,
        {},
    ),
    ("POST", "/api/v1/me/invitations/{membership_id}/decline"): lambda w, r, a: (
        f"/api/v1/me/invitations/{uuid.uuid4()}/decline",
        None,
        {},
    ),
    ("POST", "/api/v1/me/active-tenant"): lambda w, r, a: (
        "/api/v1/me/active-tenant",
        {"tenant_id": str(w.a.tenant_id)},
        {},
    ),
    ("POST", "/api/v1/me/login-event"): lambda w, r, a: ("/api/v1/me/login-event", None, {}),
    ("GET", "/api/v1/users"): lambda w, r, a: ("/api/v1/users", None, {}),
    ("GET", "/api/v1/users/{user_id}"): lambda w, r, a: (
        f"/api/v1/users/{_target(w).user_id}",
        None,
        {},
    ),
    ("POST", "/api/v1/users"): lambda w, r, a: (
        "/api/v1/users",
        {
            "display_name": "Synthetic Matrix Invitee",
            "roles": ["teacher"],
        },
        {},
    ),
    ("PATCH", "/api/v1/users/{user_id}"): lambda w, r, a: (
        f"/api/v1/users/{_target(w).user_id}",
        {"status": "active"},
        _if_match(W.version_of(a, "core.memberships", _target(w).membership_id)),
    ),
    # FR-IAM-017 (ADR-0075): clear a colleague's sign-in lockout (user.manage, step-up).
    ("POST", "/api/v1/users/{user_id}/sign-in-unlock"): lambda w, r, a: (
        f"/api/v1/users/{_target(w).user_id}/sign-in-unlock",
        None,
        {},
    ),
    # I1-4 (FR-ACC-060..070): adding people and changing how they sign in (user.manage, step-up).
    ("POST", "/api/v1/users/batch"): lambda w, r, a: (
        "/api/v1/users/batch",
        {"people": [{"display_name": "Synthetic Matrix Batch", "roles": ["teacher"]}]},
        {},
    ),
    ("POST", "/api/v1/users/sign-in-name-suggestion"): lambda w, r, a: (
        "/api/v1/users/sign-in-name-suggestion",
        {"display_name": "Synthetic Matrix Name"},
        {},
    ),
    ("GET", "/api/v1/users/{user_id}/sign-in"): lambda w, r, a: (
        f"/api/v1/users/{_target(w).user_id}/sign-in",
        None,
        {},
    ),
    ("POST", "/api/v1/users/{user_id}/password-reset"): lambda w, r, a: (
        f"/api/v1/users/{_signs_in(w, a)}/password-reset",
        {},
        {},
    ),
    ("POST", "/api/v1/users/{user_id}/mfa-reset"): lambda w, r, a: (
        f"/api/v1/users/{_signs_in(w, a)}/mfa-reset",
        None,
        {},
    ),
    ("POST", "/api/v1/users/{user_id}/sign-out"): lambda w, r, a: (
        f"/api/v1/users/{_signs_in(w, a)}/sign-out",
        None,
        {},
    ),
    ("PUT", "/api/v1/users/{user_id}/roles"): lambda w, r, a: (
        f"/api/v1/users/{_target(w).user_id}/roles",
        {"roles": ["teacher"]},
        {},
    ),
    ("PUT", "/api/v1/users/{user_id}/scopes"): lambda w, r, a: (
        f"/api/v1/users/{_target(w).user_id}/scopes",
        {"scopes": []},
        {},
    ),
    ("GET", "/api/v1/roles"): lambda w, r, a: ("/api/v1/roles", None, {}),
    ("GET", "/api/v1/permissions"): lambda w, r, a: ("/api/v1/permissions", None, {}),
    ("GET", "/api/v1/staff"): lambda w, r, a: ("/api/v1/staff", None, {}),
    ("GET", "/api/v1/tenant"): lambda w, r, a: ("/api/v1/tenant", None, {}),
    ("PATCH", "/api/v1/tenant"): lambda w, r, a: (
        "/api/v1/tenant",
        {"idle_timeout_minutes": 15},
        _if_match(W.tenant_version(a, w.a.tenant_id)),
    ),
    ("GET", "/api/v1/academic-years"): lambda w, r, a: ("/api/v1/academic-years", None, {}),
    ("GET", "/api/v1/academic-years/{year_id}"): lambda w, r, a: (
        f"/api/v1/academic-years/{w.a.ids['old_year']}",
        None,
        {},
    ),
    ("POST", "/api/v1/academic-years"): _new_year,
    ("PATCH", "/api/v1/academic-years/{year_id}"): lambda w, r, a: (
        f"/api/v1/academic-years/{w.a.ids['old_year']}",
        {},
        _if_match(W.version_of(a, "core.academic_years", w.a.ids["old_year"])),
    ),
    ("POST", "/api/v1/academic-years/{year_id}/make-current"): lambda w, r, a: (
        f"/api/v1/academic-years/{w.a.ids['year']}/make-current",
        None,
        _if_match(W.version_of(a, "core.academic_years", w.a.ids["year"])),
    ),
    ("GET", "/api/v1/classes"): lambda w, r, a: ("/api/v1/classes", None, {}),
    ("POST", "/api/v1/classes/defaults"): lambda w, r, a: ("/api/v1/classes/defaults", None, {}),
    ("GET", "/api/v1/classes/{class_id}"): lambda w, r, a: (
        f"/api/v1/classes/{_ct(r, w, 'class_x', 'class_ix')}",
        None,
        {},
    ),
    ("POST", "/api/v1/classes"): lambda w, r, a: (
        "/api/v1/classes",
        {
            "code": W.unique("M")[:12],
            "display_en": "Matrix class",
            "display_te": "తరగతి",
            "sort_order": 900,
        },
        {},
    ),
    ("PATCH", "/api/v1/classes/{class_id}"): lambda w, r, a: (
        f"/api/v1/classes/{w.a.ids['class_ix']}",
        {},
        _if_match(W.version_of(a, "core.classes", w.a.ids["class_ix"])),
    ),
    ("GET", "/api/v1/sections"): lambda w, r, a: ("/api/v1/sections", None, {}),
    ("GET", "/api/v1/sections/{section_id}"): lambda w, r, a: (
        f"/api/v1/sections/{_ct(r, w, 'section_10a', 'section_9a')}",
        None,
        {},
    ),
    ("POST", "/api/v1/sections"): lambda w, r, a: (
        "/api/v1/sections",
        {
            "academic_year_id": str(w.a.ids["year"]),
            "class_id": str(w.a.ids["class_ix"]),
            "name": W.unique("S")[:10],
        },
        {},
    ),
    # FR-FIT-109: many sections at once.
    ("POST", "/api/v1/sections/several"): lambda w, r, a: (
        "/api/v1/sections/several",
        {
            "academic_year_id": str(w.a.ids["year"]),
            "class_ids": [str(w.a.ids["class_ix"])],
            "names": [W.unique("M")[:10]],
        },
        {},
    ),
    ("PATCH", "/api/v1/sections/{section_id}"): lambda w, r, a: (
        f"/api/v1/sections/{w.a.ids['section_9a']}",
        {},
        _if_match(W.version_of(a, "core.sections", w.a.ids["section_9a"])),
    ),
    # Archive / unarchive (US-202, FR-TEN-010): a fresh row per call.
    ("POST", "/api/v1/academic-years/{year_id}/archive"): _archive("academic-years", "archive"),
    ("POST", "/api/v1/academic-years/{year_id}/unarchive"): _archive("academic-years", "unarchive"),
    ("POST", "/api/v1/classes/{class_id}/archive"): _archive("classes", "archive"),
    ("POST", "/api/v1/classes/{class_id}/unarchive"): _archive("classes", "unarchive"),
    ("POST", "/api/v1/sections/{section_id}/archive"): _archive("sections", "archive"),
    ("POST", "/api/v1/sections/{section_id}/unarchive"): _archive("sections", "unarchive"),
    ("GET", "/api/v1/audit/events"): lambda w, r, a: ("/api/v1/audit/events", None, {}),
    # Documents (FR-DOC-001..006, SEC-016).
    ("POST", "/api/v1/documents/uploads"): lambda w, r, a: (
        "/api/v1/documents/uploads",
        {
            "filename": "matrix.pdf",
            "content_type": "application/pdf",
            "size_bytes": 100,
            "purpose": "circular",
        },
        {},
    ),
    ("POST", "/api/v1/documents"): _doc_register,
    ("GET", "/api/v1/documents"): lambda w, r, a: ("/api/v1/documents", None, {}),
    ("GET", "/api/v1/documents/{document_id}"): lambda w, r, a: (
        f"/api/v1/documents/{_shared_doc(w, a, 'read')}",
        None,
        {},
    ),
    ("POST", "/api/v1/documents/{document_id}/versions"): _doc_version,
    ("GET", "/api/v1/documents/{document_id}/download-url"): lambda w, r, a: (
        f"/api/v1/documents/{_shared_doc(w, a, 'read')}/download-url",
        None,
        {},
    ),
    # D73: the cited page of a document (Ask source chips), checked like a download.
    ("GET", "/api/v1/documents/{document_id}/pages/{n}"): lambda w, r, a: (
        f"/api/v1/documents/{_shared_doc(w, a, 'read')}/pages/1",
        None,
        {},
    ),
    ("PUT", "/api/v1/documents/{document_id}/acl"): _doc_acl_put,
    ("DELETE", "/api/v1/documents/{document_id}"): _doc_delete,
    ("PATCH", "/api/v1/documents/{document_id}"): _doc_patch,
    ("POST", "/api/v1/documents/{document_id}/archive"): _doc_archive("archive"),
    ("POST", "/api/v1/documents/{document_id}/unarchive"): _doc_archive("unarchive"),
    # Document sheets (FR-DOC-009..011): read with document.read, save with document.upload.
    ("GET", "/api/v1/documents/{document_id}/sheet"): lambda w, r, a: (
        f"/api/v1/documents/{_shared_sheet_doc(w, a)}/sheet",
        None,
        {},
    ),
    ("POST", "/api/v1/documents/{document_id}/sheet/versions"): _doc_sheet_save,
    ("POST", "/api/v1/documents/{document_id}/sheet/export"): lambda w, r, a: (
        f"/api/v1/documents/{_shared_sheet_doc(w, a)}/sheet/export",
        {"format": "csv"},
        {},
    ),
    ("GET", "/api/v1/audit/verify"): lambda w, r, a: ("/api/v1/audit/verify", None, {}),
    ("POST", "/api/v1/audit/verify"): lambda w, r, a: ("/api/v1/audit/verify", {}, {}),
    # Invitation email (US-102): the target member is active and email is off in tests, so a
    # permitted caller reaches the service and gets 409 (see _success); others get 403.
    ("POST", "/api/v1/users/{user_id}/invitation-email"): lambda w, r, a: (
        f"/api/v1/users/{w.a.people['target'].user_id}/invitation-email",
        None,
        {},
    ),
    # CSV export (FR-AUD-005): a narrow filter keeps each matrix call small.
    ("GET", "/api/v1/audit/export"): lambda w, r, a: (
        "/api/v1/audit/export?action=section.created",
        None,
        {},
    ),
    # School-side routes backed by the control plane (app/platform/tenant_api.py).
    ("GET", "/api/v1/tenant/billing"): lambda w, r, a: ("/api/v1/tenant/billing", None, {}),
    ("GET", "/api/v1/tenant/billing/invoices"): lambda w, r, a: (
        "/api/v1/tenant/billing/invoices",
        None,
        {},
    ),
    ("GET", "/api/v1/announcements"): lambda w, r, a: ("/api/v1/announcements", None, {}),
    ("POST", "/api/v1/support/tickets"): lambda w, r, a: (
        "/api/v1/support/tickets",
        {"category": "other", "subject": "Matrix ticket", "body": "Synthetic question"},
        {},
    ),
    ("GET", "/api/v1/support/tickets"): lambda w, r, a: ("/api/v1/support/tickets", None, {}),
    # Students (app/students/api.py; docs/09 Students).
    ("GET", "/api/v1/attributes"): lambda w, r, a: ("/api/v1/attributes", None, {}),
    ("GET", "/api/v1/students"): lambda w, r, a: ("/api/v1/students", None, {}),
    # Name/admission-number search in the body, never the URL (SEC-008, FR-STU-010).
    ("POST", "/api/v1/students/search"): lambda w, r, a: (
        "/api/v1/students/search",
        {"query": "Synthetica", "limit": 20},
        {},
    ),
    # FR-FIT-122: words of a document's title in the body (SEC-008).
    ("POST", "/api/v1/documents/search"): lambda w, r, a: (
        "/api/v1/documents/search",
        {"query": "synthetic"},
        {},
    ),
    ("POST", "/api/v1/students/national-id-check"): lambda w, r, a: (
        "/api/v1/students/national-id-check",
        {"udise_pen": "91345678901"},
        {},
    ),
    # Typing a child in at the counter (FR-FIT-005..008; app/students/entry_api.py).
    ("GET", "/api/v1/students/next-admission-number"): lambda w, r, a: (
        "/api/v1/students/next-admission-number",
        None,
        {},
    ),
    ("POST", "/api/v1/students/entry-check"): lambda w, r, a: (
        "/api/v1/students/entry-check",
        {"full_name": "Synthetica Matrix", "dob": "2015-06-14", "phones": ["9876500000"]},
        {},
    ),
    ("POST", "/api/v1/students/{student_id}/details"): _student_details,
    # APAAR consent register (ADR-0039; app/apaar/api.py). The student is in the role's scope.
    ("GET", "/api/v1/students/{student_id}/apaar-consent"): lambda w, r, a: (
        _st(w, r, "/apaar-consent"),
        None,
        {},
    ),
    ("POST", "/api/v1/students/{student_id}/apaar-consent"): lambda w, r, a: (
        _st(w, r, "/apaar-consent"),
        {"status": "refused", "relationship": "father", "decided_on": "2026-07-01"},
        {},
    ),
    ("GET", "/api/v1/students/{student_id}/apaar-consent/form"): lambda w, r, a: (
        _st(w, r, "/apaar-consent/form"),
        None,
        {},
    ),
    ("GET", "/api/v1/sections/{section_id}/apaar-consent-forms"): lambda w, r, a: (
        f"/api/v1/sections/{w.a.ids['section_9a']}/apaar-consent-forms",
        None,
        {},
    ),
    ("GET", "/api/v1/apaar/consents"): lambda w, r, a: ("/api/v1/apaar/consents", None, {}),
    ("GET", "/api/v1/apaar/consents/summary"): lambda w, r, a: (
        "/api/v1/apaar/consents/summary",
        None,
        {},
    ),
    ("GET", "/api/v1/apaar/settings"): lambda w, r, a: ("/api/v1/apaar/settings", None, {}),
    ("PUT", "/api/v1/apaar/settings"): _apaar_settings,
    ("POST", "/api/v1/students"): lambda w, r, a: (
        "/api/v1/students",
        {
            "values": [
                {
                    "attribute_key": "full_name",
                    "source": "admission_register",
                    "value": "Synthetica Matrix Student",
                }
            ]
        },
        {},
    ),
    ("GET", "/api/v1/students/{student_id}"): lambda w, r, a: (_st(w, r), None, {}),
    ("PATCH", "/api/v1/students/{student_id}"): _student_patch,
    ("GET", "/api/v1/students/{student_id}/values"): lambda w, r, a: (
        _st(w, r, "/values"),
        None,
        {},
    ),
    ("POST", "/api/v1/students/{student_id}/values"): lambda w, r, a: (
        _st(w, r, "/values"),
        {"attribute_key": "mother_tongue", "source": "parent_form", "value": "Telugu"},
        {},
    ),
    ("POST", "/api/v1/students/{student_id}/values/{value_id}/verify"): _verify,
    ("POST", "/api/v1/students/{student_id}/sensitive-reveal"): lambda w, r, a: (
        _st(w, r, "/sensitive-reveal"),
        {"attribute_key": "health_notes"},
        {},
    ),
    ("GET", "/api/v1/students/{student_id}/guardians"): lambda w, r, a: (
        _st(w, r, "/guardians"),
        None,
        {},
    ),
    ("POST", "/api/v1/students/{student_id}/guardians"): lambda w, r, a: (
        _st(w, r, "/guardians"),
        {"relationship": "guardian", "full_name": "Synthetica Matrix Guardian"},
        {},
    ),
    ("PATCH", "/api/v1/students/{student_id}/guardians/{guardian_id}"): _guardian_patch,
    ("POST", "/api/v1/students/{student_id}/enrollments"): _enrol,
    ("GET", "/api/v1/students/{student_id}/enrollments"): lambda w, r, a: (
        _st(w, r, "/enrollments"),
        None,
        {},
    ),
    ("PATCH", "/api/v1/students/{student_id}/enrollments/{enrollment_id}"): _enrolment_patch,
    ("POST", "/api/v1/students/{student_id}/enrollments/{enrollment_id}/end"): _enrolment_end,
    ("DELETE", "/api/v1/students/{student_id}/guardians/{guardian_id}"): _guardian_delete,
    # Promotions (FR-TEN-011, US-202 AC2): tenant.structure.manage, school-wide.
    ("POST", "/api/v1/academic-years/{year_id}/promotions:preview"): _promotion("preview"),
    ("POST", "/api/v1/academic-years/{year_id}/promotions:commit"): _promotion("commit"),
    ("POST", "/api/v1/academic-years/{year_id}/promotions:undo"): _promotion(
        "undo", committed=True
    ),
    ("GET", "/api/v1/academic-years/{year_id}/promotions"): _promotion_list,
    ("GET", "/api/v1/support/tickets/{ticket_id}"): lambda w, r, a: (
        f"/api/v1/support/tickets/{_ticket(w, r)}",
        None,
        {},
    ),
    ("POST", "/api/v1/support/tickets/{ticket_id}/messages"): lambda w, r, a: (
        f"/api/v1/support/tickets/{_ticket(w, r)}/messages",
        {"body": "Synthetic follow-up"},
        {},
    ),
    # Imports (app/imports/api.py; US-401, FR-IMP-001..007).
    ("POST", "/api/v1/imports"): _import_create,
    ("GET", "/api/v1/imports"): lambda w, r, a: ("/api/v1/imports", None, {}),
    ("GET", "/api/v1/imports/{import_id}"): lambda w, r, a: (
        f"/api/v1/imports/{_shared_import(w, a)}",
        None,
        {},
    ),
    ("GET", "/api/v1/imports/{import_id}/rows"): lambda w, r, a: (
        f"/api/v1/imports/{_shared_import(w, a)}/rows",
        None,
        {},
    ),
    ("PUT", "/api/v1/imports/{import_id}/mapping"): _import_mapping,
    ("POST", "/api/v1/imports/{import_id}/validate"): lambda w, r, a: (
        f"/api/v1/imports/{_fresh_import(w, a)}/validate",
        None,
        {},
    ),
    ("POST", "/api/v1/imports/{import_id}/commit"): lambda w, r, a: (
        f"/api/v1/imports/{_fresh_import(w, a)}/commit",
        {},
        {},
    ),
    ("POST", "/api/v1/imports/{import_id}/revert"): _import_committed,
    # Staged sheet (FR-IMP-008, FR-IMP-009): import.run; the download also needs step-up.
    ("GET", "/api/v1/imports/{import_id}/sheet"): lambda w, r, a: (
        f"/api/v1/imports/{_shared_import(w, a)}/sheet",
        None,
        {},
    ),
    ("PATCH", "/api/v1/imports/{import_id}/sheet/rows/{row_no}"): _import_sheet_edit,
    ("GET", "/api/v1/imports/{import_id}/sheet/export"): lambda w, r, a: (
        f"/api/v1/imports/{_shared_import(w, a)}/sheet/export",
        None,
        {},
    ),
    ("GET", "/api/v1/import-templates"): lambda w, r, a: ("/api/v1/import-templates", None, {}),
    # Import template library (FR-IMP-030, FR-IMP-031): import.run.
    ("GET", "/api/v1/import-presets"): lambda w, r, a: ("/api/v1/import-presets", None, {}),
    ("GET", "/api/v1/import-presets/template"): lambda w, r, a: (
        "/api/v1/import-presets/template?preset=schoolos-blank",
        None,
        {},
    ),
    ("GET", "/api/v1/imports/{import_id}/preset-mapping"): lambda w, r, a: (
        f"/api/v1/imports/{_shared_import(w, a)}/preset-mapping?preset=register-excel",
        None,
        {},
    ),
    ("POST", "/api/v1/import-templates"): lambda w, r, a: (
        "/api/v1/import-templates",
        {"name": f"Matrix layout {uuid.uuid4().hex[:8]}", "import_id": str(_shared_import(w, a))},
        {},
    ),
    # Notifications (FR-NOT-001): every member, own notifications only.
    ("GET", "/api/v1/notifications"): lambda w, r, a: ("/api/v1/notifications", None, {}),
    ("GET", "/api/v1/notifications/unread-count"): lambda w, r, a: (
        "/api/v1/notifications/unread-count",
        None,
        {},
    ),
    ("POST", "/api/v1/notifications/read-all"): lambda w, r, a: (
        "/api/v1/notifications/read-all",
        None,
        {},
    ),
    ("POST", "/api/v1/notifications/{notification_id}/read"): lambda w, r, a: (
        f"/api/v1/notifications/{_notification(w.a.tenant_id, w.person(r).membership_id)}/read",
        None,
        {},
    ),
    # Break-glass, school side (US-103, FR-OPS-004): owner and principal, step-up for changes.
    ("GET", "/api/v1/breakglass/requests"): lambda w, r, a: (
        "/api/v1/breakglass/requests",
        None,
        {},
    ),
    ("GET", "/api/v1/breakglass/requests/{request_id}"): lambda w, r, a: (
        f"/api/v1/breakglass/requests/{_bg().pending_grant(w.a.tenant_id)}",
        None,
        {},
    ),
    ("POST", "/api/v1/breakglass/requests/{request_id}/approve"): lambda w, r, a: (
        f"/api/v1/breakglass/requests/{_bg().pending_grant(w.a.tenant_id)}/approve",
        None,
        {},
    ),
    ("POST", "/api/v1/breakglass/requests/{request_id}/deny"): lambda w, r, a: (
        f"/api/v1/breakglass/requests/{_bg().pending_grant(w.a.tenant_id)}/deny",
        None,
        {},
    ),
    # Data quality (app/dq/api.py; docs/09 Data quality).
    ("POST", "/api/v1/dq/runs"): lambda w, r, a: (
        "/api/v1/dq/runs",
        {"scope": {"student_ids": [str(_student(w, r))]}},
        {},
    ),
    ("GET", "/api/v1/dq/runs/{run_id}"): _dq_run,
    ("GET", "/api/v1/dq/findings"): lambda w, r, a: ("/api/v1/dq/findings", None, {}),
    ("GET", "/api/v1/dq/findings/{finding_id}"): lambda w, r, a: (
        f"/api/v1/dq/findings/{_dq_finding(w, 'read')}",
        None,
        {},
    ),
    ("POST", "/api/v1/dq/findings/{finding_id}/resolve"): lambda w, r, a: (
        f"/api/v1/dq/findings/{_dq_fresh(w, r, a)}/resolve",
        {"note": "Synthetic matrix note"},
        {},
    ),
    ("POST", "/api/v1/dq/findings/{finding_id}/waive"): lambda w, r, a: (
        f"/api/v1/dq/findings/{_dq_fresh(w, r, a)}/waive",
        {"reason": "Synthetic matrix reason"},
        {},
    ),
    # FR-FIT-065: several findings at once (ids in the body; tests/dq/test_fit_portals.py).
    ("POST", "/api/v1/dq/findings/resolve"): lambda w, r, a: (
        "/api/v1/dq/findings/resolve",
        {"items": [{"id": str(_dq_fresh(w, r, a)), "version": 1}], "note": "Synthetic note"},
        {},
    ),
    ("POST", "/api/v1/dq/findings/waive"): lambda w, r, a: (
        "/api/v1/dq/findings/waive",
        {"items": [{"id": str(_dq_fresh(w, r, a)), "version": 1}], "reason": "Synthetic reason"},
        {},
    ),
    # FR-FIT-068: the class teacher's list of one section.
    ("GET", "/api/v1/dq/readiness/{profile_key}/class-list"): lambda w, r, a: (
        f"/api/v1/dq/readiness/bseap-ssc-2027/class-list?section_id={w.a.ids['section_9a']}",
        None,
        {},
    ),
    ("GET", "/api/v1/dq/rules"): lambda w, r, a: ("/api/v1/dq/rules", None, {}),
    ("GET", "/api/v1/dq/profiles"): lambda w, r, a: ("/api/v1/dq/profiles", None, {}),
    ("GET", "/api/v1/dq/summary"): lambda w, r, a: (
        "/api/v1/dq/summary",
        None,
        {},
    ),
    # Board and portal readiness (ADR-0040): the class teacher reaches 9A only.
    ("GET", "/api/v1/dq/readiness"): lambda w, r, a: (
        "/api/v1/dq/readiness?profile_keys=bseap-ssc-2027",
        None,
        {},
    ),
    ("GET", "/api/v1/dq/readiness/{profile_key}"): lambda w, r, a: (
        "/api/v1/dq/readiness/bseap-ssc-2027",
        None,
        {},
    ),
    ("GET", "/api/v1/dq/readiness/{profile_key}/students"): lambda w, r, a: (
        f"/api/v1/dq/readiness/bseap-ssc-2027/students?section_id={w.a.ids['section_9a']}",
        None,
        {},
    ),
    ("GET", "/api/v1/dq/readiness/{profile_key}/students/{student_id}"): lambda w, r, a: (
        f"/api/v1/dq/readiness/bseap-ssc-2027/students/{_student(w, r)}",
        None,
        {},
    ),
    ("POST", "/api/v1/dq/readiness/{profile_key}/runs"): lambda w, r, a: (
        "/api/v1/dq/readiness/bseap-ssc-2027/runs",
        {"scope": {"student_ids": [str(_student(w, r))]}},
        {},
    ),
    ("GET", "/api/v1/dq/readiness/{profile_key}/slips"): lambda w, r, a: (
        f"/api/v1/dq/readiness/bseap-ssc-2027/slips?student_id={_student(w, r)}",
        None,
        {},
    ),
    # FO-01/FO-03 (FR-UDI-029, FR-UDI-039): read with dq.readiness.read, record and tick with
    # dq.readiness.manage; each write works on its own fresh student.
    ("GET", "/api/v1/dq/readiness/{profile_key}/follow-ups"): lambda w, r, a: (
        "/api/v1/dq/readiness/bseap-ssc-2027/follow-ups",
        None,
        {},
    ),
    ("GET", "/api/v1/dq/readiness/{profile_key}/follow-ups/{student_id}"): lambda w, r, a: (
        f"/api/v1/dq/readiness/bseap-ssc-2027/follow-ups/{_student(w, r)}",
        None,
        {},
    ),
    ("POST", "/api/v1/dq/readiness/{profile_key}/follow-ups"): _followup_record,
    # FR-APC-008..020 (FR-APC-017): APAAR on board forms, read with dq.readiness.read; the class
    # teacher reaches 9A only.
    ("GET", "/api/v1/dq/apaar-board"): lambda w, r, a: ("/api/v1/dq/apaar-board", None, {}),
    ("GET", "/api/v1/sections/{section_id}/apaar-board"): lambda w, r, a: (
        f"/api/v1/sections/{w.a.ids['section_9a']}/apaar-board",
        None,
        {},
    ),
    ("GET", "/api/v1/dq/apaar-board/print"): lambda w, r, a: (
        f"/api/v1/dq/apaar-board/print?section_id={w.a.ids['section_9a']}"
        if _student(w, r)
        else "",
        None,
        {},
    ),
    ("GET", "/api/v1/dq/udise-todo"): lambda w, r, a: ("/api/v1/dq/udise-todo", None, {}),
    ("PUT", "/api/v1/dq/udise-todo/{item_key}"): _todo_mark,
    ("DELETE", "/api/v1/dq/udise-todo/{item_key}"): _todo_reopen,
    # R3-1D portal calendar (ADR-0053): read with dq.readiness.read, change with
    # readiness.calendar.manage; each write works on its own fresh own event.
    ("GET", "/api/v1/dq/calendar"): lambda w, r, a: ("/api/v1/dq/calendar", None, {}),
    ("GET", "/api/v1/dq/calendar/assignees"): lambda w, r, a: (
        "/api/v1/dq/calendar/assignees",
        None,
        {},
    ),
    ("PUT", "/api/v1/dq/calendar/{event_key}"): _calendar_confirm,
    ("POST", "/api/v1/dq/calendar"): lambda w, r, a: (
        "/api/v1/dq/calendar",
        {**_calendar_body(w), "label": "Synthetic matrix event"},
        {},
    ),
    ("DELETE", "/api/v1/dq/calendar/{event_key}"): _calendar_delete,
    ("POST", "/api/v1/tasks/{task_id}/portal-event"): _calendar_link,
    # SchoolOS support only (ADR-0023): every school role is refused (support principals are
    # tested in tests/breakglass/test_support_signin.py).
    ("POST", "/api/v1/breakglass/support-session"): lambda w, r, a: (
        "/api/v1/breakglass/support-session",
        {"platform_request_id": str(uuid.uuid4())},
        {},
    ),
    ("POST", "/api/v1/breakglass/grants/{grant_id}/revoke"): lambda w, r, a: (
        f"/api/v1/breakglass/grants/{_bg().active_grant(w.a.tenant_id, w.person('owner'))}/revoke",
        None,
        {},
    ),
    # Change requests (US-601, FR-CR-*): makers request/cancel, checkers approve/reject.
    ("POST", "/api/v1/change-requests"): _cr_submit,
    ("GET", "/api/v1/change-requests"): lambda w, r, a: ("/api/v1/change-requests", None, {}),
    ("GET", "/api/v1/change-requests/{change_request_id}"): lambda w, r, a: (
        f"/api/v1/change-requests/{_cr_shared(w, a)}",
        None,
        {},
    ),
    ("GET", "/api/v1/change-requests/{change_request_id}/memo"): lambda w, r, a: (
        f"/api/v1/change-requests/{_cr_shared(w, a)}/memo",
        None,
        {},
    ),
    ("POST", "/api/v1/change-requests/{change_request_id}/approve"): lambda w, r, a: (
        f"/api/v1/change-requests/{_cr_pending(w, a)}/approve",
        None,
        _if_match(1),
    ),
    ("POST", "/api/v1/change-requests/{change_request_id}/reject"): lambda w, r, a: (
        f"/api/v1/change-requests/{_cr_pending(w, a)}/reject",
        {"reason": "Synthetic matrix rejection"},
        _if_match(1),
    ),
    ("POST", "/api/v1/change-requests/{change_request_id}/cancel"): lambda w, r, a: (
        f"/api/v1/change-requests/{_cr_pending(w, a, r)}/cancel",
        None,
        _if_match(1),
    ),
    # Register-photo extraction (US-402, FR-IMP-020..023).
    ("GET", "/api/v1/extraction-batches"): lambda w, r, a: ("/api/v1/extraction-batches", None, {}),
    ("POST", "/api/v1/extraction-batches"): _x_create,
    ("GET", "/api/v1/extraction-batches/{batch_id}"): lambda w, r, a: (
        f"/api/v1/extraction-batches/{_x_batch(w, a)}",
        None,
        {},
    ),
    ("GET", "/api/v1/extraction-items"): lambda w, r, a: ("/api/v1/extraction-items", None, {}),
    ("GET", "/api/v1/extraction-items/{item_id}"): lambda w, r, a: (
        f"/api/v1/extraction-items/{_x_item(w, a)}",
        None,
        {},
    ),
    ("POST", "/api/v1/extraction-items/{item_id}/confirm"): _x_confirm,
    ("POST", "/api/v1/extraction-items/{item_id}/reject"): _x_reject,
    # Exports (app/exports/api.py; docs/09 Exports).
    ("GET", "/api/v1/export-profiles"): lambda w, r, a: ("/api/v1/export-profiles", None, {}),
    ("POST", "/api/v1/exports"): lambda w, r, a: ("/api/v1/exports", _precheck_body(w), {}),
    ("POST", "/api/v1/exports/student-list"): lambda w, r, a: (
        "/api/v1/exports/student-list",
        _list_body(w),
        {},
    ),
    # Print jobs (FR-DQ-047, FR-APC-007): one student in the role's scope.
    ("POST", "/api/v1/exports/readiness-slips"): lambda w, r, a: (
        "/api/v1/exports/readiness-slips",
        {"profile_key": "bseap-ssc-2027", "student_id": str(_student(w, r))},
        {},
    ),
    ("POST", "/api/v1/exports/apaar-consent-forms"): lambda w, r, a: (
        "/api/v1/exports/apaar-consent-forms",
        {"student_id": str(_student(w, r))},
        {},
    ),
    ("GET", "/api/v1/exports"): lambda w, r, a: ("/api/v1/exports", None, {}),
    ("GET", "/api/v1/exports/{export_id}"): lambda w, r, a: (
        f"/api/v1/exports/{_export_id(w, r, ready=False)}",
        None,
        {},
    ),
    ("GET", "/api/v1/exports/{export_id}/download-url"): lambda w, r, a: (
        f"/api/v1/exports/{_export_id(w, r, ready=True)}/download-url",
        None,
        {},
    ),
    # Admin console (app/admin/api.py; docs/09 Exports, audit, admin; US-1201).
    ("POST", "/api/v1/admin/tenant-export"): _tenant_export_request,
    ("GET", "/api/v1/admin/tenant-export"): lambda w, r, a: (
        "/api/v1/admin/tenant-export",
        None,
        {},
    ),
    ("GET", "/api/v1/admin/tenant-export/{tenant_export_id}"): lambda w, r, a: (
        f"/api/v1/admin/tenant-export/{_tenant_export_id(w, r, a)}",
        None,
        {},
    ),
    ("GET", "/api/v1/admin/tenant-export/{tenant_export_id}/download-url"): lambda w, r, a: (
        f"/api/v1/admin/tenant-export/{_tenant_export_id(w, r, a)}/download-url",
        None,
        {},
    ),
    ("GET", "/api/v1/admin/retention"): lambda w, r, a: ("/api/v1/admin/retention", None, {}),
    ("PUT", "/api/v1/admin/retention"): _retention_put,
    # Certificates and registers (app/certificates/api.py; docs/09 Certificates; US-1101..1106).
    ("GET", "/api/v1/certificates/types"): lambda w, r, a: (
        "/api/v1/certificates/types",
        None,
        {},
    ),
    ("GET", "/api/v1/students/{student_id}/certificates/preview"): lambda w, r, a: (
        f"/api/v1/students/{_cert_student(w)}/certificates/preview?certificate_type=bonafide",
        None,
        {},
    ),
    ("POST", "/api/v1/students/{student_id}/certificates"): lambda w, r, a: (
        f"/api/v1/students/{_cert_student(w)}/certificates",
        {"certificate_type": "bonafide", "inputs": {"purpose": "bus_pass"}},
        {},
    ),
    ("GET", "/api/v1/certificates"): lambda w, r, a: ("/api/v1/certificates", None, {}),
    # N1-2: printing a class at a time, the numbers carried on from the book.
    ("GET", "/api/v1/certificates/print"): lambda w, r, a: (
        f"/api/v1/certificates/print?id={_cert_issued(w, a).id}",
        None,
        {},
    ),
    ("GET", "/api/v1/certificates/serial-numbers"): lambda w, r, a: (
        "/api/v1/certificates/serial-numbers",
        None,
        {},
    ),
    ("PUT", "/api/v1/certificates/serial-numbers"): lambda w, r, a: (
        "/api/v1/certificates/serial-numbers",
        # No conduct certificate is issued in this school; each call starts a little higher.
        {"certificate_type": "conduct", "next_number": next(_SERIAL_STARTS)},
        {},
    ),
    ("GET", "/api/v1/certificates/{certificate_id}"): _cert_path(),
    ("GET", "/api/v1/certificates/{certificate_id}/print"): _cert_path("/print"),
    ("GET", "/api/v1/certificates/{certificate_id}/download-url"): _cert_path("/download-url"),
    ("POST", "/api/v1/certificates/{certificate_id}/render"): _cert_path("/render"),
    ("POST", "/api/v1/certificates/{certificate_id}/duplicates"): lambda w, r, a: (
        f"/api/v1/certificates/{_cert_issued(w, a).id}/duplicates",
        {"reason": "Synthetic matrix duplicate reason"},
        {},
    ),
    ("POST", "/api/v1/certificates/{certificate_id}/approve"): _cert_decide("approve"),
    ("POST", "/api/v1/certificates/{certificate_id}/reject"): _cert_decide("reject"),
    ("POST", "/api/v1/certificates/{certificate_id}/withdraw"): _cert_decide("withdraw"),
    ("POST", "/api/v1/certificates/{certificate_id}/cancel"): _cert_cancel,
    # R2-1A (ADR-0045): formats, verification codes.
    ("GET", "/api/v1/certificates/formats"): lambda w, r, a: (
        "/api/v1/certificates/formats",
        None,
        {},
    ),
    # FO-09: the TC request log.
    ("GET", "/api/v1/tc-requests"): lambda w, r, a: ("/api/v1/tc-requests", None, {}),
    ("POST", "/api/v1/tc-requests"): _tc_request_log,
    ("GET", "/api/v1/tc-requests/{tc_request_id}"): lambda w, r, a: (
        f"/api/v1/tc-requests/{_tc_request(w).id}",
        None,
        {},
    ),
    ("POST", "/api/v1/tc-requests/{tc_request_id}/status"): _tc_request_move,
    ("GET", "/api/v1/certificates/{certificate_id}/verification"): _cert_path("/verification"),
    ("POST", "/api/v1/certificates/{certificate_id}/verification"): _cert_without_code,
    ("POST", "/api/v1/certificates/{certificate_id}/verification/withdraw"): (_cert_withdraw_code),
    ("GET", "/api/v1/registers/transfer-certificates"): lambda w, r, a: (
        "/api/v1/registers/transfer-certificates",
        None,
        {},
    ),
    ("GET", "/api/v1/registers/certificates"): lambda w, r, a: (
        "/api/v1/registers/certificates",
        None,
        {},
    ),
    ("GET", "/api/v1/registers/admission-withdrawal"): lambda w, r, a: (
        "/api/v1/registers/admission-withdrawal",
        None,
        {},
    ),
    # Knowledge ("Ask the school"; docs/09 Knowledge, FR-KB-*, FR-KB-030).
    ("POST", "/api/v1/knowledge/ask"): _kb_ask,
    ("POST", "/api/v1/knowledge/search"): lambda w, r, a: (
        "/api/v1/knowledge/search",
        {"query": "parent-teacher meeting"},
        {},
    ),
    ("POST", "/api/v1/knowledge/queries/{query_id}/feedback"): _kb_feedback,
    ("GET", "/api/v1/knowledge/verified-answers"): lambda w, r, a: (
        "/api/v1/knowledge/verified-answers",
        None,
        {},
    ),
    ("POST", "/api/v1/knowledge/verified-answers"): _kb_verified,
    ("POST", "/api/v1/knowledge/verified-answers/{answer_id}/review"): _kb_manage("review"),
    ("POST", "/api/v1/knowledge/verified-answers/{answer_id}/retire"): _kb_manage("retire"),
    # ADR-0034: the caller's own conversations and memory (kb.ask).
    ("GET", "/api/v1/knowledge/conversations"): lambda w, r, a: (
        "/api/v1/knowledge/conversations",
        None,
        {},
    ),
    ("GET", "/api/v1/knowledge/conversations/{conversation_id}"): _kb_conversation("get"),
    ("PATCH", "/api/v1/knowledge/conversations/{conversation_id}"): _kb_conversation("patch"),
    ("DELETE", "/api/v1/knowledge/conversations/{conversation_id}"): _kb_conversation("delete"),
    ("GET", "/api/v1/knowledge/memories"): lambda w, r, a: ("/api/v1/knowledge/memories", None, {}),
    ("POST", "/api/v1/knowledge/memories"): _kb_memory_create,
    ("DELETE", "/api/v1/knowledge/memories"): lambda w, r, a: (
        "/api/v1/knowledge/memories",
        None,
        {},
    ),
    ("PATCH", "/api/v1/knowledge/memories/{memory_id}"): _kb_memory("patch"),
    ("DELETE", "/api/v1/knowledge/memories/{memory_id}"): _kb_memory("delete"),
    ("POST", "/api/v1/knowledge/memories/{memory_id}/confirm"): _kb_memory("confirm"),
    ("GET", "/api/v1/knowledge/memory-settings"): lambda w, r, a: (
        "/api/v1/knowledge/memory-settings",
        None,
        {},
    ),
    ("PUT", "/api/v1/knowledge/memory-settings"): lambda w, r, a: (
        "/api/v1/knowledge/memory-settings",
        {"enabled": True},
        {},
    ),
    # R2.4 (FR-KB-040, FR-KB-042).
    ("GET", "/api/v1/knowledge/usage"): _kb_usage,
    # D89 (FR-KB-118): how SchoolOS AI handles the school's data (kb.ask or settings.manage).
    ("GET", "/api/v1/knowledge/data-handling"): lambda w, r, a: (
        "/api/v1/knowledge/data-handling",
        None,
        {},
    ),
    ("GET", "/api/v1/knowledge/resolve"): _kb_resolve,
    # Circulars, tasks and parent notices (M4; FR-CIR-*, FR-TASK-*, FR-NOTICE-*).
    ("GET", "/api/v1/circulars"): lambda w, r, a: ("/api/v1/circulars", None, {}),
    ("GET", "/api/v1/circulars/{document_id}"): lambda w, r, a: (
        f"/api/v1/circulars/{KB.shared_document(a, w.a)}",
        None,
        {},
    ),
    ("POST", "/api/v1/circulars/{document_id}/read"): _circular_read,
    ("POST", "/api/v1/circulars/{document_id}/review"): _circular_review,
    ("POST", "/api/v1/circular-suggestions/{suggestion_id}/confirm"): _suggestion("confirm"),
    ("POST", "/api/v1/circular-suggestions/{suggestion_id}/dismiss"): _suggestion("dismiss"),
    ("GET", "/api/v1/tasks"): lambda w, r, a: ("/api/v1/tasks", None, {}),
    ("POST", "/api/v1/tasks"): lambda w, r, a: (
        "/api/v1/tasks",
        {
            "title": "Send the synthetic report",
            "owner_membership_id": str(w.person(r).membership_id),
            "due_on": "2026-12-01",
        },
        {},
    ),
    ("GET", "/api/v1/task-assignees"): lambda w, r, a: ("/api/v1/task-assignees", None, {}),
    ("GET", "/api/v1/tasks/{task_id}"): lambda w, r, a: (
        f"/api/v1/tasks/{_own_task(w, r)}",
        None,
        {},
    ),
    ("PATCH", "/api/v1/tasks/{task_id}"): lambda w, r, a: (
        f"/api/v1/tasks/{_own_task(w, r)}",
        {"title": "Send the synthetic report today"},
        _if_match(1),
    ),
    ("POST", "/api/v1/tasks/{task_id}/status"): lambda w, r, a: (
        f"/api/v1/tasks/{_own_task(w, r)}/status",
        {"status": "in_progress"},
        _if_match(1),
    ),
    ("GET", "/api/v1/notices"): lambda w, r, a: ("/api/v1/notices", None, {}),
    ("POST", "/api/v1/notices"): lambda w, r, a: ("/api/v1/notices", {"source": "blank"}, {}),
    ("GET", "/api/v1/notices/{notice_id}"): lambda w, r, a: (
        f"/api/v1/notices/{CI.complete_notice(w.a)[0]}",
        None,
        {},
    ),
    ("PATCH", "/api/v1/notices/{notice_id}"): _notice("draft"),
    ("POST", "/api/v1/notices/{notice_id}/approve"): _notice("approve"),
    ("POST", "/api/v1/notices/{notice_id}/render"): _notice("render"),
    ("POST", "/api/v1/notices/{notice_id}/draft"): _notice("redraft"),
    # D89 (FR-KB-108): Draft with AI in the notice editor (nothing saved; offline fake model).
    ("POST", "/api/v1/notices/{notice_id}/ai-draft"): _notice("ai_draft"),
    ("GET", "/api/v1/notices/{notice_id}/download-url"): _notice("download"),
    # M5 student timeline and early warning (FR-ATT-*, FR-MRK-*, FR-EW-*): school A's section
    # 9A and student s9a (the class teacher's scope).
    ("GET", "/api/v1/sections/{section_id}/attendance"): lambda w, r, a: (
        _m5_section(w, "/attendance"),
        None,
        {},
    ),
    # N1 (FR-FIT-084): the day across the caller's sections.
    ("GET", "/api/v1/attendance/day"): lambda w, r, a: ("/api/v1/attendance/day", None, {}),
    ("GET", "/api/v1/sections/{section_id}/attendance/month"): lambda w, r, a: (
        _m5_section(w, f"/attendance/month?month={_m5_day()[:7]}"),
        None,
        {},
    ),
    ("POST", "/api/v1/sections/{section_id}/attendance"): lambda w, r, a: (
        _m5_section(w, "/attendance"),
        {"entries": [{"student_id": str(_m5_s9a(w)), "on_date": _m5_day(), "status": "present"}]},
        {},
    ),
    ("POST", "/api/v1/sections/{section_id}/attendance/sheet"): _m5_sheet("attendance"),
    # FO-10 board candidate choices (FR-STU-026..029): section 9A (Class IX, BSEAP SSC).
    ("GET", "/api/v1/board-candidates/schemes"): lambda w, r, a: (
        "/api/v1/board-candidates/schemes",
        None,
        {},
    ),
    ("GET", "/api/v1/sections/{section_id}/board-candidates"): lambda w, r, a: (
        f"/api/v1/sections/{_ct(r, w, 'section_10a', 'section_9a')}/board-candidates"
        "?scheme=bseap-ssc",
        None,
        {},
    ),
    ("PUT", "/api/v1/sections/{section_id}/board-candidates"): lambda w, r, a: (
        _m5_section(w, "/board-candidates"),
        {
            "scheme": "bseap-ssc",
            "rows": [{"student_id": str(_m5_s9a(w)), "exam_medium": "english"}],
        },
        {},
    ),
    ("GET", "/api/v1/students/{student_id}/board-candidate"): lambda w, r, a: (
        _st(w, r, "/board-candidate"),
        None,
        {},
    ),
    # FT-10 board marks pre-check and the CBSE Class X second exam (FR-EXP-031..050): class X is
    # 10A; the class teacher (scoped to 9A) reads 9A, a class outside the profiles (applies:
    # false), the subject teacher (scoped to class X) 10A.
    ("GET", "/api/v1/board-marks"): lambda w, r, a: ("/api/v1/board-marks", None, {}),
    ("PUT", "/api/v1/board-marks/{profile_key}/sources"): lambda w, r, a: (
        "/api/v1/board-marks/cbse-ia-x-2027/sources",
        {"sources": [{"component_key": "internal_assessment", "exam_id": None}]},
        {},
    ),
    ("GET", "/api/v1/board-marks/{profile_key}/sections/{section_id}"): lambda w, r, a: (
        f"/api/v1/board-marks/cbse-ia-x-2027/sections/{_marks_section_for(w, r)}",
        None,
        {},
    ),
    (
        "GET",
        "/api/v1/board-marks/{profile_key}/sections/{section_id}/best-of-two",
    ): lambda w, r, a: (
        f"/api/v1/board-marks/cbse-second-exam-2027/sections/{_marks_section_for(w, r)}"
        "/best-of-two",
        None,
        {},
    ),
    ("GET", "/api/v1/sections/{section_id}/second-exam"): lambda w, r, a: (
        f"/api/v1/sections/{_ct(r, w, 'section_10a', 'section_9a')}/second-exam",
        None,
        {},
    ),
    ("PUT", "/api/v1/sections/{section_id}/second-exam"): lambda w, r, a: (
        _m5_section(w, "/second-exam"),
        {"rows": [{"student_id": str(_m5_s9a(w))}]},
        {},
    ),
    ("GET", "/api/v1/exports/board-marks/{profile_key}/sheet"): lambda w, r, a: (
        f"/api/v1/exports/board-marks/cbse-ia-x-2027/sheet?section_id={w.a.ids['section_10a']}"
        "&format=csv",
        None,
        {},
    ),
    ("GET", "/api/v1/exports/second-exam/{profile_key}/sheet"): lambda w, r, a: (
        f"/api/v1/exports/second-exam/cbse-second-exam-2027/sheet?section_id="
        f"{w.a.ids['section_10a']}&format=csv",
        None,
        {},
    ),
    ("GET", "/api/v1/exams"): lambda w, r, a: ("/api/v1/exams", None, {}),
    ("POST", "/api/v1/exams"): lambda w, r, a: (
        "/api/v1/exams",
        {"name": f"Matrix exam {uuid.uuid4().hex[:8]}", "held_on": _m5_day()},
        {},
    ),
    ("GET", "/api/v1/sections/{section_id}/exams/{exam_id}/marks"): lambda w, r, a: (
        _m5_marks(w, "", r),
        None,
        {},
    ),
    # FT-02 (ADR-0060): the subject teacher writes their allocated subject in 10A.
    ("POST", "/api/v1/sections/{section_id}/exams/{exam_id}/marks"): lambda w, r, a: (
        _m5_marks(w, "", r),
        {
            "entries": [
                {
                    "student_id": str(SW.ensure_students(w)[_subjects().marks_student_key(r)]),
                    "subject": "Maths",
                    "max_marks": "50",
                    "marks": "20",
                }
            ]
        },
        {},
    ),
    ("POST", "/api/v1/sections/{section_id}/exams/{exam_id}/marks/sheet"): _m5_sheet("marks"),
    # FT-01 (D84): a fresh exam per call (a second lock of one exam is 409).
    ("POST", "/api/v1/exams/{exam_id}/lock"): lambda w, r, a: (
        f"/api/v1/exams/{IN.world_fresh_exam(w)}/lock",
        None,
        {},
    ),
    ("POST", "/api/v1/exams/{exam_id}/unlock"): lambda w, r, a: (
        f"/api/v1/exams/{IN.world_fresh_exam(w, locked=True)}/unlock",
        {"reason": "Synthetic correction after lock"},
        {},
    ),
    # FT-06 school calendar (FR-CAL-*): school A's 2025-26 year (its current year keeps no
    # calendar, so the attendance specs above mark any day).
    ("GET", "/api/v1/academic-years/{year_id}/calendar"): lambda w, r, a: (
        f"/api/v1/academic-years/{w.a.ids['year']}/calendar",
        None,
        {},
    ),
    ("PUT", "/api/v1/academic-years/{year_id}/calendar"): lambda w, r, a: (
        f"/api/v1/academic-years/{IN.world_calendar_year(w)}/calendar",
        {"weekly_off": [], "saturdays_off": []},
        {},
    ),
    ("GET", "/api/v1/academic-years/{year_id}/calendar/month"): lambda w, r, a: (
        f"/api/v1/academic-years/{w.a.ids['year']}/calendar/month?month=2026-11",
        None,
        {},
    ),
    ("GET", "/api/v1/academic-years/{year_id}/calendar/suggestions"): lambda w, r, a: (
        f"/api/v1/academic-years/{w.a.ids['year']}/calendar/suggestions",
        None,
        {},
    ),
    ("POST", "/api/v1/academic-years/{year_id}/calendar/entries"): lambda w, r, a: (
        f"/api/v1/academic-years/{IN.world_calendar_year(w)}/calendar/entries",
        {
            "kind": "holiday",
            "name": "Matrix holiday",
            "starts_on": (day := IN.world_calendar_day()),
            "ends_on": day,
        },
        {},
    ),
    ("DELETE", "/api/v1/academic-years/{year_id}/calendar/entries/{entry_id}"): lambda w, r, a: (
        f"/api/v1/academic-years/{IN.world_calendar_year(w)}/calendar/entries/"
        f"{IN.world_calendar_entry(w)}",
        None,
        {},
    ),
    ("GET", "/api/v1/sections/{section_id}/exams/{exam_id}/marks/history"): lambda w, r, a: (
        _m5_marks(w, "/history", r),
        None,
        {},
    ),
    # FT-08 (D85): year-end results, held-back suggestions and the UDISE+ progression sheet.
    ("GET", "/api/v1/sections/{section_id}/year-results"): lambda w, r, a: (
        _m5_section(w, "/year-results"),
        None,
        {},
    ),
    ("POST", "/api/v1/sections/{section_id}/year-results"): lambda w, r, a: (
        _m5_section(w, "/year-results"),
        {"entries": [{"student_id": str(_m5_s9a(w)), "result": "passed"}]},
        {},
    ),
    ("GET", "/api/v1/academic-years/{year_id}/year-results/held-back"): lambda w, r, a: (
        f"/api/v1/academic-years/{w.a.ids['year']}/year-results/held-back",
        None,
        {},
    ),
    ("GET", "/api/v1/academic-years/{year_id}/udise-progression"): lambda w, r, a: (
        f"/api/v1/academic-years/{w.a.ids['year']}/udise-progression",
        None,
        {},
    ),
    ("GET", "/api/v1/academic-years/{year_id}/udise-progression/csv"): lambda w, r, a: (
        f"/api/v1/academic-years/{w.a.ids['year']}/udise-progression/csv",
        None,
        {},
    ),
    ("GET", "/api/v1/insights/flags"): lambda w, r, a: ("/api/v1/insights/flags", None, {}),
    ("GET", "/api/v1/insights/summary"): lambda w, r, a: ("/api/v1/insights/summary", None, {}),
    # FT-13 / FT-14 (D86): counts for management; completeness per section.
    ("GET", "/api/v1/insights/counts"): lambda w, r, a: ("/api/v1/insights/counts", None, {}),
    ("GET", "/api/v1/completeness/attendance"): lambda w, r, a: (
        "/api/v1/completeness/attendance",
        None,
        {},
    ),
    ("GET", "/api/v1/completeness/exams/{exam_id}"): lambda w, r, a: (
        f"/api/v1/completeness/exams/{IN.world_exam(w)}",
        None,
        {},
    ),
    ("POST", "/api/v1/completeness/reminders"): lambda w, r, a: (
        "/api/v1/completeness/reminders",
        {"section_id": str(w.a.ids["section_9a"]), "kind": "attendance"},
        {},
    ),
    ("GET", "/api/v1/insights/flags/{flag_id}"): lambda w, r, a: (
        f"/api/v1/insights/flags/{_m5_shared_flag(w)}",
        None,
        {},
    ),
    ("POST", "/api/v1/students/{student_id}/flags"): lambda w, r, a: (
        f"/api/v1/students/{_m5_s9a(w)}/flags",
        {"indicator": "attendance"},
        {},
    ),
    ("POST", "/api/v1/insights/flags/{flag_id}/actions"): lambda w, r, a: (
        f"/api/v1/insights/flags/{_m5_shared_flag(w)}/actions",
        {"kind": "talked_with_student"},
        {},
    ),
    ("POST", "/api/v1/insights/flags/{flag_id}/close"): _m5_fresh_flag("close"),
    ("GET", "/api/v1/insights/flags/{flag_id}/owners"): lambda w, r, a: (
        f"/api/v1/insights/flags/{_m5_shared_flag(w)}/owners",
        None,
        {},
    ),
    ("POST", "/api/v1/insights/flags/{flag_id}/assign"): _m5_fresh_flag("assign"),
    ("POST", "/api/v1/insights/flags/{flag_id}/erase"): _m5_fresh_flag("erase"),
    ("GET", "/api/v1/insights/settings"): lambda w, r, a: ("/api/v1/insights/settings", None, {}),
    ("PUT", "/api/v1/insights/settings"): _m5_settings,
    ("GET", "/api/v1/students/{student_id}/behaviour-notes"): lambda w, r, a: (
        f"/api/v1/students/{_m5_s9a(w)}/behaviour-notes",
        None,
        {},
    ),
    ("POST", "/api/v1/students/{student_id}/behaviour-notes"): lambda w, r, a: (
        f"/api/v1/students/{_m5_s9a(w)}/behaviour-notes",
        {"category": "positive", "text": "Synthetic matrix note."},
        {},
    ),
    ("POST", "/api/v1/behaviour-notes/{note_id}/erase"): _m5_note_erase,
    ("GET", "/api/v1/students/{student_id}/timeline"): lambda w, r, a: (
        f"/api/v1/students/{_m5_s9a(w)}/timeline",
        None,
        {},
    ),
}


def _bg() -> ModuleType:
    """tests/breakglass/objects.py (pending/active grants through the real services)."""
    name = "sos_test_breakglass_objects"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "breakglass" / "objects.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _notification(tenant_id: uuid.UUID, membership_id: uuid.UUID) -> uuid.UUID:
    """A notification for ``membership_id`` (created through app.notifications.service)."""
    from sqlalchemy import text

    from app.core.db import tenant_session
    from app.notifications import service as notifications

    key = f"matrix:{uuid.uuid4()}"
    with tenant_session(tenant_id) as s:
        notifications.notify(
            s,
            tenant_id=tenant_id,
            recipients=[membership_id],
            template_key="import.committed",
            params={"import_id": str(uuid.uuid4()), "rows": 1},
            dedupe_key=key,
        )
        value: object = s.execute(
            text("SELECT id FROM ops.notifications WHERE dedupe_key = :k"), {"k": key}
        ).scalar_one()
    return uuid.UUID(str(value))


def _ticket(w: Any, role: str) -> uuid.UUID:
    """A ticket of school A opened by the caller (through the platform service): a member reads
    and answers only the tickets they opened, unless they hold support.manage (R-17)."""
    from app.platform import service as platform_service

    ticket = platform_service.open_ticket_from_tenant(
        w.a.tenant_id,
        w.a.people[role].user_id,
        platform_service.TicketCreateSchool(
            category="other", subject="Matrix ticket", body="Synthetic question"
        ),
    )
    return ticket.id


def _route_table() -> dict[tuple[str, str], Any]:
    table: dict[tuple[str, str], Any] = {}
    for rc in iter_route_contexts(create_app().routes):
        route = rc.original_route
        if not isinstance(route, APIRoute):
            continue
        guard = [d.call for d in route.dependant.dependencies if hasattr(d.call, "sos_permission")]
        if not guard:
            continue  # public health checks
        if str(rc.path).startswith(("/api/v1/platform/", "/api/v1/fleet/")):
            continue  # control plane: tests/platform/test_authz_matrix.py (operator roles)
        if str(rc.path).startswith("/api/v1/edge/"):
            continue  # Tally edge agent, device-signed (ADR-0032): tests/tally/test_api.py
        if str(rc.path).startswith(("/api/v1/public/", "/api/v1/webhooks/")):
            continue  # no member (ADR-0047): tests/public/, pinned by test_route_enumeration.py
        if getattr(guard[0], "sos_public_guard", "") == "sign_in_surface":
            continue  # no member (ADR-0080): tests/identity/, pinned by test_route_enumeration.py
        if getattr(guard[0], "sos_own_account", False):
            # A person's own account: no school and no role (staff or operator, real accounts):
            # tests/identity/test_auth_sessions.py, pinned by test_route_enumeration.py.
            continue
        for method in rc.methods or ():
            table[(method, str(rc.path))] = guard[0]
    return table


ROUTES = _route_table()
ROLES = tuple(system_roles())
# Routes guarded by session.authenticated whose service accepts ONLY a SchoolOS support
# principal (ADR-0023): 403 ``breakglass_only`` for every school role.
SUPPORT_ONLY = frozenset({("POST", "/api/v1/breakglass/support-session")})
STEP_UP_ROUTES = sorted(k for k, g in ROUTES.items() if g.sos_step_up)


# --- Tally connector (M6; ADR-0032 Proposed): school A flag on around each call -------------------


def _tally() -> ModuleType:
    """tests/tally/support.py (connector rows written as the test superuser, the flag)."""
    name = "sos_test_tally_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "tally" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _tally_party(w: Any, a: Engine) -> uuid.UUID:
    if "matrix_tally_party" not in w.a.ids:
        w.a.ids["matrix_tally_party"] = _tally().seed_party(
            a, w.a.tenant_id, w.person("owner").user_id, ledger="Synthetic Matrix Ledger"
        )
    value: uuid.UUID = w.a.ids["matrix_tally_party"]
    return value


def _tally_code(w: Any, r: str, a: Engine) -> Request:
    """A new code needs a free device slot: earlier matrix rows may have left agents active."""
    with a.begin() as c:
        c.execute(
            text(
                "UPDATE ops.tally_devices SET status = 'revoked', key_id = NULL, "
                "key_ciphertext = NULL, next_key_id = NULL, next_key_ciphertext = NULL, "
                "rotation_started_at = NULL, revoked_at = now() "
                "WHERE tenant_id = :t AND status = 'active'"
            ),
            {"t": w.a.tenant_id},
        )
    return "/api/v1/tally/enrolment-codes", {"device_name": "Matrix PC"}, {}


def _tally_revoke(w: Any, r: str, a: Engine) -> Request:
    device = _tally().seed_device(a, w.a.tenant_id, w.person("owner").user_id)
    return f"/api/v1/tally/devices/{device}/revoke", None, {"If-Match": 'W/"1"'}


def _tally_auto_update(w: Any, r: str, a: Engine) -> Request:
    """ADR-0079: switch automatic updates for one agent (owner, step-up)."""
    device = _tally().seed_device(a, w.a.tenant_id, w.person("owner").user_id)
    return (
        f"/api/v1/tally/devices/{device}/auto-update",
        {"auto_update": True},
        {"If-Match": 'W/"1"'},
    )


def _tally_link(w: Any, r: str, a: Engine) -> Request:
    student = SW.ensure_students(w)["s9a"]
    return (
        f"/api/v1/tally/parties/{_tally_party(w, a)}/links",
        {"student_id": str(student)},
        {},
    )


def _tally_unlink(w: Any, r: str, a: Engine) -> Request:
    party, student = _tally_party(w, a), SW.ensure_students(w)["s9a"]
    _tally().seed_link(a, w.a.tenant_id, party, student, w.person("owner").user_id)
    return f"/api/v1/tally/parties/{party}/links/{student}", None, {}


SPECS.update(
    {
        ("GET", "/api/v1/tally/status"): lambda w, r, a: ("/api/v1/tally/status", None, {}),
        ("GET", "/api/v1/tally/devices"): lambda w, r, a: ("/api/v1/tally/devices", None, {}),
        ("POST", "/api/v1/tally/enrolment-codes"): _tally_code,
        ("POST", "/api/v1/tally/devices/{device_id}/revoke"): _tally_revoke,
        ("PUT", "/api/v1/tally/devices/{device_id}/auto-update"): _tally_auto_update,
        ("GET", "/api/v1/tally/groups"): lambda w, r, a: ("/api/v1/tally/groups", None, {}),
        ("PUT", "/api/v1/tally/groups/selection"): lambda w, r, a: (
            "/api/v1/tally/groups/selection",
            {"company": "Synthetic Matrix Company", "group_ids": []},
            {},
        ),
        ("GET", "/api/v1/tally/parties"): lambda w, r, a: ("/api/v1/tally/parties", None, {}),
        ("POST", "/api/v1/tally/parties/search"): lambda w, r, a: (
            "/api/v1/tally/parties/search",
            {"query": "Synthetic"},
            {},
        ),
        ("GET", "/api/v1/tally/parties/{party_id}"): lambda w, r, a: (
            f"/api/v1/tally/parties/{_tally_party(w, a)}",
            None,
            {},
        ),
        ("POST", "/api/v1/tally/parties/{party_id}/links"): _tally_link,
        ("DELETE", "/api/v1/tally/parties/{party_id}/links/{student_id}"): _tally_unlink,
        ("GET", "/api/v1/tally/dues"): lambda w, r, a: ("/api/v1/tally/dues", None, {}),
    }
)


# --- FM-03 Tally voucher export (fees gate; the check also needs the connector flag) -------------

_VOUCHER_DAYS_BACK = 25  # a past day no other matrix row closes (day closes go 1, 2, 3... back)


def _voucher_period(w: Any, a: Engine) -> dict[str, Any]:
    """Once per world: a receipt of school A dated a past day that is then closed, and a saved
    mapping, so every allowed role downloads a file (``include_exported``: repeats too)."""
    if "tally_voucher_day" not in w.a.ids:
        import datetime as dt
        from unittest import mock

        from app.fees import _common
        from app.fees import service as fees

        f = _fees().F
        day = f.today() - dt.timedelta(days=_VOUCHER_DAYS_BACK)
        real = _common.now
        with mock.patch.object(
            _common, "now", lambda s: real(s) - dt.timedelta(days=_VOUCHER_DAYS_BACK)
        ):
            f.issue(w.a, f.account(w.a), "1.00", role="office_staff")
            f.call(w.a, "accountant", fees.close_day, day)
        with a.begin() as c:
            c.execute(
                text(
                    "INSERT INTO ops.tally_export_settings (id, tenant_id, party_mode, "
                    "receivable_ledger, mode_ledgers, updated_by) VALUES (:i, :t, 'student', "
                    "'Fee receivable', '{\"cash\": \"Cash\"}', :u) "
                    "ON CONFLICT (tenant_id) DO NOTHING"
                ),
                {"i": uuid.uuid4(), "t": w.a.tenant_id, "u": w.person("owner").user_id},
            )
        w.a.ids["tally_voucher_day"] = day
    day = w.a.ids["tally_voucher_day"]
    return {"period_from": str(day), "period_to": str(day), "include_exported": True}


def _voucher_settings_put(w: Any, r: str, a: Engine) -> Request:
    body = {
        "party_mode": "student",
        "receivable_ledger": "Fee receivable",
        "mode_ledgers": {"cash": "Cash"},
    }
    return "/api/v1/tally/vouchers/settings", body, {}


def _voucher_preview(w: Any, r: str, a: Engine) -> Request:
    q = _voucher_period(w, a)
    return (
        f"/api/v1/tally/vouchers/preview?period_from={q['period_from']}&period_to={q['period_to']}",
        None,
        {},
    )


SPECS.update(
    {
        ("GET", "/api/v1/tally/vouchers/settings"): lambda w, r, a: (
            "/api/v1/tally/vouchers/settings",
            None,
            {},
        ),
        ("PUT", "/api/v1/tally/vouchers/settings"): _voucher_settings_put,
        ("GET", "/api/v1/tally/vouchers/preview"): _voucher_preview,
        ("POST", "/api/v1/tally/vouchers/export"): lambda w, r, a: (
            "/api/v1/tally/vouchers/export",
            _voucher_period(w, a),
            {},
        ),
        ("GET", "/api/v1/tally/vouchers/exports"): lambda w, r, a: (
            "/api/v1/tally/vouchers/exports",
            None,
            {},
        ),
        ("GET", "/api/v1/tally/vouchers/check"): lambda w, r, a: (
            "/api/v1/tally/vouchers/check",
            None,
            {},
        ),
    }
)


# --- R2-1C WhatsApp messaging (ADR-0043): fake provider, school A connected as needed -------------


def _msg() -> ModuleType:
    """tests/messaging/support.py (connect with the fake provider, synthetic guardians)."""
    name = "sos_test_messaging_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "messaging" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _msg_unconnect(w: Any, a: Engine) -> None:
    """Retire school A's live account (setup only) so a connect call has a free slot."""
    with a.begin() as c:
        c.execute(
            text(
                "UPDATE msg.accounts SET status = 'disconnected', disconnected_at = now(), "
                "token_ciphertext = NULL, pin_ciphertext = NULL "
                "WHERE tenant_id = :t AND status <> 'disconnected'"
            ),
            {"t": w.a.tenant_id},
        )


def _msg_ids() -> tuple[str, str]:
    m = _msg()
    return "7" + m.digits(14), "8" + m.digits(14)


def _msg_signup(w: Any, r: str, a: Engine) -> Request:
    _msg_unconnect(w, a)
    waba, number = _msg_ids()
    body = {"code": "matrix-signup-code-" + r, "waba_id": waba, "phone_number_id": number}
    return "/api/v1/messaging/account/embedded-signup", body, {}


def _msg_manual(w: Any, r: str, a: Engine) -> Request:
    _msg_unconnect(w, a)
    waba, number = _msg_ids()
    body = {"token": "matrix-pilot-token-0000-" + r, "waba_id": waba, "phone_number_id": number}
    return "/api/v1/messaging/account/manual", body, {}


def _msg_resume(w: Any, r: str, a: Engine) -> Request:
    _msg().connect(w.a)
    with a.begin() as c:
        c.execute(
            text(
                "UPDATE msg.accounts SET status = 'paused', pause_reason = 'quality_flagged' "
                "WHERE tenant_id = :t AND status <> 'disconnected'"
            ),
            {"t": w.a.tenant_id},
        )
    return "/api/v1/messaging/account/resume", None, {}


def _msg_connected(path: str, body: dict[str, Any] | None = None) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        _msg().connect(w.a)
        return path, body, {}

    return build


def _msg_settings(w: Any, r: str, a: Engine) -> Request:
    with a.connect() as c:
        version = c.execute(
            text("SELECT version FROM msg.settings WHERE tenant_id = :t"), {"t": w.a.tenant_id}
        ).scalar_one_or_none()
    body = {
        "notices_enabled": False,
        "absence_alerts_enabled": False,
        "fee_reminders_enabled": False,
        "fee_receipts_enabled": False,
        "absence_alert_time": "11:00:00",
        "quiet_start": "21:00:00",
        "quiet_end": "07:00:00",
        "daily_cap": None,
        "office_phone": None,
    }
    return "/api/v1/messaging/settings", body, _if_match(int(version or 0))


def _msg_guardian(w: Any) -> uuid.UUID:
    value: uuid.UUID = SW.ensure_students(w)["g9a"]
    return value


def _msg_slips(w: Any, r: str, a: Engine) -> Request:
    _msg().connect(w.a)
    student = SW.ensure_students(w)["s9a"]
    return (
        "/api/v1/messaging/join-slips",
        {"student_ids": [str(student)], "categories": ["notices"]},
        {},
    )


def _msg_section_slips(w: Any, r: str, a: Engine) -> Request:
    _msg().connect(w.a)
    # The shared 9A guardian with a mobile number (g9a), so the case does not rely on earlier
    # tests having added one: run alone it otherwise answered 409 no_slips (FR-MSG-009).
    _msg_guardian(w)
    section = w.a.ids["section_9a"]
    return f"/api/v1/sections/{section}/join-slips?categories=notices", None, {}


SPECS.update(
    {
        ("GET", "/api/v1/messaging/account"): lambda w, r, a: (
            "/api/v1/messaging/account",
            None,
            {},
        ),
        ("POST", "/api/v1/messaging/account/embedded-signup"): _msg_signup,
        ("POST", "/api/v1/messaging/account/manual"): _msg_manual,
        ("POST", "/api/v1/messaging/account/resume"): _msg_resume,
        ("DELETE", "/api/v1/messaging/account"): _msg_connected("/api/v1/messaging/account"),
        ("GET", "/api/v1/messaging/templates"): lambda w, r, a: (
            "/api/v1/messaging/templates",
            None,
            {},
        ),
        ("POST", "/api/v1/messaging/templates/sync"): _msg_connected(
            "/api/v1/messaging/templates/sync"
        ),
        ("GET", "/api/v1/messaging/settings"): lambda w, r, a: (
            "/api/v1/messaging/settings",
            None,
            {},
        ),
        ("PUT", "/api/v1/messaging/settings"): _msg_settings,
        # FP-11 (FR-MSG-032): counts and rupees only; message.read school-wide.
        ("GET", "/api/v1/messaging/spend"): lambda w, r, a: (
            "/api/v1/messaging/spend",
            None,
            {},
        ),
        ("GET", "/api/v1/guardians/{guardian_id}/optins"): lambda w, r, a: (
            f"/api/v1/guardians/{_msg_guardian(w)}/optins",
            None,
            {},
        ),
        ("POST", "/api/v1/guardians/{guardian_id}/optins"): lambda w, r, a: (
            f"/api/v1/guardians/{_msg_guardian(w)}/optins",
            {
                "category": "notices",
                "status": "opted_in",
                "method": "in_person",
                "decided_on": "2026-10-01",
            },
            {},
        ),
        ("POST", "/api/v1/messaging/join-slips"): _msg_slips,
        ("GET", "/api/v1/sections/{section_id}/join-slips"): _msg_section_slips,
        ("GET", "/api/v1/sections/{section_id}/optins/summary"): lambda w, r, a: (
            f"/api/v1/sections/{w.a.ids['section_9a']}/optins/summary",
            None,
            {},
        ),
        # FP-09 (FR-MSG-071, FR-MSG-072): parents' quick replies; attendance.read, scope.
        ("GET", "/api/v1/sections/{section_id}/absence-replies"): lambda w, r, a: (
            _m5_section(w, f"/absence-replies?on_date={_m5_day()}"),
            None,
            {},
        ),
        ("GET", "/api/v1/students/{student_id}/absence-replies"): lambda w, r, a: (
            f"/api/v1/students/{_m5_s9a(w)}/absence-replies"
            f"?date_from={_m5_day()}&date_to={_m5_day()}",
            None,
            {},
        ),
        ("POST", "/api/v1/messages/search"): lambda w, r, a: (
            "/api/v1/messages/search",
            {"guardian_id": str(_msg_guardian(w))},
            {},
        ),
    }
)


# --- R2-3G WhatsApp sending (ADR-0043): an approved notice and a broadcast of school A ----------

_SENDS: dict[str, uuid.UUID] = {}


def _send_notice(w: Any) -> uuid.UUID:
    if "notice" not in _SENDS:
        _SENDS["notice"] = CI.complete_notice(w.a, approved=True)[0]
    return _SENDS["notice"]


def _send_broadcast(w: Any, a: Engine) -> uuid.UUID:
    if "broadcast" not in _SENDS:
        broadcast = uuid.uuid4()
        with a.begin() as c:
            c.execute(
                text(
                    "INSERT INTO msg.broadcasts (id, tenant_id, notice_id, section_ids, status, "
                    "requested_by, confirmed_by, confirmed_at, expires_at) VALUES (:b, :t, :n, "
                    "ARRAY[:s]::uuid[], 'sending', :u, :u, now(), now())"
                ),
                {
                    "b": broadcast,
                    "t": w.a.tenant_id,
                    "n": _send_notice(w),
                    "s": w.a.ids["section_9a"],
                    "u": w.a.people["owner"].user_id,
                },
            )
        _SENDS["broadcast"] = broadcast
    return _SENDS["broadcast"]


def _send_section(w: Any) -> list[str]:
    return [str(w.a.ids["section_9a"])]


SPECS.update(
    {
        ("POST", "/api/v1/notices/{notice_id}/broadcasts/preview"): lambda w, r, a: (
            f"/api/v1/notices/{_send_notice(w)}/broadcasts/preview",
            {"section_ids": _send_section(w)},
            {},
        ),
        # A preview token that is not the caller's: the guard passed, the service says 409.
        ("POST", "/api/v1/notices/{notice_id}/broadcasts"): lambda w, r, a: (
            f"/api/v1/notices/{_send_notice(w)}/broadcasts",
            {"preview_token": "bp_" + uuid.uuid4().hex, "section_ids": _send_section(w)},
            {"Idempotency-Key": str(uuid.uuid4())},
        ),
        ("GET", "/api/v1/notices/{notice_id}/broadcasts"): lambda w, r, a: (
            f"/api/v1/notices/{_send_notice(w)}/broadcasts",
            None,
            {},
        ),
        ("GET", "/api/v1/messaging/broadcasts"): lambda w, r, a: (
            "/api/v1/messaging/broadcasts",
            None,
            {},
        ),
        ("GET", "/api/v1/messaging/broadcasts/{broadcast_id}"): lambda w, r, a: (
            f"/api/v1/messaging/broadcasts/{_send_broadcast(w, a)}",
            None,
            {},
        ),
        ("GET", "/api/v1/messaging/automatic"): lambda w, r, a: (
            "/api/v1/messaging/automatic",
            None,
            {},
        ),
        # A message without a parent link: the guard passed, the service says 404.
        ("POST", "/api/v1/messages/{message_id}/revoke-link"): lambda w, r, a: (
            f"/api/v1/messages/{uuid.uuid4()}/revoke-link",
            None,
            {},
        ),
    }
)


# --- FP-01 reach follow-up and FP-02 urgent closures (FR-MSG-039..055; D85) ---------------------


def _closure_day() -> str:
    return (dt.datetime.now(dt.UTC) + dt.timedelta(days=1)).date().isoformat()


SPECS.update(
    {
        ("GET", "/api/v1/messaging/coverage"): lambda w, r, a: (
            "/api/v1/messaging/coverage",
            None,
            {},
        ),
        ("GET", "/api/v1/sections/{section_id}/optins/not-reached"): lambda w, r, a: (
            f"/api/v1/sections/{w.a.ids['section_9a']}/optins/not-reached",
            None,
            {},
        ),
        ("GET", "/api/v1/messaging/broadcasts/{broadcast_id}/follow-up"): lambda w, r, a: (
            f"/api/v1/messaging/broadcasts/{_send_broadcast(w, a)}/follow-up",
            None,
            {},
        ),
        ("POST", "/api/v1/messaging/closures/preview"): lambda w, r, a: (
            "/api/v1/messaging/closures/preview",
            {"whole_school": True, "closed_from": _closure_day(), "reason": "weather"},
            {},
        ),
        # A digest that is not the preview's: the guard passed, the service says 409.
        ("POST", "/api/v1/messaging/closures"): lambda w, r, a: (
            "/api/v1/messaging/closures",
            {
                "whole_school": True,
                "closed_from": _closure_day(),
                "reason": "weather",
                "preview_token": "cl_" + "0" * 40,
            },
            {"Idempotency-Key": str(uuid.uuid4())},
        ),
        ("GET", "/api/v1/messaging/closures"): lambda w, r, a: (
            "/api/v1/messaging/closures",
            None,
            {},
        ),
        # FP-02 follow-up (FR-MSG-059..063): a closure of school A that started today.
        ("POST", "/api/v1/messaging/closures/{closure_id}/reopening/preview"): lambda w, r, a: (
            f"/api/v1/messaging/closures/{_closure_row(w, a)}/reopening/preview",
            {"reopens_on": _closure_day()},
            {},
        ),
        # A digest that is not the preview's: the guard passed, the service says 409.
        ("POST", "/api/v1/messaging/closures/{closure_id}/reopening"): lambda w, r, a: (
            f"/api/v1/messaging/closures/{_closure_row(w, a)}/reopening",
            {"reopens_on": _closure_day(), "preview_token": "ro_" + "0" * 40},
            {"Idempotency-Key": str(uuid.uuid4())},
        ),
    }
)


def _closure_row(w: Any, a: Engine) -> uuid.UUID:
    """A synthetic closure of school A (today only), inserted once (FP-02 follow-up)."""
    if "closure" not in _SENDS:
        closure = uuid.uuid4()
        with a.begin() as c:
            c.execute(
                text(
                    "INSERT INTO msg.closures (id, tenant_id, whole_school, closed_from, "
                    "closed_to, reason_code, sent_by) VALUES (:i, :t, true, :d, :d, 'weather', :u)"
                ),
                {
                    "i": closure,
                    "t": w.a.tenant_id,
                    "d": dt.datetime.now(dt.UTC).date(),
                    "u": w.a.people["owner"].user_id,
                },
            )
        _SENDS["closure"] = closure
    return _SENDS["closure"]


# --- R2-3J: manual fee reminders, a receipt on WhatsApp, notice withdrawal ---------------------


# Guard passed; the service refuses: manual fee reminders also need finance.read (FR-MSG-025).
# FP-06 (FR-MSG-076..085): change-of-number slips, decisions and the numbers to check.
def _contact_slip(w: Any, r: str, a: Engine) -> Request:
    _msg().connect(w.a)
    _msg().contact_changes_on(w.a)
    guardian = SW.ensure_students(w)["g9a"]
    return f"/api/v1/guardians/{guardian}/contact-change-slip?categories=notices", None, {}


def _contact_decision(verb: str) -> Builder:
    def build(w: Any, r: str, a: Engine) -> Request:
        change_id, version = _msg().pending_contact_change(w.a)
        body = {"reason": "other"} if verb == "reject" else None
        return (
            f"/api/v1/messaging/contact-changes/{change_id}:{verb}",
            body,
            _if_match(version),
        )

    return build


SPECS.update(
    {
        ("GET", "/api/v1/guardians/{guardian_id}/contact-change-slip"): _contact_slip,
        ("GET", "/api/v1/messaging/contact-changes"): lambda w, r, a: (
            "/api/v1/messaging/contact-changes",
            None,
            {},
        ),
        ("POST", "/api/v1/messaging/contact-changes/{change_id}:approve"): _contact_decision(
            "approve"
        ),
        ("POST", "/api/v1/messaging/contact-changes/{change_id}:reject"): _contact_decision(
            "reject"
        ),
        ("GET", "/api/v1/messaging/numbers-to-check"): lambda w, r, a: (
            "/api/v1/messaging/numbers-to-check",
            None,
            {},
        ),
    }
)
# Approving also changes the guardian record: the students service checks
# student.update_nonidentity for every linked student (FR-MSG-082).
CONTACT_APPROVE = ("POST", "/api/v1/messaging/contact-changes/{change_id}:approve")

REMINDER_ROUTES = frozenset(
    {
        ("POST", "/api/v1/fees/reminders/preview"),
        ("POST", "/api/v1/fees/reminders"),
        # FR-FEE-152..157 (D89): the reminder wave before an exam.
        ("POST", "/api/v1/fees/before-exams/reminders/preview"),
        ("POST", "/api/v1/fees/before-exams/reminders"),
    }
)


def _withdraw_notice(w: Any, r: str, a: Engine) -> tuple[str, Any, dict[str, str]]:
    notice_id, version = CI.complete_notice(w.a, approved=True)
    return (
        f"/api/v1/notices/{notice_id}/withdraw",
        {"reason": "The date in this notice was wrong"},
        {"If-Match": f'"{version}"'},
    )


SPECS.update(
    {
        ("POST", "/api/v1/fees/reminders/preview"): lambda w, r, a: (
            "/api/v1/fees/reminders/preview",
            {"all_matching": True},
            {},
        ),
        # A digest that is not the preview's: the guard passed, the service says 409.
        ("POST", "/api/v1/fees/reminders"): lambda w, r, a: (
            "/api/v1/fees/reminders",
            {"all_matching": True, "preview_token": "fr_" + "0" * 40},
            {"Idempotency-Key": str(uuid.uuid4())},
        ),
        ("GET", "/api/v1/fees/receipts/{receipt_id}/whatsapp"): lambda w, r, a: (
            f"/api/v1/fees/receipts/{_fees()._shared_receipt(w, a)}/whatsapp",
            None,
            {},
        ),
        # No guardian opted in (or WhatsApp not connected): the guard passed, the service says 409.
        ("POST", "/api/v1/fees/receipts/{receipt_id}/whatsapp"): lambda w, r, a: (
            f"/api/v1/fees/receipts/{_fees()._shared_receipt(w, a)}/whatsapp",
            None,
            {"Idempotency-Key": str(uuid.uuid4())},
        ),
        ("POST", "/api/v1/notices/{notice_id}/withdraw"): _withdraw_notice,
    }
)


# --- R2-1B fees (ADR-0042): fees on for school A around each call -------------------------------


def _fees() -> ModuleType:
    """tests/fees/security_support.py (fee requests built through the real services)."""
    name = "sos_test_fees_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_fees().matrix_specs())


def _upi() -> ModuleType:
    """tests/fees/upi_security_support.py (R2-2E UPI and bank statement requests)."""
    name = "sos_test_fees_upi_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "upi_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_upi().matrix_specs())


def _tax() -> ModuleType:
    """tests/fees/tax_security_support.py (FM-06 tuition fee certificates of school A)."""
    name = "sos_test_fees_tax_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "tax_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_tax().matrix_specs())


def _fee_reports() -> ModuleType:
    """tests/fees/reports_security_support.py (FM-04 accountant and management reports)."""
    name = "sos_test_fees_reports_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "reports_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_fee_reports().matrix_specs())


def _addons() -> ModuleType:
    """tests/fees/addon_security_support.py (FM-02 add-on fees)."""
    name = "sos_test_fees_addon_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "addon_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_addons().matrix_specs())


def _family() -> ModuleType:
    """tests/fees/family_security_support.py (FM-07 family counter, FM-10 fee structure)."""
    name = "sos_test_fees_family_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "family_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_family().matrix_specs())


def _exam_dues() -> ModuleType:
    """tests/fees/exam_dues_security_support.py (FR-FEE-143..157, D89: dues before exams)."""
    name = "sos_test_fees_exam_dues_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "exam_dues_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_exam_dues().matrix_specs())


def _autopay() -> ModuleType:
    """tests/fees/autopay_security_support.py (ADR-0064 UPI Autopay routes)."""
    name = "sos_test_fees_autopay_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "autopay_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_autopay().matrix_specs())


def _financing() -> ModuleType:
    """tests/fees/financing_security_support.py (ADR-0063 fee financing settlements)."""
    name = "sos_test_fees_financing_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "financing_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_financing().matrix_specs())


def _sponsors() -> ModuleType:
    """tests/fees/sponsors_security_support.py (FM-11 sponsor and scheme payers)."""
    name = "sos_test_fees_sponsors_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "sponsors_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_sponsors().matrix_specs())


def _siblings() -> ModuleType:
    """tests/fees/siblings_security_support.py (FR-FEE-226..245 sibling concessions)."""
    name = "sos_test_fees_siblings_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "siblings_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_siblings().matrix_specs())


def _followups() -> ModuleType:
    """tests/fees/followups_security_support.py (FM-09 fee follow-up log, ADR-0073)."""
    name = "sos_test_fees_followups_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "fees" / "followups_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_followups().matrix_specs())


def _disclosure() -> ModuleType:
    """tests/disclosure/security_support.py (R3-1C: CBSE on per call, snapshots of a school)."""
    name = "sos_test_disclosure_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "disclosure" / "security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _privacy() -> ModuleType:
    """tests/privacy/security_support.py (R3-1A privacy requests, notices, reports)."""
    name = "sos_test_privacy_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "privacy" / "security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# --- R3-1C CBSE disclosure (ADR-0051): school A is CBSE while the request is sent -------------

_DISCLOSURE: dict[str, uuid.UUID] = {}


def _disclosure_snapshot(w: Any, a: Engine, which: str) -> uuid.UUID:
    """``live``: the newest snapshot of school A; ``old``: an older one (not withdrawable)."""
    if not _DISCLOSURE:
        owner = w.a.people["owner"].user_id
        _DISCLOSURE["old"] = _disclosure().insert_snapshot(a, w.a.tenant_id, owner, days_ago=2)
        _DISCLOSURE["live"] = _disclosure().insert_snapshot(a, w.a.tenant_id, owner)
    return _DISCLOSURE[which]


SPECS.update(
    {
        ("GET", "/api/v1/disclosure/format"): lambda w, r, a: (
            "/api/v1/disclosure/format",
            None,
            {},
        ),
        ("GET", "/api/v1/disclosure/draft"): lambda w, r, a: ("/api/v1/disclosure/draft", None, {}),
        ("PUT", "/api/v1/disclosure/draft"): lambda w, r, a: (
            "/api/v1/disclosure/draft",
            {"inputs": {}, "documents": {}},
            _if_match(_disclosure().draft_version(a, w.a.tenant_id)),
        ),
        ("POST", "/api/v1/disclosure/publish"): lambda w, r, a: (
            "/api/v1/disclosure/publish",
            {"confirm_no_student_data": True},
            {"Idempotency-Key": str(uuid.uuid4())},
        ),
        ("GET", "/api/v1/disclosure/snapshots"): lambda w, r, a: (
            "/api/v1/disclosure/snapshots",
            None,
            {},
        ),
        ("GET", "/api/v1/disclosure/snapshots/{snapshot_id}"): lambda w, r, a: (
            f"/api/v1/disclosure/snapshots/{_disclosure_snapshot(w, a, 'live')}",
            None,
            {},
        ),
        ("POST", "/api/v1/disclosure/snapshots/{snapshot_id}/withdraw"): lambda w, r, a: (
            f"/api/v1/disclosure/snapshots/{_disclosure_snapshot(w, a, 'old')}/withdraw",
            {"reason": "Synthetic withdrawal reason"},
            {},
        ),
        ("GET", "/api/v1/disclosure/snapshots/{snapshot_id}/download-url"): lambda w, r, a: (
            f"/api/v1/disclosure/snapshots/{_disclosure_snapshot(w, a, 'live')}"
            "/download-url?format=pdf",
            None,
            {},
        ),
        ("GET", "/api/v1/disclosure/link"): lambda w, r, a: ("/api/v1/disclosure/link", None, {}),
        ("POST", "/api/v1/disclosure/link/rotate"): lambda w, r, a: (
            "/api/v1/disclosure/link/rotate",
            None,
            {},
        ),
    }
)
SPECS.update(_privacy().matrix_specs())


def _consents() -> ModuleType:
    """tests/privacy/r3b_security_support.py (R3-1B consents and breaches of school A)."""
    name = "sos_test_r3b_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "privacy" / "r3b_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_consents().matrix_specs())


def _udise() -> ModuleType:
    """tests/dq/udise_security_support.py (FO-02 UDISE+ correction requests)."""
    name = "sos_test_dq_udise_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "dq" / "udise_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_udise().matrix_specs())


def _fix_letters() -> ModuleType:
    """tests/dq/fix_letter_security_support.py (FA-08 fix-owner letters)."""
    name = "sos_test_dq_fix_letter_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "dq" / "fix_letter_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_fix_letters().matrix_specs())


def _gaps() -> ModuleType:
    """tests/knowledge/gaps_security_support.py (FA-06 knowledge gaps)."""
    name = "sos_test_knowledge_gaps_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "knowledge" / "gaps_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_gaps().matrix_specs())
SPECS.update(_subjects().matrix_specs())  # FT-02 (ADR-0060)


def _report_cards() -> ModuleType:
    """tests/academics/report_cards_security_support.py (FT-03 schemes, FT-04 report cards)."""
    name = "sos_test_report_cards_security_support"
    if name not in sys.modules:
        path = (
            Path(__file__).resolve().parents[1] / "academics" / "report_cards_security_support.py"
        )
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_report_cards().matrix_specs(_m5_s9a))  # FT-03 / FT-04 (D89)


def _report_card_links() -> ModuleType:
    """tests/public/report_card_link_security_support.py (FR-PUB-017..030 report card links)."""
    name = "sos_test_report_card_link_security_support"
    if name not in sys.modules:
        path = (
            Path(__file__).resolve().parents[1] / "public" / "report_card_link_security_support.py"
        )
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _ptm() -> ModuleType:
    """tests/ptm/ptm_security_support.py (wave F7 parent-teacher meetings)."""
    name = "sos_test_ptm_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "ptm" / "ptm_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _hpc() -> ModuleType:
    """tests/hpc/support.py (ADR-0066 holistic progress cards)."""
    name = "sos_test_hpc_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "hpc" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_report_card_links().matrix_specs(_m5_s9a))  # FR-PUB-017..030
SPECS.update(_hpc().matrix_specs(_m5_s9a))  # ADR-0066 (D90)
SPECS.update(_ptm().matrix_specs(_m5_s9a))  # Wave F7 (FR-PTM-001, FR-PTM-020)


def _exams() -> ModuleType:
    """tests/academics/exam_security_support.py (wave F10 exam schedule and seating)."""
    name = "sos_test_exam_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "academics" / "exam_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_exams().matrix_specs())  # Wave F10 (ADR-0074, FR-EXM-001)


def _staff() -> ModuleType:
    """tests/staff/support.py (ADR-0067 staff register)."""
    name = "sos_test_staff_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "staff" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_staff().matrix_specs())  # ADR-0067 (FR-STF-002)


def _senior() -> ModuleType:
    """tests/students/senior_security_support.py (ADR-0071 CBSE Classes XI and XII)."""
    name = "sos_test_senior_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "students" / "senior_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_senior().matrix_specs())  # ADR-0071 (FR-SNR-040)


def _udise_match(w: Any, r: str, a: Engine) -> Request:
    """FO-04 (FR-UDI-014): skip the unmatched row of a fresh UDISE+ list of school A."""
    data = IM.xlsx_bytes(
        [
            ["Name of Student", "Date of Birth", "Class", "Section"],
            ["Synthetica Nobody", "02/02/2012", "IX", "A"],
        ]
    )
    batch_id = IM.start(a, w.a, data, source="udise_plus")
    return (
        f"/api/v1/imports/{batch_id}/rows/2/match",
        {"decision": "skip"},
        _if_match(IM.batch(a, batch_id)["version"]),
    )


SPECS[("PUT", "/api/v1/imports/{import_id}/rows/{row_no}/match")] = _udise_match


# FA-05 weekly management brief (FR-BRF-002): one stored week of school A (counts only).
_BRIEF: dict[str, uuid.UUID] = {}


def _brief_week(w: Any, a: Engine) -> uuid.UUID:
    if not _BRIEF:
        brief_id = uuid.uuid4()
        counts = (
            '{"v": 1, "as_of": "2026-10-19", "readiness": [], "findings": {"blockers": 0, '
            '"warnings": 0, "students_with_blockers": 0}, "changes_waiting": 0, '
            '"certificates_issued": 0, "deadlines": [], "fees": null, "ask": null}'
        )
        with a.begin() as c:
            c.execute(
                text(
                    "INSERT INTO ops.weekly_briefs (id, tenant_id, week_start, counts) "
                    "VALUES (:i, :t, '2026-10-12', CAST(:c AS jsonb))"
                ),
                {"i": brief_id, "t": w.a.tenant_id, "c": counts},
            )
        _BRIEF["week"] = brief_id
    return _BRIEF["week"]


SPECS.update(
    {
        # FR-FIT-124: the Today card (D114).
        ("GET", "/api/v1/brief/today"): lambda w, r, a: ("/api/v1/brief/today", None, {}),
        ("GET", "/api/v1/brief/weekly"): lambda w, r, a: ("/api/v1/brief/weekly", None, {}),
        ("GET", "/api/v1/brief/weekly/history"): lambda w, r, a: (
            "/api/v1/brief/weekly/history",
            None,
            {},
        ),
        ("GET", "/api/v1/brief/weekly/{brief_id}"): lambda w, r, a: (
            f"/api/v1/brief/weekly/{_brief_week(w, a)}",
            None,
            {},
        ),
        ("GET", "/api/v1/brief/preferences"): lambda w, r, a: (
            "/api/v1/brief/preferences",
            None,
            {},
        ),
        ("PUT", "/api/v1/brief/preferences"): lambda w, r, a: (
            "/api/v1/brief/preferences",
            {"in_app": True, "email": False},
            {},
        ),
        # FA-11 school side: the go-live checklist (FR-ONB-018; counts only, stateless).
        ("GET", "/api/v1/go-live"): lambda w, r, a: ("/api/v1/go-live", None, {}),
    }
)


def _compliance() -> ModuleType:
    """tests/compliance/support.py (FC-01 compliance certificates of school A)."""
    name = "sos_test_compliance_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "compliance" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_compliance().matrix_specs())


def _export_packs() -> ModuleType:
    """tests/exports/pack_security_support.py (FO-06 enrolment statistics, FO-11 scheme packs)."""
    name = "sos_test_exports_pack_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "exports" / "pack_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_export_packs().matrix_specs())


def _safety() -> ModuleType:
    """tests/compliance/safety_support.py (FC-09 checks, FC-10 policies of school A)."""
    name = "sos_test_compliance_safety_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "compliance" / "safety_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_safety().matrix_specs())


def _wellbeing() -> ModuleType:
    """tests/compliance/wellbeing_support.py (FR-WEL: wellbeing guidelines and referrals of A)."""
    name = "sos_test_compliance_wellbeing_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "compliance" / "wellbeing_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_wellbeing().matrix_specs())


def _committees() -> ModuleType:
    """tests/compliance/committees_support.py (FC-05, ADR-0068: committees of school A)."""
    name = "sos_test_compliance_committees_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "compliance" / "committees_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_committees().matrix_specs())


def _eligibility() -> ModuleType:
    """tests/academics/eligibility_security_support.py (FT-07 board attendance eligibility)."""
    name = "sos_test_eligibility_security_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "academics" / "eligibility_security_support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_eligibility().matrix_specs())


def _letters() -> ModuleType:
    """tests/academics/attendance_letters_security_support.py (FT-07 parent letters)."""
    name = "sos_test_attendance_letters_security_support"
    if name not in sys.modules:
        path = (
            Path(__file__).resolve().parents[1]
            / "academics"
            / "attendance_letters_security_support.py"
        )
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_letters().matrix_specs())


def _admissions() -> ModuleType:
    """tests/admissions/support.py (ADR-0061 admission enquiries of school A)."""
    name = "sos_test_admissions_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "admissions" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SPECS.update(_admissions().matrix_specs())


def _success(method: str, path: str) -> int:  # noqa: PLR0911, PLR0912 - one answer per route family
    creates = {
        "/api/v1/users",
        "/api/v1/academic-years",
        "/api/v1/classes",
        "/api/v1/sections",
        "/api/v1/sections/several",
        "/api/v1/support/tickets",
        "/api/v1/students",
        "/api/v1/students/{student_id}/values",
        "/api/v1/students/{student_id}/details",
        "/api/v1/students/{student_id}/guardians",
        "/api/v1/students/{student_id}/enrollments",
        "/api/v1/documents/uploads",
        "/api/v1/import-templates",
        "/api/v1/change-requests",
        "/api/v1/academic-years/{year_id}/promotions:commit",
        "/api/v1/knowledge/verified-answers",
        "/api/v1/knowledge/memories",
        "/api/v1/students/{student_id}/certificates",
        "/api/v1/tc-requests",  # FO-09
        "/api/v1/certificates/{certificate_id}/duplicates",
        "/api/v1/certificates/{certificate_id}/verification",
        "/api/v1/tasks",
        "/api/v1/circular-suggestions/{suggestion_id}/confirm",
        "/api/v1/exams",
        "/api/v1/academic-years/{year_id}/calendar/entries",
        "/api/v1/students/{student_id}/flags",
        "/api/v1/insights/flags/{flag_id}/actions",
        "/api/v1/students/{student_id}/behaviour-notes",
        "/api/v1/tally/enrolment-codes",
        "/api/v1/tally/parties/{party_id}/links",
        "/api/v1/students/{student_id}/apaar-consent",
        # R2-1C WhatsApp (ADR-0043)
        "/api/v1/messaging/account/embedded-signup",
        "/api/v1/messaging/account/manual",
        "/api/v1/guardians/{guardian_id}/optins",
        # R3-1D portal calendar (FR-RDY-005): the school's own event
        "/api/v1/dq/calendar",
        # FO-01 (FR-UDI-025): a follow-up step
        "/api/v1/dq/readiness/{profile_key}/follow-ups",
    }
    accepted = {
        "/api/v1/documents",
        "/api/v1/documents/{document_id}/versions",
        "/api/v1/documents/{document_id}/sheet/versions",
        "/api/v1/imports",
        "/api/v1/imports/{import_id}/validate",
        "/api/v1/imports/{import_id}/commit",
        "/api/v1/dq/runs",
        "/api/v1/dq/readiness/{profile_key}/runs",
        "/api/v1/extraction-batches",
        "/api/v1/exports",
        "/api/v1/exports/student-list",
        "/api/v1/exports/readiness-slips",
        "/api/v1/exports/apaar-consent-forms",
        "/api/v1/admin/tenant-export",
        "/api/v1/circulars/{document_id}/read",
        # FR-NOTICE-003: a notice is accepted at once and drafted in the background.
        "/api/v1/notices",
        "/api/v1/notices/{notice_id}/draft",
        "/api/v1/notices/{notice_id}/render",
        # R-19: a chain check is queued; the result is read with GET /audit/verify.
        "/api/v1/audit/verify",
        # R2-1C: template provisioning and sync run in the worker.
        "/api/v1/messaging/templates/sync",
    }
    if method == "POST" and path in accepted | _privacy().MATRIX_ACCEPTED | (
        _consents().MATRIX_ACCEPTED
        | _compliance().MATRIX_ACCEPTED
        | _export_packs().MATRIX_ACCEPTED
    ):
        return 202
    if (method, path) in _udise().MATRIX_STATUS:
        return int(_udise().MATRIX_STATUS[(method, path)])  # FO-02: guard passed (no difference)
    if (method, path) in _fix_letters().MATRIX_STATUS:
        return int(_fix_letters().MATRIX_STATUS[(method, path)])  # FA-08: no board difference
    if (method, path) in _gaps().MATRIX_STATUS:
        return int(_gaps().MATRIX_STATUS[(method, path)])  # FA-06: guard passed, no such gap
    if (method, path) in _subjects().MATRIX_STATUS:
        return int(_subjects().MATRIX_STATUS[(method, path)])  # FT-02: nothing to map
    if (method, path) in _report_cards().MATRIX_STATUS:
        return int(_report_cards().MATRIX_STATUS[(method, path)])  # FT-04: guard passed
    if (method, path) in _report_card_links().MATRIX_STATUS:
        return int(_report_card_links().MATRIX_STATUS[(method, path)])  # FR-PUB-025: links off
    if (method, path) in _hpc().MATRIX_STATUS:
        return int(_hpc().MATRIX_STATUS[(method, path)])  # ADR-0066: guard passed
    if (method, path) in _exams().MATRIX_STATUS:
        return int(_exams().MATRIX_STATUS[(method, path)])  # F10: guard passed
    if (method, path) in _ptm().MATRIX_STATUS:
        return int(_ptm().MATRIX_STATUS[(method, path)])  # F7: guard passed
    if (method, path) in _eligibility().MATRIX_STATUS:
        return int(_eligibility().MATRIX_STATUS[(method, path)])  # FT-07: no board class in A
    if (method, path) in _letters().MATRIX_STATUS:
        return int(_letters().MATRIX_STATUS[(method, path)])  # FT-07 letters: guard passed
    if (method, path) in _staff().MATRIX_STATUS:
        return int(_staff().MATRIX_STATUS[(method, path)])  # ADR-0067: creates
    if (method, path) in _senior().MATRIX_STATUS:
        return int(_senior().MATRIX_STATUS[(method, path)])  # ADR-0071: a stream is created
    if method == "POST" and path in _fix_letters().MATRIX_CREATES:
        return 201
    if (method, path) in _disclosure().MATRIX_STATUS:
        return int(_disclosure().MATRIX_STATUS[(method, path)])
    if (method, path) in _compliance().MATRIX_STATUS:
        return int(_compliance().MATRIX_STATUS[(method, path)])  # FR-COMP-073: still queued
    if (method, path) in _admissions().MATRIX_STATUS:
        return int(_admissions().MATRIX_STATUS[(method, path)])  # ADR-0061: guard passed
    if (method, path) in _consents().MATRIX_STATUS:
        return int(_consents().MATRIX_STATUS[(method, path)])
    if method == "POST" and path in (
        _privacy().MATRIX_CREATES
        | _consents().MATRIX_CREATES
        | _compliance().MATRIX_CREATES
        | _export_packs().MATRIX_CREATES
        | _safety().MATRIX_CREATES
        | _subjects().MATRIX_CREATES
        | _wellbeing().MATRIX_CREATES
        | _committees().MATRIX_CREATES
        | _admissions().MATRIX_CREATES
    ):
        return 201
    if (method, path) in _privacy().MATRIX_STATUS:
        return int(_privacy().MATRIX_STATUS[(method, path)])
    if method == "POST" and path in (
        _fees().MATRIX_CREATES
        | _upi().MATRIX_CREATES
        | _tax().MATRIX_CREATES
        | _addons().MATRIX_CREATES
        | _family().MATRIX_CREATES
        | _financing().MATRIX_CREATES
        | _sponsors().MATRIX_CREATES
        | _siblings().MATRIX_CREATES
        | _followups().MATRIX_CREATES
    ):
        return 201
    if (method, path) in _fees().ONLINE_REFUSED:
        return 409  # guard passed; no Razorpay partner application in tests (R2-2D)
    if (method, path) in _autopay().MATRIX_STATUS:
        return int(_autopay().MATRIX_STATUS[(method, path)])  # ADR-0064: Autopay off
    if (method, path) == ("POST", "/api/v1/notices/{notice_id}/broadcasts"):
        return 409  # guard passed; the preview token is not the caller's (R2-3G)
    if (method, path) == ("POST", "/api/v1/messages/{message_id}/revoke-link"):
        return 404  # guard passed; no such message with a link (R2-3G)
    if (method, path) in (
        ("POST", "/api/v1/fees/reminders"),
        ("POST", "/api/v1/fees/receipts/{receipt_id}/whatsapp"),
        ("POST", "/api/v1/fees/before-exams/reminders"),  # FR-FEE-155: not the preview's digest
    ):
        return 409  # guard passed; a stale digest / nobody to send to (R2-3J)
    if (method, path) in (
        ("POST", "/api/v1/messaging/closures"),
        ("POST", "/api/v1/messaging/closures/{closure_id}/reopening"),
    ):
        return 409  # guard passed; the digest is not the preview's (FP-02)
    if (method, path) == ("POST", "/api/v1/users/{user_id}/invitation-email"):
        return 409  # guard passed; the service refuses (email off in tests)
    if (method, path) == ("POST", "/api/v1/completeness/reminders"):
        return 409  # guard passed; reminders are off by default (FT-14, D86)
    if method == "POST" and path.startswith("/api/v1/me/invitations/"):
        return 404  # guard passed; not the caller's own open invitation (DL-09)
    if method == "DELETE" and path in (
        "/api/v1/knowledge/conversations/{conversation_id}",
        "/api/v1/knowledge/memories",
        "/api/v1/knowledge/memories/{memory_id}",
        "/api/v1/documents/{document_id}",
        "/api/v1/students/{student_id}/guardians/{guardian_id}",
        "/api/v1/tally/parties/{party_id}/links/{student_id}",
        "/api/v1/messaging/account",
        "/api/v1/dq/calendar/{event_key}",
        "/api/v1/academic-years/{year_id}/calendar/entries/{entry_id}",
        "/api/v1/dq/udise-todo/{item_key}",
    ):
        return 204
    return 201 if method == "POST" and path in creates else 200


def _call(api: Any, w: Any, admin: Engine, role: str, key: tuple[str, str], **kw: Any) -> Any:
    if _fees().is_fee_path(key[1]):
        # R2-1B: fees are on for school A only while the request is built and sent.
        with _fees().on(admin, w.a.tenant_id, key[1]):
            path, body, headers = SPECS[key](w, role, admin)
            if key[1].startswith("/api/v1/tally/"):
                # FM-03: the voucher routes follow the fees gate; the check also needs the
                # connector flag.
                with _tally().flag_on(admin, w.a.tenant_id):
                    return api.call(w.person(role), key[0], path, json=body, headers=headers, **kw)
            return api.call(w.person(role), key[0], path, json=body, headers=headers, **kw)
    # ADR-0061: the admissions desk, ADR-0066: holistic progress cards, ADR-0067: the staff
    # register; each is on for school A only while the request is built and sent.
    switch = (
        _admissions()
        if _admissions().is_admissions_path(key[1])
        else _hpc()
        if _hpc().is_hpc_path(key[1])
        else _staff()
        if _staff().is_staff_path(key[1])
        else None
    )
    if switch is not None:
        with switch.switched_on(admin, w.a.tenant_id):
            path, body, headers = SPECS[key](w, role, admin)
            return api.call(w.person(role), key[0], path, json=body, headers=headers, **kw)
    if _disclosure().is_disclosure_path(key[1]):
        # R3-1C: the disclosure is offered to CBSE schools only (FR-DISC-001).
        with _disclosure().cbse_on(admin, w.a.tenant_id):
            path, body, headers = SPECS[key](w, role, admin)
            return api.call(w.person(role), key[0], path, json=body, headers=headers, **kw)
    path, body, headers = SPECS[key](w, role, admin)
    if key[1].startswith("/api/v1/tally/"):
        # The Tally connector is behind a per-school flag (default off, ADR-0032): on for the call.
        with _tally().flag_on(admin, w.a.tenant_id):
            return api.call(w.person(role), key[0], path, json=body, headers=headers, **kw)
    return api.call(w.person(role), key[0], path, json=body, headers=headers, **kw)


def test_SEC_003_matrix_covers_every_protected_route() -> None:
    assert set(SPECS) == set(ROUTES)


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("key", sorted(SPECS), ids=lambda k: f"{k[0]} {k[1]}")
def test_SEC_003_role_route_matrix(
    world: Any, api: Any, admin_engine: Engine, role: str, key: tuple[str, str]
) -> None:
    guard = ROUTES[key]
    # require_any() guards (change-request reads) pass with any of their permissions.
    permissions = (guard.sos_permission, *getattr(guard, "sos_any_of", ()))
    held = system_roles()[role].permission_keys
    granted = AUTHENTICATED in permissions or any(p in held for p in permissions)
    res = _call(api, world, admin_engine, role, key)
    expected = _success(*key) if granted and key not in SUPPORT_ONLY else 403
    # Guard passed; the service refuses: confirming a register row as a *new* student also needs
    # student.create (audit A-06). The exact code proves the route guard itself let the role in.
    needs_create = (
        key == ("POST", "/api/v1/extraction-items/{item_id}/confirm")
        and granted
        and "student.create" not in held
    )
    if needs_create:
        expected = 403
    whatsapp = _privacy().WHATSAPP_ALSO_NEEDS.get(key)
    if whatsapp is not None and granted and not all(p in held for p in whatsapp):
        expected = 403  # FP-13: the service also needs notice.draft/approve and message.send
    also = _consents().ALSO_NEEDS.get(key)
    if also is not None and granted and also not in held:
        expected = 403  # R3-1B: recording a withdrawal also needs consent.record (FR-DPDP-026)
    marks_also = BOARD_MARKS_ALSO_NEEDS.get(key)
    if marks_also is not None and granted and marks_also not in held:
        expected = 403  # FT-10: the check sheet also needs marks.read (FR-EXP-038)
    if key == CONTACT_APPROVE and granted and "student.update_nonidentity" not in held:
        expected = 403  # FP-06: approving needs the guardian edit permission (FR-MSG-082)
    if key in REMINDER_ROUTES and granted and "finance.read" not in held:
        expected = 403  # R2-3J: the fees service checks finance.read (FR-MSG-025)
    grant = system_roles()[role].grant(guard.sos_permission)
    if getattr(guard, "sos_scope", None) == "school" and grant is not None and grant.scoped:
        expected = 403  # scope="school": a section-scoped grant is refused (07 §6.2 "S")
    if (
        key == ("POST", "/api/v1/tasks/{task_id}/portal-event")
        and granted
        and "task.manage" not in held
    ):
        expected = 403  # R3-1D: the circulars service also checks task.manage (FR-RDY-010)
    assert res.status_code == expected, f"{role} {key}: {res.status_code} {res.text}"
    if needs_create:
        assert res.json()["code"] == "student_create_required"
    if key in SUPPORT_ONLY:
        assert res.json()["code"] == "breakglass_only"


@pytest.mark.parametrize("key", STEP_UP_ROUTES, ids=lambda k: f"{k[0]} {k[1]}")
def test_SEC_005_step_up_routes_need_recent_mfa(
    world: Any, api: Any, admin_engine: Engine, key: tuple[str, str]
) -> None:
    guard = ROUTES[key]
    # require_any(..., step_up=True) guards (POST /exports, ADR-0021): every alternative's holders.
    permissions = (guard.sos_permission, *getattr(guard, "sos_any_of", ()))
    holders = [r for r in ROLES if set(permissions) & system_roles()[r].permission_keys]
    assert holders
    for role in holders:
        res = _call(api, world, admin_engine, role, key, auth_age_s=301)
        assert res.status_code == 428, (role, res.text)
        assert res.json()["code"] == "step_up_required"


# Downloads of personal data whose permission is not a step-up permission itself, but which need
# a recent MFA sign-in anyway (FR-EXP-004): the staged import sheet always; a document sheet
# when the document is personal (C2) or restricted (C3), as the matrix's shared sheet is.
PERSONAL_DOWNLOADS = (
    ("GET", "/api/v1/imports/{import_id}/sheet/export"),
    ("POST", "/api/v1/documents/{document_id}/sheet/export"),
)


@pytest.mark.parametrize("key", PERSONAL_DOWNLOADS, ids=lambda k: f"{k[0]} {k[1]}")
def test_FR_EXP_004_sheet_downloads_need_recent_mfa(
    world: Any, api: Any, admin_engine: Engine, key: tuple[str, str]
) -> None:
    permission = ROUTES[key].sos_permission
    holders = [r for r in ROLES if permission in system_roles()[r].permission_keys]
    assert holders
    for role in holders:
        res = _call(api, world, admin_engine, role, key, auth_age_s=301)
        assert res.status_code == 428, (role, res.text)
        assert res.json()["code"] == "step_up_required"


@pytest.mark.parametrize("key", sorted(SPECS), ids=lambda k: f"{k[0]} {k[1]}")
def test_FR_IAM_002_privileged_roles_need_mfa_on_every_route(
    world: Any, api: Any, admin_engine: Engine, key: tuple[str, str]
) -> None:
    for role in ("owner", "principal", "office_admin"):
        res = _call(api, world, admin_engine, role, key, mfa=False)
        assert res.status_code == 403, (role, res.text)
        assert res.json()["code"] == "mfa_required"


# --- ADR-0021: who sees and downloads whose exports (export.read_all, export.download_any) -------

_READ_ALL, _DOWNLOAD_ANY = "export.read_all", "export.download_any"
_READERS = (*_EXPORT_PERMISSIONS, _READ_ALL)
_DOWNLOADERS = (*_EXPORT_PERMISSIONS, _DOWNLOAD_ANY)


def _coordinator_export(w: Any) -> uuid.UUID:
    """A ready pre-check of school A requested by its exam coordinator (one per session)."""
    if "matrix_coordinator_export" not in w.a.ids:
        SW.ensure_students(w)
        w.a.ids["matrix_coordinator_export"] = _ex().ready_export(w.a, "exam_coordinator")
    value: uuid.UUID = w.a.ids["matrix_coordinator_export"]
    return value


def _holds(role: str, permissions: tuple[str, ...]) -> bool:
    return bool(set(permissions) & system_roles()[role].permission_keys)


@pytest.mark.parametrize("role", ROLES)
def test_ADR_0021_list_all_exports_matrix(world: Any, api: Any, role: str) -> None:
    export_id = str(_coordinator_export(world))
    params = {"requested_by": "all", "limit": 200}
    res = api.call(world.person(role), "GET", "/api/v1/exports", params=params)
    if _holds(role, (_READ_ALL,)):
        assert res.status_code == 200, (role, res.text)
        assert export_id in {e["id"] for e in res.json()["data"]}
    else:
        assert res.status_code == 403, (role, res.text)


@pytest.mark.parametrize("role", ROLES)
def test_ADR_0021_someone_elses_export_matrix(world: Any, api: Any, role: str) -> None:
    """Detail: own or export.read_all -> 200; other export readers -> 404 (existence hidden);
    everyone else -> 403 at the guard. Download: own or export.download_any -> 200 (step-up);
    export.read_all only -> 403 not_own_export; other downloaders -> 404; others -> 403."""
    export_id = _coordinator_export(world)
    who = world.person(role)
    own = role == "exam_coordinator"
    detail = api.call(who, "GET", f"/api/v1/exports/{export_id}")
    sees = own or _holds(role, (_READ_ALL,))
    expected = 200 if sees else 404 if _holds(role, _READERS) else 403
    assert detail.status_code == expected, (role, detail.text)
    link = api.call(who, "GET", f"/api/v1/exports/{export_id}/download-url")
    if own or _holds(role, (_DOWNLOAD_ANY,)):
        assert link.status_code == 200, (role, link.text)
    elif _holds(role, _DOWNLOADERS):
        expected = 403 if _holds(role, (_READ_ALL,)) else 404
        assert link.status_code == expected, (role, link.text)
        if expected == 403:
            assert link.json()["code"] == "not_own_export"
    else:
        assert link.status_code == 403, (role, link.text)
        assert link.json()["code"] == "forbidden"


def test_ADR_0021_download_any_needs_step_up_and_stays_in_school(world: Any, api: Any) -> None:
    export_id = _coordinator_export(world)
    holders = [r for r in ROLES if _holds(r, (_DOWNLOAD_ANY,))]
    assert holders == ["owner"], "ADR-0021: only the owner by default"
    path = f"/api/v1/exports/{export_id}/download-url"
    stale = api.call(world.person("owner"), "GET", path, auth_age_s=301)
    assert stale.status_code == 428
    assert stale.json()["code"] == "step_up_required"
    # School B's owner holds the same permissions in B: school A's export is not found.
    b_owner = world.b.people["owner"]
    for p in (path, f"/api/v1/exports/{export_id}"):
        assert api.call(b_owner, "GET", p).status_code == 404
