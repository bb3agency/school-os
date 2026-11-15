"""Staff register rules without a database (ADR-0067; FR-STF-011, FR-STF-018, FR-STF-032)."""

from __future__ import annotations

import datetime as dt
from importlib import resources

import pytest
import yaml

from app.compliance import wellbeing_config
from app.staff import config as cfg

DAY = dt.date(2026, 11, 15)
LEAD = (30, 7, 0)


def _raw() -> dict[str, object]:
    text = resources.files("app.staff").joinpath("config.yaml").read_text("utf-8")
    raw: dict[str, object] = yaml.safe_load(text)
    return raw


def _due(left: int, last_lead: int | None, last_ago: int | None) -> cfg.DueReminder | None:
    return cfg.due_reminder(
        DAY + dt.timedelta(days=left),
        DAY,
        lead_days=LEAD,
        expired_every_days=30,
        last_lead=last_lead,
        last_on=None if last_ago is None else DAY - dt.timedelta(days=last_ago),
    )


def test_FR_STF_011_config_is_unverified_and_matches_the_database_checks() -> None:
    rules = cfg.rules()
    assert rules.verified is False
    assert tuple(rules.categories) == cfg.CATEGORIES
    assert tuple(rules.verification_kinds) == cfg.VERIFICATION_KINDS
    assert rules.required_kinds() == ("police", "psychometric")


def test_FR_STF_011_a_bad_file_is_refused() -> None:
    raw = _raw()
    raw["categories"] = {"teaching": "Teaching"}
    with pytest.raises(ValueError, match="categories"):
        cfg.parse(raw)
    raw = _raw()
    raw["training_topics"] = {
        "first_aid": {"label": "First aid"},
        "fire_safety": {"label": "Fire safety"},
    }
    with pytest.raises(ValueError, match="policy_briefing"):
        cfg.parse(raw)


def test_FR_STF_032_wellbeing_topics_are_wellbeing_yaml_topics() -> None:
    topics = cfg.rules().wellbeing_topics()
    assert topics
    assert topics <= set(wellbeing_config.rules().topics)


def test_FR_STF_018_reminder_steps() -> None:
    first = _due(20, None, None)
    assert first is not None
    assert (first.lead, first.expired) == (30, False)
    assert _due(20, 30, 0) is None
    lapsed = _due(-2, 0, 3)
    assert lapsed is not None
    assert lapsed.expired
    assert lapsed.days == 2
    assert _due(-10, cfg.EXPIRED_LEAD, 5) is None
    again = _due(-40, cfg.EXPIRED_LEAD, 30)
    assert again is not None
    assert cfg.add_months(dt.date(2026, 1, 31), 1) == dt.date(2026, 2, 28)
