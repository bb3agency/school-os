"""The release steps run in every deploy (FR-REL-004, FR-REL-006; docs/10 §8.2).

Shared tier: ``deploy/shared/release.sh`` is run with bash, jq and a fake ``aws`` that keeps the
state of two services; nothing leaves this machine. Dedicated tier: ``upgrade.sh`` runs
``release.sh`` last.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[4]
SHARED = REPO / "deploy" / "shared" / "release.sh"
DEDICATED = REPO / "deploy" / "dedicated" / "scripts"
WORKFLOWS = REPO / ".github" / "workflows"
REGISTRY = "111111111111.dkr.ecr.ap-south-1.amazonaws.com/schoolos"
DIGEST = "sha256:" + "a" * 64

FAKE_AWS = r"""
import json, os, sys
from pathlib import Path

state = Path(os.environ["FAKE_STATE"])
data = json.loads(state.read_text())
args = sys.argv[1:]
call = " ".join(args[:3] if args[:2] == ["ecs", "wait"] else args[:2])


def arg(name, default=None):
    return args[args.index(name) + 1] if name in args else default


def out(value):
    print(value if isinstance(value, str) else json.dumps(value))


target = arg("--service") or arg("--task-definition") or ""
data["calls"].append([call, target, arg("--overrides", "")])
if call == "ecs describe-services":
    name = arg("--services")
    network = "networkConfiguration" in arg("--query")
    out({"awsvpcConfiguration": {}} if network else data["services"][name])
elif call == "ecs describe-task-definition" and target == os.environ.get("FAKE_MISSING_FAMILY"):
    sys.exit("ClientException: Unable to describe task definition.")
elif call == "ecs wait tasks-stopped" and arg("--tasks") == os.environ.get("FAKE_ENDLESS_TASK"):
    state.write_text(json.dumps(data))
    sys.exit("Waiter TasksStopped failed: Max attempts exceeded")
elif call == "ecs describe-task-definition":
    out({"taskDefinition": data["families"][arg("--task-definition")]})
elif call == "ecs register-task-definition":
    path = arg("--cli-input-json")[len("file://"):]
    if os.name == "nt" and path.startswith("/tmp/"):
        path = os.path.join(os.environ["TEMP"], path[5:])
    td = json.loads(Path(path).read_text())
    data["registered"][td["family"]] = td
    out(f"arn:{td['family']}:new")
elif call == "ecs run-task":
    data["tasks"] += 1
    out(f"task-{data['tasks']}")
elif call == "ecs describe-tasks":
    failed = arg("--tasks") == f"task-{os.environ.get('FAKE_FAIL_TASK')}"
    out({"stopped": "", "containers": [{"name": "app", "exit": int(failed), "reason": None}]})
elif call == "ecs update-service":
    if arg("--service") != os.environ.get("FAKE_ROLLED_BACK"):
        data["services"][arg("--service")] = arg("--task-definition")
    out(arg("--service"))
elif call not in ("ecs wait tasks-stopped", "ecs wait services-stable"):
    sys.exit(f"unexpected call {args}")
