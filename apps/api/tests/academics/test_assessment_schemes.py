"""Assessment scheme files and the weighted result engine (FT-03; lead decision D89;
FR-MRK-041, FR-MRK-043..FR-MRK-046; invariant 13). Pure: no database. Synthetic marks only.
"""

from __future__ import annotations

import datetime as dt
import itertools
import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.academics import report_card_templates as templates
from app.academics.assessment_schemes import (
    ANNUAL,
    Paper,
    Scheme,
    compute,
    get_scheme,
    load_schemes,
    weight_errors,
)
from app.academics.report_card_schemas import (
    CardAttendance,
    CardColumn,
    CardSubject,
    GradeBandOut,
    ReportCardContent,
)
from app.core.redaction import verhoeff_check_digit
from app.tenancy.service import strftime_pattern

D = Decimal


def _paper(exam_type: str, marks: float | None, max_marks: float = 20, *, absent: bool = False,
           day: int = 1) -> Paper:  # fmt: skip
    return Paper(
        exam_id=uuid.uuid4(),
        exam_type=exam_type,
        held_on=dt.date(2026, 7, day),
        marks=None if marks is None or absent else D(str(marks)),
        max_marks=D(str(max_marks)),
        absent=absent,
    )


def test_FR_MRK_041_three_unverified_schemes_with_source() -> None:
    schemes = load_schemes()
    assert set(schemes) == {"bseap-cce", "cbse-secondary", "cisce"}
    for s in schemes.values():
        assert s.verified is False
        assert len(s.source) > 20
        assert sum(c.weight for c in s.components) == 100
        assert s.grades[-1].min == 0
        assert s.periods[-1] == ANNUAL


def test_FR_MRK_041_bseap_is_fa_20_and_sa_80() -> None:
    s = get_scheme("bseap-cce")
    assert s is not None
    assert s.default_weights() == {"formative": 20, "summative": 80}
    assert [e.key for e in s.types_in("T1")] == ["FA1", "FA2", "SA1"]
    assert [e.key for e in s.types_in("T2")] == ["FA3", "FA4", "SA2"]


def test_FR_MRK_041_cbse_is_80_written_and_20_internal() -> None:
    s = get_scheme("cbse-secondary")
    assert s is not None
    weights = s.default_weights()
    assert weights["written"] == 80
    assert sum(v for k, v in weights.items() if k != "written") == 20


def _raw(**changes: object) -> dict[str, object]:
    s = get_scheme("cisce")
    assert s is not None
    raw = s.model_dump()
    raw.update(changes)
    return raw


def test_FR_MRK_041_broken_scheme_files_are_refused() -> None:
    s = get_scheme("cisce")
    assert s is not None
    comps = [c.model_dump() for c in s.components]
    comps[0]["weight"] = 30
    with pytest.raises(ValidationError, match="add up to 100"):
        Scheme.model_validate(_raw(components=comps))
    comps = [c.model_dump() for c in s.components]
    comps[0]["min_weight"] = 25  # weight 20 outside 25..40
    with pytest.raises(ValidationError, match="outside"):
        Scheme.model_validate(_raw(components=comps))
    types = [e.model_dump() for e in s.exam_types]
    types[0]["component"] = "nonexistent"
    with pytest.raises(ValidationError, match="unknown component"):
        Scheme.model_validate(_raw(exam_types=types))
    grades = [g.model_dump() for g in s.grades][:-1]  # no band down to 0
    with pytest.raises(ValidationError, match="down to 0"):
        Scheme.model_validate(_raw(grades=grades))


def test_FR_MRK_043_weights_only_within_bounds_and_total_100() -> None:
    s = get_scheme("bseap-cce")
    assert s is not None
    assert weight_errors(s, {"formative": 30, "summative": 70}) == []
    assert ("weights.formative", "weight_out_of_bounds") in weight_errors(
        s, {"formative": 10, "summative": 90}
    )
    assert weight_errors(s, {"formative": 30, "summative": 80}) == [("weights", "weights_not_100")]
    assert ("weights.summative", "weight_missing") in weight_errors(s, {"formative": 20})
    assert ("weights.extra", "unknown_component") in weight_errors(
        s, {"formative": 20, "summative": 80, "extra": 0}
    )


