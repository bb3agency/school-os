"""A list cut at its limit says so (FR-DDA-173; FR-KB-003/004).

``find_students``, ``list_findings`` and ``list_documents`` give the model at most
``max_results`` rows. Unless the passages say that more exist, the model (and the person reading
its answer) takes the first rows for all of them: "class IX-B has 20 students", "there are 20
open mismatches". ``list_due_tasks`` already says it. Synthetic data only."""

from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace
from typing import Any, cast

import pytest

from app.documents import service as documents
from app.dq import service as dq
from app.knowledge.config.tools import load_tools_config
from app.knowledge.tools.documents import LIST_NAME, ListDocumentsTool
from app.knowledge.tools.findings import NAME as FINDINGS
from app.knowledge.tools.findings import ListFindingsTool
from app.knowledge.tools.students import FIND, FindStudentsTool
from app.students import service as students

CTX = SimpleNamespace(has=lambda _permission: True)
MORE = "more"


def _run(tool: Any, arguments: dict[str, object]) -> list[str]:
    outcome = tool.run(cast(Any, None), cast(Any, CTX), "call-1", arguments)
    assert not outcome.is_error
    return [block.text for block in outcome.blocks]


def _student(n: int) -> Any:
    return SimpleNamespace(
        id=uuid.uuid4(),
        display_name=f"Synthetic Pupil {n}",
        admission_no=f"A{n}",
        class_section="IX-B",
        status="active",
    )


@pytest.mark.parametrize("cursor", ["next", None])
def test_FR_DDA_173_find_students_says_when_more_students_match(
    monkeypatch: pytest.MonkeyPatch, cursor: str | None
) -> None:
    config = load_tools_config().tools[FIND]
    assert config.max_results == 20
    rows = [_student(n) for n in range(20)]
    monkeypatch.setattr(
        students, "search", lambda *_a, **_k: SimpleNamespace(data=rows, next_cursor=cursor)
    )
    texts = _run(FindStudentsTool(config), {"query": "9b"})
    assert len(texts) == 20
    said = "Only the first 20 matching students are listed here; more match." in texts[-1]
    assert said is (cursor is not None)
    assert all(MORE not in t for t in texts[:-1])


def _finding(n: int) -> Any:
    return SimpleNamespace(
        id=uuid.uuid4(),
        student=SimpleNamespace(display_name=f"Synthetic Pupil {n}", admission_no=f"A{n}"),
        attribute_key="dob",
        rule_id="DQ-002",
        severity="blocker",
        blocker=True,
        status="open",
        explanation=SimpleNamespace(en="The dates differ."),
    )


@pytest.mark.parametrize("cursor", ["next", None])
def test_FR_DDA_173_list_findings_says_when_there_are_more(
    monkeypatch: pytest.MonkeyPatch, cursor: str | None
) -> None:
    rows = [_finding(n) for n in range(20)]
    monkeypatch.setattr(
        dq, "list_findings", lambda *_a, **_k: SimpleNamespace(data=rows, next_cursor=cursor)
    )
    texts = _run(ListFindingsTool(load_tools_config().tools[FINDINGS]), {})
    assert len(texts) == 20
    said = "Only the 20 most severe findings are listed here; there are more." in texts[-1]
    assert said is (cursor is not None)


@pytest.mark.parametrize("count", [20, 21, 150])
def test_FR_DDA_173_list_documents_says_when_there_are_more(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    created = dt.datetime(2026, 11, 2, 6, 0, tzinfo=dt.UTC)
    store = [
        SimpleNamespace(
            id=uuid.uuid4(),
            purpose="circular",
            sensitivity="C2",
            doc_type="circular",
            title=f"Circular {n}",
            issuer=None,
            issued_on=None,
            current_version=SimpleNamespace(version_no=1, created_at=created),
        )
        for n in range(count)
    ]

    def page(
        _session: Any, _ctx: Any, *, limit: int, before_id: uuid.UUID | None = None, **_: Any
    ) -> tuple[list[Any], uuid.UUID | None]:
        start = 0 if before_id is None else [d.id for d in store].index(before_id) + 1
        found = store[start : start + limit]
        return found, found[-1].id if start + limit < len(store) else None

    monkeypatch.setattr(documents, "list_documents", page)
    monkeypatch.setattr(
        documents, "sensitive_scope_reaches", lambda _s, _c, docs: {d.id for d in docs}
    )
    texts = _run(ListDocumentsTool(load_tools_config().tools[LIST_NAME]), {})
    assert len(texts) == 20
    said = "Only the 20 newest documents are listed here; there are more." in texts[-1]
    assert said is (count > 20)
