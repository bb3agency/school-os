"""Dates on papers and reports are the day in India, not the UTC day (FR-DDA-326)."""

from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.academics import attendance_letters, subjects
from app.core.subjects import Subject

# 00:30 IST on 1 June 2027 and on 1 January 2027: still the day before in UTC.
JUNE = dt.datetime(2027, 5, 31, 19, 0, tzinfo=dt.UTC)
NEW_YEAR = dt.datetime(2026, 12, 31, 19, 0, tzinfo=dt.UTC)


def test_FR_DDA_326_the_access_report_shows_the_day_in_india(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = SimpleNamespace(
        confirmed_at=JUNE,
        created_at=JUNE,
        issued_at=JUNE,
        updated_at=JUNE,
        result="promoted",
        percent=None,
        days_attended=None,
        reason="medical",
        percent_shown=None,
        status="requested",
        decided_on=None,
        kind="warning",
        as_of=dt.date(2027, 5, 31),
        delivery="printed",
        text_version=1,
        rule_version=1,
        period="annual",
        remark="Synthetic remark",
        subject_id=uuid.uuid4(),
    )
    batch = SimpleNamespace(period="annual", generated_at=JUNE, status="approved")
    monkeypatch.setattr("app.academics.subjects.yrepo.results_of_student", lambda *a, **k: [row])
    monkeypatch.setattr(
        "app.academics.subjects.erepo.condonations_of_student", lambda *a, **k: [row]
    )
    monkeypatch.setattr("app.academics.subjects.lrepo.letters_of_student", lambda *a, **k: [row])
    monkeypatch.setattr("app.academics.subjects.rrepo.results_of_student", lambda *a, **k: [])
    monkeypatch.setattr("app.academics.subjects.srepo.subjects_by_id", lambda *a, **k: {})
    monkeypatch.setattr("app.academics.subjects.rrepo.remarks_of_student", lambda *a, **k: [row])
    monkeypatch.setattr(
        "app.academics.subjects.rrepo.cards_with_batches_of_student", lambda *a: [(row, batch)]
    )
    session: Any = None
    subject = Subject("student", uuid.uuid4())

    year = subjects._year_results(session, subject)
    condonation = subjects._condonations(session, subject)
    letters = subjects._letters(session, subject)
    remarks, cards = subjects._computed(session, subject)

    assert year is not None
    assert condonation is not None
    assert letters is not None
    assert [
        year.rows[0][0],
        condonation.rows[0][0],
        letters.rows[0][0],
        remarks.rows[0][2],
        cards.rows[0][1],
    ] == ["01/06/2027"] * 5


def test_FR_DDA_326_a_letter_reference_takes_the_year_of_its_date() -> None:
    letter: Any = SimpleNamespace(
        id=uuid.uuid4(),
        issued_at=NEW_YEAR,
        kind=next(iter(attendance_letters.texts().kinds)),
        student=SimpleNamespace(full_name="Synthetica Student", admission_no="S/1"),
        section=SimpleNamespace(label="IX A"),
        percent=50,
        attended_days=50,
        counted_days=100,
        as_of=dt.date(2026, 12, 31),
        window_starts_on=dt.date(2026, 6, 1),
        cutoff_on=dt.date(2027, 3, 1),
        threshold_percent=75,
        board="CBSE",
        delivery="printed",
        text_version=1,
        rule_version=1,
    )
    page = attendance_letters._page(letter)
    assert page.issued_on == "01 Jan 2027"
    assert page.reference.startswith("AL/2027/")
