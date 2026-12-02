"""Can the caller still see a ``sos://`` source NOW? (invariant 8; docs/06 §5, ADR-0034).

Earlier answers are shown again (conversation history), sent again as context (recent turns, the
rolling summary, chat search) and reused (the answer cache). Each of those re-checks every source
the earlier answer cited, under the caller's CURRENT permissions and scopes, through the owning
modules' services (the same rules as the UI and the record tools):

- ``doc``: the documents service's visibility (ACL and scope) and, for a restricted (C3)
  document, ``student.read_sensitive`` reaching it (``documents.sensitive_scope_reaches``,
  FR-IAM-038); the cited version must still exist and be ``ready`` (a version discarded since,
  PRV-016, is withheld: docs/08 §7). :meth:`current` additionally needs the cited version to be
  the document's current, active version.
- ``student``: ``students.get_profile`` under the caller's scope, and the field not masked for
  the caller now (a restricted value they may no longer read is withheld).
- ``finding`` / ``change``: the dq / changes services' scoped reads.
- ``verified``: an answer of this school that is not retired and whose every citation is a
  document the caller can read, at a version that still exists and is ``ready``.
- ``count`` / ``fee``: aggregates of a tool; visible while the caller may still use that tool
  (fail closed when the caller's tools are not known) AND the scope fingerprint in the source
  equals the fingerprint of the caller's current reach for the tool's permission, so a total
  computed over a wider scope is not shown or sent again after the scope narrows (audit
  2026-10-04 W3-09). A key stored before the fingerprint existed is visible only to a caller
  whose reach is school-wide.
- ``task`` (D74): ``circulars.service.task_visible_for_ask`` through the registered reader
  (``task.read``; the caller's own task, or any for a school-wide ``task.read_all`` /
  ``task.manage`` holder; a task linked to a circular only while the caller may still open that
  circular), and ``list_due_tasks`` still offered to the caller (fail closed).
- ``readiness`` / ``attendance`` / ``compliance`` (D86; FA-04, FC-11): aggregates of
  ``get_readiness_summary``, ``get_attendance_summary`` and ``list_compliance_status``, checked
  exactly like ``count`` / ``fee`` (tool still offered, same scope fingerprint).
- ``certificate`` (D86; FA-04): ``certificates.service.get_certificate`` under the caller's
  certificate reach (404 outside it), in a status the tool reports, and ``get_certificates``
  still offered to the caller.
- ``conversation``: one of the caller's own conversations that is not deleted, the cited question
  in it, and every source that question's answer cited (the passage repeats that answer).

Anything that does not parse is not visible (fail closed). Results are cached per instance
(one request or job). Nothing here logs source text.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Final

from app.certificates import service as certificates
from app.changes import service as changes
from app.core.errors import DomainError
from app.documents import service as documents
from app.dq import service as dq
from app.knowledge import repository as repo
from app.knowledge import sources
from app.knowledge.config.tools import load_tools_config
from app.knowledge.sealed import cited_sources_of
from app.knowledge.tools.certificates import SHOWN as CERTIFICATE_STATUSES
from app.knowledge.tools.due import task_reader
from app.knowledge.tools.students import ROW_FIELDS
from app.students import service as students

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.authz.context import UserContext
    from app.documents.schemas import DocumentDetail

COUNT_TOOL: Final = "count_students"
FEE_TOOL: Final = "get_fee_dues"
TASK_TOOL: Final = "list_due_tasks"
CERTIFICATE_TOOL: Final = "get_certificates"
AGGREGATE_TOOLS: Final = {
    "readiness": "get_readiness_summary",
    "attendance": "get_attendance_summary",
    "compliance": "list_compliance_status",
}
"""D86 (FA-04, FC-11): aggregate sources, checked like ``count`` / ``fee``."""


class SourceVisibility:
    """Per-request cache of "may the caller see this source now"."""

    def __init__(
        self,
        session: Session,
        ctx: UserContext,
        *,
        tools_available: Callable[[], Iterable[str]] | None = None,
    ) -> None:
        self._session = session
        self._ctx = ctx
        self._tools_available = tools_available
        self._tools: frozenset[str] | None = None
        self._cache: dict[str, bool] = {}
        self._docs: dict[uuid.UUID, DocumentDetail | None] = {}

    def visible(self, source: str) -> bool:
        if source not in self._cache:
            self._cache[source] = self._check(source)
        return self._cache[source]

    def all_visible(self, found: Iterable[str]) -> bool:
        return all(self.visible(s) for s in found)

    def current(self, source: str) -> bool:
        """A document page of the caller's visible, active document at its CURRENT version, or
        an ACTIVE verified answer the caller can see (the answer cache reuses only answers
        given current passages)."""
        try:
            ref = sources.parse(source)
        except ValueError:
            return False
        if ref.kind == "verified":
            row = repo.get_verified_answer(self._session, ref.object_id)
            return row is not None and row.status == "active" and self.visible(source)
        if ref.kind != "doc" or not self.visible(source):
            return False
        doc = self._document(ref.object_id)
        return (
            doc is not None
            and doc.status == "active"
            and doc.current_version is not None
            and doc.current_version.version_no == ref.version_no
        )

    # --- checks ---------------------------------------------------------------------------------

    def _check(self, source: str) -> bool:  # noqa: PLR0911, PLR0912 - one return per source kind
        try:
            ref = sources.parse(source)
        except ValueError:
            return False
        try:
            match ref.kind:
                case "doc":
                    return self._doc_visible(ref.object_id) and self._version_kept(
                        ref.object_id, ref.version_no
                    )
                case "student":
                    return self._field_visible(ref.object_id, ref.attribute)
                case "finding":
                    dq.get_finding(self._session, self._ctx, ref.object_id)
                    return True
                case "change":
                    changes.get_request(self._session, self._ctx, ref.object_id)
                    return True
                case "verified":
                    return self._verified_visible(ref.object_id)
                case "count":
                    return COUNT_TOOL in self._tool_names() and self._same_scope(COUNT_TOOL, ref)
                case "fee":
                    return FEE_TOOL in self._tool_names() and self._same_scope(FEE_TOOL, ref)
                case "conversation":
                    return self._chat_visible(ref.object_id, ref.query_id)
                case "task":
                    reader = task_reader()
                    return (
                        reader is not None
                        and TASK_TOOL in self._tool_names()
                        and reader.visible(self._session, self._ctx, ref.object_id)
                    )
                case "readiness" | "attendance" | "compliance":
                    tool = AGGREGATE_TOOLS[ref.kind]
                    return tool in self._tool_names() and self._same_scope(tool, ref)
                case "certificate":
                    if CERTIFICATE_TOOL not in self._tool_names():
                        return False
                    found = certificates.get_certificate(self._session, self._ctx, ref.object_id)
                    return found.status in CERTIFICATE_STATUSES
        except DomainError:
            return False
        return False  # pragma: no cover - every SourceKind is matched above

    def _same_scope(self, tool: str, ref: sources.SourceRef) -> bool:
        """The aggregate was computed over the caller's CURRENT reach for the tool's permission
        (an old key without a fingerprint: only when that reach is school-wide)."""
        grant = self._ctx.scope_for(load_tools_config().tools[tool].permission)
        if ref.scope is None:
            return grant.school_wide
        return ref.scope == sources.scope_fingerprint(grant)

    def _document(self, document_id: uuid.UUID) -> DocumentDetail | None:
        if document_id not in self._docs:
            try:
                self._docs[document_id] = documents.get_document(
                    self._session, self._ctx, document_id
                )
            except DomainError:
                self._docs[document_id] = None
        return self._docs[document_id]

    def _doc_visible(self, document_id: uuid.UUID) -> bool:
        doc = self._document(document_id)
        return doc is not None and documents.content_visible(self._session, self._ctx, doc)

    def _version_kept(self, document_id: uuid.UUID, version_no: int | None) -> bool:
        """The cited version still exists and is usable: a version discarded since (PRV-016,
        ``quarantined``) or gone is withheld like a deleted document (docs/08 §7 erasure)."""
        doc = self._document(document_id)
        return doc is not None and any(
            v.version_no == version_no and v.status == "ready" for v in doc.versions
        )

    def _field_visible(self, student_id: uuid.UUID, attribute: str | None) -> bool:
        profile = students.get_profile(self._session, self._ctx, student_id)
        if attribute is None:
            return False
        if attribute in ROW_FIELDS:
            return True
        value = profile.canonical.get(attribute)
        return value is None or not value.masked

    def _verified_visible(self, answer_id: uuid.UUID) -> bool:
        row = repo.get_verified_answer(self._session, answer_id)
        if row is None or row.status == "retired":
            return False
        for citation in row.citations:
            try:
                ref = sources.parse(str(citation.get("source", "")))
            except ValueError:
                return False
            if ref.kind != "doc" or not self._doc_visible(ref.object_id):
                return False
            if not self._version_kept(ref.object_id, ref.version_no):
                return False
        return True

    def _chat_visible(self, conversation_id: uuid.UUID, query_id: uuid.UUID | None) -> bool:
        """The caller's own live conversation, the cited question in it, and every source that
        question's answer cited (the passage repeats that answer; as for ``verified``)."""
        if repo.get_conversation(self._session, conversation_id, self._ctx.user_id) is None:
            return False
        if query_id is None:
            return False
        row = repo.get_query_of_user(self._session, query_id, self._ctx.user_id)
        if row is None or row.conversation_id != conversation_id:
            return False
        own = sources.conversation_question(conversation_id, query_id)
        self._cache[own] = False  # an answer citing itself (or a cycle) is never visible
        return self.all_visible(cited_sources_of(self._session, row))

    def _tool_names(self) -> frozenset[str]:
        if self._tools is None:
            self._tools = (
                frozenset(self._tools_available()) if self._tools_available else frozenset()
            )
        return self._tools


