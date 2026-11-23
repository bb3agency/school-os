"""Catalog test for the security control evidence matrix (docs/security/controls-evidence.md).

The matrix is the evidence for the pilot-gate line "SEC-001..017, SEC-021..024 and SEC-026..029
implemented and verified" (docs/14-roadmap.md). This test keeps it honest; it fails when:

- a SEC id of docs/07-security-architecture.md §16 has no row (or a row has an unknown id);
- a row cites a file that does not exist, or a ``file.py::test_name`` whose function is missing;
- a "verified by test" row cites no test (a pytest function or a web test file);
- a cited pytest function asserts nothing (no ``assert``, no ``pytest.raises``, no assert helper,
  directly or through a helper of its own module): citing a test that only mentions the id;
- the summary counts at the top do not match the rows;
- the pilot-gate verification table (wave F16-3) misses a pilot-gate control, cites a test that
  does not exist or asserts nothing, or contradicts the matrix status (a "verified by test" row
  with a part that is weak, missing or needs the live account).
"""

from __future__ import annotations

import ast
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


# Calls that count as an assertion: pytest.raises/warns/fail, and helpers named assert*/expect*.
ASSERT_ATTRS = frozenset({"raises", "warns", "fail"})
ASSERT_PREFIXES = ("assert", "_assert", "expect", "_expect")


def _call_name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else ""


