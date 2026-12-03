"""The infrastructure gives the code what it needs (wave P1; FR-INF-002..009; docs/10).

Terraform is not installed on developer machines and no AWS account exists yet, so these tests read
the Terraform, compose, shell and workflow files. Each one keeps a mistake fixed that worked in
every local test and would have failed in staging or production.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from tests.deploy.test_env_contract import COMPOSE, SHARED, _brace_body, compose_doc, shared_hcl
from tests.deploy.test_upgrade_role_sync import LIB, REPO, _bash

MODULES = REPO / "infra" / "terraform" / "modules"
APP = REPO / "apps" / "api" / "app"
HOST = MODULES / "dedicated_host" / "main.tf"


# --- IAM: what the code calls against what its role may do (FR-INF-002, FR-INF-003) --------------


def role_actions(tf: Path, document: str) -> set[str]:
    """Every allowed action of an ``aws_iam_policy_document``, its source documents included."""
    text = tf.read_text(encoding="utf-8")
    start = text.index(f'data "aws_iam_policy_document" "{document}"')
    body = _brace_body(text, start)
    actions = {
        a
        for block in re.findall(r"\bactions\s*=\s*\[(.*?)\]", body, re.DOTALL)
        for a in re.findall(r'"([a-z0-9-]+:[A-Za-z*]+)"', block)
    }
    for source in re.findall(r"aws_iam_policy_document\.(\w+)\.json", body):
        actions |= role_actions(tf, source)
    return actions


def allowed(action: str, actions: set[str]) -> bool:
    return any(re.fullmatch(a.replace("*", ".*"), action) for a in actions)


# boto3 client method -> the actions it needs, as this code calls it.
CALLS: dict[str, set[str]] = {
    "head_object": {"s3:GetObject"},
    "get_object": {"s3:GetObject"},
    "copy_object": {"s3:GetObject", "s3:GetObjectTagging", "s3:PutObject"},
    "put_object": {"s3:PutObject"},
    "create_multipart_upload": {"s3:PutObject"},
    "upload_part": {"s3:PutObject"},
    "complete_multipart_upload": {"s3:PutObject"},
    "abort_multipart_upload": {"s3:AbortMultipartUpload"},
    "put_object_tagging": {"s3:PutObjectTagging", "s3:PutObjectVersionTagging"},
    "delete_object": {"s3:DeleteObject"},
    "delete_objects": {"s3:DeleteObject"},
    "list_objects_v2": {"s3:ListBucket"},
    "list_object_versions": {"s3:ListBucketVersions"},
    "generate_presigned_url": {"s3:GetObject"},
    "generate_presigned_post": {"s3:PutObject"},
    "encrypt": {"kms:Encrypt"},
    "decrypt": {"kms:Decrypt"},
    "sign": {"kms:Sign"},
    "get_public_key": {"kms:GetPublicKey"},
    "send_email": {"ses:SendEmail"},
}
AWS_FILES = (
    APP / "audit" / "archive.py",
    APP / "audit" / "signing.py",
    APP / "audit" / "tasks.py",
    APP / "core" / "crypto.py",
    APP / "documents" / "storage.py",
    APP / "knowledge" / "gateway" / "gemini_auth.py",  # credentials only, no AWS call
    APP / "notifications" / "email.py",
    APP / "platform" / "invoice_storage.py",
)
CALL = re.compile(r"\b(?:s3|client|_client|_presign)\.([a-z][a-z0-9_]+)\(")
NOT_AWS_METHODS = {"get_paginator", "request"}  # request: httpx (Google), gemini_auth.py


def test_FR_INF_002_every_module_that_uses_boto3_is_checked_here() -> None:
    users = {
        p for p in APP.rglob("*.py") if re.search(r"^import boto3", p.read_text("utf-8"), re.M)
    }
    assert users <= set(AWS_FILES), "a new boto3 user: add its calls to the role policies and here"


def _calls(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    calls = set(CALL.findall(text)) | set(re.findall(r'get_paginator\("([a-z0-9_]+)"\)', text))
    return calls - NOT_AWS_METHODS


@pytest.mark.parametrize("path", AWS_FILES, ids=lambda p: p.name)
def test_FR_INF_002_the_worker_role_allows_every_aws_call(path: Path) -> None:
    """The worker runs every job, so its role needs every action, on both tiers (email is the shared
    tier's; worker-pdf alone writes and deletes the control plane's invoice files)."""
    calls = _calls(path)
    unknown = calls - set(CALLS)
    assert not unknown, f"{path.name}: add these boto3 calls and their IAM actions: {unknown}"
    needed = set().union(*(CALLS[c] for c in calls)) if calls else set()
    shared_role = "worker_pdf" if path.name == "invoice_storage.py" else "worker"
    shared = role_actions(SHARED / "main.tf", shared_role)
    assert {a for a in needed if not allowed(a, shared)} == set(), "shared tier"
    if path.name != "email.py":
        dedicated = role_actions(HOST, "worker")
        assert {a for a in needed if not allowed(a, dedicated)} == set(), "dedicated tier"


def test_FR_INF_002_locked_archives_may_be_written_on_both_tiers() -> None:
    """The archive's PutObject sends a retain-until date, which S3 refuses without
    ``s3:PutObjectRetention``; the days follow the bucket's Object Lock setting."""
    assert "ObjectLockRetainUntilDate" in (APP / "audit" / "archive.py").read_text("utf-8")
    for tf, role in ((SHARED / "main.tf", "worker"), (HOST, "worker")):
        assert "s3:PutObjectRetention" in role_actions(tf, role)
        # Nobody may shorten or skip a retention, and the api never touches the archive.
        assert "s3:BypassGovernanceRetention" not in tf.read_text("utf-8")
        assert "s3:PutObjectRetention" not in role_actions(tf, "api")
    days = shared_hcl().container_env("worker")["SOS_AUDIT_ARCHIVE_RETENTION_DAYS"]
    assert "audit_object_lock_days" in days
    assert "var.audit_object_lock_years * 365 + 1" in HOST.read_text(encoding="utf-8")


