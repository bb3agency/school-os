"""Journey Y1-1: one whole school year of the office, the exam coordinator and the principal
(wave Y1, D111; FR-YEAR-001..FR-YEAR-011). Synthetic data only (invariant 11).

A State Board school of its own with Classes VI to X (the class list is the default one, up to
XII) lives from the second month to the first weeks of the next year, each step on what the
earlier months left behind:

1. Set-up, a unit test, a late admission and the entry page that has to say when it is done.
2. A child leaves with a TC in September, another in December; the half-yearly report cards, a
   mark corrected after the approval, the cards generated again.
3. The child of September comes back in January; a TC is cancelled because the family stays.
4. Final results, the next year, the promotion: wrong the first time and undone although two
   families left meanwhile; then right.
5. The holidays: a TC and a bonafide certificate between the two years.
6. The new year has begun: a TC for a child who never came back, last year's marks corrected and
   last year's report card generated again, and what a class teacher still reaches.

No clock is moved: the first year ended three weeks ago and the second begins in ten days, so
today is in the holidays and the year is recorded with its own dates. For step 6 the second
year's first day is put into the past in the database, as if two weeks had gone by.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import re
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core import pdf

pytestmark = pytest.mark.db

_HERE = Path(__file__).resolve()


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# The exams journey has the helpers of every journey here: the eager outbox, the PDF stand-in.
J = _load("sos_test_journey_exams", _HERE.with_name("test_journey_exams.py"))
W, SW, ok, drain = J.W, J.SW, J.ok, J.drain

TODAY: dt.date = J.today()
Y1_ENDS = TODAY - dt.timedelta(days=21)
Y2_STARTS = TODAY + dt.timedelta(days=10)
# A year's label carries the calendar year it starts in, so the two start in different ones.
Y1_STARTS = min(Y1_ENDS - dt.timedelta(days=314), dt.date(Y2_STARTS.year - 1, 12, 31))
CLASSES = ("VI", "VII", "VIII", "IX", "X")
PER_CLASS = 6


def day(n: int) -> dt.date:
    """The ``n``-th day of the first year."""
    return Y1_STARTS + dt.timedelta(days=n)


def label(starts: dt.date) -> str:
    return f"{starts.year}-{(starts.year + 1) % 100:02d}"


class Year:
    """The school, its people and the short cuts of the walk."""

    def __init__(self, admin: Engine, api: Any) -> None:
        self.admin, self.api = admin, api
        self.school = W.School(W.provision_school())
        self.tenant_id: uuid.UUID = self.school.tenant_id
        for key, role in (
            ("owner", "owner"),
            ("office", "office_admin"),
            ("principal", "principal"),
            ("exam", "exam_coordinator"),
        ):
            self.school.people[key] = W.add_member(
                admin, self.tenant_id, [role], display_name=f"Synthetic {key.title()}"
            )
        self.y1 = self.y2 = ""
        self.classes: dict[str, str] = {}
        self.sections: dict[str, str] = {}
        self.next_sections: dict[str, str] = {}
        self.subjects: dict[str, list[dict[str, Any]]] = {}
        self.kids: dict[str, list[str]] = {}
        self.exams: dict[str, str] = {}
        self._admission = 1000

    def call(self, who: str, method: str, path: str, **kw: Any) -> Any:
        if method != "GET":
            kw["headers"] = {**J._key(), **kw.get("headers", {})}
        return self.api.call(self.school.people[who], method, f"/api/v1{path}", **kw)

    def do(self, who: str, method: str, path: str, **kw: Any) -> Any:
        res = self.call(who, method, path, **kw)
        assert res.status_code < 300, res.text
        return res.json()

    def admit(self, klass: str, name: str, **extra: Any) -> str:
        self._admission += 1
        admitted = extra.pop("admitted", Y1_STARTS - dt.timedelta(days=365))
        values = {
            "admission_no": str(self._admission),
            "full_name": name,
            "dob": "2013-03-14",
            "gender": "female",
            "father_name": "Synthetic Father",
            "mother_name": "Synthetic Mother",
            "admission_date": admitted.isoformat(),
        }
        out = self.do(
            "office",
            "POST",
            "/students",
            json={
                "section_id": self.sections[klass],
                "status": "active",
                "values": [
                    {"attribute_key": k, "source": "admission_register", "value": v}
                    for k, v in values.items()
                ],
                **extra,
            },
        )
        return str(out["id"])

    def status(self, student: str, status: str, left_on: dt.date | None = None) -> None:
        record = self.call("office", "GET", f"/students/{student}")
        body = {"status": status, **({"left_on": left_on.isoformat()} if left_on else {})}
        self.do(
            "office",
            "PATCH",
            f"/students/{student}",
            json=body,
            headers={"If-Match": record.headers["ETag"]},
        )

    def marks(self, klass: str, exam: str, *, skip: tuple[str, ...] = ()) -> None:
        path = f"/sections/{self.sections[klass]}/exams/{self.exams[exam]}/marks"
        entries = [
            {
                "student_id": row["student"]["student_id"],
                "subject": s["name"],
                "subject_id": s["id"],
                "max_marks": "80",
                "marks": str(30 + (i * 5 + j * 3) % 45),
            }
            for i, row in enumerate(self.do("exam", "GET", path)["students"])
            if row["student"]["student_id"] not in skip
            for j, s in enumerate(self.subjects[klass])
        ]
        self.do("exam", "POST", path, json={"entries": entries})

    def correct(self, klass: str, exam: str, student: str, subject: str, marks: str) -> Any:
        """The principal unlocks, the exam coordinator corrects one mark and locks again."""
        self.do(
            "principal", "POST", f"/exams/{self.exams[exam]}/unlock", json={"reason": "Retotal"}
        )
        path = f"/sections/{self.sections[klass]}/exams/{self.exams[exam]}/marks"
        grid = {r["student"]["student_id"]: r for r in self.do("exam", "GET", path)["students"]}
        assert student in grid, f"{len(grid)} students in the marks grid of {klass}"
        ref = next(s for s in self.subjects[klass] if s["name"] == subject)
        old = next(m for m in grid[student]["marks"] if m["subject"] == subject)
        entry = {
            "student_id": student,
            "subject": subject,
            "subject_id": ref["id"],
            "max_marks": old["max_marks"],
            "marks": marks,
            "expected_version": old["version"],
        }
        out = self.do("exam", "POST", path, json={"entries": [entry], "reason": "Retotal"})
        self.do("exam", "POST", f"/exams/{self.exams[exam]}/lock")
        return out

    def cards(self, klass: str, period: str) -> dict[str, Any]:
        """Generate, approve and print a section's report cards; the batch afterwards."""
        path = f"/sections/{self.sections[klass]}/report-cards"
        ready = self.do("exam", "GET", f"{path}/readiness", params={"period": period})
        assert ready["ready"] is True, ready
        batch = self.do("exam", "POST", path, json={"period": period})
        base = f"/report-card-batches/{batch['id']}"
        self.do("principal", "POST", f"{base}/approve", headers=J._ifm(batch["version"]))
        drain(self.admin, self.tenant_id)
        done: dict[str, Any] = self.do("exam", "GET", base)
        assert done["pdfs_ready"] == done["cards"] == len(done["items"]), done
        return done

    def tc(self, student: str, left_on: dt.date, **inputs: str) -> dict[str, Any]:
        body = {
            "certificate_type": "transfer",
            "inputs": {
                "leaving_date": left_on.isoformat(),
                "leaving_reason": "parent_transferred",
                "promotion": "promoted",
                "conduct": "good",
                **inputs,
            },
        }
        asked = self.do("office", "POST", f"/students/{student}/certificates", json=body)
        path = f"/certificates/{asked['id']}"
        draft = self.do("principal", "GET", path)
        out: dict[str, Any] = self.do(
            "principal",
            "POST",
            f"{path}/approve",
            json={"draft_sha256": draft["draft_sha256"]},
            headers=J._ifm(draft["version"]),
        )
        assert out["status"] == "issued", out
        return out

    def enrolments(self, student: str) -> list[tuple[str, str]]:
        rows = self.do("office", "GET", f"/students/{student}/enrollments")
        names = {v: f"{k} now" for k, v in self.sections.items()}
        names.update({v: f"{k} next" for k, v in self.next_sections.items()})
        return [(names[r["section_id"]], r["status"]) for r in rows]


