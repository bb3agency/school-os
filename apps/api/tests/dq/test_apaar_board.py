"""APAAR on board forms: the "will block the form" list per class and section
(FR-APC-008..FR-APC-020; invariants 3-7). Synthetic data only: APAAR-like IDs from
:func:`app.devtools.fake_ids.synthetic_apaar_id`.

The authz matrix (tests/security/test_authz_matrix.py) covers every role and the BOLA suite
another school's section in the path; these tests cover the classification, the counts, the
reach, the print and its audit, refusals and the logs.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import random
import re
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text
from structlog.testing import capture_logs

from app.devtools.fake_ids import synthetic_apaar_id
from app.dq import apaar_board as ab
from app.dq import apaar_board_page as page
from app.dq import readiness as rd
from app.students import service as students
from app.students.schemas import ValueIn

DS = sys.modules["sos_test_dq_support"]
RNG = random.Random(uuid.uuid4().int)
SUMMARY = "/api/v1/dq/apaar-board"
PRINT = "/api/v1/dq/apaar-board/print"
# A 12-digit number that passes the Verhoeff check (synthetic, not a real Aadhaar number).
VERHOEFF_12 = "234123412346"


def _apaar_support() -> ModuleType:
    name = "sos_test_apaar_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "apaar" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# --- configuration and classification (no database) ---------------------------------------------


def test_FR_APC_008_config_is_versioned_unverified_and_cbse_only() -> None:
    cfg = ab.load_config()
    assert cfg.version >= 1
    assert cfg.verified is False
    assert cfg.source
    cbse = cfg.boards["CBSE"]
    assert cbse.required is True
    assert cbse.refusal_code == "REFUSED"
    assert set(cbse.all_classes) == {"IX", "X", "XI", "XII"}
    assert {f.key: f.classes for f in cbse.forms} == {
        "cbse-registration": ("IX", "XI"),
        "cbse-loc": ("X", "XII"),
    }
    # No public source found for the State Board or CISCE: not applicable, with a note.
    for board in ("BSEAP", "CISCE"):
        assert cfg.boards[board].required is False
        assert cfg.boards[board].note
    assert set(cfg.reasons) == set(ab.REASONS)
    # The class follows a requiring board when it may follow several.
    assert cfg.board_for("X", ["BSEAP", "CBSE"]) == ("CBSE", cbse)
    assert cfg.board_for("X", ["BSEAP"]) == ("BSEAP", cfg.boards["BSEAP"])
    assert cfg.board_for("VIII", ["CBSE"]) is None


def test_FR_APC_008_config_validation_refuses_incomplete_entries() -> None:
    raw: dict[str, Any] = json.loads(ab.load_config().model_dump_json())
    bad = json.loads(json.dumps(raw))
    bad["boards"]["CBSE"]["refusal_code"] = None
    with pytest.raises(ValueError, match="refusal code"):
        ab.parse_config(bad)
    bad = json.loads(json.dumps(raw))
    del bad["reasons"]["consent_refused"]
    with pytest.raises(ValueError, match="reasons"):
        ab.parse_config(bad)
    bad = json.loads(json.dumps(raw))
    bad["boards"]["BSEAP"]["note"] = None
    with pytest.raises(ValueError, match="note"):
        ab.parse_config(bad)


def _item(owner: rd.Owner, *, reason: rd.Reason = "mismatch", attr: str = "full_name") -> rd.Item:
    source = {"parent_aadhaar": "aadhaar_as_printed", "school_udise": "udise_plus"}.get(owner)
    return rd.Item(
        attribute=attr,
        reason=reason,
        owner=owner,
        sources=(source or "admission_register",),
        source=source,
    )


def _inputs(**kw: Any) -> ab.StudentInputs:
    base: dict[str, Any] = {
        "consent": "pending",
        "apaar_values": {},
        "canonical": None,
        "verified": False,
        "duplicate": False,
        "items": (),
    }
    return ab.StudentInputs(**{**base, **kw})


def _codes(result: ab.Assessment) -> list[str]:
    return [line.code for line in result.reasons]


def test_FR_APC_011_refusals_are_refusals_never_a_gap_to_chase() -> None:
    """A refusal or withdrawal is lawful: one line with the board's code, no consent form, no
    other reason (FR-APC-006, ADR-0039)."""
    for consent, code in (("refused", "consent_refused"), ("withdrawn", "consent_withdrawn")):
        result = ab.assess(_inputs(consent=consent, items=(_item("parent_aadhaar"),)))
        assert result.status == "refused"
        assert _codes(result) == [code]
        (line,) = result.reasons
        assert line.actions == ("board_refusal_code",)
        assert line.blocking is False
        assert "print_consent_form" not in line.actions


def test_FR_APC_012_no_apaar_id_reasons_and_generation_differences() -> None:
    pending = ab.assess(_inputs(items=(_item("parent_aadhaar"), _item("school_udise", attr="dob"))))
    assert pending.status == "blocked"
    assert _codes(pending) == ["consent_pending", "generation_mismatch", "generation_mismatch"]
    assert pending.reasons[0].actions == ("print_consent_form", "record_consent")
    parent, udise = pending.reasons[1:]
    assert (parent.owner, parent.actions, parent.attributes) == (
        "parent_aadhaar",
        ("parent_letter",),
        ("full_name",),
    )
    assert (udise.owner, udise.actions, udise.sources) == (
        "school_udise",
        ("udise_correction",),
        ("udise_plus",),
    )
    given = ab.assess(_inputs(consent="given"))
    assert (given.status, _codes(given)) == ("blocked", ["no_apaar_id"])
    assert given.reasons[0].actions == ("record_apaar_id",)
    missing = ab.assess(_inputs(consent="given", items=(_item("unknown", reason="missing"),)))
    assert _codes(missing) == ["no_apaar_id", "details_missing"]
    assert missing.reasons[1].actions == ("record_details",)
    register = ab.assess(_inputs(consent="given", items=(_item("school_register"),)))
    assert register.reasons[1].actions == ("change_request",)
    # Advisory differences (capital letters only) do not count.
    advisory = rd.Item("full_name", "mismatch", "school_udise", ("udise_plus",), advisory=True)
    assert _codes(ab.assess(_inputs(consent="given", items=(advisory,)))) == ["no_apaar_id"]


def test_FR_APC_013_apaar_id_format_duplicate_and_verification() -> None:
    number = synthetic_apaar_id(RNG)
    ready = ab.assess(_inputs(consent="given", canonical=number, verified=True))
    assert (ready.status, ready.has_id, ready.reasons) == ("ready", True, ())
    # An ID recorded before the consent register: consent is not asked again.
    assert ab.assess(_inputs(canonical=number, verified=True)).status == "ready"
    unverified = ab.assess(_inputs(consent="given", canonical=number))
    assert (unverified.status, unverified.has_id, _codes(unverified)) == (
        "check",
        False,
        ["apaar_id_unverified"],
    )
    with_diff = ab.assess(
        _inputs(consent="given", canonical=number, verified=True, items=(_item("school_udise"),))
    )
    assert (with_diff.status, _codes(with_diff)) == ("check", ["record_mismatch"])
    invalid = ab.assess(
        _inputs(consent="given", canonical="12345", apaar_values={"manual_entry": "12345"})
    )
    assert invalid.status == "blocked"
    assert _codes(invalid) == ["apaar_id_invalid", "no_apaar_id"]
    assert invalid.reasons[0].sources == ("manual_entry",)
    duplicate = ab.assess(_inputs(consent="given", canonical=number, verified=True, duplicate=True))
    assert (duplicate.status, _codes(duplicate)) == ("blocked", ["apaar_id_duplicate"])
    counts = ab.counts([("ready", True), ("blocked", False), ("refused", False), ("check", False)])
    assert counts == {
        "students": 4,
        "with_apaar_id": 1,
        "ready": 1,
        "blocked": 1,
        "check": 1,
        "refused": 1,
    }


def test_FR_APC_015_page_escapes_masks_and_allows_only_the_hashed_style() -> None:
    html = page.render(
        page.PageData(
            school_name="<b>Synthetic</b> School",
            verified=False,
            version=1,
            printed_at=dt.datetime(2026, 11, 15, 5, 0, tzinfo=dt.UTC),
            sections=[
                page.SectionBlock(
                    title="IX A",
                    form="CBSE registration (Class IX and XI)",
                    counts={"students": 2, "blocked": 1},
                    refusal_code="REFUSED",
                    lines=[
                        page.StudentLine(
                            student=f"Name {VERHOEFF_12}",
                            admission_no="A-1",
                            status="blocked",
                            reasons=[page.ReasonText("No consent", "", "School office", "Ask")],
                        )
                    ],
                )
            ],
        )
    )
    assert VERHOEFF_12 not in html
    assert "&lt;b&gt;Synthetic" in html
    assert "<script" not in html
    assert "not yet confirmed" in html
    assert "REFUSED" in html
    assert "style-src 'sha256-" in page.STYLE_CSP
    assert "default-src 'none'" in page.STYLE_CSP


# --- API ----------------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _keys(keyring: None) -> None:
    return None


@contextmanager
def _boards(
    admin: Engine, tenant_id: uuid.UUID, boards: list[str], class_boards: dict[str, str]
) -> Iterator[None]:
    """The school's boards and class map for one block (the world is shared)."""
    with admin.begin() as c:
        row = c.execute(
            text("SELECT boards, settings FROM core.tenants WHERE id = :t"), {"t": tenant_id}
        ).one()
        c.execute(
            text(
                "UPDATE core.tenants SET boards = :b, "
                "settings = settings || jsonb_build_object('class_boards', CAST(:cb AS jsonb)) "
                "WHERE id = :t"
            ),
            {"b": boards, "cb": json.dumps(class_boards), "t": tenant_id},
        )
    try:
        yield
    finally:
        with admin.begin() as c:
            c.execute(
                text("UPDATE core.tenants SET boards = :b, settings = :s WHERE id = :t"),
                {"b": list(row.boards), "s": json.dumps(row.settings), "t": tenant_id},
            )


