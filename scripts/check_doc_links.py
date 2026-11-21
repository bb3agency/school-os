"""Check internal links in the docs (stdlib only).

Two kinds of reference are checked in ``docs/**/*.md``, ``CLAUDE.md`` and every ``README.md``
outside ``node_modules``, ``.venv`` and ``.claude`` (``docs/design/reference/`` holds copies of
another project and is skipped):

1. Relative markdown links, ``[text](path)`` and ``[text](path#anchor)``: the target file or
   directory must exist (resolved against the linking file's directory). Anchors are not checked.
2. ``path:line`` references such as ``apps/api/app/core/db.py:120`` that contain a ``/``: the file
   must exist and have at least that many lines. The path is tried against the linking file's
   directory, the repository root and the usual source roots (``apps/api``, ``apps/api/app``,
   ``apps/web``, ``apps/web/src``, ``apps``). Bare file names (``api.py:12``) are ambiguous and
   skipped.

Text inside fenced code blocks is ignored. Usage::

    python scripts/check_doc_links.py            # exit 1 and a list when something is broken
    python scripts/check_doc_links.py --root DIR

Exit 0 when every reference resolves.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

# Reference copies of other projects (their paths point into those projects, not this repo).
SKIP_PREFIXES = ("docs/design/reference/",)
SKIP_DIRS = {"node_modules", ".venv", ".claude", ".git", ".next", "dist", "build", "__pycache__"}
SOURCE_ROOTS = (
    "",
    "apps/api",
    "apps/api/app",
    "apps/api/app/knowledge",
    "apps/web",
    "apps/web/src",
    "apps",
    "infra/terraform",
)
LINK_RE = re.compile(r"(?<!!)\[(?:[^\]\[]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
FILE_LINE_RE = re.compile(
    r"(?<![\w./-])((?:[\w.-]+/)+[\w.-]+\.(?:py|ts|tsx|js|mjs|md|ya?ml|sql|toml|json|tf|sh|css))"
    r":(\d+)(?:-\d+)?\b"
)
EXTERNAL = ("http://", "https://", "mailto:", "tel:", "data:", "ftp://")


@dataclass(frozen=True)
class Broken:
    source: Path
    line: int
    target: str
    reason: str

    def render(self, root: Path) -> str:
        return (
            f"{self.source.relative_to(root).as_posix()}:{self.line}: {self.target} ({self.reason})"
        )


def doc_files(root: Path) -> list[Path]:
    """Markdown files to check: docs/**, CLAUDE.md and every README.md."""
    found: set[Path] = set()
    docs = root / "docs"
    candidates = list(docs.rglob("*.md")) if docs.is_dir() else []
    candidates += list(root.rglob("README.md"))
    if (root / "CLAUDE.md").is_file():
        candidates.append(root / "CLAUDE.md")
    for path in candidates:
        rel = path.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel):
            continue
        if path.relative_to(root).as_posix().startswith(SKIP_PREFIXES):
            continue
        found.add(path)
    return sorted(found)


def _prose_lines(text: str) -> list[tuple[int, str]]:
    """Lines outside fenced code blocks, with their 1-based numbers; inline code is kept."""
    out: list[tuple[int, str]] = []
    fence: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        if fence is None and (stripped.startswith("```") or stripped.startswith("~~~")):
            fence = stripped[:3]
            continue
        if fence is not None:
            if stripped.startswith(fence):
                fence = None
            continue
        out.append((number, line))
    return out


def _line_count(path: Path, cache: dict[Path, int]) -> int:
    if path not in cache:
        try:
            cache[path] = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            cache[path] = 0
    return cache[path]


def check_file(path: Path, root: Path, cache: dict[Path, int] | None = None) -> list[Broken]:
    """Broken relative links and ``path:line`` references in one markdown file."""
    cache = {} if cache is None else cache
    broken: list[Broken] = []
    text = path.read_text(encoding="utf-8", errors="replace")
    for number, line in _prose_lines(text):
        targets = [m.group(1) for m in LINK_RE.finditer(line)]
        targets += [m.group(1) for m in IMAGE_RE.finditer(line)]
        for raw in targets:
            if raw.startswith(EXTERNAL) or raw.startswith("#") or "{" in raw:
                continue
            target = unquote(raw.split("#", 1)[0].split("?", 1)[0])
            if not target:
                continue
            resolved = (
                (root / target.lstrip("/")) if target.startswith("/") else path.parent / target
            )
            if not resolved.exists():
                broken.append(Broken(path, number, raw, "missing file"))
        for m in FILE_LINE_RE.finditer(line):
            ref, wanted = m.group(1), int(m.group(2))
            bases = [path.parent] + [root / r if r else root for r in SOURCE_ROOTS]
            hits = [b / ref for b in bases if (b / ref).is_file()]
            if not hits:
                broken.append(Broken(path, number, m.group(0), "missing file"))
            elif all(_line_count(h, cache) < wanted for h in hits):
                broken.append(Broken(path, number, m.group(0), "line past end of file"))
    return broken


def check(root: Path) -> list[Broken]:
    cache: dict[Path, int] = {}
    result: list[Broken] = []
    for path in doc_files(root):
        result.extend(check_file(path, root, cache))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    broken = check(root)
    for item in broken:
        print(item.render(root))
    if broken:
        print(f"{len(broken)} broken doc reference(s)", file=sys.stderr)
        return 1
    print("doc links ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