def details(certificate: dict[str, Any]) -> dict[str, str]:
    return {line["key"]: line["value"] for line in certificate["content"]["details"]}


def names(batch: dict[str, Any]) -> set[str]:
    return {card["student"]["student_id"] for card in batch["items"]}


@pytest.fixture
def year(api: Any, admin_engine: Engine) -> Iterator[Year]:
    SW.configure_keyring()
    J.D.memory_store()
    pdf.set_renderer(J.FakeRenderer())
    try:
        yield Year(admin_engine, api)
    finally:
        pdf.set_renderer(None)


# --- the year -------------------------------------------------------------------------------------


def step_1_set_up_and_first_test(y: Year) -> None:
    y.y1 = y.do(
        "owner",
        "POST",
        "/academic-years",
        json={
            "label": label(Y1_STARTS),
            "starts_on": Y1_STARTS.isoformat(),
            "ends_on": Y1_ENDS.isoformat(),
            "is_current": True,
        },
    )["id"]
    y.do("owner", "POST", "/classes/defaults")
    listed = y.do("owner", "GET", "/classes", params={"limit": 50})["data"]
    y.classes = {c["code"]: c["id"] for c in listed}
    assert {"XI", "XII"} <= set(y.classes)  # a school up to Class X keeps the default list
    teacher = W.add_member(y.admin, y.tenant_id, ["class_teacher"], display_name="Synthetic Anitha")
    y.school.people["ct"] = teacher
    for code in CLASSES:
        y.sections[code] = y.do(
            "owner",
            "POST",
            "/sections",
            json={"academic_year_id": y.y1, "class_id": y.classes[code], "name": "A"},
        )["id"]
    scopes = {"scopes": [{"type": "section", "ref": y.sections["VIII"]}]}
    y.do("owner", "PUT", f"/users/{teacher.user_id}/scopes", json=scopes, headers=J._ifm(1))
    body = {"class_ids": [y.classes[c] for c in CLASSES], "board": "BSEAP"}
    y.do("owner", "POST", f"/academic-years/{y.y1}/subjects/defaults", json=body)
    for code in CLASSES:
        path = f"/academic-years/{y.y1}/subjects?class_id={y.classes[code]}"
        y.subjects[code] = y.do("owner", "GET", path)["classes"][0]["subjects"]
        path = f"/academic-years/{y.y1}/classes/{y.classes[code]}/assessment-scheme"
        y.do("exam", "PUT", path, json={"scheme_key": "bseap-cce"})
        y.kids[code] = [y.admit(code, f"Synthetica {code} {i}") for i in range(PER_CLASS)]
    pattern = {"weekly_off": [6], "saturdays_off": []}
    y.do("owner", "PUT", f"/academic-years/{y.y1}/calendar", json=pattern)

    exam = {"scheme_key": "bseap-cce", "exam_type": "FA1", "name": "Unit test 1"}
    exam["held_on"] = day(30).isoformat()
    y.exams["FA1"] = y.do("exam", "POST", "/exams", json=exam)["id"]
    for code in CLASSES:
        y.marks(code, "FA1")
    # Two weeks later a girl joins Class VI. She missed nothing.
    y.kids["late"] = [y.admit("VI", "Synthetica Late", admitted=day(45))]