def source_deleted(session: Session, found: Iterable[str], *, since: dt.datetime) -> bool:
    """Whether a document (or the version) behind one of these sources was deleted while text
    made from them was being written (``since``): directly, through a verified answer, or
    through an earlier answer given again from the person's chats (the same reach as
    ``lifecycle.erase_answers_quoting``). Whoever stores such text asks in the storing
    transaction (FR-KB-137): the documents are held until it ends, so a delete either is seen
    here or waits and then erases what was stored."""
    pages: set[tuple[uuid.UUID, int]] = set()
    todo, seen = list(found), set[str]()
    while todo:
        source = todo.pop()
        if source in seen:
            continue
        seen.add(source)
        try:
            ref = sources.parse(source)
        except ValueError:
            continue
        if ref.kind == "doc" and ref.version_no is not None:
            pages.add((ref.object_id, ref.version_no))
        elif ref.kind == "verified":
            answer = repo.get_verified_answer(session, ref.object_id)
            if answer is not None:
                todo += [str(c.get("source", "")) for c in answer.citations]
        elif ref.kind == "conversation" and ref.query_id is not None:
            row = repo.query_by_id(session, ref.query_id)
            if row is None:
                continue
            if row.answer_ciphertext is None:
                # Erased meanwhile, or long ago (then only its question was given).
                erased = row.cache_invalidated_at
                if erased is not None and erased >= since:
                    return True
                continue
            todo += [str(r.get("source", "")) for r in [*row.retrieved, *row.citations]]
    if not pages:
        return False
    return not pages <= documents.hold_ready_versions(session, sorted({d for d, _ in pages}))


__all__ = ["SourceVisibility", "source_deleted"]
