"""Recurring CBSE returns and guideline checks as safety-log kinds (FC-09 follow-up;
FR-COMP-075..FR-COMP-077). Pure: no database."""

from __future__ import annotations

import datetime as dt
import re
from importlib import resources
from typing import Any

import pytest
import yaml

from app.compliance import safety_config as cfg
from app.compliance.config import EXPIRED_LEAD, due_reminder

RETURNS: dict[str, tuple[int, tuple[str, ...]]] = {
    "menstrual_hygiene_facilities": (1, ()),
    "menstrual_health_session": (12, ()),
    "sugar_oil_boards": (12, ("CBSE",)),
    "shvr_self_assessment": (12, ("CBSE",)),
    "nasha_mukt_review": (6, ("CBSE",)),
    "police_safety_audit": (12, ("CBSE",)),
    "safety_committee_walk": (3, ()),
    "anti_bullying_review": (12, ("CBSE",)),
}
_CIRCULAR = re.compile(r"Acad-\d{1,3}/20\d\d dated \d\d\.\d\d\.20\d\d")


def _raw() -> Any:
    return yaml.safe_load(
        resources.files("app.compliance").joinpath("checks.yaml").read_text("utf-8")
    )


def _appendix_ix_items() -> set[str]:
    raw = yaml.safe_load(
        resources.files("app.disclosure")
        .joinpath("formats/cbse-appendix-ix.v2.yaml")
        .read_text("utf-8")
    )
    keys: set[str] = set()
    for section in raw["sections"]:
        keys.update(item["key"] for item in section["items"])
    return keys


def test_FR_COMP_075_every_kind_has_a_source_frequency_and_is_unverified() -> None:
    cat = cfg.checks()
    assert cat.verified is False
    for key, kind in cat.kinds.items():
        assert kind.verified is False, key
        assert len(kind.source) >= 10, key
        if key != cfg.OTHER:
            # So many months after the last one, or a fixed date every year (FR-FIT-104).
            assert (kind.every_months is None) != (kind.yearly_on is None), key
    for key, (months, boards) in RETURNS.items():
        kind = cat.kinds[key]
        assert kind.every_months == months, key
        assert kind.boards == boards, key
        assert kind.drill is (key == "menstrual_health_session"), key
        # A circular number only where we read one; otherwise the source says what is open.
        assert (
            _CIRCULAR.search(kind.source)
            or "to confirm" in kind.source
            or "not read in full" in kind.source
        ), key


def test_FR_COMP_075_circular_references_as_read() -> None:
    kinds = cfg.checks().kinds
    assert "Acad-12/2026 dated 18.03.2026" in kinds["menstrual_hygiene_facilities"].source
    assert "Acad-12/2026" in kinds["menstrual_health_session"].source
    assert "Acad-26/2025 dated 14.05.2025" in kinds["sugar_oil_boards"].source
    assert "Acad-45/2025 dated 15.07.2025" in kinds["sugar_oil_boards"].source
    assert "Acad-54/2026 dated 10.08.2026" in kinds["shvr_self_assessment"].source
    assert "Acad-55/2026 dated 17.08.2026" in kinds["nasha_mukt_review"].source
    assert "to confirm" in kinds["police_safety_audit"].source
    assert "to confirm" in kinds["safety_committee_walk"].source


def test_FR_COMP_075_disclosure_items_exist_in_appendix_ix() -> None:
    items = _appendix_ix_items()
    backed = {k: v.disclosure_items for k, v in cfg.checks().kinds.items() if v.disclosure_items}
    assert backed["menstrual_hygiene_facilities"] == ("girls_toilets",)
    assert backed["shvr_self_assessment"] == ("sanitation_certificates",)
    for key, keys in backed.items():
        assert set(keys) <= items, key


def test_FR_COMP_075_bad_kinds_are_refused() -> None:
    raw = _raw()
    del raw["kinds"]["sugar_oil_boards"]["source"]
    with pytest.raises(ValueError, match="source"):
        cfg.parse_checks(raw)
    raw = _raw()
    del raw["kinds"]["sugar_oil_boards"]["verified"]
    with pytest.raises(ValueError, match="verified"):
        cfg.parse_checks(raw)
    raw = _raw()
    raw["kinds"]["other"]["disclosure_items"] = ["girls_toilets"]
    with pytest.raises(ValueError, match="disclosure"):
        cfg.parse_checks(raw)
    raw = _raw()
    raw["kinds"]["water_test"]["disclosure_items"] = ["Bad Key"]
    with pytest.raises(ValueError, match="disclosure"):
        cfg.parse_checks(raw)


def test_FR_COMP_076_school_level_records_only() -> None:
    text = resources.files("app.compliance").joinpath("checks.yaml").read_text("utf-8")
    assert "SCHOOL-LEVEL RECORDS ONLY" in text
    assert "never per-student data" in text.casefold()
    assert "no health or menstrual information about any student" in text
    assert "never anything about a student" in (
        cfg.checks().kinds["menstrual_hygiene_facilities"].note
    )


def test_FR_COMP_077_kinds_follow_the_school_boards() -> None:
    cat = cfg.checks()
    state_board = cat.kinds_for(["BSEAP"])
    cbse = cat.kinds_for(["CBSE"])
    for key, (_, boards) in RETURNS.items():
        assert key in cbse, key
        assert (key in state_board) is (boards == ()), key


@pytest.mark.parametrize(
    ("today", "lead", "expired"),
    [
        (dt.date(2026, 11, 8), 7, False),
        (dt.date(2026, 11, 15), 0, False),
        (dt.date(2026, 11, 29), EXPIRED_LEAD, True),
    ],
)
def test_FR_COMP_077_monthly_return_reminder_schedule(
    today: dt.date, lead: int, expired: bool
) -> None:
    """The monthly menstrual hygiene return logged on 15 Oct falls due on 15 Nov: a reminder 7
    days before, on the day, then overdue (the FC-09 reminder rules, no new machinery)."""
    cat = cfg.checks()
    rules = cat.reminders
    kind = cat.kinds["menstrual_hygiene_facilities"]
    due_on = cfg.next_due(kind, dt.date(2026, 10, 15))
    assert due_on == dt.date(2026, 11, 15)

    def at(day: dt.date) -> Any:
        return due_reminder(
            due_on,
            day,
            lead_days=rules.lead_days,
            expired_every_days=rules.overdue_every_days,
            last_lead=None,
            last_on=None,
        )

    due = at(today)
    assert due is not None
    assert (due.lead, due.expired) == (lead, expired)
    assert at(dt.date(2026, 11, 1)) is None  # too early
    # A month-end entry moves to the next month's end.
    assert cfg.next_due(kind, dt.date(2027, 1, 31)) == dt.date(2027, 2, 28)
