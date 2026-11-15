""" "How SchoolOS AI handles your data" (``GET /knowledge/data-handling``; FR-KB-118..FR-KB-121;
D89; docs/06 §15.2) and the "Use of AI tools by staff" policy template (FR-KB-122..FR-KB-125).

Facts only: provider, region, zero data retention and the switch come from models.yaml, the
SOS_* settings and the school's own settings at request time. Zero data retention is shown as
"not confirmed" while ``SOS_LLM_ZDR_CONFIRMED`` is false. Each "never" line of
``data_handling.yaml`` names a guard that a test pins:

- "Records or documents you cannot open yourself": invariant 8 (tests/knowledge ACL suites);
- "Full Aadhaar numbers": invariant 4 (``core.redaction``; test_cited_notice masks again);
- "Any student, parent or staff record": ``test_cited_notice.test_FR_KB_110_*``;
- "Phone numbers, email addresses or Aadhaar-like numbers": ``test_ai_draft.test_FR_KB_110_*``.

Synthetic data only.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.config import get_settings
from app.knowledge import composition
from app.knowledge.config.data_handling import load_data_handling_config
from app.knowledge.gateway.fake import FakeTransport

pytestmark = pytest.mark.db


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


K = _load("sos_test_ask_support", Path(__file__).with_name("ask_support.py"))
W = K.W
world = W.world
api = W.api

PAGE = "/api/v1/knowledge/data-handling"
TEMPLATES = "/api/v1/compliance/policy-templates"


def _runtime(**update: Any) -> None:
    settings = get_settings().model_copy(update={"kb_enabled": True, **update})
    composition.set_runtime(
        composition.build_runtime(settings, transport=FakeTransport(record=True))
    )


@pytest.fixture(autouse=True)
def _reset() -> Any:
    yield
    composition.set_runtime(None)


def test_FR_KB_119_zero_data_retention_is_not_confirmed_until_the_setting_says_so(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    K.enable_ai(admin_engine, world.a.tenant_id)
    _runtime(llm_zdr_confirmed=False)
    res = api.call(world.a.people["teacher"], "GET", PAGE)
    assert res.status_code == 200, res.text
    page = res.json()
    text = load_data_handling_config()
    assert page["provider_key"] == "gemini"
    assert page["provider"] == text.providers["gemini"]
    assert page["model_region"] == "asia-south1"
    assert page["model_region_label"] == "Mumbai, India"
    assert page["region_in_india"] is True
    assert page["zero_data_retention"] == "not_confirmed"
    assert page["zero_data_retention_text"] == text.zdr.not_confirmed
    assert "Not confirmed" in page["zero_data_retention_text"]
    assert page["offline"] is True, "local runs use the offline stand-in"
    assert page["offline_note"] == text.offline_note
    assert page["school_ai_enabled"] is True
    assert page["query_retention_days"] == 180
    assert "180 days" in page["retention"][0]
    assert {f["key"] for f in page["features"]} >= {"ask", "notice_draft"}
    _runtime(llm_zdr_confirmed=True, llm_gcp_location="asia-south2")
    page = api.call(world.a.people["owner"], "GET", PAGE).json()
    assert page["zero_data_retention"] == "confirmed"
    assert page["zero_data_retention_text"] == text.zdr.confirmed
    assert page["model_region_label"] == "Delhi, India"


def test_FR_KB_120_the_switch_reads_the_school_and_the_kill_switch(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    a = world.a
    try:
        K.enable_ai(admin_engine, a.tenant_id, enabled=False)
        _runtime()
        assert api.call(a.people["owner"], "GET", PAGE).json()["school_ai_enabled"] is False
    finally:
        K.enable_ai(admin_engine, a.tenant_id)
    _runtime(kb_enabled=False)
    assert api.call(a.people["owner"], "GET", PAGE).json()["school_ai_enabled"] is False


def test_FR_KB_121_page_claims_nothing_the_config_does_not_say() -> None:
    """No line may promise model training terms or a provider contract (not configuration)."""
    text = load_data_handling_config()
    lines = [
        *text.always,
        text.retention.questions,
        text.retention.drafts,
        text.retention.ledger,
        text.zdr.confirmed,
        text.zdr.not_confirmed,
        *(line for f in text.features for line in (*f.sends, *f.never)),
    ]
    for line in lines:
        folded = line.casefold()
        for claim in ("train", "never stored by google", "guarantee", "100%", "certified"):
            assert claim not in folded, line


def test_FR_KB_122_use_of_ai_tools_template_is_filled_with_facts(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    _runtime(llm_zdr_confirmed=False)
    res = api.call(world.a.people["principal"], "GET", TEMPLATES)
    assert res.status_code == 200, res.text
    items = res.json()["items"]
    template = next(t for t in items if t["key"] == "ai_use_by_staff")
    assert template["title"] == "Use of AI tools by staff"
    assert template["version"] == 1
    body = " ".join(s["text"] for s in template["sections"])
    assert "{" not in body
    assert template["school_name"] in body
    assert "Mumbai, India (asia-south1)" in body
    assert "Not confirmed" in body
    assert "180 days" in body
    # A teacher without compliance.read cannot list templates.
    assert api.call(world.a.people["teacher"], "GET", TEMPLATES).status_code == 403
