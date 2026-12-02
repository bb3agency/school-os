"""Aadhaar/PII redaction (CLAUDE.md invariant 4; PRV-013, PRV-015, SEC-008, SEC-013).

All numbers here are synthetic: they are generated in-process with a valid Verhoeff check digit
and never correspond to a real person (no real data in tests, invariant 11).
"""

from __future__ import annotations

import random
import re
import sys
import time
import unicodedata
import uuid

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from app.core.redaction import (
    AadhaarMatch,
    contains_full_aadhaar,
    contains_grouped_aadhaar,
    find_aadhaar,
    mask_aadhaar,
    redact,
    redact_log,
    verhoeff_check_digit,
    verhoeff_valid,
)

TELUGU_DIGITS = str.maketrans("0123456789", "౦౧౨౩౪౫౬౭౮౯")
DEVANAGARI_DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")


def generate_valid_aadhaar_like(rng: random.Random) -> str:
    """A synthetic 12-digit number with a valid Verhoeff check digit (test-only helper).

    It never leaves the test process and is not a real Aadhaar number.
    """
    body = str(rng.randint(2, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(10))
    return body + verhoeff_check_digit(body)


def make_invalid(number: str) -> str:
    """Flip the check digit so the Verhoeff checksum fails."""
    last = int(number[-1])
    return number[:-1] + str((last + 1) % 10)


RNG = random.Random(20260926)
VALID = generate_valid_aadhaar_like(RNG)
VALID_2 = generate_valid_aadhaar_like(RNG)
INVALID = make_invalid(VALID)


def spaced(n: str) -> str:
    return f"{n[:4]} {n[4:8]} {n[8:]}"


def hyphenated(n: str) -> str:
    return f"{n[:4]}-{n[4:8]}-{n[8:]}"


def masked(n: str) -> str:
    return f"XXXX XXXX {n[-4:]}"


# --- Verhoeff -------------------------------------------------------------------------------


def test_PRV_015_verhoeff_known_vectors() -> None:
    # Classic published Verhoeff examples: 236 -> check digit 3; 12345 -> 1.
    assert verhoeff_check_digit("236") == "3"
    assert verhoeff_valid("2363")
    assert not verhoeff_valid("2364")
    assert verhoeff_check_digit("12345") == "1"
    assert verhoeff_valid("123451")


def test_PRV_015_verhoeff_rejects_non_digits_and_empty() -> None:
    assert not verhoeff_valid("")
    assert not verhoeff_valid("12a4")
    assert not verhoeff_valid("1234 5678")


def test_PRV_015_verhoeff_accepts_telugu_digits() -> None:
    assert verhoeff_valid(VALID.translate(TELUGU_DIGITS))
    assert not verhoeff_valid(INVALID.translate(TELUGU_DIGITS))


def test_PRV_015_helper_generates_valid_numbers() -> None:
    rng = random.Random(1)
    for _ in range(50):
        n = generate_valid_aadhaar_like(rng)
        assert len(n) == 12
        assert verhoeff_valid(n)
        assert not verhoeff_valid(make_invalid(n))


# --- Aadhaar masking: table-driven ---------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (VALID, masked(VALID)),
        (spaced(VALID), masked(VALID)),
        (hyphenated(VALID), masked(VALID)),
        (f"{VALID[:6]} {VALID[6:]}", masked(VALID)),  # free grouping 6-6
        (f"{VALID[:2]}-{VALID[2:9]} {VALID[9:]}", masked(VALID)),  # mixed separators
        (f"{VALID[:4]}  {VALID[4:8]}  {VALID[8:]}", masked(VALID)),  # double spaces (OCR)
        (f"{VALID[:4]} - {VALID[4:8]} - {VALID[8:]}", masked(VALID)),
        (f"{VALID[:4]}\u00a0{VALID[4:8]}\u00a0{VALID[8:]}", masked(VALID)),  # NBSP
        (f"Student UID: {spaced(VALID)}.", f"Student UID: {masked(VALID)}."),
        (f"ఆధార్ సంఖ్య {spaced(VALID)} ఉంది", f"ఆధార్ సంఖ్య {masked(VALID)} ఉంది"),
        (f"విద్యార్థి{VALID}పేరు", f"విద్యార్థి{masked(VALID)}పేరు"),
        (f"({VALID})", f"({masked(VALID)})"),
        (f"a={VALID};b={VALID_2}", f"a={masked(VALID)};b={masked(VALID_2)}"),
        (f"Class 5 {spaced(VALID)}", f"Class 5 {masked(VALID)}"),  # neighbouring small number
    ],
)
def test_PRV_015_valid_aadhaar_is_masked(text: str, expected: str) -> None:
    assert redact(text) == expected
    assert mask_aadhaar(text) == expected