def step_2_the_entry_page_says_done(y: Year) -> None:
    """FR-YEAR-005: the classes of the school do not have the same subjects, and nobody waits for
    the marks of a child who was not there yet. Every section used to stay "partly entered"."""
    page = y.do("exam", "GET", f"/completeness/exams/{y.exams['FA1']}")
    assert (page["sections"], page["complete"], page["partial"]) == (5, 5, 0), page
    six = next(r for r in page["rows"] if r["label"] == "VI-A")
    assert six["students"] == PER_CLASS
    other = next(c for c in six["subjects"] if c["subject"] == "Biological Science")
    assert other == {"subject": "Biological Science", "entered": 0, "status": "not_taught"}
    # A subject the class has and nobody typed is still missing.
    y.exams["X"] = y.do(
        "exam", "POST", "/exams", json={"name": "Slip test", "held_on": day(31).isoformat()}
    )["id"]
    everything = y.subjects["IX"]
    y.subjects["IX"] = everything[:-1]
    y.marks("IX", "X")
    y.subjects["IX"] = everything
    y.marks("X", "X")
    page = y.do("exam", "GET", f"/completeness/exams/{y.exams['X']}")
    assert {r["label"]: r["status"] for r in page["rows"]} == {
        "VI-A": "not_started",
        "VII-A": "not_started",
        "VIII-A": "not_started",
        "IX-A": "partial",
        "X-A": "complete",
    }


