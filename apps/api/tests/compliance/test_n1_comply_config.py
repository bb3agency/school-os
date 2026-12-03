"""Catalogue rules of wave N1 (FR-FIT-102..FR-FIT-104, FR-FIT-108). Pure."""

from __future__ import annotations

import datetime as dt
from importlib import resources
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from app.compliance import committees_config
from app.compliance import config as cfg
from app.compliance import safety_config as safety


def _raw(name: str) -> dict[str, Any]:
    out: dict[str, Any] = yaml.safe_load(
        resources.files("app.compliance").joinpath(name).read_text("utf-8")
    )
    return out


def test_FR_FIT_102_conditional_kinds_stay_unverified_hints() -> None:
    cat = cfg.catalogue()
    assert cat.verified is False
    conditional = {k for k, v in cat.kinds.items() if v.only_if}
    assert {"lift_licence", "insurance", "food_licence", "trade_licence"} <= conditional
    assert not conditional & set(cat.kinds_for(["CBSE", "BSEAP"]))
    # Vehicles were refused by the owner (no transport): nothing here names a bus.
    assert not [k for k, v in cat.kinds.items() if "bus" in v.label.lower().split()]


def test_FR_FIT_103_early_renewals_add_reminder_days() -> None:
    cat = cfg.catalogue()
    assert cat.lead_days("fire_noc") == cat.reminders.lead_days
    assert cat.lead_days("tax_exemption") == (213, 183, 90, 60, 30, 7, 0)
    assert cat.soon_days("tax_exemption") == 213
    assert cat.soon_days("fire_noc") == cat.expiring_days
    # CBSE: apply by 31 May of the session before (SARAS manual, Appendix I).
    assert cat.apply_by("cbse_affiliation", dt.date(2028, 3, 31)) == dt.date(2027, 5, 31)
    raw = _raw("catalogue.yaml")
    raw["kinds"]["other"]["only_if"] = "never"
    with pytest.raises(ValidationError, match="condition"):
        cfg.parse(raw)


@pytest.mark.parametrize(
    ("done", "due"),
    [
        ((2026, 12, 5), (2028, 1, 31)),  # sent early: it is the January 2027 return
        ((2027, 1, 31), (2028, 1, 31)),
        ((2027, 2, 20), (2028, 1, 31)),  # sent late
        ((2027, 8, 1), (2029, 1, 31)),
    ],
)
def test_FR_FIT_104_next_fixed_date(done: tuple[int, ...], due: tuple[int, ...]) -> None:
    kind = safety.checks().kinds["posh_annual_report"]
    assert safety.next_due(kind, dt.date(*done)) == dt.date(*due)


def test_FR_FIT_104_bad_fixed_dates_are_refused() -> None:
    raw = _raw("checks.yaml")
    raw["kinds"]["posh_annual_report"]["yearly_on"] = "02-30"
    with pytest.raises(ValidationError, match="no date of every year"):
        safety.parse_checks(raw)
    raw["kinds"]["posh_annual_report"].update(yearly_on="01-31", every_months=12)
    with pytest.raises(ValidationError, match="not both"):
        safety.parse_checks(raw)


def test_FR_FIT_104_returns_name_real_committees() -> None:
    committees = committees_config.catalogue().kinds
    named = {v.committee for v in safety.checks().kinds.values() if v.committee}
    assert named
    assert named <= set(committees)


def test_FR_FIT_108_committees_marked_as_not_expected() -> None:
    kinds = committees_config.catalogue().kinds
    assert {k for k, v in kinds.items() if not v.expected} == {
        "rte_school_management_committee",
        "governing_body",
    }
