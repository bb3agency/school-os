"""The image build context stays small (docs/10 §6): local-only trees never reach `docker build`.

Agent worktrees (`.claude/worktrees/*`, each a full checkout with its own `node_modules` and
`.venv`), nested virtualenvs and local data made every build send gigabytes to the daemon.

It is also complete: the web image has its own ignore file, and everything `next build` checks there
comes with what it imports (FR-QA5-004).
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
REQUIRED = {".claude", "**/.venv", "**/node_modules", "**/.next", ".data", "evals/reports"}


def _patterns() -> set[str]:
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    return {line.strip().rstrip("/") for line in lines if line.strip() and not line.startswith("#")}


def test_NFR_MNT_002_build_context_excludes_local_only_trees() -> None:
    missing = REQUIRED - _patterns()
    assert not missing, f".dockerignore must exclude {sorted(missing)}"


def test_SEC_056_no_secret_of_a_developer_reaches_an_image() -> None:
    """Found in X1-2: a pattern without ``**/`` holds for the repository root only."""
    assert {"**/.env", "**/.env.*", ".data"} <= _patterns()


# --- the web image (apps/web/Dockerfile.dockerignore) ---------------------------------------------

WEB = ROOT / "apps" / "web"
IMPORT = re.compile(
    r"""(?:\bfrom\s+|\bimport\s+|\bimport\(\s*|\brequire\(\s*)["'](\.{1,2}/[^"']+|@/[^"']+)["']"""
)
GENERATED = {"node_modules", ".next", "test-results", "playwright-report", "audit-out"}
Rules = list[tuple[re.Pattern[str], bool]]


def _web_rules() -> Rules:
    """The ignore file's lines in order as (pattern, kept); the last one that fits decides."""
    rules: Rules = []
    text = (WEB / "Dockerfile.dockerignore").read_text(encoding="utf-8")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [
            "(?:.*/)?" if part == "**" else re.escape(part).replace(r"\*", "[^/]*") + "/"
            for part in line.lstrip("!").strip("/").split("/")
        ]
        # A folder's rule holds for everything below it.
        pattern = "".join(parts).removesuffix("/") + r"(?:/.*)?"
        rules.append((re.compile(pattern), line.startswith("!")))
    return rules


def _sent(rules: Rules, name: str) -> bool:
    sent = True
    for pattern, kept in rules:
        if pattern.fullmatch(name):
            sent = kept
    return sent


def _type_checked(rules: Rules) -> list[Path]:
    """What ``next build`` type-checks in the image: tsconfig.json's ``include`` as sent."""
    found = []
    for pattern in json.loads((WEB / "tsconfig.json").read_text(encoding="utf-8"))["include"]:
        if pattern.startswith(".next"):
            continue
        for path in WEB.glob(pattern):
            if GENERATED & set(path.relative_to(WEB).parts):
                continue
            if _sent(rules, path.relative_to(ROOT).as_posix()):
                found.append(path)
    return found


def test_FR_QA5_004_every_file_the_web_image_type_checks_comes_with_what_it_imports() -> None:
    """The web image could not be built: the ignore file left out ``e2e/`` and kept
    ``playwright.config.ts``, which imports from it, and ``next build`` checks every file that
    tsconfig.json includes."""
    rules = _web_rules()
    files = _type_checked(rules)
    assert len(files) > 500, "the reader found the web sources"
    missing = []
    for path in files:
        for target in IMPORT.findall(path.read_text(encoding="utf-8")):
            if target.startswith("./.next/"):
                # next-env.d.ts (left by a local build) points at types `next build` writes itself.
                continue
            base = WEB / "src" / target[2:] if target.startswith("@/") else path.parent / target
            names = [f"{base}{end}" for end in ("", ".ts", ".tsx", ".d.ts", "/index.ts")]
            there = [Path(os.path.normpath(n)) for n in [*names, f"{base}/index.tsx"]]
            if not any(n.is_file() and _sent(rules, n.relative_to(ROOT).as_posix()) for n in there):
                missing.append(f"{path.relative_to(ROOT).as_posix()}: {target}")
    assert missing == []


def test_FR_QA5_004_the_web_context_holds_what_is_copied_and_no_tests_or_local_settings() -> None:
    rules = _web_rules()
    dockerfile = (WEB / "Dockerfile").read_text(encoding="utf-8")
    copied = {
        name
        for line in re.findall(r"(?m)^COPY (?!--from)(.+)$", dockerfile)
        for name in line.split()[:-1]
    }
    assert {"package-lock.json", "apps/web", "packages/api-client"} <= copied
    assert [c for c in copied if not (_sent(rules, c) and (ROOT / c).exists())] == []
    for name in ("e2e/support/browser.ts", "playwright.config.ts", ".env.local"):
        assert not _sent(rules, f"apps/web/{name}"), name