state.write_text(json.dumps(data))
"""


def _bash() -> str | None:
    if sys.platform == "win32":
        git = shutil.which("git")  # System32\bash.exe would start WSL
        for parent in Path(git).resolve().parents if git else ():
            if (parent / "bin" / "bash.exe").exists():
                return str(parent / "bin" / "bash.exe")
        return None
    return shutil.which("bash")


def _task_definition(family: str, image: str) -> dict[str, Any]:
    return {
        "family": family,
        "taskDefinitionArn": f"arn:{family}:newest",
        "revision": 7,
        "containerDefinitions": [
            {
                "name": "app",
                "image": f"{REGISTRY}/{image}:old",
                "environment": [
                    {"name": "SOS_VERSION", "value": "old"},
                    {"name": "SOS_ADDED_BY_TERRAFORM", "value": "yes"},
                ],
            },
            {"name": "sidecar", "image": "public.example/api:1"},
        ],
    }


def _run(tmp_path: Path, **env: str) -> tuple[int, str, dict[str, Any]]:
    bash = _bash()
    if bash is None or shutil.which("jq") is None:
        pytest.skip("bash and jq are needed")
    state = tmp_path / "state.json"
    state.write_text(
        json.dumps(
            {
                "calls": [],
                "tasks": 0,
                "registered": {},
                "services": {
                    "sos-api": "arn:sos-api:running",
                    "sos-worker": "arn:sos-worker:running",
                },
                "families": {
                    "sos-api": _task_definition("sos-api", "api"),
                    "sos-worker": _task_definition("sos-worker", "worker"),
                    "sos-migrate": _task_definition("sos-migrate", "api"),
                },
            }
        )
    )
    (tmp_path / "fake_aws.py").write_text(FAKE_AWS, encoding="utf-8")
    python = Path(sys.executable).as_posix()
    harness = (
        f'aws() {{ "{python}" "{(tmp_path / "fake_aws.py").as_posix()}" "$@" | tr -d "\\r"; '
        'return "${PIPESTATUS[0]}"; }\n'
        f'. "{SHARED.as_posix()}"\n'
    )
    res = subprocess.run(
        [bash, "-c", harness],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={
            **os.environ,
            "MSYS_NO_PATHCONV": "1",
            "FAKE_STATE": str(state),
            "CLUSTER": "sos",
            "SERVICES": "sos-api sos-worker",
            "MIGRATE_FAMILY": "sos-migrate",
            "API_IMAGE": f"{REGISTRY}/api@{DIGEST}",
            "WORKER_IMAGE": f"{REGISTRY}/worker:2026.12.1",
            "WEB_IMAGE": f"{REGISTRY}/web:2026.12.1",
            "RELEASE": "2026.12.1",
            **env,
        },
    )
    return res.returncode, res.stdout + res.stderr, json.loads(state.read_text())


def _commands(state: dict[str, Any]) -> list[str]:
    """What happened, in order: the one-off tasks by command, and the services rolled."""
    out = []
    for call, target, overrides in state["calls"]:
        if call == "ecs run-task":
            out.append(
                json.loads(overrides)["containerOverrides"][0]["command"][0]
                if overrides
                else "migrate"
            )
        elif call == "ecs update-service":
            out.append(f"roll {target}")
    return out


DRY_RUN = "python -m app.release check || [ $? -eq 1 ]"
CHECK = "python -m app.release check"
BEFORE = "python -m app.release apply --before-restart"
AFTER = "python -m app.release apply && python -m app.release check"


def test_FR_REL_006_shared_release_runs_every_step_in_order(tmp_path: Path) -> None:
    """By default it changes no school's roles: on the shared tier people do (ADR-0026)."""
    code, output, state = _run(tmp_path)
    assert code == 0, output
    assert _commands(state) == ["migrate", DRY_RUN, "roll sos-api", "roll sos-worker", CHECK]
    api = state["registered"]["sos-api"]["containerDefinitions"]
    assert api[0]["image"] == f"{REGISTRY}/api@{DIGEST}"
    assert state["registered"]["sos-worker"]["containerDefinitions"][0]["image"].endswith(
        "/worker:2026.12.1"
    )
    # The version the containers report, and what Terraform put into the family's newest revision.
    assert {e["name"]: e["value"] for e in api[0]["environment"]} == {
        "SOS_VERSION": "2026.12.1",
        "SOS_ADDED_BY_TERRAFORM": "yes",
    }
    assert api[1]["image"] == "public.example/api:1"
    assert "revision" not in state["registered"]["sos-api"]


def test_FR_REL_006_shared_release_applies_the_steps_when_told_to(tmp_path: Path) -> None:
    code, output, state = _run(tmp_path, RELEASE_STEPS="apply")
    assert code == 0, output
    assert _commands(state) == ["migrate", BEFORE, "roll sos-api", "roll sos-worker", AFTER]
    code, _, state = _run(tmp_path, RELEASE_STEPS="prune")
    assert (code, state["calls"]) == (2, [])


@pytest.mark.parametrize(("task", "ran"), [("1", ["migrate"]), ("2", ["migrate", DRY_RUN])])
def test_FR_REL_006_a_failed_step_before_the_restart_leaves_the_services_alone(
    tmp_path: Path, task: str, ran: list[str]
) -> None:
    code, output, state = _run(tmp_path, FAKE_FAIL_TASK=task)
    assert code == 1
    assert "The services were NOT updated" in output
    assert _commands(state) == ran


