"""Review records of the parent-facing Telugu texts (FP-10; FR-LANG-007..FR-LANG-012).

Owner decision D23 (2026-10-14): a fluent Telugu reviewer signs the parent-facing Telugu texts off
before any Telugu school goes live. ``app/core/parent_texts.yaml`` lists every such text (WhatsApp
templates and replies, the join slip, parent pages, readiness slips, consent and APAAR forms) with
its review record:

- ``files``: where the Telugu text lives (repo-relative path, and a dotted ``select`` path into a
  YAML/JSON document, ``"."`` for the whole document; without ``select`` the file's lines that
  contain Telugu letters are the text);
- ``reviewed``, ``reviewer`` (a role or label from ``reviewers``, never a person's name),
  ``reviewed_hash`` (the SHA-256 of the exact text the reviewer read) and ``reviewed_on``.

A text counts as reviewed only when it is marked reviewed **and** its current content hash equals
``reviewed_hash``: an edit after the review makes it unreviewed again (``changed``). The current
hashes are kept in ``parent_text_hashes.json`` next to this module, because the API image does not
carry the web catalogues; ``tests/core/test_telugu_review.py`` fails when that manifest is stale
(``python -m app.core.telugu_review --write-hashes`` refreshes it).

Go-live guard (FR-LANG-010, FR-LANG-011): while ``SOS_TELUGU_ENABLED`` is on, a school's or a
guardian's parent language cannot be set to Telugu while any parent-facing Telugu text is
unreviewed (409 ``telugu_texts_unreviewed``, raised by ``app.core.telugu_guard`` so this module
stays free of web and database imports), and a WhatsApp message whose Telugu text is
unreviewed goes out in English (``language_fallback``). While the switch is off nothing here
changes behaviour.

Checklist report: ``python -m app.core.telugu_review --report`` (``make telugu-review``).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any, Final, Literal

import yaml

from app.core.languages import telugu_enabled

REGISTRY: Final = "parent_texts.yaml"
MANIFEST: Final = "parent_text_hashes.json"
REPO_ROOT: Final = Path(__file__).resolve().parents[4]

Status = Literal["reviewed", "unreviewed", "changed"]

_HASH = re.compile(r"^[0-9a-f]{64}$")
_TELUGU = re.compile("[ఀ-౿]")


@dataclass(frozen=True, slots=True)
class TextFile:
    path: str
    select: str | None


@dataclass(frozen=True, slots=True)
class ReviewRecord:
    """One parent-facing Telugu text and its review record (FR-LANG-007)."""

    key: str
    files: tuple[TextFile, ...]
    reviewed: bool
    reviewer: str | None
    reviewed_hash: str | None
    reviewed_on: dt.date | None


@dataclass(frozen=True, slots=True)
class ReviewItem:
    """A review record with the text's current hash and what that means (FR-LANG-008)."""

    record: ReviewRecord
    current_hash: str | None
    status: Status

    @property
    def key(self) -> str:
        return self.record.key


@dataclass(frozen=True, slots=True)
class Registry:
    reviewers: tuple[str, ...]
    records: dict[str, ReviewRecord]


def _fail(message: str) -> ValueError:
    return ValueError(f"{REGISTRY}: {message}")


def _files(key: str, raw: object) -> tuple[TextFile, ...]:
    if not isinstance(raw, list) or not raw:
        raise _fail(f"{key!r} needs a non-empty 'files' list")
    out: list[TextFile] = []
    for entry in raw:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise _fail(f"{key!r}: each file needs a 'path'")
        select = entry.get("select")
        if select is not None and not isinstance(select, str):
            raise _fail(f"{key!r}: 'select' must be a dotted path")
        out.append(TextFile(entry["path"], select))
    return tuple(out)