GAPS = [
    "\t",  # copied from a spreadsheet
    "\n",  # wrapped in a text area
    "\r\n",
    "   ",  # three spaces (PDF copy, OCR)
    "\u2002",  # en space
    "\u2003",  # em space
    "\u2009",  # thin space
    "\u202f",  # narrow no-break space
    "\u3000",  # ideographic space
    "\u200b",  # zero-width space
    "\ufeff",  # zero-width no-break space
    "\u2014",  # em dash
    "\u2212",  # minus sign
    "\uff0d",  # full-width hyphen-minus
    "  -  ",
    " \u2013 ",  # spaced en dash
]


@pytest.mark.parametrize("gap", ["    ", "\t\t\t\t", "\n\n\n\n\n", " -   ", "\u3000 \t \n "])
def test_PRV_015_input_check_refuses_what_whitespace_collapsing_would_store(gap: str) -> None:
    """DL-01: however wide the gap, the single-spaced text that would be stored is refused."""
    raw = gap.join([VALID[:4], VALID[4:8], VALID[8:]])
    assert contains_full_aadhaar(raw)
    assert contains_full_aadhaar(re.sub(r"\s+", " ", raw))


def test_PRV_015_structured_numbers_with_slashes_and_dots_are_not_joined() -> None:
    """Dots, slashes and commas are not separators: invoice numbers (``SOS/2026-27/000123``),
    dates and amounts must not read as Aadhaar numbers (audit DL-01 follow-up)."""
    for serial in range(100, 1100):
        text = f"SOS/2026-27/{serial:06d}"
        assert not contains_full_aadhaar(text), text
        assert redact(text) == text
    assert not contains_full_aadhaar("1234.5678.9012 / 12/03/2026 / 1,234,567,890")


@pytest.mark.parametrize("gap", GAPS)
def test_PRV_015_any_gap_that_collapses_or_reads_as_a_separator_is_detected(gap: str) -> None:
    """SEC-013 / invariant 4: input checks run on the raw text, and the stored value has its
    whitespace collapsed to single spaces; a tab, line break, wide space or zero-width character
    between the groups must not let a full Aadhaar number through (audit 2026-10-04, DL-01)."""
    text = f"Ref {gap.join([VALID[:4], VALID[4:8], VALID[8:]])} end"
    assert contains_full_aadhaar(text)
    assert VALID[:4] not in mask_aadhaar(text)
    assert masked(VALID) in mask_aadhaar(text)
    assert masked(VALID) in redact(text)
    assert [m.verhoeff for m in find_aadhaar(text)] == [True]


@pytest.mark.parametrize(
    "mark",
    [
        "\u00ad",  # soft hyphen (word processors, PDF copy)
        "\u200e",  # left-to-right mark (mixed Telugu/English text)
        "\u200f",  # right-to-left mark
        "\u202a",  # left-to-right embedding
        "\u202c",  # pop directional formatting
        "\u2066",  # left-to-right isolate
        "\u2069",  # pop directional isolate
        "\u2062",  # invisible times
        "\u061c",  # Arabic letter mark
        "\u180e",  # Mongolian vowel separator
    ],
)
def test_PRV_015_invisible_format_characters_inside_a_number_do_not_hide_it(mark: str) -> None:
    """SEC-013 / invariant 4: an invisible format character (category Cf) shows nothing on
    screen or in print, so ``2345<mark>67890124`` reads as a full Aadhaar number. It must be
    refused on input, masked in text pipelines and located, like a zero-width space."""
    for text in (
        f"Ref {VALID[:6]}{mark}{VALID[6:]} end",
        f"Ref {mark.join([VALID[:4], VALID[4:8], VALID[8:]])} end",
        f"Ref {VALID[:4]} {mark}{VALID[4:8]}{mark} {VALID[8:]} end",
    ):
        assert contains_full_aadhaar(text), ascii(text)
        assert masked(VALID) in mask_aadhaar(text), ascii(text)
        assert masked(VALID) in redact(text), ascii(text)
        assert masked(VALID) in redact_log(text), ascii(text)
        assert [m.verhoeff for m in find_aadhaar(text)] == [True], ascii(text)


def test_PRV_015_telugu_and_devanagari_digits_are_masked() -> None:
    for table in (TELUGU_DIGITS, DEVANAGARI_DIGITS):
        out = redact(f"సంఖ్య {spaced(VALID).translate(table)}")
        assert out == f"సంఖ్య {masked(VALID)}"


def test_PRV_015_invalid_checksum_without_context_is_untouched() -> None:
    assert redact(INVALID) == INVALID
    assert redact(f"Receipt {spaced(INVALID)} paid") == f"Receipt {spaced(INVALID)} paid"


@pytest.mark.parametrize(
    "template",
    [
        "Aadhaar: {n}",
        "aadhar no {n}",
        "UID {n}",
        "UIDAI ref {n}",
        "ఆధార్ {n}",
        "आधार {n}",
        "{n} (Aadhaar)",
    ],
)
def test_PRV_015_invalid_checksum_in_aadhaar_context_is_masked(template: str) -> None:
    text = template.format(n=spaced(INVALID))
    out = redact(text)
    assert INVALID not in re.sub(r"\D", "", out)
    assert masked(INVALID) in out


