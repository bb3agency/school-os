"""Check that every requirement marked T in docs/03 names a test (stdlib only; NFR-MNT-007..008).

docs/03-TRD.md gives each requirement a verification method; ``T`` means a test. CLAUDE.md §2
asks for requirement ids in test names, so this checker lists the ``T`` rows whose id appears in
no test file. A test names a requirement when its file mentions the id in any of these forms:

- the id itself, ``FR-STU-004``, or with underscores, ``test_FR_STU_004_...``;
- a chain of numbers of one prefix, ``test_FR_DEMO_018_019_...`` or ``FR-DPDP-070/071``;
- a range in a docstring or comment, ``FR-RC-001..025`` or ``FR-RC-001..FR-RC-025``.

Test files: ``apps/api/tests``, ``apps/edge-agent/tests``, ``evals`` (Python), the web unit tests
(``apps/web/src/**/*.test.ts[x]``), the Playwright specs and their support (``apps/web/e2e``) and
the Terraform tests (``infra/**/*.tftest.hcl``). A row's id may itself be a range
(``FR-AUD-001..004``); each number in it is checked. Usage::

    python scripts/check_requirement_tests.py            # exit 1 and a list when an id has no test
    python scripts/check_requirement_tests.py --root DIR

Exit 0 when every ``T`` requirement is named by a test.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterator
from pathlib import Path

SKIP_DIRS = {"node_modules", ".venv", ".next", "dist", "build", "__pycache__", ".git"}

# A requirement row: ``| FR-XYZ-001 | text | T |`` (also ``T, R``). Only rows whose method list
# contains T are checked.
_ROW = re.compile(
    r"^\| ((?:N?FR)-[A-Z0-9]+(?:-[A-Z0-9]+)*?-\d+(?:\.\.\d+)?) \|.*\|\s*([A-Z, ]+)\s*\|\s*$"
)


def requirement_ids(trd: str) -> list[str]:
    """Every requirement id in a docs/03 row verified by test (``T``), ranges expanded."""
    out: list[str] = []
    for line in trd.splitlines():
        m = _ROW.match(line)
        if m is None or "T" not in {p.strip() for p in m.group(2).split(",")}:
            continue
        rid = m.group(1)
        rng = re.fullmatch(r"(?P<prefix>.*-)(?P<lo>\d+)\.\.(?P<hi>\d+)", rid)
        if rng is None:
            out.append(rid)
            continue
        width = len(rng["lo"])
        out.extend(
            f"{rng['prefix']}{n:0{width}d}" for n in range(int(rng["lo"]), int(rng["hi"]) + 1)
        )
    return out


def _walk(base: Path) -> Iterator[Path]:
    if not base.exists():
        return
    for path in base.rglob("*"):
        if path.is_file() and not SKIP_DIRS.intersection(path.relative_to(base).parts):
            yield path


def test_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for rel in ("apps/api/tests", "apps/edge-agent/tests", "evals"):
        files += [p for p in _walk(root / rel) if p.suffix == ".py"]
    files += [p for p in _walk(root / "apps/web/src") if re.search(r"\.test\.tsx?$", p.name)]
    files += [p for p in _walk(root / "apps/web/e2e") if p.suffix == ".ts"]
    files += [p for p in _walk(root / "infra") if p.name.endswith(".tftest.hcl")]
    return sorted(files)


def named_ids(text: str) -> set[str]:
    """Every requirement id the text names, in any of the module docstring's forms."""
    text = text.replace("_", "-")
    found: set[str] = set()
    token = re.compile(r"\b(N?FR-[A-Z0-9]+(?:-[A-Z]+[0-9]*)*-)(\d{3})((?:[-/]\d{3})*)(?!\d)")
    for m in token.finditer(text):
        prefix, first, chain = m.group(1), m.group(2), m.group(3)
        width = len(first)
        found.add(f"{prefix}{first}")
        found.update(f"{prefix}{n}" for n in re.findall(r"\d{3}", chain))
        rest = text[m.end() : m.end() + len(prefix) + 8]
        rng = re.match(r"\.\.(?:" + re.escape(prefix) + r")?(\d{3})(?!\d)", rest)
        if rng is not None and not chain:
            lo, hi = int(first), int(rng.group(1))
            found.update(f"{prefix}{n:0{width}d}" for n in range(lo, hi + 1) if hi - lo <= 200)
    return found


def check(root: Path) -> list[str]:
    """The ``T`` requirement ids no test names, in docs/03 order."""
    wanted = requirement_ids((root / "docs" / "03-TRD.md").read_text(encoding="utf-8"))
    named: set[str] = set()
    for path in test_files(root):
        named |= named_ids(path.read_text(encoding="utf-8", errors="ignore"))
    return [rid for rid in wanted if rid not in named]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    missing = check(args.root)
    for rid in missing:
        print(f"{rid}: marked T in docs/03-TRD.md, named by no test")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
