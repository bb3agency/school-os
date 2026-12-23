"""Ask while the embeddings provider is down: documents are still searched by their words."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.engine import Engine

from app.knowledge import composition


def _load(name: str, path: Path) -> Any:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


K = _load("sos_test_ask_support", Path(__file__).with_name("ask_support.py"))
world = K.W.world
api = K.W.api
SPORTS = "Sports day will be held on 28/11/2026 on the school ground. All classes take part."


@pytest.fixture
def installed(world: Any, admin_engine: Engine) -> Iterator[Any]:
    runtime, _ = K.install_runtime()
    acl = [("role", "office_staff")]
    K.text_document(admin_engine, world.a, SPORTS, title="Sports day", acl=acl)
    K.enable_ai(admin_engine, world.a.tenant_id)
    yield runtime
    composition.set_runtime(None)


def test_FR_DDA_465_ask_still_finds_a_document_when_embeddings_are_down(
    world: Any,
    api: Any,
    installed: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def down(texts: Any, input_type: Any) -> Any:
        raise TimeoutError("synthetic: the embeddings provider does not answer")

    monkeypatch.setattr(installed.embedder._provider, "embed", down)

    res, events = K.ask(api, world.person("office_staff"), "When is sports day?")

    assert res.status_code == 200, res.text
    assert events[-1][1]["status"] == "answered", [e for e in events if e[0] != "delta"]
    assert any(e[0] == "citation" for e in events), events
