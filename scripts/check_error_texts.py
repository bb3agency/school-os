"""Check that every error a person can meet has a plain text (stdlib only; FR-UX-ERR-001..003).

``api_error_codes.py`` reads the codes the API can answer with and the routes that can raise
them. This script compares them with the web:

- a *problem code* needs ``errors.api.<code>.{title,body}``, or ``<namespace>.errors.<code>`` in a
  namespace that the calling feature gives to its error alerts. A feature is a folder of
  ``apps/web/src/features``; it calls a route when the route's path is written in it;
- a *field code* needs ``errors.field.<code>``: the form shows it at its field, and the alert of a
  button shows it when no field can.

A code only a program can meet is in ``PROGRAM_ONLY`` or ``PROGRAM_ONLY_FIELDS`` with the reason.
A place whose code is worked out at run time is in ``RUN_TIME`` with the codes it can give.

    python scripts/check_error_texts.py      # exit 1 and a list when a text is missing

Exit 0 when every code has its text and no allowlist entry is left over.
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from api_error_codes import ROOT, Codes, collect

_HEADER = "the web sends this header itself; a person can't leave it out or mistype it"
_SIGN_IN = "the BFF signs the person in again (or asks for the second step) and never shows it"
_KEYS = "key management runs as a command on the server; no screen calls it"
_COMMAND = "a command of the admin shell; its output says what to do"
_LIST = "the page sizes, cursors and periods of these lists are the screen's own"

# Problem codes no screen can show, and why.
PROGRAM_ONLY: dict[str, str] = {
    "bad_cursor": _LIST,
    "bad_if_match": _HEADER,
    "bad_limit": _LIST,
    "bad_range": _LIST,
    "data_remaining": "a check inside the deletion job; the operator sees the job's state",
    "idempotency_key_required": _HEADER,
    "if_match_required": _HEADER,
    "invalid_idempotency_key": _HEADER,
    "invalid_if_match": _HEADER,
    "key_cache_window": _KEYS,
    "key_census_missing": _KEYS,
    "key_current": _KEYS,
    "key_in_use": _KEYS,
    "key_state": _KEYS,
    "key_versions_exhausted": _KEYS,
    "keys_remaining": _KEYS,
    "name_in_use": "a list of people: the row says it, in the page's own words",
    "not_available": "an action the screens offer to nobody it is refused for",
    "not_local": "local development only",
    "operator_exists": _COMMAND,
    "operator_not_found": _COMMAND,
    "operator_required": "every route behind it is an operator's; only a job could meet it",
    "purge_owner_missing": "a mistake in a release, caught by the deletion job's own tests",
    "session_ended": _SIGN_IN,
    "step_up_required": _SIGN_IN,
    "tasks_not_allowed": "an Ask tool; the answer says what it could not read",
    "telugu_texts_unreviewed": "only with SOS_TELUGU_ENABLED on, which is hidden (ADR-0036)",
    "token_expired": _SIGN_IN,
    "unauthenticated": _SIGN_IN,
    "use_console": _COMMAND,
}

# Field codes no screen can show, and why.
PROGRAM_ONLY_FIELDS: dict[str, str] = {
    "idempotency_key": _HEADER,
    "memory_ok": "f'memory_{verdict}' is raised only for a verdict that is not ok",
    "memory_unavailable": "that verdict is the 503 memory_check_unavailable instead",
}

# Codes that can come up in one feature only, though its service is reached from others (the AI
# drafts and the parents' notice use these services with their own texts).
ONE_FEATURE: dict[str, str] = {
    "certificate_format_changed": "certificates",
    "memory_check_unavailable": "ask",
    "memory_full": "ask",
    "memory_off": "ask",
    "memory_others": "ask",
    "memory_unsure": "ask",
    "message_not_revisable": "ask",
    "message_superseded": "ask",
    "notice_incomplete": "circulars",
    "notice_personal_data": "circulars",
    "notice_source_personal": "circulars",
    "reviewer_must_differ": "ask",
    "title_control_characters": "ask",
    "title_length": "ask",
    "title_personal_number": "ask",
    "verified_answer_retired": "ask",
}

_PYDANTIC = [
    "field:date_from_datetime_parsing",
    "field:date_parsing",
    "field:datetime_from_date_parsing",
    "field:datetime_parsing",
    "field:decimal_max_digits",
    "field:decimal_max_places",
    "field:decimal_parsing",
    "field:decimal_whole_digits",
    "field:enum",
    "field:greater_than",
    "field:greater_than_equal",
    "field:int_from_float",
    "field:int_parsing",
    "field:invalid",
    "field:less_than",
    "field:less_than_equal",
    "field:literal_error",
    "field:missing",
    "field:string_pattern_mismatch",
    "field:string_too_long",
    "field:string_too_short",
    "field:timezone_aware",
    "field:too_long",
    "field:too_short",
    "field:uuid_parsing",
    "field:value_error",
]
_ROWS = "a row of the file that was read: shown in its list of rows, not as an error answer"
_MACHINE = "a dedicated host's own request; no person sees the answer"

# Places whose code is worked out at run time: the codes they can give, or why no screen shows
# them as an error.
RUN_TIME: dict[str, list[str] | str] = {
    "app.ptm.service:_removable (code)": ["problem:families_invited"],
    "app.academics.scheme_service:set_class_scheme (c)": [
        "field:unknown_component",
        "field:weight_missing",
        "field:weights_not_100",
        "field:weight_out_of_bounds",
    ],
    "app.certificates.service:_clean_inputs (code)": [
        "field:date_in_future",
        "field:invalid_choice",
        "field:invalid_date",
        "field:invalid_number",
        "field:too_large",
        "field:too_long",
    ],
    "app.circulars.service:ai_draft_notice (exc.code)": ["field:no_text"],
    "app.core.errors:install_error_handlers (f\"errors.{err.get('type', 'invalid')}\")": _PYDANTIC,
    "app.documents.service:_delete (code)": [
        "problem:document_published",
        "problem:import_file_retained",
        "problem:import_in_progress",
    ],
    "app.documents.service:_verify_object (code)": [
        "problem:empty_file",
        "problem:polyglot_suspected",
        "problem:type_mismatch",
    ],
    "app.fees.financing:settle_manually (fitted.reason)": [
        "problem:account_closed",
        "problem:amount_differs",
        "problem:exceeds_due",
        "problem:not_collectable",
        "problem:partner_differs",
    ],
    "app.fees.financing_settlements:_refused (f'errors.{icode}')": [
        "field:bad_amount",
        "field:date_out_of_range",
        "field:duplicate_reference",
        "field:invalid_amount",
        "field:invalid_date",
        "field:invalid_reference",
        "field:no_student_reference",
        "field:too_long",
    ],
    "app.fees.financing_settlements:match_line (fitted.reason)": "as settle_manually",
    "app.fees.statements:_refused (f'errors.{icode}')": [
        "field:bad_amount",
        "field:bad_date",
        "field:bad_type",
        "field:date_out_of_range",
    ],
    "app.imports.service:_row_failure (code)": _ROWS,
    "app.imports.validation:_RowValidator._national_ids (f'errors.{key}_in_use')": _ROWS,
    "app.imports.validation:_RowValidator._parent_phone (problem)": _ROWS,
    "app.imports.validation:_RowValidator._value (parsed.error or 'invalid_date')": _ROWS,
    "app.imports.validation:_RowValidator._value (spec.format_code)": _ROWS,
    "app.platform.fleet:verify_heartbeat (f\"errors.{err['type']}\")": _MACHINE,
    "app.platform.whatsapp_relay:verify_pull (f\"errors.{err['type']}\")": _MACHINE,
    "app.students.definitions:validate_value (definition.format_code)": [
        "field:board_code_required",
        "field:board_codes_required",
        "field:digits11_required",
    ],
    "app.students.service:_guard_national_ids (f'errors.{key}_in_use')": [
        "field:apaar_id_in_use",
        "field:udise_pen_in_use",
    ],
    "app.tenancy.service:_validation_failed (f\"errors.{err['type']}\")": "as the request's own",
}

# Tables a feature shows its own 422 codes from, besides errors.field.
OWN_TABLES: dict[str, tuple[str, ...]] = {
    "imports": ("imports.issues", "sheets.errors"),
    "udise": ("imports.issues",),
    "documents": ("sheets.errors",),
    "insights": ("insights.problems",),
    "disclosure": ("disclosure.itemErrors",),
    "circulars": ("notices.aiDraft.errors", "notices.draftError"),
    "change-requests": ("changeRequests.fieldErrors",),
}

SHARED = {"problem": "errors.api", "field": "errors.field"}

_PATH = re.compile(
    r"""(?:\b(GET|POST|PUT|PATCH|DELETE)\(\s*)?["'`](/api/v1/[A-Za-z0-9_{}/:.$\-]+)"""
)
_NAMESPACE = re.compile(r"""amespaces?\s*[=:]\s*\{?\s*(\[[^\]]*\]|["'][A-Za-z.]+["'])""")
_QUOTED = re.compile(r"""["']([A-Za-z][\w.]*)["']""")

_KEY = re.compile(r"^\s+([a-z][a-z0-9_]+): ", re.MULTILINE)


def _messages(root: Path) -> dict[str, Any]:
    path = root / "apps" / "web" / "messages" / "en.json"
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _at(messages: dict[str, Any], key: str) -> Any:
    here: Any = messages
    for part in key.split("."):
        here = here.get(part) if isinstance(here, dict) else None
    return here


def _told(messages: dict[str, Any], table: str, code: str) -> bool:
    entry = _at(messages, f"{table}.{code}")
    if isinstance(entry, dict):
        return bool(entry.get("title")) and bool(entry.get("body"))
    return isinstance(entry, str) and table != SHARED["problem"]


def _generic(path: str) -> str:
    """``/api/v1/students/{student_id}`` and ``/api/v1/students/${id}`` are one path."""
    return re.sub(r"\$?\{[^}]*\}", "{}", path)


def aliases(root: Path, name: str) -> dict[str, str]:
    """``CODE_ALIASES`` or ``FIELD_ALIASES`` of lib/api-errors.ts: code to the code whose text it
    is shown with."""
    text = (root / "apps" / "web" / "src" / "lib" / "api-errors.ts").read_text(encoding="utf-8")
    block = re.search(rf"const {name}\b[^=]*= \{{(.*?)\n\}};", text, re.DOTALL)
    pairs = re.findall(r'^\s+"?([\w.]+)"?: "([\w.]+)",', block[1] if block else "", re.MULTILINE)
    return dict(pairs)


@dataclass
class Feature:
    calls: set[str] = field(default_factory=set)  # routes
    tables: set[str] = field(default_factory=set)  # message tables its alerts look in
    names: set[str] = field(default_factory=set)  # codes it says in its own way


def features(root: Path) -> dict[str, Feature]:
    base = root / "apps" / "web" / "src" / "features"
    out: dict[str, Feature] = defaultdict(Feature)
    for path in sorted([*base.rglob("*.ts"), *base.rglob("*.tsx")]):
        if ".test." in path.name:
            continue
        text = path.read_text(encoding="utf-8")
        name = path.relative_to(base).parts[0]
        use = out[name]
        use.tables.update(OWN_TABLES.get(name, ()))
        use.names |= set(_QUOTED.findall(text)) | set(_KEY.findall(text))
        use.calls |= {f"{method} {_generic(p)}".strip() for method, p in _PATH.findall(text)}
        for given in _NAMESPACE.findall(text):
            for table in _QUOTED.findall(given):
                use.tables.add(table if table.endswith(".errors") else f"{table}.errors")
    return out


def missing(root: Path = ROOT, codes: Codes | None = None) -> list[str]:
    """One line per missing text, unread place or left-over allowlist entry."""
    codes = codes or collect(root)
    messages = _messages(root)
    out: list[str] = []
    problem = {c: set(r) for c, r in codes.problem.items()}
    fields = {c: set(r) for c, r in codes.fields.items()}
    for place in sorted(codes.dynamic):
        if place not in RUN_TIME:
            out.append(f"run time: {place}: add its codes to RUN_TIME")
    for place, given in RUN_TIME.items():
        if place not in codes.dynamic:
            out.append(f"left over: RUN_TIME {place}")
        for entry in given if isinstance(given, list) else []:
            kind, _, code = entry.partition(":")
            (problem if kind == "problem" else fields).setdefault(code, set())

    users = features(root)
    same = {"problem": aliases(root, "CODE_ALIASES"), "field": aliases(root, "FIELD_ALIASES")}
    for kind, found, allowed in (
        ("problem", problem, PROGRAM_ONLY),
        ("field", fields, PROGRAM_ONLY_FIELDS),
    ):
        for code, routes in sorted(found.items()):
            shown_as = same[kind].get(code, code)
            if code in allowed or _told(messages, SHARED[kind], shown_as):
                continue
            known = set() if code in ONE_FEATURE else routes
            called = {_generic(r) for r in known}
            called |= {r.partition(" ")[2] for r in called}  # a path written without its method
            short = code.rpartition(".")[2]
            callers = {name for name, use in users.items() if called & use.calls}
            silent = {
                name
                for name in (callers if known else users)
                if short not in users[name].names
                and not any(_told(messages, t, short) for t in users[name].tables)
            }
            # Without a route, one feature that says it is enough: the one it belongs to.
            if silent if known else silent == set(users):
                who = ", ".join(sorted(silent)) if known else "any feature"
                out.append(f"{kind}: {code}: no text in {who} ({min(routes, default='no route')})")
    out += [f"left over: ONE_FEATURE {c}" for c in ONE_FEATURE if c not in {**problem, **fields}]
    out += [f"left over: PROGRAM_ONLY {c}" for c in PROGRAM_ONLY if c not in problem]
    out += [f"left over: PROGRAM_ONLY_FIELDS {c}" for c in PROGRAM_ONLY_FIELDS if c not in fields]
    return out


def main() -> int:
    lines = missing()
    if not lines:
        sys.stdout.write("Every API error code has its text.\n")
        return 0
    sys.stdout.write("\n".join(lines))
    sys.stdout.write(
        f"\n{len(lines)} to fix. Say what happened and what to do, in one or two short sentences, "
        "in messages/en.json and te.json (docs/17, FR-UX-ERR-001).\n"
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
