"""Parents and mobile numbers from a spreadsheet, end to end (FR-IMP-043..FR-IMP-054; D109).

The import pipeline runs synchronously against the synthetic school A. Every test uses numbers of
its own, so one test's families never meet another's. Synthetic data only.
"""

from __future__ import annotations

import dataclasses
import itertools
import logging
import sys
import time
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, event, text
from tests.text_checks import without_ids

from app.audit import service as audit
from app.core.db import tenant_session
from app.core.errors import Conflict, Forbidden
from app.core.subjects import Subject
from app.imports import service
from app.imports.schemas import ColumnMap, MappingIn
from app.students import service as students
from app.students.schemas import GuardianCreate, GuardianPatch, RevealIn
from app.students.subjects import subject_report

pytestmark = pytest.mark.db
S = sys.modules["sos_test_imports_support"]
_next = itertools.count(uuid.uuid4().int % 800_000)
HEADER = ["Adm No", "Student Name", "Father's Name", "Father Mobile", "Mother's Name", "Mother Ph"]


def mobile() -> str:
    """A synthetic mobile number nobody else in the suite uses."""
    return f"9{(next(_next) * 10 + 1) % 10**7:07d}91"


def _ctx(school: Any, role: str = "office_admin") -> Any:
    return S.ctx(school, role)


def _run(school: Any, fn: Any, *args: Any, role: str = "office_admin", **kw: Any) -> Any:
    with tenant_session(school.tenant_id, school.people[role].user_id) as s:
        return fn(s, _ctx(school, role), *args, **kw)


def _parents(school: Any, sid: uuid.UUID) -> dict[str, Any]:
    return {g.relationship: g for g in _run(school, students.list_guardians, sid)}


def _number(school: Any, sid: uuid.UUID, guardian_id: uuid.UUID) -> str:
    asked = RevealIn(attribute_key="guardian_phone", guardian_id=guardian_id)
    return str(_run(school, students.reveal_sensitive, sid, asked).value).replace(" ", "")


def _student(admin: Engine, school: Any, number: str) -> uuid.UUID:
    sid = S.student_by_adm(admin, school.tenant_id, number)
    assert sid is not None
    return uuid.UUID(str(sid))


def _file(*rows: list[Any], header: list[str] | None = None) -> bytes:
    data: bytes = S.xlsx_bytes([header or HEADER, *rows])
    return data


def _row(number: str, *cells: Any) -> list[Any]:
    return [number, f"Synthetica {number}", *cells]


def _import(admin: Engine, school: Any, *rows: list[Any], source: str = "manual_entry") -> Any:
    return S.imported(admin, school, _file(*rows), source=source)


def _revert(school: Any, batch_id: uuid.UUID) -> Any:
    return _run(school, service.revert, batch_id)


def _guardians_named(admin: Engine, name: str) -> int:
    return int(S.count(admin, "SELECT count(*) FROM sis.guardians WHERE full_name = :n", n=name))


def _family(tag: str) -> tuple[str, str]:
    unique = "".join(chr(65 + int(c, 16)) for c in uuid.uuid4().hex[:8])
    return f"Synthetica {tag} {unique}", f"Synthetica Amma {unique}"


# --- adding ---------------------------------------------------------------------------------------


def test_FR_IMP_043_a_register_import_brings_parents_and_numbers(
    world: Any, admin_engine: Engine
) -> None:
    number, (father, mother), phone = S.adm(), _family("Appa"), mobile()
    batch_id = S.start(
        admin_engine,
        world.a,
        _file(_row(number, father, float(phone), mother, None)),
        source="manual_entry",
    )
    batch = S.batch(admin_engine, batch_id)
    assert batch["status"] == "validated"
    assert batch["mapping"] == {
        "0": "admission_no",
        "1": "full_name",
        "2": "father_name",
        "3": "father_phone",
        "4": "mother_name",
        "5": "mother_phone",
    }
    preview = _run(world.a, service.list_rows, batch_id, status=None, limit=5).data[0]
    assert [(p.relationship, p.name, p.has_phone, p.action) for p in preview.parents] == [
        ("father", father, True, "new"),
        ("mother", mother, False, "new"),
    ]
    assert S.commit(world.a, batch_id) == "committed"

    sid = _student(admin_engine, world.a, number)
    parents = _parents(world.a, sid)
    assert (parents["father"].full_name, parents["father"].is_primary) == (father, True)
    assert (parents["mother"].full_name, parents["mother"].has_phone) == (mother, False)
    assert _number(world.a, sid, parents["father"].id).endswith(phone)
    # What SchoolOS finds the family by afterwards (join, sibling suggestion) works too.
    with tenant_session(world.a.tenant_id) as s:
        assert students.guardian_ids_by_phone(s, phone) == [parents["father"].id]
    # The register value keeps its own rules: certificates still read it.
    with tenant_session(world.a.tenant_id) as s:
        values = students.source_values(s, [sid], ["father_name"])[sid]["father_name"]
    assert values["manual_entry"].value == father
    assert S.batch(admin_engine, batch_id)["stats"]["parents_new"] == 2