def test_FR_REL_006_a_service_rolled_back_by_the_circuit_breaker_fails_the_release(
    tmp_path: Path,
) -> None:
    code, output, state = _run(tmp_path, FAKE_ROLLED_BACK="sos-worker")
    assert code == 1
    assert "rolled back to the previous release: sos-worker" in output
    assert CHECK not in _commands(state)


def test_FR_REL_006_every_revision_is_registered_before_anything_changes(tmp_path: Path) -> None:
    """Found in R1: the worker's definition was read after the api had been replaced, so a mistake
    there left a new api with old workers."""
    code, output, state = _run(tmp_path, FAKE_MISSING_FAMILY="sos-worker")
    assert code == 1
    assert "no new revision of sos-worker. Nothing was changed." in output
    assert _commands(state) == []


def test_FR_REL_006_a_release_that_replaces_no_image_is_refused(tmp_path: Path) -> None:
    """Found in R1: with another registry address nothing matched, every service kept its old image
    and the release was green."""
    other = "222222222222.dkr.ecr.ap-south-1.amazonaws.com/schoolos"
    code, output, state = _run(
        tmp_path,
        API_IMAGE=f"{other}/api@{DIGEST}",
        WORKER_IMAGE=f"{other}/worker@{DIGEST}",
        WEB_IMAGE=f"{other}/web@{DIGEST}",
    )
    assert code == 1
    assert "uses none of the images of this release" in output
    assert _commands(state) == []
    assert state["registered"] == {}


def test_FR_REL_006_a_migration_that_does_not_end_is_named(tmp_path: Path) -> None:
    code, output, state = _run(tmp_path, FAKE_ENDLESS_TASK="task-1")
    assert code == 1
    assert "'migrations' did not end in 30 minutes and may still run (task-1)" in output
    assert "The services were NOT updated" in output
    assert _commands(state) == ["migrate"]


def test_FR_REL_006_a_step_left_after_the_restart_fails_the_release(tmp_path: Path) -> None:
    code, output, _ = _run(tmp_path, FAKE_FAIL_TASK="3")
    assert code == 1
    assert "The new release runs; an operator runs" in output


def test_FR_REL_006_staging_and_production_run_the_same_script() -> None:
    for name, job in (("deploy-staging.yml", "deploy"), ("release.yml", "shared-tier")):
        wf = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
        steps = "\n".join(str(s.get("run", "")) for s in wf["jobs"][job]["steps"])
        assert "./deploy/shared/release.sh" in steps, name
        assert "_RELEASE_STEPS || 'check'" in str(wf["jobs"][job]), name
    release = yaml.safe_load((WORKFLOWS / "release.yml").read_text(encoding="utf-8"))
    job = release["jobs"]["shared-tier"]
    assert {"images", "bundle"} <= set(job["needs"])
    assert job["environment"]["name"] == "production"
    assert job["concurrency"] == {"group": "production-shared-tier", "cancel-in-progress": False}
    # The credentials outlive the job (the deploy role allows it): a long migration must not end in
    # "expired token" with the services half rolled.
    (aws,) = [s["with"] for s in job["steps"] if "role-to-assume" in s.get("with", {})]
    assert aws["role-duration-seconds"] == 7200 > job["timeout-minutes"] * 60
    ci = (REPO / "infra/terraform/modules/ci_oidc/main.tf").read_text(encoding="utf-8")
    assert "max_session_duration = max(var.max_session_seconds, 7200)" in ci


def test_FR_REL_006_the_one_off_tasks_can_run_the_release_steps() -> None:
    """The migrate task has both database addresses and a shell entry point, and its container has
    the name the override uses; on a dedicated host the migrate service is the same."""
    tf = (REPO / "infra/terraform/modules/shared_platform/main.tf").read_text(encoding="utf-8")
    migrate = tf[tf.index('module "migrate" {') : tf.index('module "db_bootstrap" {')]
    assert 'entry_point      = ["/bin/sh", "-c"]' in migrate
    assert "merge(local.app_base_secrets" in migrate
    assert "SOS_MIGRATOR_DATABASE_URL" in migrate
    assert "container_name" not in migrate
    variables = (REPO / "infra/terraform/modules/ecs_service/variables.tf").read_text("utf-8")
    block = variables[variables.index('variable "container_name"') :]
    assert 'default     = "app"' in block[: block.index("\n}")]
    compose = yaml.safe_load((REPO / "deploy/dedicated/compose.yaml").read_text(encoding="utf-8"))
    service = compose["services"]["migrate"]
    assert service["entrypoint"] == ["/bin/sh", "-c"]
    assert {"SOS_DATABASE_URL", "SOS_MIGRATOR_DATABASE_URL"} <= set(service["environment"])