def test_FR_INF_003_the_api_role_only_reads_invoice_files() -> None:
    """Only worker-pdf writes invoices and certificates of deletion; the internet-facing api signs
    downloads. Found in P1: the api role could replace or delete them."""
    api = role_actions(SHARED / "main.tf", "api")
    assert not {"s3:DeleteObject", "s3:PutObjectTagging"} & api
    body = _brace_body(
        (SHARED / "main.tf").read_text("utf-8"),
        (SHARED / "main.tf").read_text("utf-8").index('"aws_iam_policy_document" "api"'),
    )
    for block in body.split("statement")[1:]:
        if "platform/invoices" in block:
            assert "s3:PutObject" not in block


# --- containers (FR-INF-007) ----------------------------------------------------------------------


def final_stages(dockerfile: Path) -> dict[str, str]:
    """The stages a release builds (``--target`` in the workflows, or the last one)."""
    parts = re.split(r"(?m)^FROM ", dockerfile.read_text(encoding="utf-8"))[1:]
    stages = {p.splitlines()[0].split(" AS ")[-1].strip(): p for p in parts}
    return {n: b for n, b in stages.items() if n in ("api", "worker", "runtime")}


@pytest.mark.parametrize("name", ["api", "web"])
def test_FR_INF_007_images_keep_tmp_writable_on_fargate(name: str) -> None:
    """Fargate mounts an empty volume at each writable path. It belongs to root (0755) unless the
    image declares the path as a VOLUME; then it keeps the image's mode, so UID 10001 can write."""
    stages = final_stages(REPO / "apps" / name / "Dockerfile")
    assert set(stages) == ({"api", "worker"} if name == "api" else {"runtime"})
    for stage, body in stages.items():
        lines = [ln.strip() for ln in body.splitlines()]
        assert 'VOLUME ["/tmp"]' in lines, stage
        last_run = max((i for i, ln in enumerate(lines) if ln.startswith("RUN")), default=-1)
        assert lines.index('VOLUME ["/tmp"]') > last_run, f"{stage}: after the last RUN"