def test_PRV_015_context_further_than_20_chars_does_not_apply() -> None:
    text = "Aadhaar" + " filler text here, more " + spaced(INVALID)
    assert redact(text) == text


def test_PRV_015_uid_inside_word_is_not_context() -> None:
    text = f"guide {spaced(INVALID)}"
    assert redact(text) == text


@pytest.mark.parametrize("extra", ["1", "12", "0000"])
def test_PRV_015_contiguous_runs_longer_than_12_are_not_aadhaar(extra: str) -> None:
    for text in (VALID + extra, extra + VALID):
        # 13+ contiguous digits are some other identifier; never partially masked.
        assert mask_aadhaar(text) == text


def test_PRV_015_contains_full_aadhaar() -> None:
    assert contains_full_aadhaar(f"no {spaced(VALID)}")
    assert contains_full_aadhaar(VALID.translate(TELUGU_DIGITS))
    assert not contains_full_aadhaar(f"no {spaced(INVALID)}")
    assert not contains_full_aadhaar("last4 only: 1234")
    assert not contains_full_aadhaar(VALID + "7")


def test_PRV_015_mask_aadhaar_leaves_phones_and_emails() -> None:
    text = "call 9876543210 or mail ravi@example.org"
    assert mask_aadhaar(text) == text


def test_PRV_015_redact_normalises_to_nfc() -> None:
    decomposed = unicodedata.normalize("NFD", "café")
    assert redact(decomposed) == "café"


# --- Mobiles and emails --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("9876543210", "XXXXXX3210"),
        ("ph 98765 43210.", "ph XXXXXX3210."),
        ("+91 98765 43210", "XXXXXX3210"),
        ("+91-98765-43210", "XXXXXX3210"),
        ("+919876543210", "XXXXXX3210"),
        ("09876543210", "XXXXXX3210"),
        ("0 98765-43210", "XXXXXX3210"),
        ("తల్లి ఫోన్ 7012345678", "తల్లి ఫోన్ XXXXXX5678"),
        # Written in pairs after the country code: "91 98 76 54 32" is itself 10 digits
        # starting with 9, so the shortest window used to win and left "10" (six digits of the
        # number) in view (audit Q1-1).
        ("+91 98 76 54 32 10", "XXXXXX3210"),
        ("91 98 76 54 32 10", "XXXXXX3210"),
        ("0 98 76 54 32 10", "XXXXXX3210"),
        ("5123456789", "5123456789"),  # does not start with 6-9: not a mobile
        ("Roll 12 of 40", "Roll 12 of 40"),
        ("2026-09-26", "2026-09-26"),
    ],
)
def test_SEC_008_mobile_numbers_are_masked(text: str, expected: str) -> None:
    assert redact(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ravi.kumar@example.org", "[redacted-email]"),
        ("Mail: Sai_V+school@mail.example.co.in!", "Mail: [redacted-email]!"),
        ("<a.b@c.io>", "<[redacted-email]>"),
        ("no email here @ all", "no email here @ all"),
    ],
)
def test_SEC_008_emails_are_masked(text: str, expected: str) -> None:
    assert redact(text) == expected


def test_SEC_008_aadhaar_takes_priority_over_mobile() -> None:
    # A valid Aadhaar whose tail could look like a mobile is still masked as Aadhaar.
    text = f"98 {spaced(VALID)}"
    out = redact(text)
    assert VALID not in re.sub(r"\D", "", out)
    assert masked(VALID) in out


# --- Properties ----------------------------------------------------------------------------

NON_DIGIT_TEXT = st.text(
    alphabet=st.one_of(
        st.characters(min_codepoint=0x20, max_codepoint=0x7E, exclude_categories=["Nd"]),
        st.characters(min_codepoint=0x0C00, max_codepoint=0x0C7F, exclude_categories=["Nd"]),
    ),
    max_size=40,
)


@st.composite
def valid_numbers(draw: st.DrawFn) -> str:
    body = str(draw(st.integers(2, 9))) + "".join(
        str(d) for d in draw(st.lists(st.integers(0, 9), min_size=10, max_size=10))
    )
    return body + verhoeff_check_digit(body)


@st.composite
def formatted(draw: st.DrawFn, number: str) -> str:
    style = draw(st.sampled_from(["plain", "444", "hyphen", "free", "telugu"]))
    if style == "444":
        return spaced(number)
    if style == "hyphen":
        return hyphenated(number)
    if style == "telugu":
        return spaced(number).translate(TELUGU_DIGITS)
    if style == "free":
        cuts = sorted(draw(st.sets(st.integers(1, 11), max_size=4)))
        parts, prev = [], 0
        for cut in [*cuts, 12]:
            parts.append(number[prev:cut])
            prev = cut
        return " ".join(parts)
    return number


def digits_only(text: str) -> str:
    return "".join(str(unicodedata.digit(c)) for c in text if unicodedata.category(c) == "Nd")


