"""CBSE senior secondary catalogue and rules (wave F9; ADR-0071; FR-SNR-001..FR-SNR-010,
FR-SNR-036..FR-SNR-038). Pure: no database. Codes only; no personal data."""

from __future__ import annotations

from importlib import resources
from typing import Any

import pytest
import yaml

from app.dq.profiles import load_profiles
from app.students.board_catalogue import candidate_issues, load_board_catalogue
from app.students.senior_catalogue import (
    SCHEME_KEY,
    load_senior_catalogue,
    ordered_codes,
    parse_senior_catalogue,
    stored_values,
    stream_issues,
)

READY: dict[str, str | None] = {
    "first_language": "301",
    "board_subjects": "042,043,041,044",
    "photo_signature_ready": "yes",
}


def _raw() -> dict[str, Any]:
    text = resources.files("app.students").joinpath("senior_secondary.yaml").read_text("utf-8")
    raw: dict[str, Any] = yaml.safe_load(text)
    return raw


def _issues(**values: str | None) -> set[tuple[str, str, str | None]]:
    scheme = load_board_catalogue().schemes[SCHEME_KEY]
    return {(i.field, i.reason, i.group) for i in candidate_issues(scheme, {**READY, **values})}


def test_FR_SNR_001_catalogue_is_unverified_and_names_the_cbse_source() -> None:
    cat = load_senior_catalogue()
    assert cat.verified is False, "owner decision D3: unverified until a school confirms"
    assert any("cbseacademic.nic.in" in s for s in cat.source)
    assert cat.medium == ("english", "hindi")
    assert cat.precheck_profiles == {"XI": "cbse-registration-2027", "XII": "cbse-loc-2027"}
    profiles = load_profiles()
    for profile_key in cat.precheck_profiles.values():
        assert SCHEME_KEY in profiles[profile_key].candidate_schemes


def test_FR_SNR_002_codes_are_three_digits_unique_and_marks_total_100() -> None:
    subjects = load_senior_catalogue().subjects
    assert len(subjects) > 100
    for code, subject in subjects.items():
        assert len(code) == 3
        assert code.isdigit()
        assert subject.theory + subject.practical + subject.ia == 100
    # A few rows of the CBSE list of subjects 2026-27, copied as printed.
    assert subjects["301"].name == "English Core"
    assert (subjects["042"].theory, subjects["042"].practical) == (70, 30)
    assert (subjects["027"].theory, subjects["027"].ia) == (80, 20)
    assert (subjects["843"].theory, subjects["843"].practical) == (50, 50)
    assert subjects["107"].name == "Telugu"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            {
                "groups": [
                    {
                        "key": "L",
                        "label_en": "L",
                        "subjects": [{"code": "1", "name": "X", "theory": 100}],
                    }
                ]
            },
            "three digits",
        ),
        (
            {
                "rules": {
                    "min_subjects": 5,
                    "max_subjects": 6,
                    "subject_one": ["042"],
                    "main_subjects": 5,
                }
            },
            "Group L",
        ),
        ({"source": ["http://cbse.example"]}, "https"),
        ({"precheck_profiles": {"XI": "cbse-registration-2027"}}, "XI and XII"),
    ],
)
def test_FR_SNR_003_validation_refuses_bad_entries(change: dict[str, Any], message: str) -> None:
    raw = _raw()
    raw.update(change)
    with pytest.raises(ValueError, match=message):
        parse_senior_catalogue(raw)


def test_FR_SNR_004_marks_that_do_not_total_100_are_refused() -> None:
    raw = _raw()
    raw["groups"][0]["subjects"][0]["ia"] = 10
    with pytest.raises(ValueError, match="must be 100"):
        parse_senior_catalogue(raw)


def test_FR_SNR_005_board_scheme_counts_follow_the_cbse_rules() -> None:
    scheme = load_board_catalogue().schemes[SCHEME_KEY]
    rules = load_senior_catalogue().rules
    assert scheme.entry == "ordered"
    assert scheme.classes == ("XI", "XII")
    assert scheme.keys == (
        "exam_medium",
        "first_language",
        "board_subjects",
        "photo_signature_ready",
    )
    assert scheme.languages[0].options == ("001", "301", "002", "302")
    assert scheme.subjects[0].min == rules.min_subjects - 1
    assert scheme.max_subjects == rules.max_subjects - 1
    assert scheme.medium.required is False


