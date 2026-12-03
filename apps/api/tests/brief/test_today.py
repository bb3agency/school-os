"""The Today card over HTTP (FR-FIT-124..127; lead decision D114). Synthetic data only.

Whole-school counts and totals for the owner and the principal: how many came, what came in, what
waits for me, what is late. The school of ``tests/insights/support.py`` (9-A, 9-C, 10-A) with fees
switched on through ``tests/fees/support.py``.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine

from app.circulars import service as circulars
from app.circulars.schemas import TaskCreate
from app.core.db import tenant_session

pytestmark = pytest.mark.db
TODAY = "/api/v1/brief/today"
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


S = _load("sos_test_insights_support", TESTS / "insights" / "support.py")


@pytest.fixture
def day(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Any:
    return S.insights_school(admin_engine)


def _enrol(school: Any, section_key: str, count: int) -> list[Any]:
    out = []
    for n in range(count):
        sid = S.SW.create(
            school, name=f"Synthetica Today {n}", section_key=section_key, admission_no=f"TD-{n}"
        )
        out.append(sid)
    return out


def _today(api: Any, who: Any) -> dict[str, Any]:
    res = api.call(who, "GET", TODAY)
    assert res.status_code == 200, res.text
    body: dict[str, Any] = res.json()
    return body


def test_FR_FIT_124_owner_reads_how_many_came_and_which_classes_have_not_marked(
    day: Any, api: Any
) -> None:
    """The owner holds no attendance permission: the whole school's count, never a class's own
    figure, and the labels of the classes nobody has marked."""
    owner = day.people["owner"]
    assert api.call(owner, "GET", "/api/v1/completeness/attendance").status_code == 403
    few = _today(api, owner)["attendance"]
    # Four students in all: too few to show (the brief's small number rule).
    assert (few["students"], few["marked"], few["present"]) == (None, None, None)
    assert few["sections"] == 3

    more = _enrol(day, "section_9a", 4)
    S.record(
        day,
        "section_9a",
        {
            day.ids["a1"]: ["present"],
            day.ids["a2"]: ["late"],
            more[0]: ["absent"],
            more[1]: ["leave"],
            more[2]: ["present"],
        },
        [S.academics.today_ist()],
    )
    got = _today(api, owner)["attendance"]
    assert (got["students"], got["marked"], got["present"]) == (8, 5, 3)
    assert (got["sections"], got["sections_not_marked"]) == (3, 2)
    assert got["not_marked"] == ["IX-C", "X-A"]
    assert _today(api, day.people["principal"])["attendance"] == got


def test_FR_FIT_124_only_owner_and_principal_and_nothing_of_another_school(
    day: Any, other: Any, api: Any
) -> None:
    for role in ("office_admin", "ct", "teacher"):
        assert api.call(day.people[role], "GET", TODAY).status_code == 403
    theirs = _today(api, other.owner)
    # A school without an academic year: no attendance, no fees, no error.
    assert theirs["attendance"] is None
    assert theirs["fees"] is None
    assert theirs["waiting"] == {"corrections": 0, "certificates": 0, "fee_requests": None}


def test_FR_FIT_126_late_tasks_are_counted_for_the_whole_school(day: Any, api: Any) -> None:
    today = circulars.today_ist()
    for days, owner in ((-2, "office_admin"), (-1, "ct"), (0, "ct"), (3, "ct")):
        with tenant_session(day.tenant_id, day.people["principal"].user_id) as db:
            circulars.create_task(
                db,
                S.principal_ctx(day),
                TaskCreate(
                    title="Synthetic nominal roll",
                    owner_membership_id=day.people[owner].membership_id,
                    due_on=today + dt.timedelta(days=days),
                ),
            )
    assert _today(api, day.people["owner"])["tasks"] == {
        "overdue": 2,
        "due_today": 1,
        "whole_school": True,
    }


def test_FR_FIT_127_no_name_of_anyone_in_the_answer(day: Any, api: Any) -> None:
    _enrol(day, "section_9a", 4)
    text = api.call(day.people["principal"], "GET", TODAY).text
    assert "Synthetic" not in text