@settings(max_examples=300)
@given(prefix=NON_DIGIT_TEXT, suffix=NON_DIGIT_TEXT, data=st.data(), number=valid_numbers())
def test_PRV_015_property_every_valid_number_is_masked(
    prefix: str, suffix: str, data: st.DataObject, number: str
) -> None:
    text = prefix + data.draw(formatted(number)) + suffix
    out = redact(text)
    assert number not in digits_only(out)
    assert contains_full_aadhaar(text)
    assert not contains_full_aadhaar(out)


@settings(max_examples=300)
@given(
    prefix=NON_DIGIT_TEXT,
    suffix=NON_DIGIT_TEXT,
    data=st.data(),
    numbers=st.lists(valid_numbers(), min_size=1, max_size=3),
    phone=st.from_regex(r"[6-9][0-9]{9}", fullmatch=True),
)
def test_PRV_015_property_masking_is_idempotent(
    prefix: str, suffix: str, data: st.DataObject, numbers: list[str], phone: str
) -> None:
    body = " ".join(data.draw(formatted(n)) for n in numbers)
    text = f"{prefix}{body} {phone} x@y.in{suffix}"
    once = redact(text)
    assert redact(once) == once
    assert mask_aadhaar(mask_aadhaar(text)) == mask_aadhaar(text)


@settings(max_examples=300)
@given(prefix=NON_DIGIT_TEXT, suffix=NON_DIGIT_TEXT, number=valid_numbers(), grouped=st.booleans())
def test_PRV_015_property_invalid_numbers_without_context_unchanged(
    prefix: str, suffix: str, number: str, grouped: bool
) -> None:
    invalid = make_invalid(number)
    context = re.compile(r"aa?dhaa?r|adhaa?r|uid|ఆధార్|आधार", re.IGNORECASE)
    assume(not context.search(prefix + suffix))
    assume("@" not in prefix + suffix)
    # 91 + [6-9]... is a mobile with country code; that is masked on purpose.
    assume(not re.fullmatch(r"91[6-9]\d{9}", invalid))
    text = prefix + (spaced(invalid) if grouped else invalid) + suffix
    assert redact(text) == unicodedata.normalize("NFC", text)


# --- UUIDs are identifiers, never Aadhaar candidates (false-positive fix) ----------------------

KNOWN_COLLISION = "a37058d2-1459-4055-8683-a2308be1de0d"  # digits across hyphens pass Verhoeff


def test_PRV_015_known_uuid_collision_is_not_aadhaar() -> None:
    assert not contains_full_aadhaar(KNOWN_COLLISION)
    assert mask_aadhaar(KNOWN_COLLISION) == KNOWN_COLLISION
    assert redact(f"student {KNOWN_COLLISION} updated") == f"student {KNOWN_COLLISION} updated"


@given(st.uuids())
def test_PRV_015_uuids_are_never_flagged_or_masked(value: uuid.UUID) -> None:
    for text in (str(value), str(value).upper(), f"id={value};", f"{value} {value}"):
        assert not contains_full_aadhaar(text)
        assert mask_aadhaar(text) == text


def test_PRV_015_real_aadhaar_next_to_a_uuid_is_still_found() -> None:
    body = "23456789012"
    number = body + verhoeff_check_digit(body)
    text = f"{KNOWN_COLLISION} {number[:4]} {number[4:8]} {number[8:]}"
    assert contains_full_aadhaar(text)
    masked = mask_aadhaar(text)
    assert masked.startswith(KNOWN_COLLISION)
    assert number not in masked.replace(" ", "")


# Request and trace ids are UUIDs written as 32 hex characters without hyphens; their digit
# runs look like mobile numbers (6-9 + 9 digits) or Aadhaar numbers now and then (SEC-008).
KNOWN_HEX_COLLISION = "req_01a0e0b9d6597733935fa0f8f875a46f"  # "6597733935" reads as a mobile


def test_SEC_008_known_hex_id_collision_is_not_a_phone() -> None:
    assert redact(f"request {KNOWN_HEX_COLLISION} done") == f"request {KNOWN_HEX_COLLISION} done"
    assert not contains_full_aadhaar(KNOWN_HEX_COLLISION)


@given(st.uuids())
def test_SEC_008_hex_ids_are_never_masked(value: uuid.UUID) -> None:
    for text in (value.hex, f"req_{value.hex}", f"trace_id={value.hex}"):
        assert redact(text) == text
        assert not contains_full_aadhaar(text)


def test_SEC_008_numbers_next_to_hex_ids_are_still_masked() -> None:
    body = "23456789012"
    number = body + verhoeff_check_digit(body)
    text = f"{KNOWN_HEX_COLLISION} 9876543210 {number}"
    masked = redact(text)
    assert masked.startswith(KNOWN_HEX_COLLISION)
    assert "9876543210" not in masked
    assert number not in masked
    assert contains_full_aadhaar(text)


# --- positions for image redaction (PRV-016) ------------------------------------------------