def parse_registry(raw: object) -> Registry:
    """Validate ``parent_texts.yaml`` (a reviewed entry needs a known reviewer label, the
    reviewed hash and the date)."""
    if not isinstance(raw, dict):
        raise _fail("must be a mapping")
    reviewers = raw.get("reviewers")
    if not isinstance(reviewers, list) or not all(isinstance(r, str) for r in reviewers):
        raise _fail("needs a 'reviewers' list of role labels")
    sources = raw.get("sources")
    if not isinstance(sources, dict) or not sources:
        raise _fail("needs a non-empty 'sources' mapping")
    records: dict[str, ReviewRecord] = {}
    for key, spec in sources.items():
        if not isinstance(key, str) or not isinstance(spec, dict):
            raise _fail(f"{key!r} must be a mapping")
        reviewed = spec.get("reviewed")
        if not isinstance(reviewed, bool):
            raise _fail(f"{key!r} needs reviewed: true|false")
        reviewer = spec.get("reviewer")
        reviewed_hash = spec.get("reviewed_hash")
        reviewed_on = spec.get("reviewed_on")
        if reviewer is not None and reviewer not in reviewers:
            raise _fail(f"{key!r}: reviewer must be one of the 'reviewers' labels")
        if reviewed_hash is not None and (
            not isinstance(reviewed_hash, str) or not _HASH.match(reviewed_hash)
        ):
            raise _fail(f"{key!r}: reviewed_hash must be a SHA-256 hex digest")
        if reviewed_on is not None and not isinstance(reviewed_on, dt.date):
            raise _fail(f"{key!r}: reviewed_on must be a date (YYYY-MM-DD)")
        if reviewed and (reviewer is None or reviewed_hash is None or reviewed_on is None):
            raise _fail(f"{key!r}: reviewed: true needs reviewer, reviewed_hash and reviewed_on")
        records[key] = ReviewRecord(
            key=key,
            files=_files(key, spec.get("files")),
            reviewed=reviewed,
            reviewer=reviewer,
            reviewed_hash=reviewed_hash,
            reviewed_on=reviewed_on,
        )
    return Registry(tuple(reviewers), records)


@lru_cache(maxsize=1)
def registry() -> Registry:
    text = resources.files("app.core").joinpath(REGISTRY).read_text("utf-8")
    return parse_registry(yaml.safe_load(text))


@lru_cache(maxsize=1)
def manifest() -> dict[str, str]:
    """The current content hash per key, as last written by ``--write-hashes``."""
    raw = json.loads(resources.files("app.core").joinpath(MANIFEST).read_text("utf-8"))
    hashes = raw.get("hashes") if isinstance(raw, dict) else None
    if not isinstance(hashes, dict):
        raise ValueError(f"{MANIFEST} needs a 'hashes' mapping")
    return {str(k): str(v) for k, v in hashes.items()}


# --- hashing ----------------------------------------------------------------------------------


def _drop_flags(node: Any) -> Any:
    """The text without its ``reviewed`` flags (flipping a flag is not a text change)."""
    if isinstance(node, dict):
        return {k: _drop_flags(v) for k, v in node.items() if k != "reviewed"}
    if isinstance(node, list):
        return [_drop_flags(v) for v in node]
    if isinstance(node, dt.date):
        return node.isoformat()
    return node


def _select(document: Any, path: str, where: str) -> Any:
    if path == ".":
        return document
    node = document
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise ValueError(f"{where}: {path!r} not found")
        node = node[part]
    return node


