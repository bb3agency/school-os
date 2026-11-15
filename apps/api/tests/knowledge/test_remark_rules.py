"""Report-card remark drafts with AI: request builder, schema and server-side checks (ADR-0065;
FR-RC-041..FR-RC-047; docs/06 §10.7; invariants 4, 8, 13, 14). Pure: no database or provider.
Synthetic values only."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from app.knowledge.config.remarks import load_remarks_config
from app.knowledge.domain import ModelRole
from app.knowledge.gateway.fake_circulars import structured_reply
from app.knowledge.prompts.registry import load_prompt
from app.knowledge.remarks import drafts as d

CFG = load_remarks_config()
SUBJECTS = ("English", "Mathematics", "General Science", "Telugu")
GRADES = ("A1", "A2", "B1", "B2", "C1", "C2", "D", "E")


def _item(ref: str = "S1", **kw: Any) -> d.RemarkInput:
    base: dict[str, Any] = {
        "ref": ref,
        "overall_band": "good",
        "overall_grade": "B1",
        "trend": "improved",
        "attendance": "90% or more",
        "strengths": (d.RemarkSubject("English", "A1"),),
        "needs_work": (d.RemarkSubject("Mathematics", "C2"),),
        "other_subjects": (d.RemarkSubject("General Science", "B2"),),
        "base_draft": "[CHILD] has done good work this term. Work in English is especially good.",
    }
    base.update(kw)
    return d.RemarkInput(**base)


def _check(text: str, item: d.RemarkInput | None = None) -> str | None:
    return d.check(
        text, item or _item(), CFG, subject_names=SUBJECTS, grade_labels=GRADES, max_chars=300
    )


def test_FR_RC_043_the_request_builder_takes_no_personal_field() -> None:
    fields = {f.name for f in dataclasses.fields(d.RemarkInput)}
    assert fields == {
        "ref",
        "overall_band",
        "overall_grade",
        "trend",
        "attendance",
        "strengths",
        "needs_work",
        "other_subjects",
        "base_draft",
    }
    text = d.block(_item(base_draft="[CHILD] works well. Call 9876543210."))
    assert "9876543210" not in text, "values are masked again (invariant 4)"
    assert text.startswith("S1\n")


def test_FR_RC_041_role_prompt_and_config_are_versioned() -> None:
    role: ModelRole = "remark_draft"
    prompt = load_prompt(CFG.prompt.id, CFG.prompt.version)
    assert prompt.header.model_config_key == role
    assert prompt.placeholders == {"placeholder", "max_chars"}
    assert CFG.placeholder == "[CHILD]"


def test_FR_RC_042_requests_are_split_by_count_and_size() -> None:
    items = [_item(f"S{i}") for i in range(1, 2 * CFG.students_per_call + 2)]
    batches = d.build_requests(items, CFG)
    assert len(batches) == 3
    assert [len(b[1]) for b in batches] == [CFG.students_per_call, CFG.students_per_call, 1]
    for text, carried in batches:
        assert len(text) <= CFG.max_input_chars
        for item in carried:
            assert f"\n{item.ref}\n" in text


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("[CHILD] has shown good work. Work in English is especially good.", None),
        ("[CHILD] has 90% or more attendance and a B1 overall.", None),
        ("", d.EMPTY),
        ("[CHILD] scored 95% in English.", d.UNSUPPORTED_NUMBER),
        ("[CHILD] got A2 in English.", d.UNSUPPORTED_GRADE),
        ("[CHILD] got grade D overall.", d.UNSUPPORTED_GRADE),
        ("[CHILD] does well in Telugu.", d.OTHER_SUBJECT),
        ("[CHILD] is like S2 in class.", d.REF_IN_TEXT),
        ("[CHILD] behaves well in class.", d.FORBIDDEN_TERM),
        ("[CHILD] needs a counsellor.", d.FORBIDDEN_TERM),
        ("[CHILD]'s family should help.", d.FORBIDDEN_TERM),
        ("[CHILD] చాలా బాగా చదువుతారు.", d.NOT_ENGLISH),
        ("[CHILD] " + "works well. " * 40, d.TOO_LONG),
    ],
)
def test_FR_RC_045_every_rewrite_is_checked_against_its_own_child(
    text: str, reason: str | None
) -> None:
    assert _check(text) == reason


def test_FR_RC_045_validate_keeps_only_labels_of_this_request() -> None:
    items = [_item("S1"), _item("S2", strengths=(d.RemarkSubject("Telugu", "A1"),))]
    raw = {
        "remarks": [
            {"ref": "S1", "text": "[child] has shown good work in English."},
            {"ref": "S1", "text": "ignored second copy"},
            {"ref": "S9", "text": "[CHILD] is not in this request."},
            {"ref": "S2", "text": "[CHILD] does well in Telugu."},
        ]
    }
    out = d.validate(raw, items, CFG, subject_names=SUBJECTS, grade_labels=GRADES, max_chars=300)
    assert set(out) == {"S1", "S2"}
    assert out["S1"].text == "[CHILD] has shown good work in English."
    assert out["S2"].reason is None
    # S1 naming S2's subject fails for S1 only (no other-student leakage, FR-RC-045).
    raw = {"remarks": [{"ref": "S1", "text": "[CHILD] does well in Telugu."}]}
    out = d.validate(raw, items, CFG, subject_names=SUBJECTS, grade_labels=GRADES, max_chars=300)
    assert out["S1"].reason == d.OTHER_SUBJECT
    assert out["S2"].reason == d.MISSING


def test_FR_RC_045_another_childs_first_name_is_caught() -> None:
    roster = {"ravi", "lakshmi", "sai"}
    assert d.names_other_child("Ravi works well, like Lakshmi.", "Ravi", roster)
    assert not d.names_other_child("Ravi works well.", "Ravi", roster)


def test_FR_RC_047_the_offline_stand_in_round_trips() -> None:
    items = [_item("S1"), _item("S2")]
    text, carried = d.build_requests(items, CFG)[0]
    raw = structured_reply(d.SCHEMA, text)
    assert raw is not None
    out = d.validate(raw, carried, CFG, subject_names=SUBJECTS, grade_labels=GRADES, max_chars=300)
    assert all(c.text is not None for c in out.values()), out