def test_FR_INF_007_only_the_worker_uses_the_worker_images_health_check() -> None:
    """``apps/api/Dockerfile`` asks a Celery worker to answer. Beat runs the same image and is no
    worker: it would be unhealthy for ever and fail every bootstrap and upgrade."""
    for compose in (COMPOSE, REPO / "docker-compose.yml"):
        services = yaml.safe_load(compose.read_text(encoding="utf-8"))["services"]
        assert services["beat"]["healthcheck"] == {"disable": True}, compose.name
        assert "inspect ping" in " ".join(services["worker"]["healthcheck"]["test"])


def test_FR_INF_007_exactly_one_beat_runs_in_each_tier() -> None:
    beat = shared_hcl().block("module", "beat")
    assert beat["desired_count"] == "1"
    assert beat["single_instance"] == "true"  # a deployment stops the old one first
    service = (MODULES / "ecs_service" / "main.tf").read_text(encoding="utf-8")
    assert "deployment_maximum_percent         = var.single_instance ? 100 : 200" in service
    commands: list[str] = [
        " ".join(s["command"]) if s.get("command", [""])[0] == "celery" else ""
        for s in compose_doc()["services"].values()
    ]
    assert sum(" beat " in c for c in commands) == 1
    assert not any(" worker " in c and re.search(r"(^| )(-B|--beat)( |$)", c) for c in commands)


def _wait_healthy(tmp_path: Path, lines: str) -> subprocess.CompletedProcess[str]:
    bash = _bash()
    if bash is None:
        pytest.skip("bash is not installed")
    (tmp_path / "ps.txt").write_text(lines, encoding="utf-8", newline="\n")
    script = tmp_path / "run.sh"
    script.write_text(
        'set -euo pipefail\n. "$1"\n'
        # What `docker compose ps --format` prints: the Go template with each service's fields.
        "sos_compose() { local s h t; while IFS=, read -r s h t; do\n"
        '  printf \'%s\\n\' "$3" | sed -e "s/{{.Service}}/$s/" -e "s/{{.Health}}/$h/" '
        '-e "s/{{.State}}/$t/"\n'
        'done <"$PS_FILE"; }\n'
        "sleep() { SECONDS=$((SECONDS + 100)); }\n"
        "wait_healthy 150\n",
        encoding="utf-8",
        newline="\n",
    )
    return subprocess.run(
        [bash, script.as_posix(), LIB.as_posix()],
        env={"PS_FILE": (tmp_path / "ps.txt").as_posix(), "SOS_SCRIPT": "test"},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("lines", "ok"),
    [
        ("db,healthy,running\nbeat,,running\nworker,healthy,running\n", True),
        ("db,healthy,running\nbeat,,restarting\n", False),
        ("db,healthy,running\nworker,starting,running\n", False),
        ("db,healthy,running\nworker,unhealthy,running\n", False),
    ],
)
def test_FR_INF_007_wait_healthy_accepts_a_service_without_a_health_check(
    tmp_path: Path, lines: str, ok: bool
) -> None:
    done = _wait_healthy(tmp_path, lines)
    assert (done.returncode == 0) is ok, done.stderr


def test_FR_INF_007_the_dedicated_scanner_is_the_local_one_and_starts_when_selected() -> None:
    """FR-DOC-002: the dev scanner is refused in prod, so a host needs clamd before its first
    upload. It is the image local development uses, off until host.env selects it."""
    dedicated = compose_doc()["services"]["clamav"]
    local: dict[str, Any] = yaml.safe_load((REPO / "docker-compose.yml").read_text("utf-8"))
    assert dedicated["image"] == local["services"]["clamav"]["image"]
    assert dedicated["profiles"] == ["av"]
    assert "ports" not in dedicated
    assert set(dedicated["networks"]) <= set(compose_doc()["services"]["worker"]["networks"])
    lib = LIB.read_text(encoding="utf-8")
    assert re.search(r'SOS_AV_SCANNER:-\} == "clamav" \]\]; then\s+files\+=\(--profile av\)', lib)


# --- hosts and the edge (FR-INF-005) --------------------------------------------------------------


