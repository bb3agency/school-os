"""Restricted (C3) files follow the SCOPE of ``student.read_sensitive`` (SEC-003, SEC-015, SEC-018;
FR-IAM-038, FR-DOC-004, FR-DOC-009, FR-IMP-008/009, FR-KB-002, D74; invariants 2, 3 and 8).

The permission is held for the whole school (owner, principal, office admin) or only for one's
classes (class teacher). One synthetic person here has two system roles, exam coordinator
(school-wide student and document reads, ``import.run``) and class teacher of 9A: the second
role's sensitive read must not open other classes' restricted files that the first role makes
visible. Every case goes through the real routes. Synthetic data only.
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import quote

import pytest
from sqlalchemy import Engine, text

from app.core.spreadsheet import XLSX_MIME
from app.knowledge import composition
from app.students.schemas import ValueIn

pytestmark = pytest.mark.db
TESTS = Path(__file__).resolve().parents[1]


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
IMP = _load("sos_test_imports_support", TESTS / "imports" / "support.py")
K = _load("sos_test_ask_support", TESTS / "knowledge" / "ask_support.py")
KR = _load("sos_test_kb_retrieval_support", TESTS / "knowledge" / "retrieval_support.py")
T = _load("sos_test_record_tools_db", TESTS / "knowledge" / "test_record_tools_db.py")
DUE = _load("sos_test_due_tool_db", TESTS / "knowledge" / "test_due_tool_db.py")
SW = K.SW
world = W.world
api = W.api

READERS = [("role", r) for r in ("exam_coordinator", "class_teacher", "office_staff")]
DOCS = "/api/v1/documents"
NOTE = "Synthetic restricted note"


@dataclass
class Case:
    """The synthetic documents and people of this file."""

    people: dict[str, Any]
    docs: dict[str, uuid.UUID]
    students: dict[str, uuid.UUID]


def _file(admin: Engine, world: Any, acl: list[tuple[str, str]], **kw: Any) -> uuid.UUID:
    """A restricted file uploaded by the owner, as an XLSX so it opens as a sheet too."""
    kw = {"purpose": "evidence", "doc_type": "evidence", "sensitivity": "C3", **kw}
    out: uuid.UUID = D.make_document(
        admin,
        world.a.tenant_id,
        world.person("owner").user_id,
        acl=acl,
        data=IMP.xlsx_bytes([["Adm No", "Note"], ["SYN-1", NOTE]]),
        mime_type=XLSX_MIME,
        ext="xlsx",
        **kw,
    )
    return out


def _student(world: Any, section: str, *evidence: uuid.UUID) -> uuid.UUID:
    """A synthetic student with each document as the evidence of one value."""
    keys = ("mother_tongue", "health_notes")
    out: uuid.UUID = SW.create(
        world.a,
        name=f"Synthetica Restricted {W.unique()}",
        section_key=section,
        extra=[
            ValueIn(
                attribute_key=key,
                source="parent_form",
                value="Synthetic value",
                evidence_document_id=doc,
            )
            for key, doc in zip(keys, evidence, strict=True)
        ],
    )
    return out


@pytest.fixture(scope="module")
def case(world: Any, admin_engine: Engine) -> Case:
    a = world.a
    in_9a = ("section", str(a.ids["section_9a"]))
    in_9c = ("section", str(a.ids["section_9c"]))
    people = {
        # The finding: two system roles, school-wide reads from one, sensitive reads for 9A.
        "both": W.add_member(
            admin_engine,
            a.tenant_id,
            ["exam_coordinator", "class_teacher"],
            scopes=[("section", a.ids["section_9a"])],
        ),
        "class_teacher": a.people["class_teacher"],  # of 9A, nothing else
        "coordinator": a.people["exam_coordinator"],
        "principal": a.people["principal"],
        "office_admin": a.people["office_admin"],
    }

    def other(*acl: tuple[str, str]) -> uuid.UUID:
        return _file(admin_engine, world, list(acl), purpose="other", doc_type="report")

    docs = {
        "of_9a": _file(admin_engine, world, READERS),
        "of_9c": _file(admin_engine, world, READERS),
        "of_two": _file(admin_engine, world, READERS),
        "unlinked": _file(admin_engine, world, READERS),
        "whole_school": other(*READERS),
        "class_9a": other(in_9a),
        "class_9c": other(in_9c),
        "scan_9a": _file(
            admin_engine, world, [in_9a], purpose="register_scan", doc_type="register_scan"
        ),
        "raw_import": _file(
            admin_engine,
            world,
            [*READERS, in_9a],
            purpose="import_file",
            doc_type="import_file",
            sensitivity="C2",
        ),
    }
    students = {
        "9a": _student(world, "section_9a", docs["of_9a"], docs["of_two"]),
        "9c": _student(world, "section_9c", docs["of_9c"], docs["of_two"]),
    }
    return Case(people, docs, students)


def _download(api: Any, who: Any, doc: uuid.UUID) -> Any:
    return api.call(who, "GET", f"{DOCS}/{doc}/download-url")


def _opens(api: Any, who: Any, doc: uuid.UUID) -> bool:
    res = _download(api, who, doc)
    if res.status_code == 200:
        return True
    assert (res.status_code, res.json()["code"]) == (403, "sensitive_document"), res.text
    return False


# Who opens which restricted file (None: they do not even see it, 404).
OPENS: dict[str, dict[str, bool | None]] = {
    "of_9a": {"both": True, "class_teacher": True},
    "of_9c": {"both": False, "class_teacher": False},
    "of_two": {"both": False, "class_teacher": False},
    "unlinked": {"both": False, "class_teacher": False},
    "whole_school": {"both": False, "class_teacher": False},
    "class_9a": {"both": True, "class_teacher": True},
    "class_9c": {"both": False, "class_teacher": None},
    "scan_9a": {"both": False, "class_teacher": False},
    "raw_import": {"both": False, "class_teacher": False},
}
SHEETS = sorted(set(OPENS) - {"raw_import"})  # import files open from their import only


@pytest.mark.parametrize("name", sorted(OPENS))
def test_FR_IAM_038_restricted_files_open_only_within_the_sensitive_scope(
    case: Case, api: Any, name: str
) -> None:
    doc = case.docs[name]
    for who, expected in OPENS[name].items():
        if expected is None:
            assert _download(api, case.people[who], doc).status_code == 404
            continue
        assert _opens(api, case.people[who], doc) is expected, (name, who)
    # Whole-school holders keep everything.
    for who in ("principal", "office_admin"):
        assert _opens(api, case.people[who], doc), (name, who)


@pytest.mark.parametrize("name", sorted(OPENS))
def test_FR_IAM_038_the_document_says_whether_its_file_opens(
    case: Case, api: Any, name: str
) -> None:
    """``can_open_file`` drives the buttons: the same answer as the download."""
    doc = case.docs[name]
    for who in ("both", "class_teacher", "coordinator", "principal"):
        seen = api.call(case.people[who], "GET", f"{DOCS}/{doc}")
        if seen.status_code == 404:
            continue
        assert seen.json()["can_open_file"] is _opens(api, case.people[who], doc), (name, who)


@pytest.mark.parametrize("name", SHEETS)
def test_FR_IAM_038_sheets_and_cited_pages_follow_the_same_rule(
    case: Case, api: Any, name: str
) -> None:
    doc, both = case.docs[name], case.people["both"]
    allowed = OPENS[name]["both"]
    sheet = api.call(both, "GET", f"{DOCS}/{doc}/sheet")
    assert sheet.status_code == (200 if allowed else 403), sheet.text
    assert (NOTE in sheet.text) is allowed
    page = api.call(both, "GET", f"{DOCS}/{doc}/pages/1")
    assert page.status_code == (415 if allowed else 403), page.text  # XLSX: no page view
    out = api.call(both, "POST", f"{DOCS}/{doc}/sheet/export", json={"format": "csv"})
    assert out.status_code == (200 if allowed else 403), out.text


def test_FR_IAM_038_a_link_the_reader_made_does_not_open_the_file(
    case: Case, world: Any, api: Any, admin_engine: Engine
) -> None:
    """Naming someone else's unlinked evidence on a request for a student of one's own class
    must not open it; a colleague's link does."""
    doc, both = _file(admin_engine, world, READERS), case.people["both"]
    assert not _opens(api, both, doc)

    def request(who: Any, value: str) -> None:
        res = api.call(
            who,
            "POST",
            "/api/v1/change-requests",
            json={
                "student_id": str(case.students["9a"]),
                "attribute_key": "father_name",
                "new_value": value,
                "reason": "Synthetic correction",
                "evidence_document_id": str(doc),
            },
        )
        assert res.status_code == 201, res.text
        path = f"/api/v1/change-requests/{res.json()['id']}"
        etag = api.call(who, "GET", path).headers["ETag"]
        done = api.call(who, "POST", f"{path}/cancel", headers={"If-Match": etag})
        assert done.status_code == 200, done.text

    request(both, "Synthetica Father One")
    assert not _opens(api, both, doc)
    request(case.people["coordinator"], "Synthetica Father Two")
    assert _opens(api, both, doc)