def test_PRV_016_find_aadhaar_reports_positions_digits_and_checksum() -> None:
    spaced = f"{VALID[:4]} {VALID[4:8]} {VALID[8:]}"
    text = f"Name: Synthetica  UID {spaced} / roll 12"
    found = find_aadhaar(text)
    assert found == [
        AadhaarMatch(text.index(spaced), text.index(spaced) + len(spaced), VALID, verhoeff=True)
    ]
    assert text[found[0].start : found[0].end] == spaced


def test_PRV_016_find_aadhaar_matches_what_mask_aadhaar_masks() -> None:
    # Keyword-near invalid numbers are masked too, so they are reported (verhoeff=False).
    text = f"Aadhaar {INVALID} and {VALID_2} and plain {INVALID}"
    found = find_aadhaar(text)
    assert [(m.digits, m.verhoeff) for m in found] == [(INVALID, False), (VALID_2, True)]
    masked = mask_aadhaar(text)
    assert masked.count(INVALID) == 1, "only the plain invalid number is left"
    assert VALID_2 not in masked
    assert text[found[0].start : found[0].end] == INVALID


def test_PRV_016_find_aadhaar_reports_windows_not_merged_regions() -> None:
    # Each qualifying 12-digit window is reported on its own (mask_aadhaar merges overlapping
    # ones), so callers can compare the windows found in different texts of one page.
    second = VALID[4:] + "123" + verhoeff_check_digit(VALID[4:] + "123")
    text = f"{VALID[:4]} {VALID[4:8]} {VALID[8:]} {second[-4:]}"
    found = find_aadhaar(text)
    assert [m.digits for m in found] == [VALID, second]
    assert found[0].start < found[1].start < found[0].end


def test_PRV_016_aadhaar_match_repr_never_shows_the_digits() -> None:
    # A match that ends up in a log line, an assertion message or a traceback must not carry
    # the number (invariants 4 and 5).
    match = find_aadhaar(f"{VALID[:4]} {VALID[4:8]} {VALID[8:]}")[0]
    for shown in (repr(match), str(match), f"{match!r}"):
        assert VALID not in shown
        assert VALID[:4] not in shown


def test_PRV_016_find_aadhaar_ignores_phones_uuids_and_long_blocks() -> None:
    assert find_aadhaar("+91 98765 43210") == []
    assert find_aadhaar(str(KNOWN_COLLISION)) == []
    assert find_aadhaar(VALID + "7") == []
    assert find_aadhaar("") == []


@settings(max_examples=200)
@given(prefix=NON_DIGIT_TEXT, suffix=NON_DIGIT_TEXT, data=st.data(), number=valid_numbers())
def test_PRV_016_property_every_valid_number_is_located(
    prefix: str, suffix: str, data: st.DataObject, number: str
) -> None:
    text = unicodedata.normalize("NFC", prefix + data.draw(formatted(number)) + suffix)
    found = [m for m in find_aadhaar(text) if m.digits == number]
    assert found
    assert found[0].verhoeff
    assert digits_only(text[found[0].start : found[0].end]) == number


# --- Dot, slash or comma separated numbers (audit 2026-10-04 data-layer note 11) -------------

PUNCT_SEPARATORS = (".", "/", ",")


def punctuated(n: str, sep: str) -> str:
    return f"{n[:4]}{sep}{n[4:8]}{sep}{n[8:]}"


@pytest.mark.parametrize("sep", PUNCT_SEPARATORS)
def test_DL_hardening_11_punctuated_aadhaar_is_refused_masked_and_found(sep: str) -> None:
    text = f"Guardian ID {punctuated(VALID, sep)} on file."
    assert contains_full_aadhaar(text)
    assert mask_aadhaar(text) == f"Guardian ID {masked(VALID)} on file."
    assert redact(text) == f"Guardian ID {masked(VALID)} on file."
    assert redact(redact(text)) == redact(text)
    matches = find_aadhaar(text)
    assert len(matches) == 1
    start = text.index(punctuated(VALID, sep))
    assert (matches[0].start, matches[0].end) == (start, start + 14)
    assert matches[0].digits == VALID
    assert matches[0].verhoeff


@pytest.mark.parametrize("sep", PUNCT_SEPARATORS)
def test_DL_hardening_11_punctuated_telugu_digits_are_masked(sep: str) -> None:
    text = f"ఆధార్ {punctuated(VALID, sep).translate(TELUGU_DIGITS)}"
    assert contains_full_aadhaar(text)
    assert mask_aadhaar(text).endswith("XXXX XXXX " + VALID[-4:])


@pytest.mark.parametrize("sep", PUNCT_SEPARATORS)
def test_DL_hardening_11_punctuated_needs_verhoeff_but_separators_may_mix(sep: str) -> None:
    """D52 widened the rule: the two separators no longer have to be the same character."""
    invalid = f"Ref {punctuated(INVALID, sep)}"
    assert not contains_full_aadhaar(invalid)
    assert redact(invalid) == invalid
    other = "/" if sep != "/" else "."
    mixed = f"Ref {VALID[:4]}{sep}{VALID[4:8]}{other}{VALID[8:]}"
    assert contains_full_aadhaar(mixed)
    assert redact(mixed) == f"Ref {masked(VALID)}"


