"""Imports: who may create students, admission numbers in another case, and what a revert may
withdraw or bring back (FR-IMP-034..FR-IMP-038, wave A2). Synthetic data only."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.core.errors import Conflict, ValidationFailed
from app.extraction import service as extraction
from app.extraction.schemas import ItemConfirm
from app.imports import service
from app.students import service as students

pytestmark = pytest.mark.db
S = sys.modules["sos_test_imports_support"]
W = S.W
X = S._load("sos_test_extraction_support", Path(__file__).parents[1] / "extraction" / "support.py")
SCOPED = ("student.create", "student.read_basic", "import.run", "import.commit")


def _revert(school: Any, batch_id: uuid.UUID) -> Any:
    with tenant_session(school.tenant_id, school.people["office_admin"].user_id) as s:
        return service.revert(s, S.ctx(school), batch_id)


def _existing(admin: Engine, school: Any) -> tuple[uuid.UUID, str]:
    rows, numbers = S.class_list(1)
    S.imported(admin, school, S.xlsx_bytes(rows))
    sid = S.student_by_adm(admin, school.tenant_id, numbers[0])
    assert sid is not None
    return sid, numbers[0]


def _current(school: Any, sid: uuid.UUID, key: str) -> dict[str, Any]:
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as s:
        values: dict[str, Any] = students.source_values(s, [sid], [key])[sid][key]
    return values


# --- creating needs the permission school-wide (FR-IMP-034) --------------------------------------


@pytest.fixture(scope="module")
def scoped_school(world: Any, admin_engine: Engine) -> Any:
    """A school whose custom role may create students, limited to section IX-A."""
    S.SW.configure_keyring()
    s = W.School(W.provision_school())
    s.people["owner"] = W.add_member(admin_engine, s.tenant_id, ["owner"])
    W.build_structure(s, s.people["owner"])
    role_id = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.roles (id, tenant_id, key, name_en, name_te) "
                "VALUES (:r, :t, 'section_importer', 'Synthetic section importer', 'x')"
            ),
            {"r": role_id, "t": s.tenant_id},
        )
        for perm in SCOPED:
            c.execute(
                text(
                    "INSERT INTO core.role_permissions (tenant_id, role_id, permission_key) "
                    "VALUES (:t, :r, :p)"
                ),
                {"t": s.tenant_id, "r": role_id, "p": perm},
            )
    s.people["scoped"] = W.add_member(
        admin_engine,
        s.tenant_id,
        ["section_importer"],
        scopes=[("section", s.ids["section_9a"])],
    )
    s.people["office_admin"] = W.add_member(admin_engine, s.tenant_id, ["office_admin"])
    return s


@pytest.mark.parametrize(("who", "allowed"), [("scoped", False), ("office_admin", True)])
def test_FR_IMP_034_an_import_creates_students_only_with_student_create_school_wide(
    scoped_school: Any, admin_engine: Engine, who: str, allowed: bool
) -> None:
    school, person = scoped_school, scoped_school.people[who]
    ctx = service.member_context(school.tenant_id, person.user_id, person.membership_id)
    assert ctx.has("student.create")
    assert ctx.scope_for("student.create").school_wide is allowed
    rows, _ = S.class_list(2)
    # The office uploads the file; the checks run with the importer's own permissions.
    batch_id = S.start(admin_engine, school, S.xlsx_bytes(rows), parse=False)
    S.run_parse(school, batch_id, role=who)
    stored = S.rows(admin_engine, batch_id)
    assert len(stored) == 2
    refused = [
        "student_create_not_permitted" in {e["code"] for e in row["errors"]} for row in stored
    ]
    assert refused == [not allowed] * 2


# --- admission numbers ignore case (FR-IMP-035, D53) ---------------------------------------------


@pytest.mark.parametrize("source", ["admission_register", "manual_entry"])
def test_FR_IMP_035_a_register_that_differs_only_in_case_is_no_change(
    world: Any, admin_engine: Engine, source: str
) -> None:
    rows, numbers = S.class_list(1)
    S.imported(admin_engine, world.a, S.xlsx_bytes(rows), source=source)
    sid = S.student_by_adm(admin_engine, world.a.tenant_id, numbers[0])
    assert sid is not None
    before = _current(world.a, sid, "admission_no")[source]
    again = [rows[0], [numbers[0].lower() if c == numbers[0] else c for c in rows[1]]]
    assert numbers[0].lower() != numbers[0]
    batch_id = S.imported(admin_engine, world.a, S.xlsx_bytes(again), source=source)
    (row,) = S.rows(admin_engine, batch_id)
    assert (row["status"], row["action"], row["student_id"]) == ("committed", "update", sid)
    after = _current(world.a, sid, "admission_no")[source]
    assert (after.value_id, after.value) == (before.value_id, numbers[0])


# --- what a revert cannot bring back (FR-IMP-036) ------------------------------------------------


def _assert_untouched(admin: Engine, school: Any, batch_id: uuid.UUID, sid: uuid.UUID) -> None:
    assert S.batch(admin, batch_id)["status"] == "committed"
    assert (
        S.count(
            admin,
            "SELECT count(*) FROM sis.attribute_values WHERE import_batch_id = :b "
            "AND verification_status = 'unverified' AND superseded_by IS NULL",
            b=batch_id,
        )
        == 2
    )
    assert _current(school, sid, "nationality")["udise_plus"].verification_status == "unverified"


def test_FR_IMP_036_revert_says_when_the_earlier_evidence_is_gone(
    world: Any, admin_engine: Engine
) -> None:
    sid, number = _existing(admin_engine, world.a)
    owner = world.a.people["owner"].user_id
    scan = X.register_scan(admin_engine, world.a.tenant_id, owner, X.page_png([]))
    ctx = S.SW.admin_ctx(world.a)
    with tenant_session(world.a.tenant_id, ctx.user_id) as s:
        students.record_value(
            s, ctx, sid, "mother_tongue", "udise_plus", "Telugu", evidence_document_id=scan
        )
    sheet = [["Admission Number", "Mother Tongue", "Nationality"], [number, "Urdu", "Indian"]]
    batch_id = S.imported(admin_engine, world.a, S.xlsx_bytes(sheet), source="udise_plus")
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE kb.document_versions SET status = 'quarantined' WHERE document_id = :d"),
            {"d": scan},
        )
    with pytest.raises(Conflict) as err:
        _revert(world.a, batch_id)
    assert err.value.code == "import_restore_evidence_unavailable"
    _assert_untouched(admin_engine, world.a, batch_id, sid)
    assert _current(world.a, sid, "mother_tongue")["udise_plus"].value == "Urdu"


def test_FR_IMP_036_revert_says_when_the_earlier_pen_is_on_another_record(
    world: Any, admin_engine: Engine
) -> None:
    sid, number = _existing(admin_engine, world.a)
    other, _ = _existing(admin_engine, world.a)
    old, new = (str(10**10 + uuid.uuid4().int % 10**10) for _ in range(2))
    ctx = S.SW.admin_ctx(world.a)
    with tenant_session(world.a.tenant_id, ctx.user_id) as s:
        students.record_value(s, ctx, sid, "udise_pen", "udise_plus", old)
    sheet = [["Admission Number", "UDISE PEN", "Nationality"], [number, new, "Indian"]]
    batch_id = S.imported(admin_engine, world.a, S.xlsx_bytes(sheet), source="udise_plus")
    assert _current(world.a, sid, "udise_pen")["udise_plus"].value == new
    with tenant_session(world.a.tenant_id, ctx.user_id) as s:
        students.record_value(s, ctx, other, "udise_pen", "udise_plus", old)
    with pytest.raises(Conflict) as err:
        _revert(world.a, batch_id)
    assert err.value.code == "import_restore_id_in_use"
    assert old not in str(err.value)
    _assert_untouched(admin_engine, world.a, batch_id, sid)


def test_FR_IMP_036_any_other_refusal_is_a_stated_conflict_too() -> None:
    refused = ValidationFailed([{"field": "value", "code": "digits11_required"}])
    assert students._restore_refused(refused).code == "import_restore_value_refused"


# --- withdrawn values stay withdrawn (FR-IMP-037) ------------------------------------------------


def test_FR_IMP_037_a_value_withdrawn_by_a_revert_cannot_be_verified_again(
    world: Any, admin_engine: Engine
) -> None:
    sid, number = _existing(admin_engine, world.a)
    sheet = [["Admission Number", "Mother Tongue", "Remarks"], [number, "Telugu", ""]]
    batch_id = S.imported(admin_engine, world.a, S.xlsx_bytes(sheet), source="udise_plus")
    value_id = _current(world.a, sid, "mother_tongue")["udise_plus"].value_id
    _revert(world.a, batch_id)
    ctx = S.SW.admin_ctx(world.a)
    with (
        tenant_session(world.a.tenant_id, ctx.user_id) as s,
        pytest.raises(Conflict) as err,
    ):
        students.verify_value(s, ctx, sid, value_id)
    assert err.value.code == "value_withdrawn"
    assert _current(world.a, sid, "mother_tongue")["udise_plus"].verification_status == "rejected"
    # Still so after a second import over it was undone too (the value is recorded back).
    sheet[1][1] = "Urdu"
    _revert(world.a, S.imported(admin_engine, world.a, S.xlsx_bytes(sheet), source="udise_plus"))
    back = _current(world.a, sid, "mother_tongue")["udise_plus"]
    assert (back.value, back.verification_status) == ("Telugu", "rejected")
    with (
        tenant_session(world.a.tenant_id, ctx.user_id) as s,
        pytest.raises(Conflict) as err,
    ):
        students.verify_value(s, ctx, sid, back.value_id)
    assert err.value.code == "value_withdrawn"
    # Recording it again is the way back.
    with tenant_session(world.a.tenant_id, ctx.user_id) as s:
        students.record_value(s, ctx, sid, "mother_tongue", "udise_plus", "Telugu")
    again = _current(world.a, sid, "mother_tongue")["udise_plus"]
    with tenant_session(world.a.tenant_id, ctx.user_id) as s:
        assert students.verify_value(s, ctx, sid, again.value_id).verification_status == "verified"


def test_FR_IMP_037_a_value_a_person_rejected_can_still_be_verified(
    world: Any, admin_engine: Engine
) -> None:
    sid, number = _existing(admin_engine, world.a)
    sheet = [["Admission Number", "Mother Tongue", "Remarks"], [number, "Telugu", ""]]
    S.imported(admin_engine, world.a, S.xlsx_bytes(sheet), source="udise_plus")
    value_id = _current(world.a, sid, "mother_tongue")["udise_plus"].value_id
    ctx = S.SW.admin_ctx(world.a)
    with tenant_session(world.a.tenant_id, ctx.user_id) as s:
        students.verify_value(s, ctx, sid, value_id, "rejected")
        assert students.verify_value(s, ctx, sid, value_id).verification_status == "verified"


# --- a register photo checked since (FR-IMP-038) -------------------------------------------------


def test_FR_IMP_038_revert_refused_when_a_confirmed_register_photo_uses_its_values(
    world: Any, admin_engine: Engine
) -> None:
    """The register had no father's name; the import added it and a photo row confirmed since
    kept that value (FR-IMP-023). Withdrawing it would take it from a page a person checked."""
    head = ["Admission Number", "Student Name", "Date of Birth"]
    number, name = S.adm(), f"Synthetica Photo {W.unique()}"
    S.imported(admin_engine, world.a, S.xlsx_bytes([head, [number, name, "2012-06-15"]]))
    sid = S.student_by_adm(admin_engine, world.a.tenant_id, number)
    assert sid is not None
    father = "Synthetica Father Rao"
    sheet = [["Admission Number", "Father Name", "Remarks"], [number, father, ""]]
    batch_id = S.imported(admin_engine, world.a, S.xlsx_bytes(sheet))
    untouched = S.imported(
        admin_engine,
        world.a,
        S.xlsx_bytes(
            [["Admission Number", "Mother Name", "Remarks"], [number, "Synthetica Mother Devi", ""]]
        ),
    )
    value_id = _current(world.a, sid, "father_name")["admission_register"].value_id
    item_id = X.pending_item(admin_engine, world.a, name=name, admission_no=number)
    ctx = S.ctx(world.a, "principal")
    with tenant_session(world.a.tenant_id, ctx.user_id) as s:
        # The page read the admission number in lower case: no change either (FR-IMP-035).
        out = extraction.confirm_item(
            s,
            ctx,
            item_id,
            ItemConfirm(
                student_id=sid, fields={"admission_no": number.lower(), "father_name": father}
            ),
        )
    assert value_id in X.row_of(admin_engine, "sis.extraction_items", out.id)["value_ids"]
    with pytest.raises(Conflict) as err:
        _revert(world.a, batch_id)
    assert err.value.code == "import_has_dependents"
    assert S.batch(admin_engine, batch_id)["status"] == "committed"
    kept = _current(world.a, sid, "father_name")["admission_register"]
    assert (kept.value_id, kept.verification_status) == (value_id, "unverified")
    # An import whose values the row does not use can still be undone.
    assert _revert(world.a, untouched).status == "reverted"


# --- a withdrawn value is not the register value (FR-IMP-042) ------------------------------------


def _mothers(number: str, name: str) -> bytes:
    data: bytes = S.xlsx_bytes([["Adm No", "Mother Name", "Remark"], [number, name, "x"]])
    return data


def _record(school: Any, sid: uuid.UUID, key: str, value: str) -> Any:
    with tenant_session(school.tenant_id, school.people["office_admin"].user_id) as s:
        return students.record_value(s, S.ctx(school), sid, key, "admission_register", value)


def test_FR_IMP_042_a_value_withdrawn_by_an_undo_can_be_recorded_again(
    world: Any, admin_engine: Engine
) -> None:
    sid, number = _existing(admin_engine, world.a)  # the class list has no mother's name
    batch = S.imported(admin_engine, world.a, _mothers(number, "Synthetica Wrong"))
    _revert(world.a, batch)
    withdrawn = _current(world.a, sid, "mother_name")["admission_register"]
    assert withdrawn.verification_status == "rejected"

    _record(world.a, sid, "mother_name", "Synthetica Right")
    now = _current(world.a, sid, "mother_name")["admission_register"]
    assert (now.value, now.verification_status) == ("Synthetica Right", "unverified")
    kept = S.count(
        admin_engine,
        "SELECT count(*) FROM sis.attribute_values WHERE id = :i AND superseded_by = :n",
        i=withdrawn.value_id,
        n=now.value_id,
    )
    assert kept == 1  # the history keeps the withdrawn value
    # From here on it is the register value: a change needs a request (invariant 6).
    with pytest.raises(students.IdentityChangeRequired):
        _record(world.a, sid, "mother_name", "Synthetica Other")


def test_FR_IMP_042_the_corrected_file_can_be_imported_and_undone_again(
    world: Any, admin_engine: Engine
) -> None:
    sid, number = _existing(admin_engine, world.a)
    for name in ("Synthetica Wrong", "Synthetica Right", "Synthetica Right"):
        batch = S.imported(admin_engine, world.a, _mothers(number, name))
        now = _current(world.a, sid, "mother_name")["admission_register"]
        assert (now.value, now.verification_status) == (name, "unverified")
        _revert(world.a, batch)
        gone = _current(world.a, sid, "mother_name")["admission_register"]
        assert gone.verification_status == "rejected"


def test_FR_IMP_042_a_value_that_ever_stood_keeps_the_change_request(
    world: Any, admin_engine: Engine
) -> None:
    """A withdrawn row lifts nothing when any other register value was ever recorded there, and
    a value nobody withdrew is untouched."""
    sid, number = _existing(admin_engine, world.a)
    with pytest.raises(students.IdentityChangeRequired):
        _record(world.a, sid, "full_name", "Synthetica Other Name")
    batch = S.imported(admin_engine, world.a, _mothers(number, "Synthetica Wrong"))
    _revert(world.a, batch)
    current = _current(world.a, sid, "mother_name")["admission_register"]
    # A confirmed value in the history beside the withdrawn one.
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO sis.attribute_values (id, tenant_id, student_id, attribute_key, "
                "source, value_text, value_norm, verification_status, verified_by, verified_at, "
                "recorded_by, superseded_by) VALUES (:i, :t, :s, 'mother_name', "
                "'admission_register', 'Synthetica Stood', 'synthetica stood', 'verified', :u, "
                "now(), :u, :by)"
            ),
            {
                "i": uuid.uuid4(),
                "t": world.a.tenant_id,
                "s": sid,
                "u": world.a.people["owner"].user_id,
                "by": current.value_id,
            },
        )
    with pytest.raises(students.IdentityChangeRequired):
        _record(world.a, sid, "mother_name", "Synthetica Right")
    again = S.start(admin_engine, world.a, _mothers(number, "Synthetica Right"))
    (row,) = S.rows(admin_engine, again)
    assert [(e["field"], e["code"]) for e in row["errors"]] == [
        ("mother_name", "identity_change_required")
    ]