def test_FR_DOC_004_the_uploader_still_opens_their_own_restricted_file(
    case: Case, world: Any, api: Any, admin_engine: Engine
) -> None:
    both = case.people["both"]
    own = D.make_document(
        admin_engine,
        world.a.tenant_id,
        both.user_id,
        acl=READERS,
        sensitivity="C3",
        purpose="evidence",
        doc_type="evidence",
    )
    assert _opens(api, both, own)


# --- spreadsheet imports -------------------------------------------------------------------------


def _import(admin: Engine, world: Any) -> uuid.UUID:
    rows, _ = IMP.class_list(1, section="C")
    rows[0].append("Religion")  # a restricted (C3) field
    rows[1].append("Synthetic faith")
    out: uuid.UUID = IMP.start(admin, world.a, IMP.xlsx_bytes(rows))
    return out


def test_FR_IAM_039_import_sheets_hide_restricted_columns_from_a_scoped_holder(
    case: Case, world: Any, api: Any, admin_engine: Engine
) -> None:
    batch = _import(admin_engine, world)

    def export(who: str) -> str:
        res = api.call(case.people[who], "GET", f"/api/v1/imports/{batch}/sheet/export")
        assert res.status_code == 200, res.text
        out: str = res.content.decode("utf-8-sig")
        assert "Religion" in out
        return out

    assert "Synthetic faith" in export("office_admin")
    assert "Synthetic faith" not in export("both")


