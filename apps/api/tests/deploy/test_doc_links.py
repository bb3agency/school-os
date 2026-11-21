"""Internal doc links resolve (scripts/check_doc_links.py; docs/13 documentation standards).

Relative markdown links and ``path:line`` references in docs/, CLAUDE.md and the READMEs must
point at files that exist (and lines within them), so a rename or a deleted file shows up here.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[4]


def _checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "sos_check_doc_links", ROOT / "scripts" / "check_doc_links.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_every_internal_doc_link_resolves() -> None:
    checker = _checker()
    broken = checker.check(ROOT)
    assert not broken, "broken doc references:\n" + "\n".join(b.render(ROOT) for b in broken)


def test_checker_finds_a_missing_link_and_a_line_past_the_end(tmp_path: Path) -> None:
    checker = _checker()
    (tmp_path / "docs").mkdir()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "mod.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
    (tmp_path / "docs" / "other.md").write_text("# Other\n", encoding="utf-8")
    (tmp_path / "docs" / "page.md").write_text(
        "\n".join(
            [
                "[ok](other.md#other) and [ok dir](../src/) and [web](https://example.org/x.md)",
                "[gone](missing.md) and `src/mod.py:2` and `src/mod.py:9` and `src/nope.py:1`",
                "```",
                "[inside a fence](also-missing.md) `src/nope.py:1`",
                "```",
                "bare names are skipped: `mod.py:99`",
            ]
        ),
        encoding="utf-8",
    )
    found = sorted((b.line, b.target, b.reason) for b in checker.check(tmp_path))
    assert found == [
        (2, "missing.md", "missing file"),
        (2, "src/mod.py:9", "line past end of file"),
        (2, "src/nope.py:1", "missing file"),
    ]
