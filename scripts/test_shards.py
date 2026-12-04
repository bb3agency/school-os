"""Splits the Python suite over several CI jobs (docs/12 §9.1; FR-QA5-007).

``make test-api`` takes more than an hour and a half on a GitHub runner, so CI runs it in parts:
``make test-api-shard SHARD=2/6``. A part is a set of whole test folders. The folders are read from
the disk on every run and each one goes into exactly one part, so a new folder is in a part by
itself and nothing can be left out; ``SECONDS`` only decides which part, to make them equally long.

    python scripts/test_shards.py 2/6      the folders of part 2 of 6, for pytest
    python scripts/test_shards.py 6        every part with its expected minutes
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Seconds on a GitHub runner with coverage on, per folder: measured in the nightly run of 2026-12-02
# up to ``messaging`` (alphabetical; the job's time ran out there), estimated from the local run and
# the number of tests for the rest. Read the new times from the `slowest durations` and the totals
# of the jobs when the parts drift apart.
SECONDS = {
    "apps/api/tests/academics": 120,
    "apps/api/tests/admin": 35,
    "apps/api/tests/admissions": 40,
    "apps/api/tests/apaar": 25,
    "apps/api/tests/api": 270,
    "apps/api/tests/audit": 10,
    "apps/api/tests/authz": 10,
    "apps/api/tests/breakglass": 115,
    "apps/api/tests/brief": 10,
    "apps/api/tests/certificates": 90,
    "apps/api/tests/changes": 35,
    "apps/api/tests/circulars": 50,
    "apps/api/tests/compliance": 90,
    "apps/api/tests/core": 165,
    "apps/api/tests/deploy": 80,
    "apps/api/tests/devtools": 1000,
    "apps/api/tests/disclosure": 85,
    "apps/api/tests/documents": 45,
    "apps/api/tests/dq": 165,
    "apps/api/tests/exports": 70,
    "apps/api/tests/extraction": 50,
    "apps/api/tests/fees": 330,
    "apps/api/tests/golive": 15,
    "apps/api/tests/hpc": 35,
    "apps/api/tests/identity": 180,
    "apps/api/tests/imports": 120,
    "apps/api/tests/insights": 60,
    "apps/api/tests/knowledge": 350,
    "apps/api/tests/messaging": 230,
    "apps/api/tests/migrations": 330,
    "apps/api/tests/notifications": 40,
    "apps/api/tests/ops": 40,
    "apps/api/tests/perf": 0,  # every test carries the marker `perf`: its own job runs them
    "apps/api/tests/platform": 420,
    "apps/api/tests/privacy": 130,
    "apps/api/tests/ptm": 25,
    "apps/api/tests/public": 90,
    "apps/api/tests/security": 900,
    "apps/api/tests/staff": 30,
    "apps/api/tests/students": 220,
    "apps/api/tests/tally": 90,
    "apps/api/tests/tenancy": 70,
    "apps/api/tests/wellbeing": 25,
    "apps/edge-agent/tests": 10,
    "apps/worker/tests": 60,
    "evals/tests": 45,
}
PER_NEW_FILE = 6  # a folder not listed above yet


def test_files(folder: Path) -> list[Path]:
    """The files pytest collects below ``folder`` (its default ``python_files``)."""
    return sorted({*folder.rglob("test_*.py"), *folder.rglob("*_test.py")})


def units(root: Path = ROOT) -> dict[str, int]:
    """Folder (or file directly in a test path) -> seconds, for everything below ``testpaths``."""
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    out: dict[str, int] = {}
    for name in config["tool"]["pytest"]["ini_options"]["testpaths"]:
        base = root / name
        # apps/api/tests has a folder per module; the other test paths are small and stay whole.
        parts = sorted(base.iterdir()) if name == "apps/api/tests" else [base]
        for part in parts:
            files = test_files(part) if part.is_dir() else [part]
            if part.is_dir() and not files:
                continue
            if part.is_file() and not re.fullmatch(r"test_.*\.py|.*_test\.py", part.name):
                continue
            key = part.relative_to(root).as_posix()
            out[key] = SECONDS.get(key, PER_NEW_FILE * len(files))
    return out


def shards(total: int, root: Path = ROOT) -> list[list[str]]:
    """``total`` lists of folders: the longest folder first, always into the shortest part."""
    if total < 1:
        raise ValueError("at least one part")
    weights = units(root)
    parts: list[list[str]] = [[] for _ in range(total)]
    sums = [0] * total
    for name in sorted(weights, key=lambda n: (-weights[n], n)):
        least = sums.index(min(sums))
        parts[least].append(name)
        sums[least] += weights[name]
    return [sorted(p) for p in parts]


def main(argv: list[str]) -> int:
    asked = re.fullmatch(r"(?:([1-9]\d*)/)?([1-9]\d*)", argv[0]) if len(argv) == 1 else None
    if asked is None or (asked[1] and int(asked[1]) > int(asked[2])):
        print("usage: python scripts/test_shards.py <part>/<parts> | <parts>", file=sys.stderr)
        return 2
    parts = shards(int(asked[2]))
    if asked[1]:
        chosen = parts[int(asked[1]) - 1]
        if not chosen:
            print("this part is empty: ask for fewer parts", file=sys.stderr)
            return 2
        print(" ".join(chosen))
        return 0
    weights = units()
    for number, part in enumerate(parts, 1):
        minutes = sum(weights[name] for name in part) / 60
        print(f"{number}/{len(parts)}  {minutes:5.1f} min  {' '.join(part)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