def test_FR_IAM_039_a_scoped_holder_cannot_unhide_a_restricted_import_column(
    case: Case, world: Any, api: Any, admin_engine: Engine
) -> None:
    path = f"/api/v1/imports/{_import(admin_engine, world)}"
    batch = api.call(case.people["both"], "GET", path).json()["id"]
    mapping = {int(k): v for k, v in IMP.batch(admin_engine, batch)["mapping"].items()}
    assert mapping.pop(7) == "religion"

    def put(who: str, target: str) -> Any:
        etag = api.call(case.people[who], "GET", path).headers["ETag"]
        columns = [{"index": i, "target": t} for i, t in sorted(mapping.items())]
        return api.call(
            case.people[who],
            "PUT",
            f"{path}/mapping",
            json={"columns": [*columns, {"index": 7, "target": target}]},
            headers={"If-Match": etag},
        )

    res = put("both", "mother_tongue")  # unrestricted: its checked values would be readable
    assert res.status_code == 422, res.text
    assert res.json()["errors"][0]["code"] == "column_restricted"
    assert put("office_admin", "mother_tongue").status_code == 200


def test_FR_IAM_039_a_scoped_holder_imports_only_their_own_upload(
    case: Case, world: Any, api: Any, admin_engine: Engine
) -> None:
    data = IMP.xlsx_bytes(IMP.class_list(1)[0])
    tenant, both = world.a.tenant_id, case.people["both"]

    def post(who: Any, doc: uuid.UUID) -> int:
        body = {"document_id": str(doc), "source": "udise_plus"}
        status: int = api.call(who, "POST", "/api/v1/imports", json=body).status_code
        return status

    others = IMP.import_document(admin_engine, tenant, world.person("owner").user_id, data)
    own = IMP.import_document(admin_engine, tenant, both.user_id, data)
    assert post(both, others) == 404
    assert post(both, own) == 202
    assert post(case.people["office_admin"], others) == 202