def test_FR_IMP_050_numbers_are_encrypted_and_in_no_row_log_or_audit(
    world: Any, admin_engine: Engine, caplog: pytest.LogCaptureFixture, capsys: Any
) -> None:
    number, (father, mother), phone = S.adm(), _family("Appa"), mobile()
    caplog.set_level(logging.DEBUG)
    batch_id = _import(admin_engine, world.a, _row(number, father, phone, mother, None))
    sid = _student(admin_engine, world.a, number)
    father_id = _parents(world.a, sid)["father"].id
    with admin_engine.connect() as c:
        stored = c.execute(
            text("SELECT * FROM sis.guardians WHERE id = :g"), {"g": father_id}
        ).one()
        events = c.execute(
            text(
                "SELECT action, summary FROM audit.events WHERE tenant_id = :t AND "
                "(resource_id = :g OR resource_id = :b) ORDER BY seq"
            ),
            {"t": world.a.tenant_id, "g": father_id, "b": batch_id},
        ).all()
    assert phone.encode() not in bytes(stored.phone_ciphertext)
    assert len(bytes(stored.phone_blind_index)) == 32
    by_action = {e.action: e.summary for e in events}
    # The same events as a parent added by hand: field names, never values.
    assert by_action["guardian.created"]["fields"] == ["full_name", "phone"]
    assert by_action["guardian.linked"]["relationship"] == "father"
    committed = by_action["import.committed"]
    assert (committed["parents_created"], committed["parents_linked"]) == (2, 0)
    everything = without_ids(
        repr([dict(e._mapping) for e in events])
        + repr(S.rows(admin_engine, batch_id))
        + repr(S.batch(admin_engine, batch_id))
        + caplog.text
        + capsys.readouterr().out
    )
    assert phone not in everything
    audited = without_ids(repr([dict(e._mapping) for e in events]) + caplog.text)
    assert father not in audited
    # Once added, the row says which parent it was by id only: the name lives on the record.
    assert father not in repr(S.rows(admin_engine, batch_id)[0]["parsed"]["parents"])


def test_FR_IMP_050_the_audit_chain_stays_whole(world: Any, admin_engine: Engine) -> None:
    _import(admin_engine, world.a, _row(S.adm(), *_family("Appa")[:1], mobile(), None, None))
    with tenant_session(world.a.tenant_id) as s:
        assert audit.verify_chain(s, world.a.tenant_id).ok


def test_FR_IMP_052_a_number_is_never_an_opt_in_or_a_consent(
    world: Any, admin_engine: Engine
) -> None:
    number = S.adm()
    _import(admin_engine, world.a, _row(number, _family("Appa")[0], mobile(), None, None))
    father = _parents(world.a, _student(admin_engine, world.a, number))["father"]
    for table in ("msg.optins", "msg.join_codes", "sis.consents", "sis.apaar_consents"):
        sql = f"SELECT count(*) FROM {table} WHERE guardian_id = :g"
        assert S.count(admin_engine, sql, g=father.id) == 0


def test_FR_IMP_047_the_same_sheet_twice_adds_nothing_and_fills_only_what_is_missing(
    world: Any, admin_engine: Engine
) -> None:
    number, (father, mother), phone = S.adm(), _family("Appa"), mobile()
    _import(admin_engine, world.a, _row(number, father, phone, mother, None))
    sid = _student(admin_engine, world.a, number)
    before = _parents(world.a, sid)

    again = _import(admin_engine, world.a, _row(number, father.upper(), phone, mother, None))
    assert S.batch(admin_engine, again)["stats"]["parents_new"] == 0
    assert _parents(world.a, sid) == before

    amma, changed = mobile(), mobile()
    third = S.start(
        admin_engine,
        world.a,
        _file(_row(number, father, changed, mother, amma)),
        source="manual_entry",
    )
    assert [w["code"] for w in S.rows(admin_engine, third)[0]["warnings"]] == ["parent_phone_kept"]
    assert S.commit(world.a, third) == "committed"
    after = _parents(world.a, sid)
    assert len(after) == 2
    assert _number(world.a, sid, after["father"].id).endswith(phone)  # the recorded one stays
    assert _number(world.a, sid, after["mother"].id).endswith(amma)