def test_FR_INF_005_parent_and_verify_hosts_reach_the_load_balancer_web_and_app() -> None:
    hcl = shared_hcl()
    names = hcl.block("module", "alb")["domain_names"]
    for variable in ("app_domain", "admin_domain", "public_domain", "verify_domain"):
        assert f"var.{variable}" in names
    assert hcl.var_defaults["public_domain"] == hcl.var_defaults["verify_domain"] == "null"
    assert "local.web_public_env" in hcl.block("module", "web")["environment"]
    web = hcl.container_env("web")
    assert (web["PUBLIC_BASE_URL"], web["VERIFY_BASE_URL"]) == (
        '"https://${var.public_domain}"',
        '"https://${var.verify_domain}"',
    )
    for module in ("api", "worker", "worker_pdf"):
        env = hcl.container_env(module)
        assert env["SOS_PUBLIC_BASE_URL"] == web["PUBLIC_BASE_URL"], module
        assert env["SOS_VERIFY_BASE_URL"] == web["VERIFY_BASE_URL"], module
    assert hcl.container_env("api")["SOS_WEBHOOK_BASE_URL"] == '"https://${var.app_domain}"'


def test_FR_INF_005_health_check_paths_are_real_routes() -> None:
    alb = (MODULES / "alb_waf" / "variables.tf").read_text(encoding="utf-8")
    paths = re.findall(r'"(?:web|api)_health_check_path".*?default\s*=\s*"([^"]+)"', alb, re.DOTALL)
    assert paths == ["/healthz", "/healthz"]
    assert (REPO / "apps/web/src/app/healthz/route.ts").is_file()
    assert any('("/healthz"' in p.read_text(encoding="utf-8") for p in (APP / "core").glob("*.py"))


def test_FR_INF_005_the_edge_sends_only_machine_routes_to_the_api() -> None:
    """Every provider webhook of ``public_routes.yaml`` is under the one webhook listener rule."""
    routes = yaml.safe_load((APP / "public" / "public_routes.yaml").read_text("utf-8"))["routes"]
    # The web server calls the pages and the sign-in routes; only these come straight in.
    bff = {"public_handle", "sign_in_surface"}
    hooks = [r.split(" ", 1) for r, spec in routes.items() if spec["guard"] not in bff]
    assert hooks
    for method, path in hooks:
        assert path.startswith("/api/v1/webhooks/")
        assert method in ("GET", "POST")


# --- the edge of our own sign-in (FR-ACC-054) -----------------------------------------------------


def _named_block(text: str, start: str) -> str:
    assert text.count(start) == 1, start
    return text[text.index(start) :]


def test_FR_ACC_054_waf_caps_sign_in_posts_per_address() -> None:
    waf = (MODULES / "alb_waf" / "main.tf").read_text(encoding="utf-8")
    rule = _named_block(waf, 'name     = "rate-limit-sign-in"').split("  rule {", 1)[0]
    assert "limit                 = var.waf_sign_in_rate_limit_per_5min" in rule
    assert re.search(r'aggregate_key_type\s+= "IP"', rule)
    assert "search_string         = var.waf_auth_path_prefix" in rule
    assert 'search_string         = "POST"' in rule
    assert "response_code            = 429" in rule
    assert '"Retry-After"' in rule
    variables = (MODULES / "alb_waf" / "variables.tf").read_text(encoding="utf-8")
    limits = {
        name: int(re.findall(r"default\s+= (\d+)", _named_block(variables, f'"{name}"'))[0])
        for name in ("waf_sign_in_rate_limit_per_5min", "waf_auth_rate_limit_per_5min")
    }
    assert 10 <= limits["waf_sign_in_rate_limit_per_5min"] < limits["waf_auth_rate_limit_per_5min"]
    prefix = re.findall(r'default\s+= "([^"]+)"', _named_block(variables, '"waf_auth_path_prefix"'))
    assert prefix[0] == "/bff/auth/"
    # A rule's own priority stands 4 blanks in; those further in order the steps on a path.
    fixed = re.findall(r"(?m)^ {4}priority = (\d+)$", waf.split("path_rate_rules", 1)[1])
    assert len(fixed) >= 4
    assert len(fixed) == len(set(fixed)), "two WAF rules share a priority"


