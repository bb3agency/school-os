"""Every repository path named in a shipped YAML file exists (FR-PLT-147).

``app/platform/drills.yaml`` sent operators to ``docs/templates/incident-postmortem.md`` for months
before anybody wrote it. A path is anything that starts with a top-level folder of the repository
and names a file (with an extension) or ends in ``/``; ``docs/16 §15`` style references to a
numbered document are checked too.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SHIPPED = (
    ROOT / "apps" / "api" / "app",
    ROOT / "apps" / "worker",
    ROOT / "apps" / "edge-agent" / "sos_edge_agent",
    ROOT / "deploy",
)
# Not inside a URL or a longer path (…/docs/x.pdf of another site).
PATH = re.compile(
    r"(?<![\w./-])(?P<path>(?:apps|docs|infra|deploy|packages|scripts|evals)/[\w./-]*[\w/-])"
    r"(?P<next>.?)"
)
NUMBERED = re.compile(r"^docs/(\d{2})$")


def _yaml_files() -> list[Path]:
    files = [
        f
        for base in SHIPPED
        for pattern in ("*.yaml", "*.yml")
        for f in base.rglob(pattern)
        if "node_modules" not in f.parts and ".venv" not in f.parts
    ]
    return [*sorted(files), *sorted(ROOT.glob("docker-compose*.yml"))]


def missing_paths(text: str, folder: Path = ROOT, root: Path = ROOT) -> list[str]:
    """Paths are read from the repository root, or from the YAML file's own folder."""
    missing = []
    for match in PATH.finditer(text):
        path = match["path"]
        if match["next"] in ("*", "{", "<"):
            continue  # a pattern or placeholder, not one file
        if (numbered := NUMBERED.match(path)) is not None:
            found = any((root / "docs").glob(f"{numbered[1]}-*.md"))
        elif path.endswith("/") or "." in path.rsplit("/", 1)[1]:
            found = (root / path).exists() or (folder / path).exists()
        else:
            continue  # a folder named in prose, or wrapped text: not a file reference
        if not found:
            missing.append(path)
    return missing


def test_FR_PLT_147_every_path_named_in_a_shipped_yaml_exists() -> None:
    files = _yaml_files()
    assert len(files) > 50  # the scan sees the modules' configuration
    problems = {
        str(f.relative_to(ROOT)): found
        for f in files
        if (found := missing_paths(f.read_text(encoding="utf-8"), f.parent))
    }
    assert problems == {}


def test_FR_PLT_147_the_check_finds_a_missing_file_and_ignores_urls() -> None:
    text = (
        "a: 1  # docs/templates/incident-postmortem.md, docs/16 §15, docs/legal/, apps/api/*.py\n"
        "b: https://example.gov.in/docs/nothing-here.pdf\n"
        "c: 2  # docs/templates/not-written.md and docs/99 and docs/nowhere/\n"
    )
    assert missing_paths(text) == ["docs/templates/not-written.md", "docs/99", "docs/nowhere/"]