@pytest.mark.parametrize("sep", PUNCT_SEPARATORS)
@pytest.mark.parametrize(
    "template",
    [
        "{p}{s}1234",  # a fourth group
        "1234{s}{p}",  # a group in front
        "9{p}",  # a longer leading group
        "{p}9",  # a longer trailing group
        "{p}{s}5",  # a trailing group after the same separator
    ],
)
def test_DL_hardening_11_punctuated_inside_a_longer_run_is_not_aadhaar(
    sep: str, template: str
) -> None:
    text = "No " + template.format(p=punctuated(VALID, sep), s=sep)
    assert not contains_full_aadhaar(text), text
    assert mask_aadhaar(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "SOS/2026-27/000123",
        "Receipt RCT/2026-27/004512 dated 07.10.2026",
        "Invoice SOS/2026-27/000123 for 1,234,567.00",
        "2026/10/07",
        "07.10.2026",
        "07/10/2026 and 2026.10.07",
        "1,234,567.00",
        "1234.5678",
        "12,34,567.50",
        "Amount 1234,5678 paid",
        "v1.2.3",
    ],
)
def test_DL_hardening_11_structured_numbers_stay_untouched(text: str) -> None:
    assert not contains_full_aadhaar(text)
    assert redact(text) == text
    assert mask_aadhaar(text) == text
    assert find_aadhaar(text) == []


def test_DL_hardening_11_invoice_and_receipt_serials_never_flagged() -> None:
    for serial in range(3000):
        for text in (
            f"SOS/2026-27/{serial:06d}",
            f"RCT/2026/{serial:04d}",
            f"{serial:04d}/2026/01",
            f"{serial:04d}.2026",
        ):
            assert not contains_full_aadhaar(text), text
            assert redact(text) == text


# --- D52: any mix of 1-3 separators between 4-digit groups -----------------------------------

D52_SEPARATORS = [
    ("{a}.{b}/{c}", "dot then slash"),
    ("{a} - {b} - {c}", "spaced hyphens"),
    ("{a}\u00a0\u00a0{b}_{c}", "two no-break spaces then underscore"),
    ("{a}/ {b} .{c}", "slash-space then space-dot"),
    ("{a}_{b}_{c}", "underscores"),
    ("{a}--{b}--{c}", "double hyphens"),
    ("{a}\u2014\u2014{b}\u2013{c}", "em dashes then en dash"),
    ("{a}\u202f{b}\u2009/{c}", "narrow no-break space, thin space and slash"),
    ("{a}\u200b.\u200b{b}\u2060_{c}", "zero-width characters around a dot"),
    ("{a}\u2212{b}\u2212{c}", "minus signs"),
    ("{a}._/{b}/._{c}", "three punctuation characters"),
    ("{a}\u00ad/\u00ad{b}.{c}", "soft hyphens around a slash"),
]


def d52(template: str, number: str) -> str:
    return template.format(a=number[:4], b=number[4:8], c=number[8:])


@pytest.mark.parametrize(("template", "label"), D52_SEPARATORS)
def test_PRV_015_D52_grouped_number_with_mixed_separators_is_masked(
    template: str, label: str
) -> None:
    """Invariant 4 / lead decision D52: 4-4-4 groups joined by 1-3 characters from whitespace
    (incl. NBSP and other Zs), dashes, dot, slash, underscore and Cf, in any mix, pass the
    Verhoeff check -> refused, masked, located."""
    number = d52(template, VALID)
    text = f"Guardian ID {number} on file."
    assert contains_full_aadhaar(text), label
    assert contains_grouped_aadhaar(text), label
    assert mask_aadhaar(text) == f"Guardian ID {masked(VALID)} on file.", label
    assert redact(text) == f"Guardian ID {masked(VALID)} on file.", label
    assert masked(VALID) in redact_log(text), label
    assert redact(redact(text)) == redact(text), label
    matches = find_aadhaar(text)
    assert matches, label
    start = text.index(number)
    assert (min(m.start for m in matches), max(m.end for m in matches)) == (
        start,
        start + len(number),
    ), label
    assert all(m.digits == VALID and m.verhoeff for m in matches), label


@pytest.mark.parametrize(("template", "label"), D52_SEPARATORS)
def test_PRV_015_D52_non_verhoeff_number_with_mixed_separators_stays(
    template: str, label: str
) -> None:
    text = f"Ref {d52(template, INVALID)} end"
    assert not contains_full_aadhaar(text), label
    assert not contains_grouped_aadhaar(text), label
    assert mask_aadhaar(text) == text, label
    assert redact(text) == text, label
    assert find_aadhaar(text) == [], label


def test_PRV_015_D52_brief_examples() -> None:
    for template in ("{a}.{b}/{c}", "{a} - {b} - {c}", "{a}\u00a0\u00a0{b}_{c}", "{a}/ {b} .{c}"):
        assert mask_aadhaar(d52(template, VALID)) == masked(VALID), ascii(template)
        assert mask_aadhaar(d52(template, INVALID)) == d52(template, INVALID), ascii(template)
    assert mask_aadhaar(VALID) == masked(VALID)
    assert mask_aadhaar(INVALID) == INVALID


