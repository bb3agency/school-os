"""The rolling summary's model input never exceeds ``summary.max_input_chars`` (ADR-0034).

``body[-room:]`` with ``room == 0`` (a previous summary as long as the whole budget) is
``body[0:]``: the WHOLE body was sent instead of none of it."""

from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.knowledge import conversations
from app.knowledge import repository as repo


def _setup(monkeypatch: pytest.MonkeyPatch, previous: str, max_input: int) -> Any:
    cid, uid = uuid.uuid4(), uuid.uuid4()
    t0 = dt.datetime(2026, 11, 1, tzinfo=dt.UTC)
    rows = [
        SimpleNamespace(
            id=uuid.uuid4(), conversation_id=cid, created_at=t0 + dt.timedelta(minutes=i)
        )
        for i in range(3)
    ]
    conv = SimpleNamespace(
        id=cid,
        summary_through=None,
        summary_ciphertext=b"x",
        summary_sources=[],
        summary_oldest_at=None,
    )
    monkeypatch.setattr(repo, "get_conversation", lambda *a, **k: conv)
    monkeypatch.setattr(repo, "query_by_id", lambda *a, **k: rows[-1])
    monkeypatch.setattr(repo, "completed_turns", lambda *a, **k: rows)
    monkeypatch.setattr(conversations, "unseal", lambda *a, **k: previous)
    monkeypatch.setattr(conversations, "question_of", lambda *a, **k: "Q" * 400)
    cfg = SimpleNamespace(summary=SimpleNamespace(max_input_chars=max_input))
    payload = {"conversation_id": str(cid), "user_id": str(uid), "through": str(rows[-1].id)}
    return conversations._summary_input(None, payload, cfg)  # type: ignore[arg-type]


def test_summary_input_within_budget_when_previous_fills_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = _setup(monkeypatch, previous="P" * 1000, max_input=1000)
    assert found is not None
    assert "Q" not in found.text  # no room left: no turn text, never all of it


def test_summary_input_keeps_newest_turns_within_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    found = _setup(monkeypatch, previous="P" * 100, max_input=1000)
    assert found is not None
    assert len(found.text) <= 1000
    assert found.text.endswith("Q")
