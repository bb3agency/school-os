"""Catalog test for the security control evidence matrix (docs/security/controls-evidence.md).

The matrix is the evidence for the pilot-gate line "SEC-001..017, SEC-021..024 and SEC-026..029
implemented and verified" (docs/14-roadmap.md). This test keeps it honest; it fails when:

- a SEC id of docs/07-security-architecture.md §16 has no row (or a row has an unknown id);
- a row cites a file that does not exist, or a ``file.py::test_name`` whose function is missing;
- a "verified by test" row cites no test (a pytest function or a web test file);
- the summary counts at the top do not match the rows.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
DOCS_07 = REPO / "docs" / "07-security-architecture.md"
EVIDENCE = REPO / "docs" / "security" / "controls-evidence.md"

STATUSES = ("verified by test", "partly", "manual/infra", "not built")
# Rows allowed before their id reaches docs/07 (being added by another wave; filled at merge).
PLACEHOLDERS: frozenset[str] = frozenset()
PILOT_GATE = frozenset({f"SEC-{n:03d}" for n in [*range(1, 18), *range(21, 25), *range(26, 30)]})

# A backticked repository path, optionally followed by ``::test_name``.
CITATION = re.compile(
    r"`((?:apps|infra|deploy|evals|docs|scripts|\.github)/[^`\s:]+|\.importlinter|\.gitleaks\.toml"
    r"|Makefile)(?:::([A-Za-z_][A-Za-z0-9_]*))?`"
)
WEB_TEST = re.compile(r"\.(test|spec)\.(ts|tsx)$")
TEST_DIRS = ("apps/api/tests/", "apps/worker/tests/", "evals/tests/")


@dataclass(frozen=True)
class Row:
    sec_id: str
    control: str
    status: str
    evidence: str
    gap: str


def docs_07_ids(text: str) -> set[str]:
    return set(re.findall(r"^\| (SEC-\d{3}) \|", text, flags=re.MULTILINE))


def _between(text: str, name: str) -> str:
    match = re.search(rf"<!-- {name}:start -->(.*?)<!-- {name}:end -->", text, flags=re.DOTALL)
    assert match, f"markers <!-- {name}:start/end --> are missing in {EVIDENCE.name}"
    return match.group(1)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_rows(text: str) -> list[Row]:
    rows = []
    for line in _between(text, "controls").splitlines():
        if not line.startswith("| SEC-"):
            continue
        cells = _cells(line)
        assert len(cells) == 5, f"row needs 5 cells (id, control, status, evidence, gap): {line}"
        rows.append(Row(*cells))
    return rows


def parse_counts(text: str) -> dict[str, tuple[int, int]]:
    counts = {}
    for line in _between(text, "counts").splitlines():
        cells = _cells(line)
        if len(cells) == 3 and cells[1].isdigit() and cells[2].isdigit():
            counts[cells[0]] = (int(cells[1]), int(cells[2]))
    return counts


def _defines(path: Path, name: str) -> bool:
    pattern = rf"^\s*(async\s+)?def {re.escape(name)}\("
    return re.search(pattern, path.read_text(encoding="utf-8"), flags=re.MULTILINE) is not None


def row_problems(row: Row, repo: Path = REPO) -> list[str]:
    problems = []
    if row.status not in STATUSES:
        problems.append(f"{row.sec_id}: unknown status {row.status!r} (one of {STATUSES})")
    has_test = False
    for path_text, func in CITATION.findall(row.evidence):
        path = repo / path_text
        if not path.exists():
            problems.append(f"{row.sec_id}: cited file does not exist: {path_text}")
            continue
        if func:
            if path.suffix != ".py":
                problems.append(f"{row.sec_id}: {path_text}::{func} is not a Python file")
            elif not _defines(path, func):
                problems.append(f"{row.sec_id}: {path_text} has no function {func}")
            elif path_text.startswith(TEST_DIRS) and func.startswith("test_"):
                has_test = True
        elif WEB_TEST.search(path_text) and path_text.startswith("apps/web/"):
            has_test = True
    if row.status == "verified by test" and not has_test:
        problems.append(
            f"{row.sec_id}: 'verified by test' cites no test (a tests/*.py::test_* or a web "
            "*.test.ts(x) file)"
        )
    return problems


@pytest.fixture(scope="module")
def evidence_text() -> str:
    return EVIDENCE.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def rows(evidence_text: str) -> list[Row]:
    return parse_rows(evidence_text)


def test_SEC_001_every_docs_07_control_has_one_evidence_row(rows: list[Row]) -> None:
    expected = docs_07_ids(DOCS_07.read_text(encoding="utf-8"))
    assert len(expected) >= 48, "docs/07 §16 table not found"
    ids = [r.sec_id for r in rows]
    duplicates = sorted(i for i, n in Counter(ids).items() if n > 1)
    assert not duplicates, f"duplicate rows: {duplicates}"
    missing = sorted(expected - set(ids))
    assert not missing, f"SEC ids of docs/07 without an evidence row: {missing}"
    unknown = sorted(set(ids) - expected - PLACEHOLDERS)
    assert not unknown, f"rows for ids that are not in docs/07 §16: {unknown}"


def test_SEC_001_cited_tests_and_files_exist_and_verified_rows_cite_a_test(
    rows: list[Row],
) -> None:
    problems = [p for row in rows for p in row_problems(row)]
    assert not problems, "Evidence matrix problems:\n" + "\n".join(problems)


def test_SEC_001_summary_counts_match_the_rows(evidence_text: str, rows: list[Row]) -> None:
    counts = parse_counts(evidence_text)
    every = Counter(r.status for r in rows)
    gate = Counter(r.status for r in rows if r.sec_id in PILOT_GATE)
    for status in STATUSES:
        assert counts.get(status) == (every[status], gate[status]), (
            f"summary for {status!r} says {counts.get(status)}, rows give "
            f"{(every[status], gate[status])}"
        )
    assert counts.get("total") == (len(rows), sum(gate.values()))
    assert sum(gate.values()) == len(PILOT_GATE), "a pilot-gate control has no row"


def test_SEC_001_the_checker_catches_bad_rows(tmp_path: Path) -> None:
    """The checks above would fail on a broken row (so a green run means something)."""
    tests = tmp_path / "apps" / "api" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_x.py").write_text("def test_real() -> None:\n    pass\n", encoding="utf-8")

    def problems(status: str, evidence: str) -> list[str]:
        return row_problems(Row("SEC-999", "c", status, evidence, "g"), repo=tmp_path)

    assert problems("verified by test", "`apps/api/tests/test_x.py::test_real`") == []
    assert any(
        "no function" in p for p in problems("partly", "`apps/api/tests/test_x.py::test_gone`")
    )
    assert any("does not exist" in p for p in problems("partly", "`apps/api/tests/nope.py`"))
    assert any("cites no test" in p for p in problems("verified by test", "code only"))
    assert any("cites no test" in p for p in problems("verified by test", "`apps/api/tests`"))
    assert any("unknown status" in p for p in problems("done", "x"))
