"""The committees catalogue and its pure rules (FC-05; FR-CMT-001..FR-CMT-004, FR-CMT-015..
FR-CMT-018; ADR-0068). No database."""

from __future__ import annotations

import copy
import datetime as dt
import re
from importlib import resources
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from app.compliance import committees_config as cfg
from app.compliance.config import due_reminder

D = dt.date(2026, 11, 15)


def _raw() -> dict[str, Any]:
    text = resources.files("app.compliance").joinpath("committees.yaml").read_text("utf-8")
    out: dict[str, Any] = yaml.safe_load(text)
    return out


def test_FR_CMT_001_catalogue_loads_unverified_with_a_source_per_kind() -> None:
    cat = cfg.catalogue()
    assert cat.verified is False
    assert cfg.OTHER in cat.kinds
    expected = {
        "posh_internal_committee",
        "school_safety_committee",
        "child_protection_committee",
        "managing_committee",
        "rte_school_management_committee",
        "parent_teacher_association",
        "anti_bullying_committee",
        "grievance_redressal_committee",
    }
    assert expected <= set(cat.kinds)
    for key, kind in cat.kinds.items():
        assert kind.verified is False, key
        assert len(kind.source) >= 10, key


def test_FR_CMT_002_no_invented_circular_numbers() -> None:
    """Every circular number named in a source is one the research or checks.yaml already read;
    anything else says "source to confirm"."""
    known = {"Acad-17/2015"}
    for key, kind in cfg.catalogue().kinds.items():
        for number in re.findall(r"Acad-\d+/\d{4}", kind.source):
            assert number in known, (key, number)


def test_FR_CMT_003_posh_hints_follow_section_4() -> None:
    posh = cfg.catalogue().kinds["posh_internal_committee"]
    assert posh.confidential is True
    assert posh.term_months == 36
    rules = {r.role: r for r in posh.composition.roles}
    assert rules["presiding_officer"].woman is True
    assert rules["presiding_officer"].max == 1
    assert rules["external_member"].category == "external"
    assert rules["employee_member"].min == 2
    assert posh.composition.women_share_min == 0.5
    assert posh.composition.asks_gender is True


def test_FR_CMT_024_disclosure_items_are_appendix_ix_keys() -> None:
    cat = cfg.catalogue()
    fmt = (
        resources.files("app.disclosure")
        .joinpath("formats/cbse-appendix-ix.v2.yaml")
        .read_text("utf-8")
    )
    for kind in cat.kinds.values():
        for item in kind.disclosure_items:
            assert f"key: {item}," in fmt, item
    assert "managing_committee" in cat.kinds_for_item("smc_list")
    assert cat.kinds_for_item("pta_list") == ("parent_teacher_association",)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("kinds", "other", "meetings_per_year"), 2),
        (("kinds", "pta_x"), None),
        (("kinds", "parent_teacher_association", "meetings_per_year"), 5),
        (("kinds", "parent_teacher_association", "boards"), ["ICSE"]),
        (("reminders", "term_lead_days"), [30, 7]),
        (("roles", "member"), None),
    ],
)
def test_FR_CMT_001_bad_catalogue_is_refused(path: tuple[str, ...], value: Any) -> None:
    raw = copy.deepcopy(_raw())
    node = raw
    for key in path[:-1]:
        node = node[key]
    if value is None and path[-1] in node:
        del node[path[-1]]
    elif value is None:
        node[path[-1]] = {"label": "Bad", "confidential": False}
    else:
        node[path[-1]] = value
    with pytest.raises(ValidationError):
        cfg.parse(raw)


def test_FR_CMT_001_unknown_role_in_a_rule_is_refused() -> None:
    raw = copy.deepcopy(_raw())
    raw["kinds"]["school_safety_committee"]["composition"]["roles"].append(
        {"role": "treasurer", "min": 1}
    )
    with pytest.raises(ValidationError, match="unknown roles"):
        cfg.parse(raw)


# --- composition -------------------------------------------------------------------------------


def _posh() -> cfg.Composition:
    return cfg.catalogue().kinds["posh_internal_committee"].composition


def _seat(role: str, category: cfg.Category = "staff", woman: bool | None = True) -> cfg.Seat:
    return cfg.Seat(role=role, category=category, woman=woman)


def test_FR_CMT_015_complete_posh_committee_has_no_gap() -> None:
    seats = [
        _seat("presiding_officer"),
        _seat("employee_member", woman=False),
        _seat("employee_member"),
        _seat("external_member", "external", woman=False),
    ]
    assert cfg.composition(_posh(), seats) == []


