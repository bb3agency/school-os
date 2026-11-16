"""The message purpose CHECK at head allows every purpose the code can queue (FR-FEE-152,
FR-ENQ-020; INV-12). Guards against a later migration rebuilding the CHECK from a stale list
and dropping an earlier purpose (0117 once dropped ``exam_fee_reminder``)."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType
from typing import Any, get_args

from sqlalchemy import text

from app.messaging.catalogue import Purpose


def test_INV_12_message_purpose_check_allows_every_code_purpose(admin_engine: Any) -> None:
    with admin_engine.connect() as c:
        definition: str = c.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'messages_purpose_check'"
            )
        ).scalar_one()
    allowed = set(re.findall(r"'([a-z_]+)'", definition))
    assert set(get_args(Purpose)) <= allowed


def _migration(name: str) -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "migrations" / "versions" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"sos_test_migration_{name}", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_INV_12_0132_rebuilds_the_purpose_check_from_the_current_list() -> None:
    """0132 (FR-PTM-031) starts from the list 0122 left and keeps every value of it, in both
    directions (memory 6b73b87c: parallel agents rebuilt the CHECK from stale lists)."""

    def values(text_: str) -> set[str]:
        return set(re.findall(r"'([a-z_]+)'", text_))

    m0122 = _migration("0122_ptm_pack")
    m0132 = _migration("0132_followups")
    assert values(m0132.PURPOSES_0127) == values(m0122.NEW_PURPOSES)
    assert values(m0132.PURPOSES_0128) == values(m0122.NEW_PURPOSES) | {"ptm_cancelled"}


def test_INV_12_0134_rebuilds_the_purpose_check_from_the_current_list() -> None:
    """0134 (FR-ATT-071) starts from the list 0132 left and keeps every value of it, in both
    directions (memory 6b73b87c: parallel agents rebuilt the CHECK from stale lists)."""

    def values(text_: str) -> set[str]:
        return set(re.findall(r"'([a-z_]+)'", text_))

    m0132 = _migration("0132_followups")
    m0134 = _migration("0133_attendance_letters")
    assert values(m0134.PURPOSES_0132) == values(m0132.PURPOSES_0128)
    assert values(m0134.PURPOSES_0134) == values(m0132.PURPOSES_0128) | {"attendance_letter"}
