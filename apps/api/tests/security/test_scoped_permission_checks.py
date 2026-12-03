"""``ctx.has(permission)`` is never the only check for a permission a system role can hold for some
classes only (FR-IAM-038, SEC-015; invariants 2 and 3).

``has`` says the caller holds it AT ALL. When another role of the same person shows them the whole
school, a bare ``has`` gives them, for every class, what they hold for their own. This test reads
the code: every function that calls ``has`` with such a permission (or with one it cannot read off
the code) is on the list below with what limits it. A new one fails until somebody has decided how
it is limited: ``ctx.has_school_wide(...)``, ``ctx.scope_for(...)``, ``app.authz.scope``,
``students.ensure_in_scope`` / ``reached_students`` / ``list_students_in_scope(permissions=...)``,
or ``documents.sensitive_scope_reaches`` for restricted files.
"""

from __future__ import annotations

import ast
import functools
from pathlib import Path

import app
from app.authz.catalog import system_roles

ROOT = Path(app.__file__).parent
SCOPED = {
    key
    for role in system_roles().values()
    for key in role.permission_keys
    if (grant := role.grant(key)) is not None and grant.scoped
}
SCOPED.discard("kb.ask")  # asking is the caller's own; every source is checked by its own rule
DYNAMIC = "?"
"""The permission is not a constant of the module (a parameter, a loop variable, a tool's spec)."""

# What limits each use, and where it is used.
DECIDED: dict[str, list[tuple[str, str]]] = {
    "the student scope of the same permission is applied to what is returned": [
        ("apaar/service.py", "_reach_student"),
        ("apaar/service.py", "_section_rows"),
        ("apaar/service.py", "forms_document"),
        ("certificates/service.py", "_reach"),
        ("changes/service.py", "_reach"),
        ("changes/service.py", "memo"),
        ("dq/engine.py", "resolve_students"),
        ("dq/readiness_service.py", "_can_reveal"),
        ("dq/readiness_service.py", "_sensitive_reach"),
        ("dq/readiness_service.py", "slips"),
        ("dq/service.py", "_reach"),
        ("dq/service.py", "_require_action_scope"),
        ("dq/service.py", "readiness_for_ask"),
        ("exports/service.py", "_frozen_out_of_scope"),
        ("exports/service.py", "_holds_kind"),
        ("exports/service.py", "_need"),
        ("exports/service.py", "_others_problem"),
        ("exports/service.py", "_own_problem"),
        ("exports/service.py", "request_consent_forms"),
        ("exports/service.py", "request_purpose_consent_forms"),
        ("imports/service.py", "_sensitive_students"),
        ("insights/service.py", "_ensure_student"),
        ("insights/service.py", "_reaches"),
        ("insights/service.py", "_scope_ids"),
        ("messaging/service.py", "_reach_guardian"),
        ("privacy/consents_service.py", "_apaar_state"),
        ("privacy/consents_service.py", "_reach_student"),
        ("privacy/consents_service.py", "_reached_students"),
        ("privacy/consents_service.py", "_whatsapp_state"),
        ("privacy/service.py", "_reach"),
        ("students/service.py", "_allowed_sections"),
        ("students/service.py", "_can_reveal"),
        ("students/service.py", "summaries"),
    ],
    "the section scope of the same permission is applied next": [
        ("academics/attendance_letters.py", "letter_message_audience"),
        ("academics/service.py", "attendance_rates_for_ask"),
        ("apaar/service.py", "_section_in_reach"),
        ("dq/board_marks.py", "_marks_section"),
        ("knowledge/remark_drafts.py", "draft_section_remarks"),
        ("privacy/consents_service.py", "_section_in_reach"),
    ],
    "the scope of the same permission limits which documents match": [
        ("circulars/service.py", "_circular_titles"),
        ("documents/service.py", "_visibility"),
        ("documents/service.py", "sensitive_scope_reaches"),
        ("knowledge/service.py", "SchoolKnowledgeService.search_documents"),
        ("knowledge/tools/access.py", "acl_keys"),
    ],
    "the function asks for the permission for the whole school": [
        ("admin/service.py", "_school_wide"),
        ("circulars/service.py", "_school_grant"),
        ("circulars/service.py", "assignees"),
        ("exports/enrolment_stats.py", "_school_wide"),
        ("fees/_common.py", "holds"),
        ("fees/_common.py", "require_school_wide"),
        ("identity/service.py", "staff_directory"),
        ("messaging/sends/service.py", "_receipt_caller"),
        ("tally/vouchers.py", "_school_wide"),
    ],
    "only the subjects allocated to the caller in that section": [
        ("academics/subject_catalogue.py", "marks_reach"),
    ],
    "a visible document; changing it also needs to be its uploader or its manager": [
        ("documents/service.py", "_sheet_read_only"),
        ("documents/service.py", "save_sheet_version"),
    ],
    "only whether the tool or link is offered; the owning service limits what it returns": [
        ("knowledge/resolve.py", "resolve"),
        ("knowledge/tools/attendance.py", "GetAttendanceSummaryTool.allowed"),
        ("knowledge/tools/certificates.py", "GetCertificatesTool.allowed"),
        ("knowledge/tools/compliance.py", "ListComplianceStatusTool.allowed"),
        ("knowledge/tools/conversations.py", "SearchMyConversationsTool.allowed"),
        ("knowledge/tools/counts.py", "CountStudentsTool.allowed"),
        ("knowledge/tools/documents.py", "ListDocumentsTool.allowed"),
        ("knowledge/tools/documents.py", "SearchDocumentsTool.allowed"),
        ("knowledge/tools/due.py", "ListDueTasksTool.allowed"),
        ("knowledge/tools/fees.py", "GetFeeDuesTool.allowed"),
        ("knowledge/tools/findings.py", "ListFindingsTool.allowed"),
        ("knowledge/tools/history.py", "GetValueHistoryTool.allowed"),
        ("knowledge/tools/readiness.py", "GetReadinessSummaryTool.allowed"),
        ("knowledge/tools/students.py", "FindStudentsTool.allowed"),
        ("knowledge/tools/students.py", "GetStudentFactsTool.allowed"),
    ],
    "the students were frozen in reach; the download checks every one of them again": [
        ("exports/service.py", "_permission_problem"),
    ],
    "counts only, of the sections the caller reaches with ptm.read": [
        ("messaging/sends/ptm_invites.py", "delivery_log"),
    ],
    "no student: school settings, templates, set-up steps or a staff name": [
        ("compliance/dates.py", "dates"),
        ("exports/service.py", "_run_module_document"),
        ("exports/service.py", "list_profiles"),
        ("golive/service.py", "checklist"),
        ("knowledge/tools/history.py", "GetValueHistoryTool._actor_names"),
        ("privacy/readiness_service.py", "_need_sender"),
        ("privacy/service.py", "_need"),
    ],
}
ALLOWED = {use for uses in DECIDED.values() for use in uses}