def test_FR_IMP_048_brothers_and_sisters_share_one_parent(world: Any, admin_engine: Engine) -> None:
    (father, mother), phone = _family("Appa"), mobile()
    first, second, third = S.adm(), S.adm(), S.adm()
    _import(
        admin_engine,
        world.a,
        _row(first, father, phone, mother, None),
        _row(second, father, phone, mother, None),
    )
    _import(admin_engine, world.a, _row(third, father, phone, None, None))
    ids = [_student(admin_engine, world.a, n) for n in (first, second, third)]
    fathers = {_parents(world.a, sid)["father"].id for sid in ids}
    assert len(fathers) == 1
    with tenant_session(world.a.tenant_id) as s:
        assert set(students.guardian_student_ids(s, fathers.pop())) == set(ids)
    # The mother has no number to tell her by, so the children do not share her.
    assert _guardians_named(admin_engine, mother) == 2


# --- permission and reach (FR-IMP-049) ------------------------------------------------------------


def test_FR_IMP_049_without_the_permission_the_columns_are_not_imported(
    world: Any, admin_engine: Engine
) -> None:
    number, (father, _), phone = S.adm(), _family("Appa"), mobile()
    sid = S.SW.create(
        world.a, name="Synthetica Reach", section_key="section_9a", admission_no=number
    )
    data = _file(_row(number, father, phone, None, None))
    batch_id = S.start(admin_engine, world.a, data, role="exam_coordinator", source="manual_entry")
    out = _run(world.a, service.get_import, batch_id, role="exam_coordinator")
    assert out.parents == "not_permitted"
    by_header = {c.header: c for c in out.columns}
    assert by_header["Father Mobile"].suggested == "father_phone"  # shown as "not imported"
    assert by_header["Father Mobile"].target is None
    with pytest.raises(Forbidden) as err:
        _run(
            world.a,
            service.set_mapping,
            batch_id,
            MappingIn(
                columns=[
                    ColumnMap(index=0, target="admission_no"),
                    ColumnMap(index=3, target="father_phone"),
                ]
            ),
            role="exam_coordinator",
            expected_version=out.version,
        )
    assert err.value.code == "parents_not_permitted"
    # Somebody who may add them maps the columns; adding the file still needs the permission.
    office = _run(world.a, service.get_import, batch_id)
    _run(
        world.a,
        service.set_mapping,
        batch_id,
        MappingIn(
            columns=[
                ColumnMap(index=0, target="admission_no"),
                ColumnMap(index=2, target="father_name"),
                ColumnMap(index=3, target="father_phone"),
            ]
        ),
        expected_version=office.version,
    )
    _run(world.a, service.request_validation, batch_id)
    S.run_validate(world.a, batch_id)
    with pytest.raises(Forbidden):
        S.request_commit(world.a, batch_id, role="exam_coordinator")
    S.request_commit(world.a, batch_id)
    # Even a job already queued for them adds nothing half: the row is refused as a whole.
    assert S.run_commit(world.a, batch_id, role="exam_coordinator") == "aborted"
    assert _parents(world.a, sid) == {}
    errors = S.rows(admin_engine, batch_id)[0]["errors"]
    assert [e["code"] for e in errors] == ["sensitive_update_not_permitted"]


