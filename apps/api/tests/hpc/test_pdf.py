"""Holistic progress cards printed by headless Chromium (FR-SHW-042; FR-HPC): A4, each child's
card starts on its own sheet, and nothing entered is lost on the paper.

Structure and text only (no pixel snapshots). Skipped only when no Chromium can be launched on
this machine; ``SOS_PDF_BROWSER`` names another browser of the computer
(FR-DEMO-042). Synthetic data only (invariant 11).
"""

from __future__ import annotations

import datetime as dt
import re

import pypdfium2 as pdfium
import pytest

from app.core.config import get_settings
from app.core.pdf import ChromiumRenderer
from app.hpc import templates
from app.hpc.schemas import (
    CardAttendance,
    CardDomain,
    CardPart,
    CardRow,
    HpcCardContent,
    HpcLevelOut,
)


def _card(name: str) -> HpcCardContent:
    scale = [HpcLevelOut(value=1, label="Beginner"), HpcLevelOut(value=2, label="Proficient")]
    return HpcCardContent(
        school_name="Synthetic Model English Medium High School",
        school_address="Synthetic Nagar 530000",
        school_affiliation="",
        title="Holistic progress card",
        stage="preparatory",
        format_key="synthetic",
        format_version=1,
        verified=False,
        term="T1",
        term_name="Term 1",
        year_label="2026-27",
        class_label="Class V A",
        student_name=name,
        admission_no="SYN-1",
        roll_no="1",
        attendance=CardAttendance(present=90, working_days=100, until=dt.date(2026, 12, 22)),
        parts=[
            CardPart(
                key="teacher",
                title="Teacher's observations",
                scale=scale,
                domains=[
                    CardDomain(
                        title=f"Synthetic domain {d}",
                        rows=[
                            CardRow(
                                label=f"Synthetic goal {d}.{r}",
                                kind="level",
                                value="Proficient",
                                level=2,
                            )
                            for r in range(1, 7)
                        ],
                    )
                    for d in range(1, 9)
                ],
            )
        ],
        generated_on=dt.date(2026, 12, 22),
        generation=1,
    )


def test_FR_SHW_042_each_progress_card_starts_on_its_own_a4_sheet() -> None:
    from playwright.sync_api import Error, sync_playwright

    browser = get_settings().pdf_browser
    try:
        with sync_playwright() as p:
            p.chromium.launch(chromium_sandbox=False, executable_path=browser).close()
    except Error:
        pytest.skip("headless Chromium is not installed on this machine")
    names = ["Synthetica First", "Synthetica Second"]
    page = templates.render_page(
        [(_card(n), f"ref-{i}") for i, n in enumerate(names)],
        title="Progress cards",
        draft=False,
        approved_on=dt.date(2026, 12, 22),
        for_pdf=True,
    )
    doc = pdfium.PdfDocument(
        ChromiumRenderer(sandbox=False, timeout_ms=60_000, browser=browser).render(page)
    )
    try:
        sheets = [re.sub(r"\s+", " ", x.get_textpage().get_text_range()) for x in doc]
        assert doc[0].get_size() == pytest.approx((595.3, 841.9), abs=2)
    finally:
        doc.close()
    starts = [next(i for i, text in enumerate(sheets) if name in text) for name in names]
    assert starts[0] == 0
    assert starts[1] > 0
    for start, end in ((0, starts[1]), (starts[1], len(sheets))):
        text = " ".join(sheets[start:end])
        assert len([1 for n in names if n in text]) == 1, "two children never share a sheet"
        for d in range(1, 9):
            for r in range(1, 7):
                assert f"Synthetic goal {d}.{r}" in text
        for part in ("90 of 100 working days", "Class teacher", "Parent or guardian"):
            assert part in text