def step_3_leavers_and_the_half_yearly_cards(y: Year) -> None:
    for kind, n, name in (("FA2", 90, "Unit test 2"), ("SA1", 110, "Half-yearly")):
        body = {"name": name, "held_on": day(n).isoformat(), "scheme_key": "bseap-cce"}
        y.exams[kind] = y.do("exam", "POST", "/exams", json={**body, "exam_type": kind})["id"]
        for code in CLASSES:
            y.marks(code, kind)
    for kind in ("FA1", "FA2", "SA1"):
        y.do("exam", "POST", f"/exams/{y.exams[kind]}/lock")
    first = y.cards("VII", "T1")
    assert names(first) == set(y.kids["VII"])

    # VII 1 leaves with a TC, VII 2 just leaves. Then a mark of VII 0 was added up wrongly.
    back, gone = y.kids["VII"][1], y.kids["VII"][2]
    y.tc(back, day(120), promotion="not_applicable")
    y.status(gone, "left", day(130))
    y.correct("VII", "SA1", y.kids["VII"][0], "English", "77")
    again = y.cards("VII", "T1")
    # FR-YEAR-009: the two who left keep their half-yearly report card.
    assert again["generation"] == 2
    assert names(again) == set(y.kids["VII"])


def step_4_a_child_comes_back(y: Year) -> None:
    back = y.kids["VII"][1]
    y.status(back, "active")
    body = {"section_id": y.sections["VII"], "started_on": day(220).isoformat(), "roll_no": "2"}
    y.do("office", "POST", f"/students/{back}/enrollments", json=body)
    register = y.call("office", "GET", "/registers/admission-withdrawal")
    assert register.status_code == 200, register.text
    came = f"Parent transferred. Came back on {day(220):%d/%m/%Y}"
    assert came in re.sub(r"\s+", " ", register.text)  # FR-YEAR-008

    # A TC issued by mistake: the family stays, the TC is cancelled, the child back in class.
    stays = y.kids["VI"][3]
    wrong = y.tc(stays, day(240))
    y.do(
        "principal",
        "POST",
        f"/certificates/{wrong['id']}/cancel",
        json={"reason": "The family stays"},
        headers=J._ifm(wrong["version"]),
    )
    y.status(stays, "active")
    body = {"section_id": y.sections["VI"], "started_on": day(240).isoformat(), "roll_no": "4"}
    y.do("office", "POST", f"/students/{stays}/enrollments", json=body)

    # FR-YEAR-006: the whole year counts for a child with two enrolments in it, without the
    # months away. Only the days since the second one counted.
    rows = {
        r["student"]["student_id"]: r["proposal"]
        for code in ("VI", "VII")
        for r in y.do("principal", "GET", f"/sections/{y.sections[code]}/year-results")["students"]
    }
    everyone = rows[y.kids["VI"][0]]["working_days"]
    assert rows[stays]["working_days"] == everyone
    away = sum(1 for n in range(121, 220) if day(n).weekday() != 6)
    assert rows[back]["working_days"] == everyone - away
    joined_late = sum(1 for n in range(45) if day(n).weekday() != 6)
    assert rows[y.kids["late"][0]]["working_days"] == everyone - joined_late