def test_SEC_015_parents_stay_within_the_importers_classes(
    world: Any, admin_engine: Engine
) -> None:
    """A role limited to IX-A neither sees nor shares a parent who has children elsewhere only."""
    number, (father, _), phone = S.adm(), _family("Appa"), mobile()
    _import(
        admin_engine, world.a, _row(number, father, phone, None, None)
    )  # no section: out of reach
    mine = S.SW.create(world.a, name="Synthetica Mine", section_key="section_9a")
    scoped = S.SW.ctx_for(
        world.a.tenant_id,
        world.a.people["office_admin"],
        "office_admin",
        section_ids=frozenset({world.a.ids["section_9a"]}),
    )
    scoped = dataclasses.replace(scoped, scoped_permissions=scoped.permissions)
    elsewhere = _student(admin_engine, world.a, number)
    with tenant_session(world.a.tenant_id, scoped.user_id) as s:
        facts = students.parent_facts(
            s, scoped, student_ids=[mine, elsewhere], phones={phone}, addresses=False
        )
        assert facts.contacts == ()
        assert {f.student_id for f in facts.of_students} <= {mine}
        with pytest.raises(Exception, match="not found"):
            students.add_import_parents(
                s,
                scoped,
                [
                    students.ParentItem(
                        student_id=elsewhere,
                        relationship="mother",
                        action="new",
                        key=1,
                        full_name="Synthetica Nobody",
                    )
                ],
            )


def test_FR_IMP_050_the_sheet_never_shows_a_parents_number(
    world: Any, admin_engine: Engine
) -> None:
    phone, other = mobile(), mobile()
    header = [
        "Adm No",
        "Student Name",
        "Father's Name",
        "Father Mobile",
        "Contact No",
        "WhatsApp No",
    ]
    data = _file(_row(S.adm(), _family("Appa")[0], phone, other, other), header=header)
    batch_id = S.start(admin_engine, world.a, data, source="manual_entry")
    sheet = _run(world.a, service.get_sheet, batch_id, limit=10)
    hidden = {c.header for c in sheet.columns if c.restricted}
    assert hidden == {"Father Mobile", "Contact No", "WhatsApp No"}
    assert not any(c.editable for c in sheet.columns if c.restricted)
    assert phone not in sheet.model_dump_json()
    assert other not in sheet.model_dump_json()


# --- undo (FR-IMP-051) ----------------------------------------------------------------------------


def test_FR_IMP_051_undo_removes_exactly_what_the_import_added(
    world: Any, admin_engine: Engine
) -> None:
    (father, mother), phone, amma = _family("Appa"), mobile(), mobile()
    old = S.adm()
    _import(admin_engine, world.a, _row(old, father, phone, mother, None))
    sid = _student(admin_engine, world.a, old)
    before = _parents(world.a, sid)
    new = S.adm()
    batch_id = _import(
        admin_engine,
        world.a,
        _row(old, father, phone, mother, amma),  # fills the mother's number
        _row(new, father, phone, "Synthetica Aunt", None),  # shares the father, adds a mother
    )
    assert _parents(world.a, sid)["mother"].has_phone
    _revert(world.a, batch_id)
    after = _parents(world.a, sid)
    assert after["father"] == before["father"]
    assert after["mother"].has_phone is False
    assert S.student_by_adm(admin_engine, world.a.tenant_id, new) is None
    with tenant_session(world.a.tenant_id) as s:
        assert students.guardian_student_ids(s, before["father"].id) == [sid]
        assert audit.verify_chain(s, world.a.tenant_id).ok
    # The same file can be added again.
    _import(admin_engine, world.a, _row(new, father, phone, None, None))
    assert (
        _parents(world.a, _student(admin_engine, world.a, new))["father"].id == before["father"].id
    )


def _refused(school: Any, admin: Engine, batch_id: uuid.UUID, code: str) -> None:
    with pytest.raises(Conflict) as err:
        _revert(school, batch_id)
    assert err.value.code == code
    assert S.batch(admin, batch_id)["status"] == "committed"


def test_FR_IMP_051_undo_is_refused_once_a_parent_was_edited(
    world: Any, admin_engine: Engine
) -> None:
    number = S.adm()
    sid = S.SW.create(world.a, name="Synthetica Edited", section_key=None, admission_no=number)
    batch_id = _import(
        admin_engine, world.a, _row(number, _family("Appa")[0], mobile(), None, None)
    )
    father = _parents(world.a, sid)["father"]
    _run(
        world.a,
        students.update_guardian,
        sid,
        father.id,
        GuardianPatch(phone=mobile()),
        expected_version=father.version,
    )
    _refused(world.a, admin_engine, batch_id, "import_parents_in_use")
    assert _parents(world.a, sid)["father"].has_phone


def test_FR_IMP_051_undo_is_refused_once_another_child_shares_the_parent(
    world: Any, admin_engine: Engine
) -> None:
    number = S.adm()
    batch_id = _import(
        admin_engine, world.a, _row(number, _family("Appa")[0], mobile(), None, None)
    )
    father = _parents(world.a, _student(admin_engine, world.a, number))["father"]
    sibling = S.SW.create(world.a, name="Synthetica Sibling", section_key=None)
    _run(
        world.a,
        students.add_guardian,
        sibling,
        GuardianCreate(relationship="father", guardian_id=father.id),
    )
    _refused(world.a, admin_engine, batch_id, "import_parents_in_use")


