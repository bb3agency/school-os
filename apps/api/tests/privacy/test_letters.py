"""The printed answer letters carry what the school answered, once (FR-DDA-137; FR-DPDP-009,
FR-DPDP-013, FR-DPDP-016). The close dialog says the answer "is printed on the answer letter".
Synthetic data only."""

from __future__ import annotations

import sys
from typing import Any

import pytest

pytestmark = pytest.mark.db
P = sys.modules["sos_test_privacy_support"]
BASE = P.BASE


def _closed(school: Any, api: Any, kind: str, answer: str) -> str:
    out = P.logged(api, school.people["office_admin"], P.body(kind, student_id=P.student(school)))
    who = school.people[
        "principal" if kind in ("access", "erasure", "grievance") else "office_admin"
    ]
    res = api.call(who, "POST", f"{BASE}/{out['id']}/close", json={"response_text": answer})
    assert res.status_code == 200, res.text
    return str(out["id"])


def _letter(school: Any, api: Any, request_id: str, letter: str) -> str:
    res = api.call(school.people["principal"], "GET", f"{BASE}/{request_id}/letters/{letter}")
    assert res.status_code == 200, res.text
    return str(res.text)


@pytest.mark.parametrize("kind", ["access", "correction", "erasure", "grievance"])
def test_FR_DDA_137_the_answer_is_on_the_answer_letter_once(
    school: Any, api: Any, kind: str
) -> None:
    answer = f"Synthetic answer about the {kind} request, in plain words."
    request_id = _closed(school, api, kind, answer)

    letter = _letter(school, api, request_id, kind)
    assert letter.count(answer) == 1
    assert "[not set] Changes to official records" not in letter
    # The acknowledgement says only that the request arrived.
    assert answer not in _letter(school, api, request_id, "acknowledgement")


def test_FR_DDA_137_an_erasure_closed_without_erasing_does_not_say_nothing_was_refused(
    school: Any, api: Any
) -> None:
    request_id = _closed(school, api, "erasure", "These are records the school must keep.")

    letter = _letter(school, api, request_id, "erasure")
    assert "We could not erase: none" not in letter
    assert "nothing yet" not in letter
    assert "We could not erase: the records you asked about" in letter


def test_FR_DDA_523_a_finished_answer_letter_has_no_hole_in_it(school: Any, api: Any) -> None:
    """The nominee's relationship and a correction's written answer may both be left out; the
    letter then printed "([not set])" or ended in "[not set]"."""
    admin = school.people["office_admin"]
    gid = P.guardian(school, P.student(school))
    nomination = P.logged(
        api,
        admin,
        P.body("nomination", guardian_id=gid, nominee_name="Synthetica Nominee Varma"),
    )
    named = _letter(school, api, str(nomination["id"]), "nomination")
    assert "Synthetica Nominee Varma may act for you" in named

    out = P.logged(api, admin, P.body("correction", student_id=P.student(school)))
    res = api.call(admin, "POST", f"{BASE}/{out['id']}/close", json={})
    assert res.status_code == 200, res.text
    letter = _letter(school, api, str(out["id"]), "correction")
    assert "we have said why.</p>" in letter
