"""The fee papers a parent keeps, printed by headless Chromium (FR-SHW-042): the receipt on the
school's paper and the tuition fee certificate, one sheet each, with every figure in the text.

Structure and text only (no pixel snapshots). Skipped only when no Chromium can be launched on
this machine; ``SOS_PDF_BROWSER`` names another browser of the computer
(FR-DEMO-042). Synthetic data only (invariant 11).
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

import pypdfium2 as pdfium
import pytest

from app.core.config import get_settings
from app.core.pdf import ChromiumRenderer
from app.fees import tax_config, tax_templates, templates

SCHOOL = {
    "name": "Synthetic Model English Medium High School",
    "address": "Door No. 45-12-8/3, Opposite RTC Complex, Synthetic Nagar 530000",
    "affiliation": "Recognised by the Government, Proc. Rc. No. 1234/B2/2009",
}
STUDENT = {
    "name": "Synthetica Venkata Lakshmi Durga Bhavani",
    "admission_no": "2016/123",
    "class_section": "X Krishnaveni",
    "parent_name": "Synthetic Venkata Ramana Rao",
}
SIZES = {"A4": (595.3, 841.9), "A5": (419.5, 595.3)}


@pytest.fixture(scope="module")
def renderer() -> ChromiumRenderer:
    from playwright.sync_api import Error, sync_playwright

    browser = get_settings().pdf_browser
    try:
        with sync_playwright() as p:
            p.chromium.launch(chromium_sandbox=False, executable_path=browser).close()
    except Error:
        pytest.skip("headless Chromium is not installed on this machine")
    return ChromiumRenderer(sandbox=False, timeout_ms=60_000, browser=browser)


def _sheets(pdf: bytes) -> tuple[list[str], tuple[float, float]]:
    """The text of each sheet, and the size of the first."""
    doc = pdfium.PdfDocument(pdf)
    try:
        texts = [re.sub(r"\s+", " ", p.get_textpage().get_text_range()) for p in doc]
        return texts, doc[0].get_size()
    finally:
        doc.close()


def _receipt(paper: str, lines: int) -> dict[str, Any]:
    return {
        "school": SCHOOL,
        "receipt_number": "RCT/2026-27/000123",
        "financial_year": "2026-27",
        "receipt_date": "2026-12-22",
        "academic_year": "2026-27",
        "student": STUDENT,
        "lines": [
            {
                "instalment_no": n,
                "label": f"Term {n}",
                "head_name": f"Synthetic fee head {n}",
                "amount": "12500.00",
                "amount_text": "12,500.00",
            }
            for n in range(1, lines + 1)
        ],
        "amount": "125000.00",
        "amount_text": "1,25,000.00",
        "amount_in_words": "Rupees One Lakh Twenty Five Thousand Only",
        "mode": "cash",
        "mode_details": {},
        "utr": None,
        "collected_by_name": "Synthetic Clerk",
        "gst_note": "Education services: exempt from GST",
        "balance_after": "5000.00",
        "balance_after_text": "5,000.00",
        "paper_size": paper,
        "template_version": "v2",
    }


@pytest.mark.parametrize(("paper", "sheet"), [("A4", "A4"), ("A5", "A5"), ("ROLL80", "A5")])
def test_FR_SHW_042_receipt_is_one_sheet_with_every_line(
    renderer: ChromiumRenderer, paper: str, sheet: str
) -> None:
    page = templates.render_receipt(_receipt(paper, 6), for_pdf=True)
    sheets, size = _sheets(renderer.render(page))
    assert len(sheets) == 1
    text = sheets[0]
    assert size == pytest.approx(SIZES[sheet], abs=2)
    for n in range(1, 7):
        assert f"Synthetic fee head {n}" in text
    for part in (
        SCHOOL["name"],
        STUDENT["name"],
        "RCT/2026-27/000123",
        "22/12/2026",
        "1,25,000.00",
        "Rupees One Lakh Twenty Five Thousand Only",
        "5,000.00",
        "Synthetic Clerk",
    ):
        assert part in text
    assert "CANCELLED" not in text


def test_FR_SHW_042_cancelled_receipt_says_so_on_paper(renderer: ChromiumRenderer) -> None:
    page = templates.render_receipt(
        _receipt("A5", 2), cancelled_on=dt.date(2026, 12, 23), for_pdf=True
    )
    sheets, _ = _sheets(renderer.render(page))
    assert len(sheets) == 1
    text = sheets[0]
    assert "CANCELLED on 23/12/2026" in text
    assert "RCT/2026-27/000123" in text


def _certificate(receipts: int) -> dict[str, Any]:
    cfg = tax_config.load_config()
    return {
        "school": SCHOOL,
        "student": STUDENT,
        "title": cfg.print.title,
        "serial_number": "TFC/2026-27/0007",
        "issued_on": "2026-12-22",
        "financial_year": "2026-27",
        "period_from": "2026-04-01",
        "period_to": "2027-03-31",
        "in_progress": True,
        "as_of": "2026-12-22",
        "legal": {
            "certifies": cfg.legal.certifies,
            "section_reference": cfg.legal.section_reference,
            "disclaimer": cfg.legal.disclaimer,
        },
        "heads": ["Tuition fee"],
        "receipts": [
            {
                "receipt_number": f"RCT/2026-27/{n:06d}",
                "receipt_date": "2026-06-10",
                "amount_text": "5,000.00",
                "refunded_text": "0.00",
            }
            for n in range(1, receipts + 1)
        ],
        "paid_text": "60,000.00",
        "refunded_text": "0.00",
        "amount_text": "60,000.00",
        "amount_in_words": "Rupees Sixty Thousand Only",
        "signatory_label": cfg.print.signatory_label,
        "template_version": cfg.print.template_version,
    }


def test_FR_SHW_045_a_year_of_monthly_receipts_is_one_a4_certificate(
    renderer: ChromiumRenderer,
) -> None:
    """The signatures of a family that pays monthly landed alone on a second sheet."""
    page = tax_templates.render_certificate(_certificate(12), for_pdf=True)
    sheets, size = _sheets(renderer.render(page))
    assert len(sheets) == 1
    assert size == pytest.approx(SIZES["A4"], abs=2)
    for part in ("TFC/2026-27/0007", "RCT/2026-27/000012", "60,000.00", "School seal"):
        assert part in sheets[0]


@pytest.mark.parametrize("receipts", [13, 14, 15, 16, 17, 18, 40])
def test_FR_SHW_045_certificate_signatures_never_stand_alone(
    renderer: ChromiumRenderer, receipts: int
) -> None:
    page = tax_templates.render_certificate(_certificate(receipts), for_pdf=True)
    sheets, _ = _sheets(renderer.render(page))
    assert "School seal" in sheets[-1]
    assert "Rupees Sixty Thousand Only" in sheets[-1]