def step_5_closing_the_year(y: Year) -> None:
    for kind, n, name in (("FA3", 180, "Unit test 3"), ("SA2", 290, "Annual exam")):
        body = {"name": name, "held_on": day(n).isoformat(), "scheme_key": "bseap-cce"}
        y.exams[kind] = y.do("exam", "POST", "/exams", json={**body, "exam_type": kind})["id"]
        for code in CLASSES:
            y.marks(code, kind)
        y.do("exam", "POST", f"/exams/{y.exams[kind]}/lock")
    detained = y.kids["IX"][4]
    for code in CLASSES:
        path = f"/sections/{y.sections[code]}/year-results"
        entries = []
        for row in y.do("principal", "GET", path)["students"]:
            sid = row["student"]["student_id"]
            entry = {"student_id": sid, "result": "promoted", "expected_version": 0}
            if sid == detained:
                entry |= {"result": "detained", "reason": "Below the bar in four subjects"}
            entries.append(entry)
        y.do("principal", "POST", path, json={"entries": entries})
    y.cards("VIII", "annual")

    y.y2 = y.do(
        "owner",
        "POST",
        "/academic-years",
        json={
            "label": label(Y2_STARTS),
            "starts_on": Y2_STARTS.isoformat(),
            "ends_on": (Y2_STARTS + dt.timedelta(days=314)).isoformat(),
        },
    )["id"]
    for code in CLASSES:
        body = {"academic_year_id": y.y2, "class_id": y.classes[code], "name": "A"}
        y.next_sections[code] = y.do("owner", "POST", "/sections", json=body)["id"]
    held = y.do("principal", "GET", f"/academic-years/{y.y1}/year-results/held-back")
    assert held["held_back_student_ids"] == [detained]


def _promote(y: Year, held: list[str]) -> dict[str, Any]:
    path = f"/academic-years/{y.y1}/promotions"
    plan: dict[str, Any] = {"to_academic_year_id": y.y2, "held_back_student_ids": held}
    preview = y.do("office", "POST", f"{path}:preview", json=plan)
    # FR-YEAR-002: Class X completes school; nobody has to archive XI and XII first.
    assert (preview["problems"], preview["can_commit"]) == ([], True)
    plan["plan_fingerprint"] = preview["plan_fingerprint"]
    run: dict[str, Any] = y.do("office", "POST", f"{path}:commit", json=plan)
    return run


def step_6_a_wrong_promotion_is_undone(y: Year) -> None:
    """FR-YEAR-001: the detained child was promoted. Meanwhile one Class X leaver has the TC and
    the family of a Class VI child moved away: the whole undo was refused for that."""
    detained, ten, six = y.kids["IX"][4], y.kids["X"][0], y.kids["VI"][5]
    run = _promote(y, [])
    assert run["counts"]["graduated"] == PER_CLASS
    y.tc(ten, Y1_ENDS, leaving_reason="course_completed")
    y.tc(six, Y1_ENDS)
    runs = y.do("office", "GET", f"/academic-years/{y.y1}/promotions")
    assert runs[0]["can_undo"] is True
    assert runs[0]["changed_student_ids"] == sorted([ten, six])
    undone = y.do("office", "POST", f"/academic-years/{y.y1}/promotions:undo")
    assert undone["changed_student_ids"] == sorted([ten, six])
    assert y.do("office", "GET", f"/students/{ten}")["status"] == "graduated"
    assert y.do("office", "GET", f"/students/{six}")["status"] == "left"
    assert y.do("office", "GET", f"/students/{y.kids['X'][1]}")["status"] == "active"
    assert y.enrolments(detained) == [("IX now", "active")]

    run = _promote(y, [detained])
    assert run["counts"] == {
        "promoted": 4 * PER_CLASS - 2,  # without VII 2, VI 5 and the detained; with the late girl
        "held_back": 1,
        "graduated": PER_CLASS - 1,
        "skipped": 0,
    }
    assert y.enrolments(detained) == [("IX next", "active"), ("IX now", "completed")]