def test_FR_IMP_051_undo_is_refused_once_a_join_slip_was_printed(
    world: Any, admin_engine: Engine
) -> None:
    number = S.adm()
    batch_id = _import(
        admin_engine, world.a, _row(number, _family("Appa")[0], mobile(), None, None)
    )
    father = _parents(world.a, _student(admin_engine, world.a, number))["father"]
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO msg.join_codes (id, tenant_id, code_hash, guardian_id, categories, "
                "expires_at) VALUES (:i, :t, :h, :g, '{notices}', now() + interval '30 days')"
            ),
            {
                "i": uuid.uuid4(),
                "t": world.a.tenant_id,
                "h": uuid.uuid4().bytes * 2,
                "g": father.id,
            },
        )
    _refused(world.a, admin_engine, batch_id, "import_parents_in_use")


def test_FR_IMP_051_undo_is_refused_while_a_later_import_uses_the_parent(
    world: Any, admin_engine: Engine
) -> None:
    number, father, phone = S.adm(), _family("Appa")[0], mobile()
    S.SW.create(world.a, name="Synthetica Later", section_key=None, admission_no=number)
    first = _import(admin_engine, world.a, _row(number, father, phone, None, None))
    later = _import(
        admin_engine, world.a, _row(number, father, phone, None, None), source="parent_form"
    )
    _refused(world.a, admin_engine, first, "import_has_dependents")
    _revert(world.a, later)
    _revert(world.a, first)


def test_FR_IMP_051_every_kind_of_record_that_names_a_parent_counts(admin_engine: Engine) -> None:
    """The undo reads the foreign keys from the catalog, so a later table is covered by itself."""
    from app.students import repository as repo

    with admin_engine.connect() as c:
        tables = {r.table_name for r in c.execute(repo._GUARDIAN_REFERENCES)}
    assert {
        "msg.optins",
        "msg.join_codes",
        "msg.messages",
        "sis.apaar_consents",
        "sis.admission_enquiries",
    } <= tables
    assert "sis.student_guardians" not in tables


# --- privacy (FR-IMP-053) -------------------------------------------------------------------------


def test_FR_IMP_053_the_parents_access_report_and_removal(world: Any, admin_engine: Engine) -> None:
    number, father, phone = S.adm(), _family("Appa")[0], mobile()
    batch_id = _import(admin_engine, world.a, _row(number, father, phone, None, None))
    sid = _student(admin_engine, world.a, number)
    parent = _parents(world.a, sid)["father"]
    subject = Subject("guardian", parent.id)
    with tenant_session(world.a.tenant_id) as s:
        own = subject_report(s, subject)  # the parent's own details, as for one added by hand
        imports = service.subject_report(s, subject)
    assert phone in repr(own)
    assert [sec.title for sec in imports] == ["Spreadsheet imports that included this parent"]
    assert (len(imports[0].rows), imports[0].rows[0][-1]) == (1, "1")
    assert phone not in repr(imports)
    assert father not in repr(imports)
    # Removed from the only child: the person and the number go, and the import keeps no name.
    _run(world.a, students.remove_guardian, sid, parent.id, expected_version=parent.version)
    assert (
        S.count(admin_engine, "SELECT count(*) FROM sis.guardians WHERE id = :g", g=parent.id) == 0
    )
    assert father not in repr(S.rows(admin_engine, batch_id)[0]["parsed"]["parents"])


# --- speed (NFR-PERF-004, FR-IMP-054) -------------------------------------------------------------