def test_FR_MRK_044_term_result_is_weighted_and_graded() -> None:
    s = get_scheme("bseap-cce")
    assert s is not None
    papers = [_paper("FA1", 15), _paper("FA2", 17), _paper("SA1", 60, 80)]
    r = compute(s, s.default_weights(), papers, "T1")
    # formative: mean(75, 85) = 80; summative 75; 0.2 * 80 + 0.8 * 75 = 76
    assert r.percent == D("76.00")
    assert r.grade == "B1"
    assert r.points == 8
    assert {c.key: c.percent for c in r.components} == {
        "formative": D("80.00"),
        "summative": D("75.00"),
    }
    # T2 papers do not count in T1, every paper counts in the annual result
    later = [*papers, _paper("SA2", 80, 80)]
    assert compute(s, s.default_weights(), later, "T1").percent == D("76.00")
    annual = compute(s, s.default_weights(), later, ANNUAL)
    # summative: mean(75, 100) = 87.5; 0.2 * 80 + 0.8 * 87.5 = 86
    assert annual.percent == D("86.00")
    assert annual.grade == "A2"


def test_FR_MRK_044_school_weights_change_the_result() -> None:
    s = get_scheme("bseap-cce")
    assert s is not None
    papers = [_paper("FA1", 20), _paper("SA1", 40, 80)]
    assert compute(s, {"formative": 50, "summative": 50}, papers, "T1").percent == D("75.00")


def test_FR_MRK_005_absent_papers_are_left_out_and_weights_spread() -> None:
    s = get_scheme("bseap-cce")
    assert s is not None
    papers = [_paper("FA1", None, absent=True), _paper("SA1", 60, 80)]
    r = compute(s, s.default_weights(), papers, "T1")
    formative = next(c for c in r.components if c.key == "formative")
    assert formative.percent is None
    assert formative.absent == 1
    assert r.percent == D("75.00")  # summative carries the whole weight
    assert next(c for c in r.components if c.key == "summative").weight == D("100.00")


def test_FR_MRK_046_best_of_and_latest_combine_rules() -> None:
    s = get_scheme("cbse-secondary")
    assert s is not None
    papers = [
        _paper("PT1", 10, day=1),
        _paper("PT2", 18, day=2),
        _paper("PT3", 16, day=3),
        _paper("HY", 40, 80, day=4),
        _paper("AE", 72, 80, day=5),
    ]
    annual = compute(s, s.default_weights(), papers, ANNUAL)
    pt = next(c for c in annual.components if c.key == "periodic_test")
    assert pt.percent == D("85.00")  # best two of 50, 90, 80
    written = next(c for c in annual.components if c.key == "written")
    assert written.percent == D("90.00")  # last term only: the annual exam
    # weights 80 written + 5 periodic tests (others have no papers): (90*80 + 85*5) / 85
    assert annual.percent == D("89.71")


def test_FR_MRK_044_no_papers_no_result() -> None:
    s = get_scheme("cisce")
    assert s is not None
    r = compute(s, s.default_weights(), [_paper("IA1", 15)], "T2")
    assert r.percent is None
    assert r.grade is None
    assert r.exam_ids == ()


def test_FR_MRK_044_grade_uses_the_whole_percentage_half_up() -> None:
    s = get_scheme("bseap-cce")
    assert s is not None
    band = s.grade_for(D("90.50"))
    assert band is not None
    assert band.grade == "A1"
    band = s.grade_for(D("90.49"))
    assert band is not None
    assert band.grade == "A2"


def _content(**changes: object) -> ReportCardContent:
    base: dict[str, object] = {
        "template": "cce",
        "school_name": "Synthetic Public School",
        "school_address": "1 Synthetic Road, Guntur",
        "school_affiliation": "",
        "school_place": "Guntur",
        "title": "Progress report card",
        "period": "T1",
        "period_name": "Term 1",
        "year_label": "2026-27",
        "class_label": "Class IX A",
        "student_name": "Synthetic <b>Ravi</b>",
        "admission_no": "A-1",
        "roll_no": "1",
        "scheme_key": "bseap-cce",
        "scheme_name": "AP State Board CCE (FA and SA)",
        "scheme_version": 1,
        "columns": [CardColumn(key="FA1", label="FA1", kind="exam_type")],
        "subjects": [
            CardSubject(
                code="MAT", name="Mathematics", cells=["18/20"], percent=D("90"), grade="A2"
            ),
        ],
        "overall_percent": D("90"),
        "overall_grade": "A2",
        "rank": None,
        "rank_of": None,
        "attendance": CardAttendance(present=40, working_days=44),
        "remark": "Works steadily.",
        "grades": [
            GradeBandOut(grade="A1", min=91, max=100),
            GradeBandOut(grade="E", min=0, max=90),
        ],
        "generated_on": dt.date(2026, 10, 1),
        "generation": 1,
    }
    base.update(changes)
    return ReportCardContent.model_validate(base)