def test_FR_SNR_006_a_complete_combination_has_no_issue() -> None:
    assert _issues() == set()
    # An additional (sixth) subject is allowed.
    assert _issues(board_subjects="042,043,041,044,083") == set()


def test_FR_SNR_007_fewer_than_five_or_more_than_six_subjects_are_issues() -> None:
    assert ("board_subjects", "too_few", "electives") in _issues(board_subjects="042,043")
    assert _issues(board_subjects="") == {("board_subjects", "missing", None)}
    many = _issues(board_subjects="042,043,041,044,045,046")
    assert ("board_subjects", "too_many", None) in many


def test_FR_SNR_008_subject_one_must_be_hindi_or_english() -> None:
    assert ("first_language", "not_in_list", None) in _issues(first_language="107")
    assert _issues(first_language="002") == set()


@pytest.mark.parametrize(
    ("first", "rest", "group"),
    [
        ("301", "001,042,043,041", "english"),  # English Core and English Elective
        ("302", "002,042,043,041", "hindi"),
        ("301", "042,043,041,241", "mathematics"),  # explanation i(c)
        ("301", "042,043,065,083", "computing"),  # explanation i(b)
        ("301", "030,055,054,833", "business"),  # explanation i(a)
        ("301", "027,028,049,050", "fine_arts"),  # Group A serial 15 "Any One"
    ],
)
def test_FR_SNR_009_combinations_cbse_disallows_are_issues(
    first: str, rest: str, group: str
) -> None:
    found = _issues(first_language=first, board_subjects=rest)
    assert ("board_subjects", "exclusive", group) in found


def test_FR_SNR_010_ordered_list_maps_to_the_fo10_values_and_back() -> None:
    codes = ["301", "107", "042", "043", "041", "083"]
    stored = stored_values(codes)
    assert stored == {
        "first_language": "301",
        "board_subjects": ["107", "042", "043", "041", "083"],
    }
    assert (
        ordered_codes({"first_language": "301", "board_subjects": "107,042,043,041,083"}) == codes
    )
    assert stored_values([]) == {}
    assert stored_values(["301"]) == {"first_language": "301"}
    assert ordered_codes({}) == []


def test_FR_SNR_013_stream_rules_are_school_rules() -> None:
    offered = {"042": True, "043": True, "041": False, "301": False, "044": False}
    assert stream_issues(offered, ["301", "042", "043", "041", "044"]) == ()
    reasons = {(i.reason, i.code) for i in stream_issues(offered, ["301", "042", "041", "083"])}
    assert reasons == {("not_offered", "083"), ("stream_required", "043")}
    assert [i.reason for i in stream_issues(None, ["301"])] == ["no_stream"]
    # A stream without subjects offers everything.
    assert stream_issues({}, ["301", "042"]) == ()


def test_FR_SNR_014_templates_use_only_listed_codes() -> None:
    cat = load_senior_catalogue()
    known = set(cat.subjects)
    assert {t.key for t in cat.templates} == {
        "science_pcm",
        "science_pcb",
        "commerce",
        "humanities",
    }
    for template in cat.templates:
        assert set(template.required) | set(template.choices) <= known


def test_FR_SNR_037_xii_marks_profile_matches_the_cbse_mark_split() -> None:
    """Every subject the Class XII marks pre-check lists carries, in total, the non-theory
    marks of the CBSE list (component names are the profile's; FR-SNR-037)."""
    spec = load_profiles()["cbse-ia-xii-2027"].marks
    assert spec is not None
    assert spec.subjects_from == "candidate_or_catalogue"
    subjects = load_senior_catalogue().subjects
    for subject in spec.subjects:
        listed = subjects[subject.code]
        assert sum(subject.components.values()) == listed.practical + listed.ia, subject.code