def test_FR_IAM_039_imports_update_restricted_values_only_within_the_sensitive_scope(
    case: Case, world: Any, api: Any, admin_engine: Engine
) -> None:
    """A-10: a restricted value may be written to an existing student only by someone whose
    sensitive read reaches that student: 9A for this person, not 9C."""
    a, both = world.a, case.people["both"]
    rows = [[*IMP.HEADER, "Religion"]]
    for section, letter in (("section_9a", "A"), ("section_9c", "C")):
        row = IMP.class_list(1, section=letter)[0][1]
        number = row[0]
        SW.create(a, name=f"Synthetica {number}", section_key=section, admission_no=number)
        rows.append([*row, "Synthetic faith"])
    doc = IMP.import_document(admin_engine, a.tenant_id, both.user_id, IMP.xlsx_bytes(rows))
    body = {"document_id": str(doc), "source": "parent_form"}
    res = api.call(both, "POST", "/api/v1/imports", json=body)
    assert res.status_code == 202, res.text
    a.people["both"] = both
    try:
        IMP.run_parse(a, uuid.UUID(res.json()["id"]), role="both")
    finally:
        del a.people["both"]
    with admin_engine.connect() as c:
        found: Any = (
            c.execute(
                text("SELECT errors FROM sis.import_rows WHERE batch_id = :b ORDER BY row_no"),
                {"b": res.json()["id"]},
            )
            .scalars()
            .all()
        )
        codes: list[set[str]] = [{e["code"] for e in errors} for errors in found]
    assert len(codes) == 2
    assert "sensitive_update_not_permitted" not in codes[0]
    assert "sensitive_update_not_permitted" in codes[1]


# --- Ask the school ------------------------------------------------------------------------------


@pytest.fixture
def runtime(world: Any, admin_engine: Engine) -> Iterator[None]:
    K.install_runtime()
    K.enable_ai(admin_engine, world.a.tenant_id)
    yield
    composition.set_runtime(None)


@pytest.mark.parametrize("name", SHEETS)
def test_FR_IAM_038_citations_open_only_within_the_sensitive_scope(
    case: Case, api: Any, runtime: None, name: str
) -> None:
    source = quote(f"sos://doc/{case.docs[name]}/v1#p1", safe="")
    path = f"/api/v1/knowledge/resolve?source={source}"
    for who, expected in OPENS[name].items():
        res = api.call(case.people[who], "GET", path)
        assert res.status_code == (200 if expected else 404), (who, res.text)
    assert api.call(case.people["principal"], "GET", path).status_code == 200


def test_FR_IAM_038_retrieval_never_ranks_restricted_passages_for_a_scoped_holder(
    case: Case, world: Any, api: Any, admin_engine: Engine, runtime: None
) -> None:
    """Restricted documents are not indexed today; should one ever be, the SQL filter gives its
    passages to whole-school holders only (no passage knows its student; fail closed)."""
    word = f"synthetiquerestricted{uuid.uuid4().hex[:8]}"
    doc = KR.make_document(admin_engine, world.a.tenant_id, sensitivity="C3")
    KR.add_version(admin_engine, doc)
    KR.add_chunks(
        admin_engine,
        doc,
        [f"{word} counselling note"],
        topic="restricted-scope",
        acl_roles=["exam_coordinator", "class_teacher", "principal"],
    )

    def found(who: str) -> bool:
        body = {"query": word}
        res = api.call(case.people[who], "POST", "/api/v1/knowledge/search", json=body)
        assert res.status_code == 200, res.text
        return str(doc.document_id) in res.text

    assert found("principal")
    assert not found("coordinator")
    assert not found("both")
    assert not found("class_teacher")


def test_FR_IAM_038_the_ask_document_list_follows_the_same_rule(
    case: Case, world: Any, api: Any, admin_engine: Engine, runtime: None
) -> None:
    docs = {
        key: _file(
            admin_engine,
            world,
            [("section", str(world.a.ids[key]))],
            purpose="other",
            doc_type="minutes",
        )
        for key in ("section_9a", "section_9c")
    }
    args = {"doc_type": "minutes"}
    transport, _ = T.ask_with(api, case.people["both"], "list_documents", args)
    listed = {r["source"] for r in transport.results}
    assert f"sos://doc/{docs['section_9a']}/v1#p1" in listed
    assert f"sos://doc/{docs['section_9c']}/v1#p1" not in listed


def test_FR_IAM_038_a_task_names_a_restricted_circular_only_within_the_sensitive_scope(
    case: Case, world: Any, api: Any, admin_engine: Engine, runtime: None
) -> None:
    title = f"Synthetic restricted circular {W.unique()}"
    doc = _file(admin_engine, world, READERS, purpose="circular", doc_type="circular")
    with admin_engine.begin() as c:
        c.execute(text("UPDATE kb.documents SET title = :t WHERE id = :d"), {"t": title, "d": doc})
    for who, shown in (("principal", True), ("both", False)):
        person = case.people[who]
        DUE._task(world.a, person, f"Synthetic task for {who}", 2, document_id=doc)
        transport, _ = T.ask_with(api, person, "list_due_tasks", {})
        sent = str(transport.results)
        assert f"Synthetic task for {who}" in sent
        assert (title in sent) is shown, who