def test_FR_RC_014_template_escapes_masks_and_marks_drafts() -> None:
    digits = "23456789012"
    aadhaar = digits + str(verhoeff_check_digit(digits))
    content = _content(remark=f"Note {aadhaar}")
    page = templates.render_page([(content, "ref1")], title="t", draft=True, approved_on=None)
    assert "<b>Ravi</b>" not in page
    assert "&lt;b&gt;Ravi&lt;/b&gt;" in page
    assert aadhaar not in page
    assert "DRAFT" in page
    assert "40 of 44 working days" in page
    assert "Rank in section" not in page
    assert "<script" not in page
    approved = templates.render_page(
        [(_content(rank=2, rank_of=30), "ref1")],
        title="t",
        draft=False,
        approved_on=dt.date(2026, 10, 2),
        logo="data:image/png;base64,iVBORw0KGgo=",
    )
    assert "DRAFT" not in approved
    assert "Rank in section:</strong> 2 of 30" in approved
    assert "Approved by the principal on 02/10/2026" in approved
    assert 'src="data:image/png;base64,iVBORw0KGgo="' in approved
    # FR-WALK-011: the school's own date format (Settings), DD/MM/YYYY unless it chose another.
    dashed = templates.render_page(
        [(_content(), "ref1")],
        title="t",
        draft=False,
        approved_on=dt.date(2026, 10, 2),
        date_pattern=strftime_pattern("DD-MM-YYYY"),
    )
    assert "Approved by the principal on 02-10-2026" in dashed


def test_FR_RC_014_print_csp_pins_the_style() -> None:
    assert "style-src 'sha256-" in templates.STYLE_CSP
    assert "img-src data:" in templates.STYLE_CSP
    assert "script-src" not in templates.STYLE_CSP


# --- F14 (D101) -----------------------------------------------------------------------------------


def test_FR_MRK_058_grade_bands_are_whole_number_ranges() -> None:
    from app.academics.scheme_service import grade_bands

    for scheme in load_schemes().values():
        bands = grade_bands(scheme)
        assert bands, scheme.key
        assert bands[0].max == 100
        assert bands[-1].min == 0
        for band in bands:
            assert isinstance(band.min, int)
            assert isinstance(band.max, int)
            assert band.min <= band.max
        # contiguous, no gaps or overlaps: each band ends one below the band above it
        for upper, lower in itertools.pairwise(bands):
            assert lower.max == upper.min - 1, scheme.key
    page = templates.render_page([(_content(), "ref1")], title="t", draft=True, approved_on=None)
    assert "<span>A1: 91-100</span>" in page
    assert "<span>E: 0-90</span>" in page


def test_FR_MRK_054_only_remark_drafts_read_results_for_the_gateway() -> None:
    """Results reach an AI provider only as the minimum facts of FR-RC-043 (ADR-0065): the
    gateway never imports academics, and the one knowledge module that reads academics uses the
    remark-draft input only, never the full card or the section results."""
    import re
    from pathlib import Path

    app_dir = Path(templates.__file__).resolve().parents[1]
    for path in (app_dir / "knowledge" / "gateway").rglob("*.py"):
        assert "app.academics" not in path.read_text("utf-8"), path
    readers: dict[str, set[str]] = {}
    for path in (app_dir / "knowledge").rglob("*.py"):
        source = path.read_text("utf-8")
        if "app.academics" not in source:
            continue
        readers[path.relative_to(app_dir).as_posix()] = set(
            re.findall(r"\bacademics\.([A-Za-z_]+)", source)
        )
    results = {"report_card_data", "results_of_section", "subject_report", "remark_draft_input"}
    assert {p for p, used in readers.items() if used & results} == {"knowledge/remark_drafts.py"}
    assert readers["knowledge/remark_drafts.py"] & results == {"remark_draft_input"}