def _student(school: Any, *, aadhaar_name: str | None = None, section: str = "section_9a") -> Any:
    """A student whose register, UDISE+ and Aadhaar-as-printed agree unless told otherwise."""
    name = str(DS.unique_name("Kommineni Board")) + " Sai Kumar"
    extra = [
        *DS.aadhaar(name=aadhaar_name or name, dob="2012-03-14", gender="male", last4="4821"),
        ValueIn(attribute_key="full_name", source="udise_plus", value=name),
        ValueIn(attribute_key="dob", source="udise_plus", value="2012-03-14"),
        ValueIn(attribute_key="gender", source="udise_plus", value="male"),
    ]
    return DS.student(school, name=name, section_key=section, extra=extra), name


def _decide(api: Any, school: Any, admin: Engine, sid: uuid.UUID, status: str) -> None:
    support = _apaar_support()
    office = school.people["office_admin"]
    body = (
        support.given(support.signed_form(admin, school, office))
        if status == "given"
        else support.refused()
    )
    res = api.call(
        office,
        "POST",
        f"/api/v1/students/{sid}/apaar-consent",
        json=body,
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert res.status_code == 201, res.text


def _row(body: dict[str, Any], sid: uuid.UUID) -> dict[str, Any]:
    return next(s for s in body["students"] if s["student"]["id"] == str(sid))


def _audits(admin: Engine, action: str, since: dt.datetime) -> list[dict[str, Any]]:
    with admin.connect() as c:
        rows: Any = c.execute(
            text(
                "SELECT resource_type, resource_id, summary FROM audit.events "
                "WHERE action = :a AND occurred_at >= :s ORDER BY occurred_at"
            ),
            {"a": action, "s": since},
        ).mappings()
        return [dict(r) for r in rows]


@pytest.mark.db
def test_FR_APC_010_to_016_board_list_counts_reasons_print_and_scope(  # noqa: PLR0915 - one story
    world: Any, api: Any, admin_engine: Engine
) -> None:
    a = world.a
    number = synthetic_apaar_id(RNG)
    pending, _ = _student(a, aadhaar_name="Kommineni Board Saikumar")
    refused, _ = _student(a, aadhaar_name="Kommineni Board Saikumar")
    ready, _ = _student(a)
    given, given_name = _student(a)
    _decide(api, a, admin_engine, refused, "refused")
    _decide(api, a, admin_engine, given, "given")
    _decide(api, a, admin_engine, ready, "given")
    DS.call(a, students.record_value, ready, "apaar_id", "udise_plus", number)
    DS.call(
        a,
        students.record_value,
        ready,
        "apaar_id",
        "parent_form",
        number,
        verification="verified",
    )
    office = world.person("office_admin")
    section = a.ids["section_9a"]

    with _boards(admin_engine, a.tenant_id, ["CBSE"], {}):
        with capture_logs() as logs:
            summary = api.call(office, "GET", SUMMARY)
        assert summary.status_code == 200, summary.text
        body = summary.json()
        assert body["verified"] is False
        assert {f["code"] for f in body["forms"]} == {"cbse-registration", "cbse-loc"}
        assert body["not_applicable"] == []
        row = next(s for s in body["sections"] if s["section_id"] == str(section))
        assert (row["class_code"], row["board"], row["form_code"]) == (
            "IX",
            "CBSE",
            "cbse-registration",
        )
        assert row["students"] >= 4
        assert row["with_apaar_id"] >= 1
        assert row["refused"] >= 1
        assert row["blocked"] >= 2
        reasons = {r["code"] for r in body["reasons"]}
        assert {
            "consent_pending",
            "consent_refused",
            "no_apaar_id",
            "generation_mismatch",
        } <= reasons
        assert number not in summary.text

        listed = api.call(office, "GET", f"/api/v1/sections/{section}/apaar-board")
        assert listed.status_code == 200, listed.text
        sec = listed.json()
        assert (sec["required"], sec["board"], sec["refusal_code"]) == (True, "CBSE", "REFUSED")
        assert number not in listed.text
        p = _row(sec, pending)
        assert p["status"] == "blocked"
        assert p["consent"] == "pending"
        assert [r["code"] for r in p["reasons"]] == ["consent_pending", "generation_mismatch"]
        assert p["reasons"][1]["owner"] == "parent_aadhaar"
        assert p["reasons"][1]["actions"] == ["parent_letter"]
        r = _row(sec, refused)
        assert (r["status"], [x["code"] for x in r["reasons"]]) == ("refused", ["consent_refused"])
        assert _row(sec, ready)["status"] == "ready"
        assert _row(sec, ready)["has_apaar_id"] is True
        g = _row(sec, given)
        assert [x["code"] for x in g["reasons"]] == ["no_apaar_id"]
        statuses = [s["status"] for s in sec["students"]]
        assert statuses == sorted(statuses, key=ab.STATUSES.index), "worst first"

        # The A4 print: audited with counts, no ID and no value of the record.
        since = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)
        before = len(_audits(admin_engine, "dq.apaar_board.printed", since))
        printed = api.call(office, "GET", PRINT, params={"section_id": str(section)})
        assert printed.status_code == 200, printed.text
        html = printed.text
        assert given_name in html
        assert "Parent refused APAAR consent" in html
        assert "REFUSED" in html
        assert number not in html
        assert not re.search(r"\d{4}\s?\d{4}\s?\d{4}", html)
        assert "default-src 'none'" in printed.headers["Content-Security-Policy"]
        assert printed.headers["Cache-Control"] == "no-store"
        events = _audits(admin_engine, "dq.apaar_board.printed", since)
        assert len(events) == before + 1
        event = events[-1]
        assert (event["resource_type"], event["resource_id"]) == ("section", section)
        assert event["summary"]["students"] >= 4
        assert given_name not in str(event["summary"])
        whole = api.call(office, "GET", PRINT)
        assert whole.status_code == 200, whole.text
        assert _audits(admin_engine, "dq.apaar_board.printed", since)[-1]["resource_type"] == (
            "tenant"
        )

        # Reach: the class teacher sees 9A only; 9C is 404, like another school's section.
        teacher = world.person("class_teacher")
        mine = api.call(teacher, "GET", SUMMARY).json()
        assert {s["section_id"] for s in mine["sections"]} <= {str(section)}
        outside = a.ids["section_9c"]
        for path in (f"/api/v1/sections/{outside}/apaar-board", f"{PRINT}?section_id={outside}"):
            assert api.call(teacher, "GET", path).status_code == 404, path
        for target in (world.b.ids["section_9a"], uuid.uuid4()):
            res = api.call(office, "GET", f"/api/v1/sections/{target}/apaar-board")
            assert res.status_code == 404
            res = api.call(office, "GET", PRINT, params={"section_id": str(target)})
            assert res.status_code == 404
        # Without dq.readiness.read: 403.
        for role in ("teacher", "accountant"):
            assert api.call(world.person(role), "GET", SUMMARY).status_code == 403
    assert number not in str(logs)
    assert given_name not in str(logs)