def _function_asserts(path: Path, name: str, depth: int = 3) -> bool:
    """True when ``name`` in ``path`` asserts, directly or through a helper of the same module
    (followed ``depth`` calls deep): an ``assert``, ``pytest.raises``/``warns``/``fail``, or a
    call to an ``assert*``/``expect*`` helper."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    functions = {
        n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
    }

    def asserts(fn: str, left: int, seen: frozenset[str]) -> bool:
        node = functions.get(fn)
        if node is None:
            return False
        for sub in ast.walk(node):
            if isinstance(sub, ast.Assert):
                return True
            if isinstance(sub, ast.Call):
                called = _call_name(sub)
                if called in ASSERT_ATTRS or called.startswith(ASSERT_PREFIXES):
                    return True
                if (
                    left
                    and called in functions
                    and called not in seen
                    and asserts(called, left - 1, seen | {called})
                ):
                    return True
        return False

    return asserts(name, depth, frozenset({name}))


def citation_problems(sec_id: str, evidence: str, repo: Path = REPO) -> tuple[list[str], bool]:
    """Problems with the citations in ``evidence``, and whether it cites at least one test."""
    problems = []
    has_test = False
    for path_text, func in CITATION.findall(evidence):
        path = repo / path_text
        if not path.exists():
            problems.append(f"{sec_id}: cited file does not exist: {path_text}")
            continue
        if func:
            if path.suffix != ".py":
                problems.append(f"{sec_id}: {path_text}::{func} is not a Python file")
            elif not _defines(path, func):
                problems.append(f"{sec_id}: {path_text} has no function {func}")
            elif path_text.startswith(TEST_DIRS) and func.startswith("test_"):
                if _function_asserts(path, func):
                    has_test = True
                else:
                    problems.append(f"{sec_id}: {path_text}::{func} asserts nothing")
        elif WEB_TEST.search(path_text) and path_text.startswith("apps/web/"):
            has_test = True
    return problems, has_test


def row_problems(row: Row, repo: Path = REPO) -> list[str]:
    problems, has_test = citation_problems(row.sec_id, row.evidence, repo)
    if row.status not in STATUSES:
        problems.append(f"{row.sec_id}: unknown status {row.status!r} (one of {STATUSES})")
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


VERDICTS = ("verified", "weak", "missing", "live account")
PARTS_RESULT = re.compile(r"Result: (\d+) of the (\d+) parts are verified")


@dataclass(frozen=True)
class Part:
    sec_id: str
    part: str
    evidence: str
    verdict: str


def parse_parts(text: str) -> list[Part]:
    parts = []
    for line in _between(text, "pilot-verification").splitlines():
        if not line.startswith("| SEC-"):
            continue
        cells = _cells(line)
        assert len(cells) == 4, f"part needs 4 cells (id, part, evidence, verdict): {line}"
        parts.append(Part(*cells))
    return parts


def part_problems(parts: list[Part], status_of: dict[str, str], repo: Path = REPO) -> list[str]:
    """Problems with the pilot-gate verification table, checked against the matrix statuses."""
    problems = []
    for p in parts:
        if p.sec_id not in PILOT_GATE:
            problems.append(f"{p.sec_id}: not a pilot-gate control")
        if p.verdict not in VERDICTS:
            problems.append(f"{p.sec_id}: unknown verdict {p.verdict!r} (one of {VERDICTS})")
        cited, has_test = citation_problems(p.sec_id, p.evidence, repo)
        problems += cited
        if p.verdict == "verified" and not has_test:
            problems.append(f"{p.sec_id}: verified part cites no asserting test: {p.part}")
    verdicts: dict[str, set[str]] = {}
    for p in parts:
        verdicts.setdefault(p.sec_id, set()).add(p.verdict)
    for sec_id in sorted(PILOT_GATE - set(verdicts)):
        problems.append(f"{sec_id}: pilot-gate control without a part in the verification table")
    for sec_id, found in sorted(verdicts.items()):
        status = status_of.get(sec_id)
        if status == "verified by test" and found != {"verified"}:
            problems.append(f"{sec_id}: matrix says verified by test, parts are {sorted(found)}")
        if "live account" in found and status not in ("partly", "manual/infra"):
            problems.append(f"{sec_id}: a live-account part needs matrix status partly/manual")
        if status in ("partly", "manual/infra") and "live account" not in found:
            problems.append(f"{sec_id}: matrix says {status} but no part needs the live account")
    return problems


def test_SEC_001_pilot_gate_parts_are_verified_and_agree_with_the_matrix(
    evidence_text: str, rows: list[Row]
) -> None:
    parts = parse_parts(evidence_text)
    problems = part_problems(parts, {r.sec_id: r.status for r in rows})
    assert not problems, "Pilot-gate verification problems:\n" + "\n".join(problems)
    result = PARTS_RESULT.search(evidence_text)
    assert result, "the 'Result: N of the M parts are verified' line is missing"
    verified = sum(p.verdict == "verified" for p in parts)
    assert (int(result.group(1)), int(result.group(2))) == (verified, len(parts))


def test_SEC_001_the_parts_checker_catches_contradictions(tmp_path: Path) -> None:
    tests = tmp_path / "apps" / "api" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_y.py").write_text(
        "def test_ok() -> None:\n    assert True\n\ndef test_empty() -> None:\n    pass\n",
        encoding="utf-8",
    )
    ok = "`apps/api/tests/test_y.py::test_ok`"
    full = [Part(s, "p", ok, "verified") for s in sorted(PILOT_GATE)]
    every_verified = dict.fromkeys(PILOT_GATE, "verified by test")
    assert part_problems(full, every_verified, tmp_path) == []

    def problems(part: Part, status: str = "verified by test") -> list[str]:
        others = [p for p in full if p.sec_id != part.sec_id]
        return part_problems([*others, part], {**every_verified, part.sec_id: status}, tmp_path)

    hollow = problems(Part("SEC-001", "p", "`apps/api/tests/test_y.py::test_empty`", "verified"))
    assert any("asserts nothing" in p for p in hollow)
    assert any("cites no asserting test" in p for p in hollow)
    assert any("parts are" in p for p in problems(Part("SEC-001", "p", ok, "weak")))
    assert any("parts are" in p for p in problems(Part("SEC-001", "p", ok, "live account")))
    partly = problems(Part("SEC-005", "p", ok, "verified"), "partly")
    assert any("needs the live" in p for p in partly)
    assert any("without a part" in p for p in part_problems(full[1:], every_verified, tmp_path))
    assert any("not a pilot-gate" in p for p in problems(Part("SEC-030", "p", ok, "verified")))


def test_SEC_001_the_checker_catches_bad_rows(tmp_path: Path) -> None:
    """The checks above would fail on a broken row (so a green run means something)."""
    tests = tmp_path / "apps" / "api" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_x.py").write_text(
        "def _check(x: int) -> None:\n    assert x\n\n"
        "def test_real() -> None:\n    _check(1)\n\n"
        "def test_raises() -> None:\n    with pytest.raises(ValueError):\n        int('x')\n\n"
        "def test_mentions_SEC_999_only() -> None:\n    print('SEC-999')\n",
        encoding="utf-8",
    )

    def problems(status: str, evidence: str) -> list[str]:
        return row_problems(Row("SEC-999", "c", status, evidence, "g"), repo=tmp_path)

    assert problems("verified by test", "`apps/api/tests/test_x.py::test_real`") == []
    assert problems("verified by test", "`apps/api/tests/test_x.py::test_raises`") == []
    hollow = problems("verified by test", "`apps/api/tests/test_x.py::test_mentions_SEC_999_only`")
    assert any("asserts nothing" in p for p in hollow)
    assert any("cites no test" in p for p in hollow)
    assert any(
        "no function" in p for p in problems("partly", "`apps/api/tests/test_x.py::test_gone`")
    )
    assert any("does not exist" in p for p in problems("partly", "`apps/api/tests/nope.py`"))
    assert any("cites no test" in p for p in problems("verified by test", "code only"))
    assert any("cites no test" in p for p in problems("verified by test", "`apps/api/tests`"))
    assert any("unknown status" in p for p in problems("done", "x"))
