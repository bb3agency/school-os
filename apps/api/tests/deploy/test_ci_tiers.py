"""CI tiers for the heavy suites and the web budget gate (docs/12 §9.1; NFR-PERF-026..032).

The perf suites (statement budgets, query plans, latency report) and the API fuzz suite are left
out of ``make test-api`` by pytest marker and run in their own targets and CI jobs. These checks
keep the tiers from drifting: every perf test carries the ``perf`` marker, the fuzz suite carries
``fuzz``, ``make check`` still runs everything, and the workflows run each tier where docs/12 says.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[4]
PERF_DIR = ROOT / "apps" / "api" / "tests" / "perf"
FUZZ_FILE = ROOT / "apps" / "api" / "tests" / "security" / "test_api_fuzz.py"
WORKFLOWS = ROOT / ".github" / "workflows"


def _make_recipe(target: str) -> str:
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    match = re.search(rf"^{re.escape(target)}:[^\n]*\n((?:\t[^\n]*\n)*)", text, re.MULTILINE)
    assert match, f"make target {target} not found"
    return match.group(0)


def _workflow(name: str) -> dict[str, Any]:
    data = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _runs(job: dict[str, Any]) -> str:
    return "\n".join(str(step.get("run", "")) for step in job.get("steps", []))


def test_NFR_PERF_026_markers_are_registered() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    names = {m.split(":")[0] for m in config["tool"]["pytest"]["ini_options"]["markers"]}
    assert {"perf", "fuzz"} <= names


def test_NFR_PERF_026_every_perf_test_module_carries_the_perf_marker() -> None:
    modules = sorted(PERF_DIR.glob("test_*.py"))
    assert modules
    unmarked = [m.name for m in modules if "pytest.mark.perf" not in m.read_text("utf-8")]
    assert unmarked == []


def test_NFR_PERF_028_the_fuzz_suite_carries_the_fuzz_marker() -> None:
    assert "pytest.mark.fuzz" in FUZZ_FILE.read_text(encoding="utf-8")


def test_NFR_PERF_029_make_targets_split_the_tiers_and_check_stays_complete() -> None:
    assert '-m "not perf and not fuzz"' in _make_recipe("test-api")
    assert "-m perf" in _make_recipe("test-perf")
    fuzz = _make_recipe("test-fuzz")
    assert "-m fuzz" in fuzz
    assert "SOS_FUZZ_EXAMPLES" in fuzz
    check = _make_recipe("check").splitlines()[0]
    for target in ("test", "test-perf", "test-fuzz", "security", "lint", "typecheck"):
        assert re.search(rf"(?<![\w-]){re.escape(target)}(?![\w-])", check.split("##")[0]), target
    # test-security still runs the whole security directory, fuzz included (PR depth).
    assert "-m" not in _make_recipe("test-security")


def test_NFR_PERF_026_pull_requests_run_perf_in_its_own_job() -> None:
    jobs = _workflow("ci.yml")["jobs"]
    assert "make test-perf" in _runs(jobs["perf"])
    assert "perf" in jobs["ci-ok"]["needs"]
    assert "make test-security" in _runs(jobs["authz-suite"])
    # The PR fuzz depth is the default: no ci.yml job or step sets SOS_FUZZ_EXAMPLES.
    for job in jobs.values():
        envs = [job.get("env") or {}, *[s.get("env") or {} for s in job.get("steps", [])]]
        assert all("SOS_FUZZ_EXAMPLES" not in env for env in envs)
        assert "SOS_FUZZ_EXAMPLES=" not in _runs(job)


def test_NFR_PERF_027_028_nightly_runs_the_report_and_the_deep_fuzz() -> None:
    jobs = _workflow("nightly.yml")["jobs"]
    perf = jobs["perf-report"]
    assert perf["env"]["SOS_PERF_REPORT"] == "1"
    assert "make test-perf" in _runs(perf)
    uploads = [s for s in perf["steps"] if "upload-artifact" in str(s.get("uses", ""))]
    assert uploads
    assert str(uploads[0]["with"]["path"]).rstrip("/") in perf["env"]["SOS_PERF_REPORT_FILE"]
    fuzz = jobs["fuzz-deep"]
    assert fuzz["env"]["SOS_FUZZ_EXAMPLES"] == "60"
    assert "make test-fuzz" in _runs(fuzz)


MAKE_CALL = re.compile(r"\bmake\s+(\"\$TARGET\"|\$TARGET|[a-z][\w-]*)")
TIER_JOBS = {
    "ci.yml": (
        "test-web",
        "test-api",
        "coverage",
        "perf",
        "authz-suite",
        "e2e",
        "migrations",
    ),
    "nightly.yml": ("web-tests", "perf-report", "fuzz-deep", "test-order", "test-clock"),
}


def _make_targets() -> set[str]:
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    return set(re.findall(r"^([a-z][\w-]*):", text, re.MULTILINE))


def test_NFR_MNT_004_every_ci_tier_runs_a_make_target_that_exists_locally() -> None:
    """Local == CI: each tier job runs ``make <target>`` (a matrix ``$TARGET`` is one of its
    matrix values) and every target a workflow calls is a target of the Makefile."""
    targets = _make_targets()
    for workflow, tiers in TIER_JOBS.items():
        jobs = _workflow(workflow)["jobs"]
        for name, job in jobs.items():
            called: list[str] = []
            for found in MAKE_CALL.findall(_runs(job)):
                if "TARGET" in found:
                    called += list(job["strategy"]["matrix"]["target"])
                else:
                    called.append(found)
            if name in tiers:
                assert called, f"{workflow} {name}: a tier job runs a make target"
            missing = sorted(set(called) - targets)
            assert missing == [], f"{workflow} {name}: {missing}"


THIRD_PARTY_ACTIONS = {
    "actions/attest-build-provenance",
    "actions/attest-sbom",
    "actions/checkout",
    "actions/dependency-review-action",
    "actions/download-artifact",
    "actions/setup-node",
    "actions/upload-artifact",
    "astral-sh/setup-uv",
    "aws-actions/configure-aws-credentials",
    "github/codeql-action/analyze",
    "github/codeql-action/init",
    "github/codeql-action/upload-sarif",
}


def test_NFR_MNT_006_tier_jobs_reuse_setup_toolchain_and_no_new_third_party_action() -> None:
    """The tier jobs set up the toolchain with the local ``setup-toolchain`` action, and the
    workflows use only the third-party actions pinned here (each pinned by commit SHA:
    tests/deploy/test_workflows.py). Adding one needs this list changed in review."""
    for workflow, tiers in TIER_JOBS.items():
        jobs = _workflow(workflow)["jobs"]
        for name in tiers:
            uses = [str(s.get("uses", "")) for s in jobs[name].get("steps", [])]
            assert "./.github/actions/setup-toolchain" in uses, f"{workflow} {name}"
    github = ROOT / ".github"
    used = {
        ref.split("@")[0]
        for path in [*github.rglob("*.yml"), *github.rglob("*.yaml")]
        for ref in re.findall(
            r"^\s*(?:-\s*)?uses:\s*['\"]?([^'\"\s#]+)", path.read_text("utf-8"), re.MULTILINE
        )
        if not ref.startswith(("./", "docker://"))
    }
    assert used == THIRD_PARTY_ACTIONS


def test_NFR_PERF_031_ci_checks_the_web_budgets_after_the_build() -> None:
    steps = _workflow("ci.yml")["jobs"]["e2e"]["steps"]
    runs = [str(s.get("run", "")) for s in steps]
    build = next(i for i, r in enumerate(runs) if "npm run build" in r)
    budget = next(i for i, r in enumerate(runs) if "make web-budgets" in r)
    assert budget > build
    assert "check-web-budgets.mjs" in _make_recipe("web-budgets")
    assert (ROOT / "scripts" / "check-web-budgets.mjs").is_file()
    assert (ROOT / "apps" / "web" / "perf-budgets.json").is_file()


# --- the Python suite in parts (FR-QA5-007) -------------------------------------------------------


@pytest.fixture(scope="module")
def shards() -> ModuleType:
    path = ROOT / "scripts" / "test_shards.py"
    spec = importlib.util.spec_from_file_location("sos_test_shards", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _testpaths() -> list[str]:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return list(config["tool"]["pytest"]["ini_options"]["testpaths"])


def _files_below(names: list[str]) -> list[str]:
    found: list[str] = []
    for name in names:
        path = ROOT / name
        files = [path] if path.is_file() else [*path.rglob("test_*.py"), *path.rglob("*_test.py")]
        found += [f.relative_to(ROOT).as_posix() for f in files]
    return found


@pytest.mark.parametrize("total", [1, 2, 6, 9])
def test_FR_QA5_007_every_test_file_is_in_exactly_one_part(shards: ModuleType, total: int) -> None:
    """Read from the disk, not from the list of times: a folder nobody listed is in a part too."""
    parts = shards.shards(total)
    assert len(parts) == total
    in_parts = [f for part in parts for f in _files_below(part)]
    everything = _files_below(_testpaths())
    assert len(everything) > 700
    assert len(in_parts) == len(set(in_parts)), "a file is in two parts"
    assert sorted(in_parts) == sorted(everything)


def test_FR_QA5_007_a_folder_made_today_is_in_a_part(shards: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\ntestpaths = ["apps/api/tests", "evals/tests"]\n', "utf-8"
    )
    for name in ("apps/api/tests/brand_new/test_a.py", "apps/api/tests/test_top.py"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("", "utf-8")
    (tmp_path / "apps/api/tests/conftest.py").write_text("", "utf-8")
    (tmp_path / "evals/tests/deep").mkdir(parents=True)
    (tmp_path / "evals/tests/deep/test_b.py").write_text("", "utf-8")
    parts = shards.shards(2, tmp_path)
    assert sorted(name for part in parts for name in part) == [
        "apps/api/tests/brand_new",
        "apps/api/tests/test_top.py",
        "evals/tests",
    ]


def test_FR_QA5_007_the_parts_are_even_and_no_listed_folder_is_gone(shards: ModuleType) -> None:
    total = len(_workflow("ci.yml")["jobs"]["test-api"]["strategy"]["matrix"]["shard"])
    weights = shards.units()
    sums = [sum(weights[name] for name in part) for part in shards.shards(total)]
    assert max(sums) <= 1.25 * sum(sums) / total, sums
    assert set(shards.SECONDS) <= set(weights), "remove folders that are gone from SECONDS"


def test_FR_QA5_007_ci_runs_every_part_and_applies_the_coverage_gate_to_all() -> None:
    jobs = _workflow("ci.yml")["jobs"]
    job = jobs["test-api"]
    numbers = job["strategy"]["matrix"]["shard"]
    assert numbers == list(range(1, len(numbers) + 1))
    step = next(s for s in job["steps"] if "make test-api-shard" in str(s.get("run")))
    assert step["env"]["SHARD"] == "${{ matrix.shard }}/${{ strategy.job-total }}"
    recipe = _make_recipe("test-api-shard")
    assert '-m "not perf and not fuzz"' in recipe
    assert "scripts/test_shards.py" in recipe
    # A part alone is below the gate; all parts together meet the one of pyproject.toml.
    assert "--cov-fail-under=0" in recipe
    gate = _make_recipe("test-coverage")
    assert "coverage combine" in gate
    assert "coverage report" in gate
    assert "fail-under" not in gate
    assert jobs["coverage"]["needs"] == "test-api"
    assert "make test-coverage" in _runs(jobs["coverage"])


def test_FR_QA5_007_ci_ok_needs_every_other_job() -> None:
    """The one required check: a job it does not name could fail without anybody seeing it."""
    jobs = _workflow("ci.yml")["jobs"]
    assert set(jobs["ci-ok"]["needs"]) == set(jobs) - {"ci-ok"}
    e2e = jobs["e2e"]["strategy"]["matrix"]["shard"]
    assert e2e == list(range(1, len(e2e) + 1))


# --- one run shows every problem, and the runner's Python is ours --------------------------------


def test_FR_QA5_001_lint_and_security_go_on_after_the_first_failure() -> None:
    for target, parts in {
        "lint": ["lint-python", "lint-web"],
        "security": ["security-secrets", "security-sast", "security-deps", "security-trivy"],
    }.items():
        recipe = _make_recipe(target)
        assert "--keep-going" in recipe
        assert recipe.split("--keep-going")[1].split() == parts
        for part in parts:
            assert part in _make_targets()
    secrets = _make_recipe("security-secrets")
    # Each finding by commit, file and line, its value hidden (FR-QA5-006).
    assert {"--verbose", "--redact"} <= set(secrets.split())


def test_FR_QA5_003_workflows_use_the_python_of_uv_not_the_old_one_of_the_runner() -> None:
    for workflow in ("ci.yml", "nightly.yml"):
        assert _workflow(workflow)["env"]["UV_PYTHON_PREFERENCE"] == "only-managed", workflow


def test_FR_QA5_006_every_ignored_secret_finding_has_a_reason() -> None:
    reason = False
    entries = 0
    for line in (ROOT / ".gitleaksignore").read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            reason = len(line) > 20
            continue
        assert re.fullmatch(r"[0-9a-f]{40}:[^:]+:[a-z0-9-]+:\d+", line), line
        assert reason, f"no reason above {line}"
        entries += 1
    assert entries > 0


def test_FR_SHW_046_the_python_parts_can_print_pdfs() -> None:
    """Tests of printed papers skip themselves without a browser, so CI must install one first."""
    runs = [str(s.get("run", "")) for s in _workflow("ci.yml")["jobs"]["test-api"]["steps"]]
    install = next(i for i, r in enumerate(runs) if "uv run --locked playwright install" in r)
    tests = next(i for i, r in enumerate(runs) if "make test-api-shard" in r)
    assert install < tests
