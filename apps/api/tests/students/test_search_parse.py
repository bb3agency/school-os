"""Search query parsing (FR-STU-010, US-302 AC1). Pure unit tests."""

from __future__ import annotations

import pytest

from app.core.textnorm import phonetic_key
from app.students.search import parse_query, translit_key


@pytest.mark.parametrize(
    ("query", "name", "sections", "classes", "admission"),
    [
        ("venkat sai 9b", "venkat sai", {("IX", "B")}, set(), ()),
        ("VENKAT SAI IX-B", "VENKAT SAI", {("IX", "B")}, set(), ()),
        ("10a lakshmi", "lakshmi", {("X", "A")}, set(), ()),
        ("ukg/a", "", {("UKG", "A")}, set(), ()),
        ("9 ravi", "ravi", set(), {"IX"}, ()),
        ("2019/0457", "", set(), set(), ("2019/0457",)),
        ("k. v ramana", "k. v ramana", set(), set(), ()),  # bare roman V is an initial
        ("వెంకట సాయి 9b", "వెంకట సాయి", {("IX", "B")}, set(), ()),
        ("13b", "", set(), set(), ("13B",)),  # no class 13: an admission-number fragment
        ("45", "", set(), set(), ("45",)),  # FR-FIT-003: a short number is a number, not a name
        ("sai 45", "sai", set(), set(), ("45",)),
    ],
)
def test_FR_STU_010_query_tokens(
    query: str,
    name: str,
    sections: set[tuple[str, str]],
    classes: set[str],
    admission: tuple[str, ...],
) -> None:
    parsed = parse_query(query)
    assert parsed.name_text == name
    assert set(parsed.sections) == sections
    assert set(parsed.class_codes) == classes
    assert parsed.admission_terms == admission


def test_FR_FIT_003_a_lone_class_number_may_also_be_an_admission_number() -> None:
    assert parse_query("12").lone_number == "12"
    assert parse_query("12 ravi").lone_number is None
    assert parse_query("45").lone_number is None


def test_FR_FIT_004_words_are_looked_for_one_by_one_when_there_are_two_to_five() -> None:
    assert [key for key, _ in parse_query("sai venkateswarlu").name_parts] == [
        "SAI",
        "VENKATESWARLU",
    ]
    assert parse_query("lakshmi").name_parts == ()
    assert parse_query("k. lakshmi").name_parts == (), "an initial is no word of its own"
    assert parse_query("a1 one two three four five six").name_parts == ()


def test_FR_STU_010_telugu_query_meets_latin_name_on_phonetic_key() -> None:
    telugu = parse_query("వెంకట సాయి")
    assert telugu.name_key.isascii()
    assert telugu.name_phonetic == phonetic_key("Venkata Sai")


def test_translit_key_dedupes_spellings() -> None:
    key = translit_key(["K. Venkata Sai", "K Venkata Sai", None, "Kommineni Venkatasai"])
    assert key is not None
    assert key.count("|") == 1