@pytest.mark.db
def test_FR_APC_009_state_board_classes_are_not_applicable(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    a = world.a
    _student(a)
    office = world.person("office_admin")
    with _boards(admin_engine, a.tenant_id, ["BSEAP"], {}):
        body = api.call(office, "GET", SUMMARY).json()
        assert body["sections"] == []
        assert body["forms"] == []
        assert [n["board"] for n in body["not_applicable"]] == ["BSEAP"]
        sec = api.call(office, "GET", f"/api/v1/sections/{a.ids['section_9a']}/apaar-board")
        assert sec.status_code == 200, sec.text
        out = sec.json()
        assert (out["required"], out["board"], out["students"]) == (False, "BSEAP", [])
        assert out["note"]
        res = api.call(office, "GET", PRINT)
        assert res.status_code == 409
        assert res.json()["code"] == "nothing_to_print"
    # A class mapped to CBSE in a two-board school is checked; the other is not.
    with _boards(admin_engine, a.tenant_id, ["CBSE", "BSEAP"], {"IX": "CBSE", "X": "BSEAP"}):
        body = api.call(office, "GET", SUMMARY).json()
        assert {s["class_code"] for s in body["sections"]} <= {"IX"}
        assert [n["board"] for n in body["not_applicable"]] == ["BSEAP"]