def test_FR_IMP_054_parents_add_few_statements_to_a_large_import(
    world: Any, admin_engine: Engine, app_engine: Engine
) -> None:
    """Parents are read in a fixed number of statements, and written with the two audit steps per
    event and nothing else per parent: 200 families, then the same rows per student."""
    rows = [
        _row(
            S.adm(),
            f"Synthetica Bulk {i} {uuid.uuid4().hex[:6]}",
            mobile(),
            f"Synthetica M {i}",
            mobile(),
        )
        for i in range(200)
    ]
    batch_id = S.start(admin_engine, world.a, _file(*rows), source="manual_entry")
    S.request_commit(world.a, batch_id)
    seen: list[str] = []

    def _record(_c: Any, _cur: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    event.listen(app_engine, "before_cursor_execute", _record)
    started = time.perf_counter()
    try:
        assert S.run_commit(world.a, batch_id) == "committed"
    finally:
        event.remove(app_engine, "before_cursor_execute", _record)
    elapsed = time.perf_counter() - started
    parents = [s for s in seen if "guardians" in s]
    assert S.batch(admin_engine, batch_id)["stats"]["parents_new"] == 400
    assert 0 < len(parents) <= 12, f"{len(parents)} statements on guardians for 400 parents"
    assert elapsed < 60, f"200 students with two parents each took {elapsed:.1f}s"


def test_FR_IMP_049_mapping_parents_over_http_allowed_refused_and_unknown(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    data = _file(_row(S.adm(), _family("Appa")[0], mobile(), None, None))
    batch_id = S.start(admin_engine, world.a, data, role="exam_coordinator", source="manual_entry")
    path = f"/api/v1/imports/{batch_id}"
    body = {
        "columns": [{"index": 0, "target": "admission_no"}, {"index": 3, "target": "father_phone"}]
    }
    coordinator, office = world.person("exam_coordinator"), world.person("office_admin")
    seen = api.call(coordinator, "GET", path)
    assert seen.json()["parents"] == "not_permitted"
    match = {"If-Match": seen.headers["ETag"]}
    refused = api.call(coordinator, "PUT", f"{path}/mapping", json=body, headers=match)
    assert (refused.status_code, refused.json()["code"]) == (403, "parents_not_permitted")
    teacher = world.person("class_teacher")
    assert api.call(teacher, "PUT", f"{path}/mapping", json=body, headers=match).status_code == 403
    allowed = api.call(office, "PUT", f"{path}/mapping", json=body, headers=match)
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["parents"] == "allowed"
    other_school = S.start(None, world.b, data, role="owner", source="manual_entry", parse=False)
    for unknown in (other_school, uuid.uuid4()):
        url = f"/api/v1/imports/{unknown}/mapping"
        assert api.call(office, "PUT", url, json=body, headers=match).status_code == 404


@pytest.mark.parametrize("who", ["without", "own_classes", "office_admin", "principal"])
def test_FR_IMP_049_numbers_of_existing_students_follow_the_sensitive_right(
    world: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch, who: str
) -> None:
    """A-10, FR-IAM-039: ``student.read_sensitive`` must reach the student whose parent's number is
    written: nobody without it, 9A only for its scoped holder, both built-in roles everywhere."""
    role = who if who in ("office_admin", "principal") else "office_admin"
    ctx = S.ctx(world.a, role)
    if who == "without":
        ctx = dataclasses.replace(ctx, permissions=ctx.permissions - {"student.read_sensitive"})
    elif who == "own_classes":
        scopes = S.SW.Scopes(section_ids=frozenset({world.a.ids["section_9a"]}), school=False)
        ctx = dataclasses.replace(
            ctx, scopes=scopes, scoped_permissions=frozenset({"student.read_sensitive"})
        )
    monkeypatch.setattr(service, "member_context", lambda *_: ctx)
    numbers = {}
    for section in ("section_9a", "section_9c"):
        numbers[section] = S.adm()
        S.SW.create(
            world.a, name="Synthetica C3", section_key=section, admission_no=numbers[section]
        )
    new = S.adm()
    rows = [_row(n, _family("Appa")[0], mobile(), None, None) for n in (*numbers.values(), new)]
    batch_id = S.start(admin_engine, world.a, _file(*rows), source="manual_entry", role=role)
    refused = [
        "sensitive_update_not_permitted" in {e["code"] for e in row["errors"]}
        for row in S.rows(admin_engine, batch_id)
    ]
    expected = {"without": [True, True, False], "own_classes": [False, True, False]}
    assert refused == expected.get(who, [False] * 3)
    S.request_commit(world.a, batch_id, role=role, skip_error_rows=True)
    assert S.run_commit(world.a, batch_id, role=role, skip_error_rows=True) == "committed"
    for blocked, number in zip(refused, (*numbers.values(), new), strict=True):
        # Never half a person: the name of a refused row is not added either.
        parents = _parents(world.a, _student(admin_engine, world.a, number))
        assert [p.has_phone for p in parents.values()] == ([] if blocked else [True])
