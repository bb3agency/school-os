"""Typing a child in at the counter: register columns, parents in one step, the same-child and
same-family check, several details at once (FR-FIT-001..009). Synthetic data only."""

from __future__ import annotations

import random
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.students import service as students
from app.students.schemas import GuardianCreate

pytestmark = pytest.mark.db
SW = sys.modules["sos_test_student_world"]
BASE = "/api/v1/students"
RNG = random.Random(uuid.uuid4().int)
REGISTER = "admission_register"


def mobile() -> str:
    return "9" + "".join(str(RNG.randint(0, 9)) for _ in range(9))


def letters(n: int = 7) -> str:
    return "".join(RNG.choice("bcdfgklmnprstv") + RNG.choice("aeiou") for _ in range(n)).title()


def values(**given: str) -> list[dict[str, str]]:
    return [{"attribute_key": k, "source": REGISTER, "value": v} for k, v in given.items()]


def create(api: Any, who: Any, given: dict[str, str], **extra: Any) -> Any:
    return api.call(who, "POST", BASE, json={"values": values(**given), **extra})


def test_FR_FIT_001_the_columns_of_the_admission_register_are_recorded(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    admin = world.person("office_admin")
    given = {
        "full_name": f"Synthetica {letters()}",
        "admission_class": "UKG",
        "identification_mark_1": "A mole on the right cheek",
        "identification_mark_2": "A scar on the left knee",
        "previous_school": "Synthetic Vidya Nilayam, Guntur",
        "previous_class": "LKG",
        "previous_tc_no": "112/2025-26",
        "previous_tc_date": "2026-04-23",
        "village": "Synthapuram",
        "exam_medium": "english",
        "community": "bc_b",
        "blood_group": "ab_neg",
    }
    made = create(api, admin, given)
    assert made.status_code == 201, made.text
    sid = made.json()["id"]
    canonical = made.json()["canonical"]
    for key, value in given.items():
        assert canonical[key]["source"] == REGISTER
        # FR-FIT-002: community and blood group are restricted, the rest is not.
        assert canonical[key]["value"] == ("••••" if key in ("community", "blood_group") else value)
    with admin_engine.connect() as c:
        plain: int = c.execute(
            text(
                "SELECT count(*) FROM sis.attribute_values WHERE student_id = :s AND attribute_key "
                "IN ('community', 'blood_group') AND (value_text IS NOT NULL OR value_norm IS NOT "
                "NULL OR value_ciphertext IS NULL)"
            ),
            {"s": sid},
        ).scalar_one()
    assert plain == 0, "restricted values are stored encrypted only"
    clerk = api.call(world.person("office_staff"), "GET", f"{BASE}/{sid}").json()
    assert not {"community", "blood_group"} & clerk["canonical"].keys()
    assert clerk["canonical"]["village"]["value"] == "Synthapuram"
    bad = create(api, admin, {"full_name": "Synthetica Bad", "community": "bc"})
    assert bad.status_code == 422


def test_FR_FIT_005_next_number_and_parents_are_saved_with_the_child(world: Any, api: Any) -> None:
    admin, clerk = world.person("office_admin"), world.person("office_staff")
    prefix = f"N{letters(3).upper()}/"
    create(api, admin, {"full_name": "Synthetica One", "admission_no": f"{prefix}0099"})
    proposal = api.call(clerk, "GET", f"{BASE}/next-admission-number")
    assert (proposal.status_code, proposal.json()) == (200, {"admission_no": f"{prefix}0100"})
    assert (
        api.call(world.person("class_teacher"), "GET", f"{BASE}/next-admission-number").status_code
        == 403
    )

    made = create(
        api,
        clerk,
        {"full_name": f"Synthetica {letters()}", "admission_no": f"{prefix}0100"},
        guardians=[
            {
                "relationship": "father",
                "full_name": "Synthetic Rao",
                "phone": mobile(),
                "is_primary": True,
            },
            {
                "relationship": "guardian",
                "relation_detail": "Grandmother",
                "full_name": "Synthetic Amma",
            },
        ],
    )
    assert made.status_code == 201, made.text
    sid = made.json()["id"]
    parents = api.call(admin, "GET", f"{BASE}/{sid}/guardians").json()
    assert [
        (p["full_name"], p["relation_detail"], p["is_primary"], p["has_phone"]) for p in parents
    ] == [
        ("Synthetic Rao", None, True, True),
        ("Synthetic Amma", "Grandmother", False, False),
    ]
    # The version answered is the one to edit with.
    saved = api.call(
        clerk,
        "POST",
        f"{BASE}/{sid}/details",
        json={"values": values(village="Synthapuram")},
        headers={"If-Match": f'W/"{made.json()["version"]}"'},
    )
    assert saved.status_code == 201, saved.text


def test_FR_FIT_005_one_refused_parent_saves_nothing(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    clerk = world.person("office_staff")
    number = f"X{letters(4).upper()}1"
    refused = create(
        api,
        clerk,
        {"full_name": "Synthetica Half", "admission_no": number},
        guardians=[
            {"relationship": "father", "full_name": "Synthetic Rao"},
            {"relationship": "mother", "full_name": "Synthetic Devi", "phone": "12345678"},
        ],
    )
    assert refused.status_code == 422
    assert refused.json()["errors"][0]["field"] == "guardians.1.phone"
    with admin_engine.connect() as c:
        found: int = c.execute(
            text("SELECT count(*) FROM sis.students WHERE admission_no = :n"), {"n": number}
        ).scalar_one()
    assert found == 0


def test_FR_FIT_006_the_same_child_is_named_and_twins_are_not(world: Any, api: Any) -> None:
    clerk = world.person("office_staff")
    name, father = f"{letters()} Venkata Sai", f"{letters()} Ramana"
    first = create(api, clerk, {"full_name": name, "father_name": father, "dob": "2015-06-14"})
    sid = first.json()["id"]
    api.call(
        clerk,
        "PATCH",
        f"{BASE}/{sid}",
        json={"status": "left"},
        headers={"If-Match": f'W/"{first.json()["version"]}"'},
    )

    def check(**body: Any) -> Any:
        res = api.call(clerk, "POST", f"{BASE}/entry-check", json=body)
        assert res.status_code == 200, res.text
        return res.json()["same_child"]

    found = check(full_name=name.upper(), dob="2015-06-14")
    assert [(c["student_id"], c["status"], c["reason"]) for c in found] == [
        (sid, "left", "birth_date")
    ]
    assert [c["reason"] for c in check(full_name=name, father_name=father)] == ["father"]
    assert check(full_name=name, dob="2015-06-14", student_id=sid) == [], "not the record itself"
    # A twin has the same birthday and the same father and another name.
    assert check(full_name=f"{letters()} Lakshmi", dob="2015-06-14", father_name=father) == []
    assert check(full_name=name) == [], "a name alone is no reason to stop anybody"


def test_FR_FIT_007_a_brother_is_found_by_the_number_and_linked_to_the_same_parents(
    world: Any, api: Any
) -> None:
    clerk = world.person("office_staff")
    phone = mobile()
    father, mother = f"{letters()} Rao", f"{letters()} Devi"
    first = create(
        api,
        clerk,
        {"full_name": f"{letters()} Anil", "father_name": father, "mother_name": mother},
        guardians=[
            {"relationship": "father", "full_name": father, "phone": phone, "is_primary": True},
            {"relationship": "mother", "full_name": mother},
        ],
    ).json()["id"]
    answer = api.call(
        clerk, "POST", f"{BASE}/entry-check", json={"phones": [f"+91 {phone[:5]} {phone[5:]}"]}
    )
    assert phone not in answer.text
    (family,) = answer.json()["families"]
    assert family["reason"] == "phone"
    assert [c["student_id"] for c in family["children"]] == [first]
    assert [p["full_name"] for p in family["parents"]] == [father, mother]
    by_names = api.call(
        clerk, "POST", f"{BASE}/entry-check", json={"father_name": father, "mother_name": mother}
    ).json()["families"]
    assert [f["reason"] for f in by_names] == ["parents_names"]
    half = api.call(
        clerk, "POST", f"{BASE}/entry-check", json={"father_name": father, "phones": ["984806"]}
    )
    assert half.json() == {"same_child": [], "families": []}

    second = create(
        api,
        clerk,
        {"full_name": f"{letters()} Sunil"},
        guardians=[
            {
                "relationship": p["relationship"],
                "guardian_id": p["guardian_id"],
                "is_primary": p["is_primary"],
            }
            for p in family["parents"]
        ],
    )
    assert second.status_code == 201, second.text
    parents = api.call(clerk, "GET", f"{BASE}/{second.json()['id']}/guardians").json()
    assert [[c["student_id"] for c in p["other_children"]] for p in parents] == [[first], [first]]


def test_FR_QA5_032_parents_the_child_has_already_are_not_offered_again(
    world: Any, api: Any
) -> None:
    """The father was linked, the mother was not: one press linked the family, the father was
    refused (409) and the mother never reached."""
    clerk = world.person("office_staff")
    phone = mobile()
    made = create(
        api,
        clerk,
        {"full_name": f"{letters()} Anil"},
        guardians=[
            {"relationship": "father", "full_name": f"{letters()} Rao", "phone": phone},
            {"relationship": "mother", "full_name": f"{letters()} Devi"},
        ],
    ).json()["id"]
    father, mother = (
        p["id"]
        for p in sorted(
            api.call(clerk, "GET", f"{BASE}/{made}/guardians").json(),
            key=lambda p: p["relationship"],
        )
    )
    older = create(
        api,
        clerk,
        {"full_name": f"{letters()} Sunil"},
        guardians=[{"relationship": "father", "guardian_id": father}],
    ).json()["id"]

    def offered() -> list[list[str]]:
        answer = api.call(
            clerk, "POST", f"{BASE}/entry-check", json={"phones": [phone], "student_id": older}
        )
        return [[p["guardian_id"] for p in f["parents"]] for f in answer.json()["families"]]

    assert offered() == [[mother]]
    linked = api.call(
        clerk,
        "POST",
        f"{BASE}/{older}/guardians",
        json={"relationship": "mother", "guardian_id": mother},
    )
    assert linked.status_code == 201, linked.text
    assert offered() == []


def test_FR_FIT_007_another_schools_family_and_a_teacher_see_nothing(world: Any, api: Any) -> None:
    clerk = world.person("office_staff")
    phone = mobile()
    theirs = SW.create(world.b, name="Synthetica Alone", section_key="section_9a")
    owner = world.b.people["owner"]
    ctx = SW.ctx_for(world.b.tenant_id, owner, "office_admin")
    with tenant_session(world.b.tenant_id, owner.user_id) as db:
        students.add_guardian(
            db,
            ctx,
            theirs,
            GuardianCreate(relationship="mother", full_name="Synthetic Devi", phone=phone),
        )
    found = api.call(clerk, "POST", f"{BASE}/entry-check", json={"phones": [phone]})
    assert found.json() == {"same_child": [], "families": []}
    details = api.call(
        clerk,
        "POST",
        f"{BASE}/{theirs}/details",
        json={"values": values(village="Synthapuram")},
        headers={"If-Match": 'W/"1"'},
    )
    assert details.status_code == 404
    teacher = world.person("class_teacher")
    assert (
        api.call(teacher, "POST", f"{BASE}/entry-check", json={"phones": [phone]}).status_code
        == 403
    )


def test_FR_FIT_008_several_details_are_recorded_together_or_not_at_all(
    world: Any, api: Any
) -> None:
    clerk = world.person("office_staff")
    made = create(api, clerk, {"full_name": f"Synthetica {letters()}"}).json()
    sid, url = made["id"], f"{BASE}/{made['id']}/details"
    match = {"If-Match": f'W/"{made["version"]}"'}
    body = {
        "values": values(village="Synthapuram", identification_mark_1="A mole", religion="Hindu")
    }
    assert api.call(clerk, "POST", url, json=body).status_code == 400, "If-Match is required"
    wrong = {"values": [*body["values"], *values(exam_medium="latin")]}
    refused = api.call(clerk, "POST", url, json=wrong, headers=match)
    assert refused.status_code == 422
    assert refused.json()["errors"][0]["field"] == "values.3.value"
    assert "village" not in api.call(clerk, "GET", f"{BASE}/{sid}").json()["canonical"]

    saved = api.call(clerk, "POST", url, json=body, headers=match)
    assert (saved.status_code, saved.json()["recorded"]) == (201, 3), saved.text
    assert api.call(clerk, "POST", url, json=body, headers=match).status_code == 412
    now = {"If-Match": f'W/"{saved.json()["student_version"]}"'}
    again = api.call(clerk, "POST", url, json=body, headers=now)
    assert again.json()["recorded"] == 0, "the same again changes nothing"
    # The register's name is there already: correcting it needs a second person.
    name = {"values": values(full_name="Synthetica Other")}
    res = api.call(clerk, "POST", url, json=name, headers=now)
    assert (res.status_code, res.json()["code"]) == (403, "identity_change_required")
    assert (
        api.call(world.person("class_teacher"), "POST", url, json=body, headers=now).status_code
        == 403
    )


def test_FR_FIT_009_a_guardian_says_who_they_are(world: Any, api: Any) -> None:
    clerk = world.person("office_staff")
    sid = create(api, clerk, {"full_name": f"Synthetica {letters()}"}).json()["id"]
    url = f"{BASE}/{sid}/guardians"
    wrong = api.call(
        clerk,
        "POST",
        url,
        json={"relationship": "father", "relation_detail": "Uncle", "full_name": "S Rao"},
    )
    assert (wrong.status_code, wrong.json()["errors"][0]["code"]) == (422, "only_for_guardian")
    made = api.call(
        clerk,
        "POST",
        url,
        json={"relationship": "guardian", "relation_detail": "Uncle", "full_name": "S Rao"},
    ).json()
    assert made["relation_detail"] == "Uncle"

    def patch(version: int, body: dict[str, Any]) -> Any:
        return api.call(
            clerk, "PATCH", f"{url}/{made['id']}", json=body, headers={"If-Match": f'W/"{version}"'}
        ).json()

    renamed = patch(made["version"], {"relation_detail": "Mother's brother"})
    assert renamed["relation_detail"] == "Mother's brother"
    father = patch(renamed["version"], {"relationship": "father"})
    assert (father["relationship"], father["relation_detail"]) == ("father", None)