@functools.cache
def _constants(path: Path) -> dict[str, str]:
    """Module-level ``NAME = "permission.key"`` assignments."""
    out: dict[str, str] = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        target: ast.expr | None = None
        value: ast.expr | None = None
        if isinstance(node, ast.AnnAssign):
            target, value = node.target, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        if (
            isinstance(target, ast.Name)
            and isinstance(value, ast.Constant)
            and isinstance(value.value, str)
        ):
            out[target.id] = value.value
    return out


def _module(dotted: str) -> Path | None:
    base = ROOT.parent.joinpath(*dotted.split("."))
    for path in (base.with_suffix(".py"), base / "__init__.py"):
        if path.is_file():
            return path
    return None


def _names(path: Path, tree: ast.Module) -> dict[str, str]:
    """Names of this module that stand for a permission key, imported ones included
    (``MODULE.NAME`` for an imported module's constant)."""
    out = _constants(path)
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or not (node.module or "").startswith("app"):
            continue
        for alias in node.names:
            name = alias.asname or alias.name
            module = _module(f"{node.module}.{alias.name}")
            if module is not None:
                out.update({f"{name}.{k}": v for k, v in _constants(module).items()})
            elif (parent := _module(str(node.module))) is not None:
                constants = _constants(parent)
                if alias.name in constants:
                    out[name] = constants[alias.name]
    return out


def _permission(arg: ast.expr, names: dict[str, str]) -> str:
    if isinstance(arg, ast.Constant):
        return str(arg.value)
    if isinstance(arg, ast.Name | ast.Attribute):
        return names.get(ast.unparse(arg), DYNAMIC)
    return DYNAMIC


@functools.cache
def _uses() -> dict[tuple[str, str], set[str]]:
    """``(file, function) -> scoped permissions (or DYNAMIC)`` passed to ``has`` there."""
    out: dict[tuple[str, str], set[str]] = {}
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(("authz/", "platform/")):
            continue  # the mechanism itself; operators have no class scopes
        source = path.read_text(encoding="utf-8")
        if ".has(" not in source:
            continue
        tree = ast.parse(source)
        names = _names(path, tree)

        def visit(node: ast.AST, where: str, rel: str, names: dict[str, str]) -> None:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                where = f"{where}.{node.name}".lstrip(".")
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "has"
                and len(node.args) == 1
            ):
                key = _permission(node.args[0], names)
                if key == DYNAMIC or key in SCOPED:
                    out.setdefault((rel, where), set()).add(key)
            for child in ast.iter_child_nodes(node):
                visit(child, where, rel, names)

        visit(tree, "", rel, names)
    return out


def test_FR_IAM_038_the_scan_reads_the_permission_names() -> None:
    uses = _uses()
    assert "student.read_sensitive" in SCOPED
    assert uses[("documents/service.py", "sensitive_scope_reaches")] == {"student.read_sensitive"}
    assert uses[("dq/board_marks.py", "_marks_section")] == {"marks.read"}


def test_FR_IAM_038_every_bare_check_of_a_scoped_permission_is_decided() -> None:
    uses = _uses()
    new = {k: sorted(v) for k, v in uses.items() if k not in ALLOWED}
    assert new == {}, "has() alone does not apply the permission's class scope; see this file"
    assert set(ALLOWED) - set(uses) == set(), "no longer used: remove from ALLOWED"