def step_7_the_holidays(y: Year) -> None:
    """FR-YEAR-007: between the promotion and the first school day a child is still of the class
    they finished. The TC named the class they never sat in, and refused the leaving date; a
    bonafide certificate could not be issued at all."""
    this_year = label(Y1_STARTS)
    leaver, stays = y.kids["VIII"][1], y.kids["VIII"][2]
    preview = y.do(
        "office", "GET", f"/students/{leaver}/certificates/preview?certificate_type=transfer"
    )
    assert preview["class_label"] == "Class VIII A"
    assert {"key": "promotion", "value": "promoted", "source": "year_result"} in preview[
        "input_suggestions"
    ]
    issued = y.tc(leaver, TODAY - dt.timedelta(days=3))
    assert details(issued)["class_at_leaving"] == f"Class VIII A ({this_year})"
    assert y.enrolments(leaver) == [("IX next", "transferred"), ("VIII now", "completed")]

    body = {"certificate_type": "bonafide", "inputs": {"purpose": "bank_account"}}
    certificate = y.do("office", "POST", f"/students/{stays}/certificates", json=body)
    assert certificate["status"] == "issued", certificate
    assert certificate["content"]["class_label_en"] == "Class VIII A"
    assert details(certificate)["study_to"] == f"Class VIII A ({this_year}), still studying"


def step_8_the_new_year_has_begun(y: Year) -> None:
    second = y.call("owner", "GET", f"/academic-years/{y.y2}")
    y.do(
        "owner",
        "POST",
        f"/academic-years/{y.y2}/make-current",
        headers={"If-Match": second.headers["ETag"]},
    )
    first_day = TODAY - dt.timedelta(days=5)
    with y.admin.begin() as c:
        params = {"d": first_day, "y": y.y2}
        c.execute(text("UPDATE core.academic_years SET starts_on = :d WHERE id = :y"), params)
        c.execute(
            text(
                "UPDATE sis.enrollments SET started_on = :d, "
                "ended_on = CASE WHEN ended_on IS NULL THEN NULL ELSE CAST(:d AS date) END "
                "WHERE academic_year_id = :y"
            ),
            params,
        )
    # A child who never came back: the family asks for the TC now, from the last day of last year.
    away = y.kids["VIII"][3]
    issued = y.tc(away, Y1_ENDS)
    assert details(issued)["class_at_leaving"] == f"Class VIII A ({label(Y1_STARTS)})"
    assert y.do("office", "GET", f"/students/{away}")["status"] == "left"

    # FR-YEAR-004: last year's mark is put right and last year's report card printed again, for
    # the whole class; everybody had vanished from it with the promotion.
    grid = f"/sections/{y.sections['VIII']}/exams/{y.exams['SA2']}/marks"
    assert len(y.do("exam", "GET", grid)["students"]) == PER_CLASS
    y.correct("VIII", "SA2", y.kids["VIII"][0], "English", "79")
    cards = y.cards("VIII", "annual")
    assert cards["generation"] == 2
    assert names(cards) == set(y.kids["VIII"])
    results = y.do("principal", "GET", f"/sections/{y.sections['VIII']}/results?period=annual")
    assert len(results["students"]) == PER_CLASS
    page = y.do("exam", "GET", f"/completeness/exams/{y.exams['SA2']}")
    assert (page["complete"], page["no_students"]) == (5, 0), page
    # The class teacher of last year reaches the children of today only (owner, 2026-10-09).
    mine = y.do("ct", "GET", grid)
    assert mine["students"] == []
    assert y.call("ct", "GET", f"/students/{y.kids['VIII'][0]}").status_code == 404


def test_FR_YEAR_one_school_year_from_the_second_month_to_the_next_june(year: Year) -> None:
    step_1_set_up_and_first_test(year)
    step_2_the_entry_page_says_done(year)
    step_3_leavers_and_the_half_yearly_cards(year)
    step_4_a_child_comes_back(year)
    step_5_closing_the_year(year)
    step_6_a_wrong_promotion_is_undone(year)
    step_7_the_holidays(year)
    step_8_the_new_year_has_begun(year)
