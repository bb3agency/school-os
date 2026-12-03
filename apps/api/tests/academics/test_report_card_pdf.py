"""Report cards printed by headless Chromium: one A4 page a card (FR-RC-014, FR-QA5-065).

Skipped only when no Chromium can be launched on this machine (like tests/certificates/test_pdf.py).
Synthetic data only (invariant 11).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pypdfium2 as pdfium
import pytest

from app.academics import report_card_templates as templates
from app.academics.assessment_schemes import get_scheme
from app.academics.report_card_schemas import (
    CardAttendance,
    CardColumn,
    CardSubject,
    ReportCardContent,
)
from app.academics.scheme_service import grade_bands
from app.core.pdf import ChromiumRenderer

pytestmark = pytest.mark.chromium


def _card(subjects: int) -> ReportCardContent:
    scheme = get_scheme("bseap-cce")
    assert scheme is not None
    columns = [CardColumn(key=e.key, label=e.key, kind="exam_type") for e in scheme.exam_types]
    return ReportCardContent(
        template="cce",
        school_name="Synthetic Model English Medium High School",
        school_address="Door No. 45-12-8/3, Opposite RTC Complex, Synthetic Nagar 530000",
        school_affiliation="Recognised by the Government, Proc. Rc. No. 1234/B2/2009",
        school_place="Synthetic",
        title="Annual report card",
        period="annual",
        period_name="Annual",
        year_label="2026-27",
        class_label="Class X Krishnaveni",
        student_name="Synthetica Venkata Lakshmi Durga Bhavani",
        admission_no="2016/123",
        roll_no="12",
        scheme_key=scheme.key,
        scheme_name=scheme.name,
        scheme_version=scheme.version,
        columns=columns,
        subjects=[
            CardSubject(
                code=f"S{n}",
                name="Environmental and Social Science",
                cells=["45/50"] * len(columns),
                percent=Decimal("88.5"),
                grade="A2",
            )
            for n in range(subjects)
        ],
        overall_percent=Decimal("88.5"),
        overall_grade="A2",
        rank=12,
        rank_of=45,
        attendance=CardAttendance(present=200, working_days=220),
        remark=("Works steadily and helps others. " * 10)[:300],
        grades=grade_bands(scheme),
        generated_on=dt.date(2026, 12, 3),
        generation=2,
    )


def test_FR_QA5_065_a_card_with_many_subjects_stays_one_page() -> None:
    from playwright.sync_api import Error, sync_playwright

    try:
        with sync_playwright() as p:
            p.chromium.launch(chromium_sandbox=False).close()
    except Error:
        pytest.skip("headless Chromium is not installed on this machine")
    cards = [(_card(n), f"synthetic-{n}") for n in (6, 8, 9, 12)]
    page = templates.render_page(
        cards, title="Report cards", draft=False, approved_on=dt.date(2026, 12, 3), for_pdf=True
    )
    doc = pdfium.PdfDocument(ChromiumRenderer(sandbox=False, timeout_ms=60_000).render(page))
    try:
        assert len(doc) == len(cards)
    finally:
        doc.close()