def test_PRV_015_D52_four_separator_characters_are_not_a_group_join() -> None:
    """The rule is 1 to 3 characters; a wider gap of punctuation is not joined (whitespace runs
    are still collapsed by the input check, rule DL-01)."""
    text = f"Ref {VALID[:4]}._/.{VALID[4:8]}._/.{VALID[8:]}"
    assert not contains_full_aadhaar(text)
    assert mask_aadhaar(text) == text


def test_PRV_015_D52_every_format_character_is_a_gap() -> None:
    """Every Unicode Cf character known to this interpreter joins groups (no invisible gap)."""
    cf = [chr(c) for c in range(sys.maxunicode + 1) if unicodedata.category(chr(c)) == "Cf"]
    assert cf
    text = "".join(f"{VALID[:4]}{mark}{VALID[4:8]}{mark}{VALID[8:]} " for mark in cf)
    assert mask_aadhaar(text).count(masked(VALID)) == len(cf)


def test_PRV_015_D52_longer_digit_blocks_keep_their_boundaries() -> None:
    """Digits inside a 13+ digit block are not a group; existing semantics are kept."""
    for text in (
        f"No 9{d52('{a}.{b}/{c}', VALID)}",
        f"No {d52('{a}.{b}/{c}', VALID)}9",
        f"No {d52('{a}_{b}_{c}', VALID)}_1234",
        f"No 1234/{d52('{a}/{b}/{c}', VALID)}",
    ):
        assert not contains_full_aadhaar(text), text
        assert mask_aadhaar(text) == text, text


def test_PRV_015_D52_overlapping_windows_merge() -> None:
    """``a - b_c - d`` where ``b c d`` is also Verhoeff-valid: both windows are masked as one
    region keeping only the last four digits."""
    extra = next(f"{n:04d}" for n in range(10000) if verhoeff_valid(VALID[4:] + f"{n:04d}"))
    text = f"Ref {VALID[:4]} - {VALID[4:8]}_{VALID[8:]} - {extra} end"
    out = mask_aadhaar(text)
    assert out == f"Ref XXXX XXXX {extra} end"
    assert contains_grouped_aadhaar(text)
    assert len(find_aadhaar(text)) == 2


ADVERSARIAL = {
    "dot-joined groups": "1234." * 20000,
    "spaced hyphens": "1234 -" * 20000,
    "punctuation and zero-width": "1234._/\u200b" * 15000,
    "one long digit block": "1" * 100000,
    "huge gap": "1234" + " " * 100000 + "5678",
    "five-digit groups": "12345." * 10000 + "x",
    "four no-break spaces": "1234\u00a0\u00a0\u00a0\u00a0" * 15000,
}


@pytest.mark.parametrize("name", sorted(ADVERSARIAL))
def test_PRV_015_D52_adversarial_input_is_scanned_in_linear_time(name: str) -> None:
    """No catastrophic backtracking: every quantifier is bounded."""
    adversarial = ADVERSARIAL[name]
    started = time.perf_counter()
    mask_aadhaar(adversarial)
    contains_full_aadhaar(adversarial)
    redact(adversarial)
    assert time.perf_counter() - started < 5.0


# --- audit 2026-11-08 DPA-01: the maskers join every gap the input check collapses ------------


@pytest.mark.parametrize(
    "gap", ["    ", "\t\t\t\t", "\n\n\n\n\n", " -   ", "   -   ", "\u3000 \t \n ", " " * 40]
)
def test_PRV_015_DPA_01_masking_joins_any_whitespace_gap_the_input_check_refuses(gap: str) -> None:
    """Invariant 4 / SEC-013 (audit 2026-11-08 DPA-01): ``contains_full_aadhaar`` refuses a
    number however wide its whitespace gaps are (DL-01), but the maskers stopped at 3 gap
    characters, so text that is masked rather than refused (an Ask question, every string the
    AI gateway sends, model output, log lines) carried ``2345    6789    0124`` unmasked to the
    LLM provider and the embedding search. Every gap that collapses into a space is a join."""
    text = f"Is {gap.join([VALID[:4], VALID[4:8], VALID[8:]])} enrolled?"
    assert contains_full_aadhaar(text)
    for out in (mask_aadhaar(text), redact(text), redact_log(text)):
        assert VALID[:4] not in out, repr(out)
        assert masked(VALID) in out, repr(out)
    assert [m.verhoeff for m in find_aadhaar(text)] == [True]


ADVERSARIAL_WIDE = {
    "wide gaps then a letter": ("1234" + " " * 50 + "x") * 2000,
    "wide gaps around dashes": ("1234" + " " * 30 + "-" + " " * 30) * 2000,
    "alternating gap and dash": "1234" + " -" * 50000 + "x",
    "wide gaps around pipes": ("1234" + " " * 30 + "|" + " " * 30) * 2000,
    "pipe table of short numbers": "| 12 | 34 | 56 |" * 10000 + "x",
    "colons then a letter": ("1234" + " " * 40 + ":" + " " * 40 + "y") * 1500,
}