def test_FR_ACC_054_the_waf_never_matches_a_password_against_its_body_rules() -> None:
    """A match of the SQL or markup rules refuses the person without help and writes the matched
    piece of the body into the WAF log (invariant 5)."""
    waf = (MODULES / "alb_waf" / "main.tf").read_text(encoding="utf-8")
    groups = _named_block(waf, "for_each = local.managed_rule_groups")
    conditions = re.findall(r"for_each = (\S+) && contains\(local.webhook_body_rule_groups", groups)
    assert conditions == ["!var.expose_webhooks", "var.expose_webhooks"], "one of the two always"
    alone, with_webhooks = groups.split('dynamic "scope_down_statement"')[1:3]
    assert "search_string         = var.waf_auth_path_prefix" in alone
    assert "for_each = [var.waf_auth_path_prefix, var.waf_webhook_path_prefix]" in with_webhooks


def test_FR_ACC_054_the_waf_reads_a_path_as_the_web_app_does() -> None:
    """Found in X1-2: Node answers ``/x/../bff/auth/sign-in`` as a sign-in, which the limit for
    sign-in posts did not see, and ``/bff/auth/../api/v1/...`` as an API call, which then skipped
    the rule groups. Every path is decoded and tidied before it is compared."""
    waf = (MODULES / "alb_waf" / "main.tf").read_text(encoding="utf-8")
    steps = [
        re.findall(r'priority = (\d)\s+type\s+= "(\w+)"', after.split("byte_match_statement", 1)[0])
        for after in waf.split("uri_path {}")[1:]
    ]
    assert len(steps) == 6
    for step in steps:
        assert step[:3] == [("0", "URL_DECODE"), ("1", "NORMALIZE_PATH"), ("2", "LOWERCASE")]


# --- fleet upgrades (FR-INF-006) ------------------------------------------------------------------


def test_FR_INF_006_the_fleet_workflow_has_a_role_that_trusts_it_and_may_run_commands() -> None:
    """Found in P1: deploy-dedicated.yml used the release role, which trusts only release.yml and
    has no SSM action, so no dedicated host could have been upgraded."""
    workflow = (REPO / ".github/workflows/deploy-dedicated.yml").read_text(encoding="utf-8")
    assert "role-to-assume: ${{ vars.PRODUCTION_FLEET_AWS_ROLE_ARN }}" in workflow
    assert not re.search(r"\bPRODUCTION_AWS_ROLE_ARN\b", workflow)
    ci = MODULES / "ci_oidc" / "main.tf"
    used = {
        "ssm:" + "".join(w.title() for w in command.split("-"))
        for command in re.findall(r"aws ssm ([a-z-]+)", workflow)
    }
    assert used == {"ssm:SendCommand", "ssm:ListCommands", "ssm:ListCommandInvocations"}
    assert role_actions(ci, "fleet") == used
    assert not any(a.startswith("ssm:") for a in role_actions(ci, "deploy"))
    body = _brace_body(ci.read_text("utf-8"), ci.read_text("utf-8").index('document" "fleet"'))
    assert 'variable = "ssm:resourceTag/schoolos:tier"' in body
    fleet = shared_hcl().block("module", "ci")["fleet_workflows"]
    assert '"deploy-dedicated.yml@refs/tags/20*"' in fleet
    assert "fleet_role_arn" in (SHARED / "outputs.tf").read_text(encoding="utf-8")
    assert '"schoolos:tier"' in HOST.read_text(encoding="utf-8")


# --- alarms (FR-INF-008) --------------------------------------------------------------------------


def test_FR_INF_008_every_runbook_an_alarm_names_exists() -> None:
    runbooks = set(
        re.findall(
            r"(?m)^\| (R\d+) \|",
            (REPO / "docs/11-observability-and-operations.md").read_text("utf-8"),
        )
    )
    named: set[str] = set()
    for tf in (MODULES / "observability" / "main.tf", HOST, *MODULES.glob("security_*/main.tf")):
        for line in tf.read_text(encoding="utf-8").splitlines():
            if "description" in line:
                named |= set(re.findall(r"\b(R\d+)\b", line))
                for doc in re.findall(r"docs/(\d\d)\b", line):
                    assert list((REPO / "docs").glob(f"{doc}-*.md")), line
    assert named
    assert named <= runbooks
