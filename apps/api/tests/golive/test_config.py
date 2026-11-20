"""The go-live steps file (FR-ONB-001, FR-ONB-014; invariant 13) and the module boundary
(FR-ONB-017: the control plane gains no tenant reads). No database."""

from __future__ import annotations

import ast
from pathlib import Path

import yaml

from app.golive import service
from app.golive.config import load_config

APP = Path(__file__).resolve().parents[2] / "app"
WEB = Path(__file__).resolve().parents[4] / "apps" / "web" / "src" / "app" / "[locale]" / "(school)"
KEYS = [
    "structure",
    "students",
    "register",
    "staff",
    "staff_register",
    "class_teachers",
    "whatsapp",
    "fees",
    "certificates",
    "dpdp",
    "calendar",
    "documents",
]


def test_FR_ONB_001_the_steps_file_lists_every_step_once_in_order() -> None:
    cfg = load_config()
    assert [s.key for s in cfg.steps] == KEYS
    assert sorted(s.source for s in cfg.steps) == sorted(service.SOURCES)


def test_FR_ONB_014_see_permissions_exist_in_the_catalog_and_are_tenant_ones() -> None:
    catalog = yaml.safe_load((APP / "authz" / "permissions.yaml").read_text("utf-8"))
    perms = catalog["permissions"]
    for step in load_config().steps:
        for key in step.see:
            assert key in perms, (step.key, key)
            assert not perms[key].get("is_platform"), (step.key, key)
    assert service.READ in perms
    assert perms[service.READ].get("step_up") is False


def test_FR_ONB_015_every_step_links_to_an_existing_web_screen() -> None:
    for step in load_config().steps:
        page = WEB.joinpath(*step.href.strip("/").split("/"), "page.tsx")
        assert page.is_file(), (step.key, step.href)


def test_FR_ONB_003_module_switches_are_the_known_ones() -> None:
    assert {s.module for s in load_config().steps} == {None, "fees", "messaging", "ask", "staff"}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text("utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
            out.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
    return out


def test_FR_ONB_017_the_control_plane_never_reads_the_checklist() -> None:
    """The operator half of FA-11 waits for an ADR-0020 amendment: no platform module imports
    app.golive, and app.golive imports no platform module (also import-linter
    golive-is-a-leaf and golive-counts-only; tests/platform/test_boundaries.py is unchanged)."""
    for path in (APP / "platform").rglob("*.py"):
        assert not any(m.startswith("app.golive") for m in _imports(path)), path
    for path in (APP / "golive").rglob("*.py"):
        assert not any(m.startswith("app.platform") for m in _imports(path)), path
        assert not any(m.startswith("app.insights") for m in _imports(path)), path


def test_FR_ONB_016_golive_stores_nothing() -> None:
    """Stateless (lead default D93-D): no models or repository, no table of its own."""
    names = {p.name for p in (APP / "golive").iterdir()}
    assert "models.py" not in names
    assert "repository.py" not in names


def test_FR_ONB_031_staff_register_step_reads_counts_through_staff_service_only() -> None:
    """F13 (ADR-0067; D99): the staff register step takes counts from
    ``app.staff.service.staff_counts`` only, never the register's repository, models, crypto or
    API (import-linter golive-counts-only), and only while ``staff_register_enabled`` is on."""
    step = next(s for s in load_config().steps if s.key == "staff_register")
    assert step.module == "staff"
    assert set(step.see) == {"staff.read", "staff.manage"}
    assert step.href == "/staff-register"
    for path in (APP / "golive").rglob("*.py"):
        staff = {m for m in _imports(path) if m.startswith("app.staff")}
        assert staff <= {"app.staff", "app.staff.service"}, (path, staff)