def test_FR_REL_004_dedicated_upgrade_runs_the_release_steps_last() -> None:
    lines = [ln.strip() for ln in (DEDICATED / "upgrade.sh").read_text("utf-8").splitlines()]
    code = [ln for ln in lines if ln and not ln.startswith("#")]
    body = next(i for i, ln in enumerate(code) if '$scripts/release.sh" apply' in ln)
    assert '$scripts/release.sh" check' in code[body]
    assert code[body + 1].startswith("die ")
    # Twice: at the end, and for a host that already runs the version. Found in R1: the second run
    # of the fleet workflow was green while the step that had failed was still left.
    again, step = (i for i, ln in enumerate(code) if ln == "finish_release_steps")
    assert code[again + 1 : again + 3] == ['info "already on $version"', "exit 0"]
    assert code.index("sos_compose run --rm migrate") < step
    # Every service runs the new release and the rollback trap is gone: a step that is left to do
    # fails loudly, it does not take a healthy release away.
    assert code.index("trap - ERR") < step


@pytest.mark.parametrize("argv", [[], ["prune"], ["apply", "--prune"], ["check", "x"]])
def test_FR_REL_004_dedicated_script_takes_only_check_or_apply(argv: list[str]) -> None:
    bash = _bash()
    if bash is None:
        pytest.skip("bash is not installed")
    res = subprocess.run(
        [bash, (DEDICATED / "release.sh").as_posix(), *argv],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert res.returncode == 1
    assert "usage: release.sh check|apply" in res.stderr


PRODUCTION = {
    "PRODUCTION_ECS_CLUSTER": "sos-prod",
    "PRODUCTION_ECS_SERVICES": "sos-prod-api sos-prod-web sos-prod-worker sos-prod-worker-pdf",
    "PRODUCTION_MIGRATE_TASK_FAMILY": "sos-prod-migrate",
    "PRODUCTION_BASE_URL": "https://app.example.test",
}


@pytest.mark.parametrize(
    ("variables", "reviewers", "code", "shared"),
    [
        ({}, "return 1", 0, "enabled=false"),  # off until the owner sets every variable
        ({**PRODUCTION, "PRODUCTION_BASE_URL": ""}, "echo 1", 0, "enabled=false"),
        (PRODUCTION, "echo 1", 0, "enabled=true"),
        (PRODUCTION, "echo 0", 1, ""),  # the environment has no reviewer rule
        (PRODUCTION, "echo Not Found; return 1", 1, ""),  # there is no such environment
    ],
)
def test_FR_REL_006_production_is_off_by_default_and_never_without_an_approval(
    tmp_path: Path, variables: dict[str, str], reviewers: str, code: int, shared: str
) -> None:
    """GitHub creates an environment without rules when a job names a missing one: a tag pushed by
    anybody with write access would have rolled production with no person in between."""
    bash = _bash()
    if bash is None:
        pytest.skip("bash is not installed")
    wf = yaml.safe_load((WORKFLOWS / "release.yml").read_text(encoding="utf-8"))
    preflight = wf["jobs"]["preflight"]
    assert preflight["permissions"] == {"actions": "read"}
    step = next(s for s in preflight["steps"] if s.get("id") == "shared")
    output = tmp_path / "output"
    output.touch()
    res = subprocess.run(
        # GitHub runs a `shell: bash` step with -eo pipefail.
        [bash, "-eo", "pipefail", "-c", f"gh() {{ {reviewers}; }}\n{step['run']}"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={
            **os.environ,
            **dict.fromkeys(PRODUCTION, ""),
            **variables,
            "GITHUB_OUTPUT": output.as_posix(),
            "GITHUB_REPOSITORY": "example/schoolos",
        },
    )
    assert res.returncode == code, res.stdout + res.stderr
    assert output.read_text(encoding="utf-8").strip() == shared
    if code:
        assert "no required reviewers" in res.stdout