@pytest.mark.parametrize("name", sorted(ADVERSARIAL_WIDE))
def test_PRV_015_DPA_01_unbounded_gaps_are_scanned_in_linear_time(name: str) -> None:
    adversarial = ADVERSARIAL_WIDE[name]
    started = time.perf_counter()
    mask_aadhaar(adversarial)
    contains_full_aadhaar(adversarial)
    redact(adversarial)
    redact_log(adversarial)
    assert time.perf_counter() - started < 5.0


# --- DPA-03 (lead decision 2026-11-08, extends D52): OCR table separators ----------------------

TABLE_SEPARATORS = [
    "{a} | {b} | {c}",  # OCR table row
    "{a}|{b}|{c}",
    "| {a} | {b} | {c} |",  # markdown table row
    "{a}:{b}:{c}",
    "{a} : {b} : {c}",
    "{a}*{b}*{c}",
    "{a}  *  {b}  *  {c}",
    "{a}      |      {b}\t|\t{c}",  # wide gaps around the bar
    "{a} | {b}-{c}",  # mixed with the D52 separators
    "{a}:{b}.{c}",
]


@pytest.mark.parametrize("template", TABLE_SEPARATORS)
def test_PRV_015_DPA_03_table_separators_join_4_4_4_groups(template: str) -> None:
    """Invariant 4 (lead decision 2026-11-08 extending D52): a number grouped 4-4-4 with ``|``,
    ``:`` or ``*`` between the groups (any whitespace around them), as OCR and PDF extraction
    write table cells, is refused on input, masked by every masker and located for image
    redaction."""
    text = f"Row {d52(template, VALID)} end"
    assert contains_full_aadhaar(text), text
    assert contains_grouped_aadhaar(text), text
    for out in (mask_aadhaar(text), redact(text), redact_log(text)):
        assert VALID[:4] not in out, repr(out)
        assert VALID[4:8] not in out, repr(out)
        assert masked(VALID) in out, repr(out)
    assert [m.verhoeff for m in find_aadhaar(text)] == [True]


@pytest.mark.parametrize("template", ["{a} | {b} | {c}", "{a}:{b}:{c}", "{a}*{b}*{c}"])
def test_PRV_015_DPA_03_table_separators_need_verhoeff(template: str) -> None:
    text = f"Row {d52(template, INVALID)} end"
    assert not contains_full_aadhaar(text)
    assert mask_aadhaar(text) == text


def test_PRV_015_DPA_03_x_and_parentheses_stay_unjoined_and_times_stay_intact() -> None:
    """Only ``|``, ``:`` and ``*`` were added; ``x`` and parentheses are not separators, and a
    colon joins only three 4-digit groups, so clock times and ratios are never masked."""
    for text in (
        d52("{a}x{b}x{c}", VALID),
        d52("({a}) {b} {c}", VALID),
        "Periods 09:30 10:15 11:00 11:45 12:30 13:15 14:00",
        "Ratio 1:2:3, time 10:45:30",
    ):
        assert mask_aadhaar(text) == text, text
        assert not contains_full_aadhaar(text), text


# --- Boxed numbers (wave A2, lead decision D107): one digit per table cell ---------------------


@pytest.mark.parametrize(
    "cells",
    [list(VALID), [VALID[:4], VALID[4:]], [VALID[:8], VALID[8:]]],
    ids=["one digit per cell", "4 and 8", "8 and 4"],
)
@pytest.mark.parametrize("bar", [" | ", "|", "  |\t"])
def test_PRV_015_D107_a_number_in_boxes_is_masked(cells: list[str], bar: str) -> None:
    text = f"Aadhaar | {bar.join(cells)} | Class"
    assert contains_full_aadhaar(text)
    for out in (mask_aadhaar(text), redact(text), redact_log(text)):
        assert out == f"Aadhaar | {masked(VALID)} | Class"
    assert [m.digits for m in find_aadhaar(text) if m.verhoeff] == [VALID]


def test_PRV_015_D107_rows_of_counts_and_marks_stay() -> None:
    zeros = " | ".join("0" * 12)  # passes Verhoeff, and no Aadhaar number starts with 0
    ticks = " | ".join("1" + "0" * 30)
    longer = " | ".join([*VALID, "7"])  # 13 digit cells: a row of marks, not a number
    marks = " | ".join(VALID[i : i + 2] for i in range(0, 12, 2))  # six two-digit marks
    phone = "9876543210 | 12"
    for text in (zeros, ticks, longer, marks, phone, " | ".join(INVALID)):
        assert mask_aadhaar(text) == text, text
        assert not contains_full_aadhaar(text), text


def test_PRV_015_D107_boxed_scan_is_linear() -> None:
    text = "1 | " * 100_000
    started = time.perf_counter()
    mask_aadhaar(text)
    assert time.perf_counter() - started < 10