def test_FR_CMT_016_posh_needs_an_external_member_and_a_woman_presiding() -> None:
    seats = [
        _seat("presiding_officer", woman=False),
        _seat("employee_member"),
        _seat("employee_member"),
        _seat("member"),
    ]
    codes = {(i.code, i.role) for i in cfg.composition(_posh(), seats)}
    assert ("role_missing", "external_member") in codes
    assert ("role_must_be_woman", "presiding_officer") in codes


def test_FR_CMT_016_women_share_and_categories() -> None:
    seats = [
        _seat("presiding_officer"),
        _seat("employee_member", woman=False),
        _seat("employee_member", woman=False),
        _seat("external_member", "parent", woman=False),
    ]
    issues = cfg.composition(_posh(), seats)
    share = [i for i in issues if i.code == "women_share_low"]
    assert share
    assert share[0].needed == 2
    assert share[0].have == 1
    assert any(i.code == "role_wrong_category" and i.role == "external_member" for i in issues)


def test_FR_CMT_016_rte_smc_three_quarters_parents() -> None:
    rules = cfg.catalogue().kinds["rte_school_management_committee"].composition
    seats = [_seat("parent_member", "parent")] * 5 + [_seat("teacher_member")] * 3
    issues = cfg.composition(rules, seats)
    (low,) = [i for i in issues if i.code == "category_share_low"]
    assert (low.category, low.needed, low.have) == ("parent", 6, 5)


def test_FR_CMT_016_unknown_gender_is_its_own_gap_and_counts_as_not_a_woman() -> None:
    seats = [
        _seat("presiding_officer", woman=None),
        _seat("employee_member", woman=None),
        _seat("employee_member", woman=None),
        _seat("external_member", "external", woman=None),
    ]
    codes = {i.code for i in cfg.composition(_posh(), seats)}
    assert "gender_not_recorded" in codes
    assert "role_must_be_woman" not in codes  # not known to be wrong
    assert "women_share_low" in codes


def test_FR_CMT_015_too_few_and_too_many() -> None:
    rules = cfg.catalogue().kinds["parent_teacher_association"].composition
    issues = cfg.composition(rules, [_seat("chairperson"), _seat("chairperson")])
    codes = {i.code for i in issues}
    assert {"too_few_members", "role_too_many", "role_missing"} <= codes


def test_FR_CMT_015_other_has_no_hints() -> None:
    other = cfg.catalogue().kinds[cfg.OTHER]
    assert other.composition.asks_gender is False
    assert cfg.composition(other.composition, []) == []


# --- term and meetings -------------------------------------------------------------------------


def test_FR_CMT_018_term_states() -> None:
    assert cfg.term_state(None, D, due_soon_days=30) == "open"
    assert cfg.term_state(D, D, due_soon_days=30) == "ending"
    assert cfg.term_state(D - dt.timedelta(days=1), D, due_soon_days=30) == "ended"
    assert cfg.term_state(D + dt.timedelta(days=31), D, due_soon_days=30) == "ok"


def test_FR_CMT_018_suggested_term_end() -> None:
    posh = cfg.catalogue().kinds["posh_internal_committee"]
    assert cfg.suggested_term_end(posh, dt.date(2026, 6, 1)) == dt.date(2029, 5, 31)
    assert cfg.suggested_term_end(cfg.catalogue().kinds["managing_committee"], D) is None


def test_FR_CMT_018_next_meeting_from_term_start_then_last_meeting() -> None:
    pta = cfg.catalogue().kinds["parent_teacher_association"]  # 4 a year: every 3 months
    start = dt.date(2026, 6, 1)
    assert cfg.meeting_due(pta, start, None) == dt.date(2026, 9, 1)
    assert cfg.meeting_due(pta, start, dt.date(2026, 10, 31)) == dt.date(2027, 1, 31)
    assert cfg.meeting_due(cfg.catalogue().kinds[cfg.OTHER], start, None) is None
    assert cfg.meeting_state(None, D, due_soon_days=7) == "none"
    assert cfg.meeting_state(D - dt.timedelta(days=1), D, due_soon_days=7) == "overdue"
    assert cfg.meeting_state(D + dt.timedelta(days=7), D, due_soon_days=7) == "due_soon"
    assert cfg.meeting_state(D + dt.timedelta(days=8), D, due_soon_days=7) == "ok"


def test_FR_CMT_018_reminders_reuse_the_lead_day_rule() -> None:
    rules = cfg.catalogue().reminders
    end = D + dt.timedelta(days=20)
    first = due_reminder(
        end,
        D,
        lead_days=rules.term_lead_days,
        expired_every_days=rules.term_expired_every_days,
        last_lead=None,
        last_on=None,
    )
    assert first is not None
    assert first.lead == 30
    assert first.days == 20
    again = due_reminder(
        end,
        D,
        lead_days=rules.term_lead_days,
        expired_every_days=rules.term_expired_every_days,
        last_lead=30,
        last_on=D,
    )
    assert again is None
