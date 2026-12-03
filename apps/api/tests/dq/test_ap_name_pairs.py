"""Name matching on 315 invented Andhra Pradesh name pairs (FR-FIT-060..FR-FIT-062; docs/02 §6).

``data/ap_name_pairs.csv`` holds pairs as two school papers write them and what a school clerk
would say about each (``truth``): the same name, another order, spaces, initials, a part left
out, another spelling, a typing mistake, or another person. ``set`` says how a pair was used:
``tune`` while the rules were written, ``hold`` seen once before, ``fresh`` written after the
rules were finished and measured before anything was changed for it (0.70 then).

A *serious* result (TYPO high, DIFFERENT blocker) says "this is wrong, stop". Before this wave
101 of 155 serious results were false alarms (precision 0.35).
"""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

import pytest

from app.dq.matching import MatchClass, Thresholds, classify, letter_slip, load_match_policy
from app.dq.rules import Severity

PAIRS = list(
    csv.DictReader((Path(__file__).parent / "data" / "ap_name_pairs.csv").open(encoding="utf-8"))
)
SERIOUS = {MatchClass.TYPO, MatchClass.DIFFERENT}
CLASS_OF = {
    "same": MatchClass.EXACT,
    "order": MatchClass.ORDER,
    "spacing": MatchClass.SPACING,
    "initials": MatchClass.INITIALS,
    "part": MatchClass.PARTIAL,
    "spelling": MatchClass.VARIANT,
    "typo": MatchClass.TYPO,
    "different": MatchClass.DIFFERENT,
}


def _precision_recall(rows: list[dict[str, str]]) -> tuple[float, float]:
    counts: Counter[tuple[bool, bool]] = Counter()
    for row in rows:
        serious = classify(row["a"], row["b"]).match_class in SERIOUS
        counts[serious, row["truth"] in ("typo", "different")] += 1
    true_positives = counts[True, True]
    return (
        true_positives / (true_positives + counts[True, False]),
        true_positives / (true_positives + counts[False, True]),
    )


def test_FR_FIT_060_061_062_serious_results_are_real_problems() -> None:
    assert len(PAIRS) >= 300
    precision, recall = _precision_recall(PAIRS)
    assert precision >= 0.85, precision
    assert recall == 1.0  # another person, or a typing mistake, is never called harmless


@pytest.mark.parametrize(
    ("kind", "minimum"), [("tune", 0.90), ("hold", 0.95), ("fresh", 0.70)]
)
def test_FR_FIT_060_061_062_precision_per_set(kind: str, minimum: float) -> None:
    precision, recall = _precision_recall([r for r in PAIRS if r["set"] == kind])
    assert precision >= minimum, precision
    assert recall == 1.0


def test_FR_FIT_060_061_062_most_pairs_get_the_clerks_own_word() -> None:
    right = sum(classify(r["a"], r["b"]).match_class is CLASS_OF[r["truth"]] for r in PAIRS)
    assert right / len(PAIRS) >= 0.93, right


def test_FR_FIT_060_a_left_out_surname_is_the_same_child() -> None:
    result = classify("SAI CHARAN", "POTHULA SAI CHARAN")
    assert result.match_class is MatchClass.PARTIAL
    assert result.details["left_out"] == {"side": "b", "positions": [0], "where": "first"}
    other_way = classify("POTHULA SAI CHARAN", "SAI CHARAN").details["left_out"]
    assert other_way == {"side": "a", "positions": [0], "where": "first"}
    last = classify("MEDISETTI YAMINI DURGA", "MEDISETTI YAMINI").details["left_out"]
    assert last == {"side": "a", "positions": [2], "where": "last"}
    assert load_match_policy().severity_for(MatchClass.PARTIAL) is Severity.MEDIUM
    # Only letters in common is not enough, and neither is a part with another word beside it.
    assert classify("K", "KOMMINENI SAI").match_class is MatchClass.DIFFERENT
    assert classify("SAI TEJA", "POTHULA SAI CHARAN").match_class is MatchClass.DIFFERENT


def test_FR_FIT_061_joined_initials_and_titles() -> None:
    assert classify("KVS PRASAD", "K.V.S. PRASAD").match_class is MatchClass.SPACING
    assert classify("KVS PRASAD", "KANDULA VENKATA SIVA PRASAD").match_class is MatchClass.INITIALS
    assert classify("SK ASIF", "SHAIK ASIF").match_class is MatchClass.VARIANT
    assert classify("SMT. P. APPALAMMA", "P APPALAMMA").match_class is MatchClass.EXACT
    assert classify("K RAMANA (LATE)", "K RAMANA").match_class is MatchClass.EXACT
    # "MS" without a dot is two initials, and a name that is only a title stays a name.
    assert classify("MS DHONI", "MAHENDRA SINGH DHONI").match_class is MatchClass.INITIALS
    assert classify("LATE", "LATE").match_class is MatchClass.EXACT
    off = Thresholds(max_joined_initials=0)
    assert classify("KVS RAO", "K V S RAO", thresholds=off).match_class is MatchClass.SPACING
    result = classify("KVS PRASAD", "KANDULA VENKATA SIVA PRASAD", thresholds=off)
    assert result.match_class is MatchClass.DIFFERENT


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("HARSHITH", "HARSHITHA"),
        ("ROHIT", "ROHITA"),
        ("KRUTHIK", "KRUTHIKA"),
        ("SWAROOP", "SWAROOPA"),
        ("JAYANTH", "JAYANTHI"),
        ("KALYAN", "KALYANI"),
        ("RAMANA", "RAMANAMMA"),
    ],
)
def test_FR_FIT_062_a_boys_and_a_girls_name_are_two_names(a: str, b: str) -> None:
    assert classify(a, b).match_class is MatchClass.DIFFERENT


def test_FR_FIT_062_a_last_a_still_means_nothing_elsewhere() -> None:
    for a, b in (("VENKAT", "VENKATA"), ("VIJAY", "VIJAYA"), ("PRABHAKAR", "PRABHAKARA")):
        assert classify(a, b).match_class is MatchClass.VARIANT


def test_FR_FIT_062_one_slip_of_the_keyboard() -> None:
    assert letter_slip("CHARAN", "CHRAAN")
    assert letter_slip("HARSHITH", "HARSHIRH")
    assert not letter_slip("HASINI", "HARINI")  # r is not beside s
    assert not letter_slip("ANUSHA", "ANISHA")  # one vowel for another is another name
    assert not letter_slip("MEENA", "NEENA")  # the first letter
    assert not letter_slip("SAI", "SAIS")
    result = classify("K HARSHITH", "K HARSHIRH")
    assert result.match_class is MatchClass.TYPO
    assert result.details["typo_metric"] == "letter_slip"
