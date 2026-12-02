"""CI tiers for the heavy suites and the web budget gate (docs/12 §9.1; NFR-PERF-026..032).

The perf suites (statement budgets, query plans, latency report) and the API fuzz suite are left
out of ``make test-api`` by pytest marker and run in their own targets and CI jobs. These checks
keep the tiers from drifting: every perf test carries the ``perf`` marker, the fuzz suite carries
``fuzz``, ``make check`` still runs everything, and the workflows run each tier where docs/12 says.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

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
    "ci.yml": ("test", "perf", "authz-suite", "e2e", "migrations"),
    "nightly.yml": ("full-tests", "perf-report", "fuzz-deep", "test-order", "test-clock"),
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
