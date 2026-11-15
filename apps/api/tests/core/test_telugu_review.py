"""Review records of the parent-facing Telugu texts (FP-10; FR-LANG-007..FR-LANG-012; D23).

No database: the registry ``app/core/parent_texts.yaml``, the hash manifest
``parent_text_hashes.json``, the checklist command and the go-live guard, with
``SOS_TELUGU_ENABLED`` off (the default: nothing changes) and on (``telugu_on``).
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

import pytest

from app.core import languages, telugu_guard
from app.core import telugu_review as tr
from app.core.errors import Conflict
from app.messaging import catalogue as cat


def _registry(**sources: dict[str, Any]) -> tr.Registry:
    return tr.parse_registry({"reviewers": ["pilot_fluent_reviewer"], "sources": sources})


def _source(**extra: Any) -> dict[str, Any]:
    return {"files": [{"path": "apps/api/app/messaging/templates.yaml", "select": "slip.te"}]} | {
        "reviewed": False,
        **extra,
    }


def test_FR_LANG_009_hash_manifest_is_fresh() -> None:
    """Editing a Telugu text without ``--write-hashes`` fails here; after refreshing, the text's
    new hash no longer matches its review and it counts as unreviewed again."""
    assert tr.live_hashes() == tr.manifest(), (
        "parent_text_hashes.json is stale: run `uv run python -m app.core.telugu_review "
        "--write-hashes` (an edited Telugu text then needs a new review)"
    )


def test_FR_LANG_007_every_parent_facing_telugu_catalogue_entry_has_a_review_record() -> None:
    keys = set(tr.registry().records)
    catalogue = cat.catalogue()
    expected = {f"messaging.template.{k}" for k in catalogue.templates}
    expected |= {f"messaging.text.{k}" for k in catalogue.texts}
    expected |= {"messaging.slip"}
    assert expected <= keys
    assert {
        "apaar.consent_form",
        "dq.readiness_slip",
        "privacy.consent_form",
        "public.shell",
        "public.pages",
    } <= keys
    # The messaging catalogue's own te flags agree with the registry.
    for key in expected:
        record = tr.registry().records[key]
        if key == "messaging.slip":
            flag = catalogue.slip["te"].reviewed
        elif key.startswith("messaging.template."):
            flag = catalogue.templates[key.removeprefix("messaging.template.")].text("te").reviewed
        else:
            flag = catalogue.texts[key.removeprefix("messaging.text.")].text("te").reviewed  # type: ignore[index]
        assert flag == record.reviewed, key


def test_FR_LANG_007_reviewers_are_role_labels_not_names() -> None:
    reg = tr.registry()
    assert reg.reviewers
    assert all(re.fullmatch(r"[a-z][a-z0-9_]+", r) for r in reg.reviewers)
    for record in reg.records.values():
        assert record.reviewer is None or record.reviewer in reg.reviewers


def test_FR_LANG_007_a_reviewed_entry_needs_its_full_record() -> None:
    with pytest.raises(ValueError, match="needs reviewer, reviewed_hash and reviewed_on"):
        _registry(a=_source(reviewed=True, reviewer="pilot_fluent_reviewer"))
    with pytest.raises(ValueError, match="reviewer must be one of"):
        _registry(a=_source(reviewer="A. Person"))
    with pytest.raises(ValueError, match="SHA-256"):
        _registry(a=_source(reviewed_hash="abc"))
    with pytest.raises(ValueError, match="files"):
        _registry(a={"reviewed": False})


def test_FR_LANG_008_text_changed_after_review_counts_as_unreviewed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current = tr.manifest()["messaging.slip"]
    record = {
        "reviewed": True,
        "reviewer": "pilot_fluent_reviewer",
        "reviewed_hash": current,
        "reviewed_on": dt.date(2026, 11, 15),
    }
    reg = _registry(**{"messaging.slip": _source(**record), "other": _source()})
    monkeypatch.setattr(tr, "registry", lambda: reg)
    statuses = {i.key: i.status for i in tr.review_items()}
    assert statuses == {"messaging.slip": "reviewed", "other": "unreviewed"}
    assert tr.unreviewed_keys() == ["other"]
    assert tr.unreviewed_keys(["messaging.slip"]) == []
    # The text is edited after the review: its hash changes and the sign-off no longer counts.
    changed = tr.review_items({"messaging.slip": "0" * 64, "other": "1" * 64})
    assert {i.key: i.status for i in changed}["messaging.slip"] == "changed"


def test_FR_LANG_008_flipping_a_reviewed_flag_is_not_a_text_change(tmp_path: Any) -> None:
    (tmp_path / "a.yaml").write_text("te:\n  reviewed: false\n  body: x\n", "utf-8")
    (tmp_path / "b.yaml").write_text("te:\n  reviewed: true\n  body: x\n", "utf-8")
    (tmp_path / "c.yaml").write_text("te:\n  reviewed: true\n  body: y\n", "utf-8")
    texts = [tr.file_text(tmp_path, tr.TextFile(n, "te")) for n in ("a.yaml", "b.yaml", "c.yaml")]
    assert texts[0] == texts[1] != texts[2]


def test_FR_LANG_008_telugu_lines_mode_ignores_code_changes(tmp_path: Any) -> None:
    (tmp_path / "s.py").write_text('x = 1\nT = "తేదీ"\n', "utf-8")
    first = tr.file_text(tmp_path, tr.TextFile("s.py", None))
    (tmp_path / "s.py").write_text('x = 2  # code edit\nT = "తేదీ"\n', "utf-8")
    assert tr.file_text(tmp_path, tr.TextFile("s.py", None)) == first == 'T = "తేదీ"'


def test_FR_LANG_005_languages_module_reads_the_review_records() -> None:
    assert languages.unreviewed_parent_texts("en") == []
    assert languages.unreviewed_parent_texts("te") == tr.unreviewed_keys()
    assert set(cat.unreviewed("te")) == {
        k for k in tr.unreviewed_keys() if k.startswith("messaging.")
    }


def test_FR_LANG_010_guard_does_nothing_while_telugu_is_off() -> None:
    assert languages.telugu_enabled() is False
    assert tr.unreviewed_keys()  # every Telugu text is still unreviewed (D23 open)
    assert tr.telugu_blocked() is False
    telugu_guard.ensure_telugu_reviewed("the school's parent language")  # no error


@pytest.mark.usefixtures("telugu_on")
def test_FR_LANG_010_guard_refuses_telugu_while_texts_are_unreviewed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert tr.telugu_blocked() is True
    assert tr.telugu_blocked(["messaging.template.school_notice"]) is True
    with pytest.raises(Conflict) as exc:
        telugu_guard.ensure_telugu_reviewed("the school's parent language")
    assert exc.value.code == "telugu_texts_unreviewed"
    assert "the school's parent language" in str(exc.value.detail)
    # Once every text is reviewed (and unchanged), Telugu may go live.
    monkeypatch.setattr(tr, "unreviewed_keys", lambda keys=None: [])
    assert tr.telugu_blocked() is False
    telugu_guard.ensure_telugu_reviewed("the school's parent language")


def test_FR_LANG_012_checklist_report_lists_unreviewed_items(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert tr.main(["--report"]) == 0
    out = capsys.readouterr().out
    assert "[ ] messaging.template.school_notice: not reviewed" in out
    assert f"text hash {tr.manifest()['public.pages']}" in out
    assert "to review" in out
    assert "stale" not in out
    assert tr.main(["--report", "--strict"]) == 1
    capsys.readouterr()
    assert tr.main(["--check"]) == 0
