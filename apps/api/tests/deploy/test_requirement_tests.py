"""Every requirement marked T in docs/03 is named by a test (NFR-MNT-007..008; CLAUDE.md §2).

``scripts/check_requirement_tests.py`` lists the docs/03 rows verified by test whose id no test
file mentions (as the id, with underscores in a test name, in a chain such as
``FR_DEMO_018_019`` or in a range such as ``FR-RC-001..025``). Wave T1 found 66 such rows and
wave F14 named or wrote a test for each; this keeps the count at zero.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[4]


def _checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "sos_check_requirement_tests", ROOT / "scripts" / "check_requirement_tests.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_NFR_MNT_007_every_requirement_marked_T_is_named_by_a_test() -> None:
    checker = _checker()
    wanted = checker.requirement_ids((ROOT / "docs" / "03-TRD.md").read_text(encoding="utf-8"))
    assert len(wanted) > 1500  # the parser still reads the docs/03 tables
    missing = checker.check(ROOT)
    assert not missing, (
        "requirements marked T in docs/03 that no test names (name the test after the id, or "
        "mention the id in its docstring):\n" + "\n".join(missing)
    )


def test_NFR_MNT_008_the_checker_reads_rows_and_every_naming_form(tmp_path: Path) -> None:
    checker = _checker()
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "03-TRD.md").write_text(
        "| ID | Requirement | V |\n|---|---|---|\n"
        "| FR-ABC-001 | Named directly. | T |\n"
        "| FR-ABC-002 | Named in a chain. | T, R |\n"
        "| FR-ABC-003 | Named in a range. | T |\n"
        "| FR-UX-NAV-004..005 | A range row. | T |\n"
        "| FR-ABC-006 | Not named anywhere. | T |\n"
        "| FR-ABC-007 | Inspection only. | I |\n"
        "| NFR-A11Y-009 | Named in a web test. | T |\n",
        encoding="utf-8",
    )
    tests = tmp_path / "apps" / "api" / "tests" / "abc"
    tests.mkdir(parents=True)
    (tests / "test_abc.py").write_text(
        '"""FR-ABC-003..FR-ABC-003 and FR-UX-NAV-004..005."""\n'
        "def test_FR_ABC_001_x(): ...\n"
        "def test_FR_ABC_010_002_y(): ...\n"
        "def test_FR_ABC_0060_is_not_006(): ...\n",
        encoding="utf-8",
    )
    web = tmp_path / "apps" / "web" / "src" / "features"
    web.mkdir(parents=True)
    (web / "x.test.tsx").write_text('it("NFR-A11Y-009: ok", () => {});\n', encoding="utf-8")
    (web / "x.tsx").write_text("/** FR-ABC-006, product code: not a test. */\n", encoding="utf-8")
    assert checker.check(tmp_path) == ["FR-ABC-006"]
    assert checker.main(["--root", str(tmp_path)]) == 1
