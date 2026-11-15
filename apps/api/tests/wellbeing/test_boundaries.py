"""The referral register stays inside its boundary (ADR-0062; FR-WEL-035; invariants 8 and 14).

Nothing but the app entry point, the school's full export and the worker may import
``app.wellbeing``: so no Ask tool or retrieval source, no print view, no message, no parent page,
no insight and no other export can read it. The privacy registry reaches its access report by
name through ``app/privacy/subjects.yaml`` (not an import). A new importer fails this test until
the ADR's privacy review accepts it.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from app.authz import catalog

APP = Path(__file__).resolve().parents[2] / "app"
WORKER = Path(__file__).resolve().parents[3] / "worker"
IMPORT = re.compile(r"^\s*(?:from\s+app\.wellbeing\b|import\s+app\.wellbeing\b)", re.M)
ALLOWED = {
    "main.py",  # the routes
    "admin/service.py",  # the school's full export (FR-WEL-035)
}


def _importers(root: Path) -> set[str]:
    out = set()
    for path in root.rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if rel.startswith("wellbeing/"):
            continue
        if IMPORT.search(path.read_text("utf-8")):
            out.add(rel)
    return out


def test_FR_WEL_035_only_the_entry_point_and_the_full_export_import_it() -> None:
    assert _importers(APP) == ALLOWED
    assert _importers(WORKER) == {"sos_worker/celery_app.py"}


def test_FR_WEL_035_no_ask_source_or_tool_names_the_tables() -> None:
    for module in ("knowledge", "insights", "exports", "messaging", "public", "certificates"):
        for path in (APP / module).rglob("*"):
            if path.suffix in {".py", ".yaml"}:
                assert "wellbeing_referral" not in path.read_text("utf-8"), path


def test_FR_WEL_032_the_permission_is_critical_and_the_principals_only() -> None:
    pdef = catalog.permission_catalog()["wellbeing.referral.manage"]
    assert pdef.sensitivity == "critical"
    holders = {
        key
        for key, role in catalog.system_roles().items()
        if "wellbeing.referral.manage" in role.permission_keys
    }
    assert holders == {"principal"}


def test_FR_WEL_031_record_class_is_restricted_with_retention() -> None:
    raw = yaml.safe_load((APP / "privacy" / "record_classes.yaml").read_text("utf-8"))
    cls = raw["classes"]["wellbeing_referrals"]
    assert cls["classification"] == "C3"
    assert cls["erasure"] == "allowed_after_retention"
    assert cls["owner"] == "wellbeing"