def file_text(root: Path, spec: TextFile) -> str:
    """The canonical text of one file part: the selected node as sorted JSON, or the file's
    lines that contain Telugu letters (stripped). NFC-normalised."""
    content = (root / spec.path).read_text("utf-8")
    if spec.select is None:
        lines = [line.strip() for line in content.splitlines() if _TELUGU.search(line)]
        text = "\n".join(lines)
    else:
        document = json.loads(content) if spec.path.endswith(".json") else yaml.safe_load(content)
        node = _drop_flags(_select(document, spec.select, spec.path))
        text = json.dumps(node, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return unicodedata.normalize("NFC", text)


def content_hash(root: Path, files: Sequence[TextFile]) -> str:
    digest = hashlib.sha256()
    for spec in files:
        digest.update(f"{spec.path}#{spec.select or ''}\n".encode())
        digest.update(file_text(root, spec).encode("utf-8"))
        digest.update(b"\n\x00\n")
    return digest.hexdigest()


def live_hashes(root: Path = REPO_ROOT) -> dict[str, str]:
    """Hashes computed from the repository files (needs a full checkout)."""
    return {key: content_hash(root, rec.files) for key, rec in registry().records.items()}


# --- review state -----------------------------------------------------------------------------


def _status(record: ReviewRecord, current: str | None) -> Status:
    if not record.reviewed:
        return "unreviewed"
    if current is None or current != record.reviewed_hash:
        return "changed"
    return "reviewed"


def review_items(hashes: Mapping[str, str] | None = None) -> list[ReviewItem]:
    """Every registered text with its status, sorted by key (FR-LANG-008)."""
    current = manifest() if hashes is None else hashes
    return [
        ReviewItem(rec, current.get(key), _status(rec, current.get(key)))
        for key, rec in sorted(registry().records.items())
    ]


def unreviewed_keys(keys: Iterable[str] | None = None) -> list[str]:
    """Keys (all, or those of ``keys`` that are registered) not counting as reviewed now:
    never reviewed, or changed since the review (FR-LANG-008)."""
    wanted = None if keys is None else set(keys)
    return [
        item.key
        for item in review_items()
        if item.status != "reviewed" and (wanted is None or item.key in wanted)
    ]


def telugu_blocked(keys: Iterable[str] | None = None) -> bool:
    """True when Telugu is switched on and any of ``keys`` (all texts when ``None``) is not
    reviewed: such a Telugu text must not reach a parent (FR-LANG-011). Always ``False`` while
    ``SOS_TELUGU_ENABLED`` is off (behaviour unchanged, ADR-0036)."""
    return telugu_enabled() and bool(unreviewed_keys(keys))


# --- command line -----------------------------------------------------------------------------


def _report(items: Sequence[ReviewItem], live: Mapping[str, str] | None) -> str:
    lines = ["Parent-facing Telugu texts: review checklist (FP-10; D23)", ""]
    for item in items:
        rec = item.record
        mark = "[x]" if item.status == "reviewed" else "[ ]"
        detail = {
            "reviewed": f"reviewed by {rec.reviewer} on {rec.reviewed_on}",
            "unreviewed": "not reviewed",
            "changed": f"CHANGED since the review by {rec.reviewer} on {rec.reviewed_on}",
        }[item.status]
        current = item.current_hash or "?"
        lines.append(f"{mark} {item.key}: {detail}")
        lines.append(f"      text hash {current}")
        for spec in rec.files:
            lines.append(f"      {spec.path}" + (f" ({spec.select})" if spec.select else ""))
    todo = [i for i in items if i.status != "reviewed"]
    lines += ["", f"{len(items) - len(todo)} of {len(items)} reviewed; {len(todo)} to review."]
    if live is None:
        lines.append("Hashes from the manifest (repository files not available here).")
    elif dict(live) != manifest():
        lines.append(f"WARNING: {MANIFEST} is stale; run --write-hashes.")
    lines += [
        "",
        "To sign a text off: the reviewer reads the files above; copy its text hash into",
        "reviewed_hash, set reviewed: true, reviewer (a role label) and reviewed_on in",
        f"apps/api/app/core/{REGISTRY} (and the te 'reviewed' flag in the messaging catalogue).",
    ]
    return "\n".join(lines)


def _write_manifest(hashes: Mapping[str, str]) -> Path:
    path = Path(__file__).with_name(MANIFEST)
    body = {
        "_comment": "Generated by python -m app.core.telugu_review --write-hashes; do not edit.",
        "hashes": dict(sorted(hashes.items())),
    }
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", "utf-8", newline="\n")
    return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.core.telugu_review", description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--report", action="store_true", help="print the review checklist")
    group.add_argument("--write-hashes", action="store_true", help=f"refresh {MANIFEST}")
    group.add_argument("--check", action="store_true", help=f"exit 1 when {MANIFEST} is stale")
    parser.add_argument(
        "--strict", action="store_true", help="with --report: exit 1 while any text is unreviewed"
    )
    args = parser.parse_args(argv)
    live: dict[str, str] | None
    try:
        live = live_hashes()
    except FileNotFoundError:
        live = None
    if args.write_hashes or args.check:
        if live is None:
            sys.stderr.write("Repository files not found; run from a full checkout.\n")
            return 2
        if args.write_hashes:
            sys.stdout.write(f"Wrote {_write_manifest(live)}\n")
            return 0
        stale = live != manifest()
        sys.stdout.write(f"{MANIFEST} is {'stale' if stale else 'fresh'}.\n")
        return 1 if stale else 0
    items = review_items(live)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.stdout.write(_report(items, live) + "\n")
    return 1 if args.strict and any(i.status != "reviewed" for i in items) else 0


__all__ = [
    "Registry",
    "ReviewItem",
    "ReviewRecord",
    "TextFile",
    "content_hash",
    "file_text",
    "live_hashes",
    "manifest",
    "parse_registry",
    "registry",
    "review_items",
    "telugu_blocked",
    "unreviewed_keys",
]


if __name__ == "__main__":
    raise SystemExit(main())
