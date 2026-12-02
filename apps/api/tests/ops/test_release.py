"""``python -m app.release``: the steps a release needs after its migrations (FR-REL-001..004).

Each test has its own database with synthetic schools made through the real provisioning path, so
"every school" means these. The upgrade of an old populated database is
``tests/migrations/test_release_upgrade.py``.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import threading
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from app import release
from app.core import db as core_db
from app.core.config import DeploymentMode, Environment, KeyWrapperKind, Settings
from app.knowledge import backfill, store
from app.knowledge.config.chunking import load_chunking_config
from app.knowledge.domain import Chunk
from app.knowledge.ingestion import hooks
from app.knowledge.ingestion.ports import ChunkAcl, ChunkFilters, IndexedChunk, VersionIndex
from app.knowledge.store import SqlChunkStore

pytestmark = pytest.mark.db

DB = "schoolos_release"
PASSAGE = "Annual day rehearsal in the auditorium."


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


TESTS = Path(__file__).resolve().parents[1]
W = _load("sos_test_api_world", TESTS / "api" / "world.py")


@dataclass
class Env:
    admin: Engine
    settings: Settings
    schools: list[uuid.UUID]

    def run(
        self, *argv: str, settings: Settings | None = None, wait: float = 60
    ) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        code = release.main(
            list(argv),
            settings=settings or self.settings,
            stdout=out,
            stderr=err,
            lock_wait_seconds=wait,
        )
        return code, out.getvalue(), err.getvalue()

    def scalar(self, sql: str, **params: Any) -> Any:
        with self.admin.connect() as c:
            return c.execute(text(sql), params).scalar_one()

    def events(self, school: uuid.UUID, action: str) -> list[dict[str, Any]]:
        return [dict(e["summary"]) for e in W.audit_events(self.admin, school, action)]

    def take_grant_away(self, school: uuid.UUID) -> None:
        with self.admin.begin() as c:
            c.execute(
                text(
                    "DELETE FROM core.role_permissions WHERE tenant_id = :t "
                    "AND permission_key = 'exam.schedule.read'"
                ),
                {"t": school},
            )

    def grants(self, school: uuid.UUID) -> int:
        return int(
            self.scalar(
                "SELECT count(*) FROM core.role_permissions WHERE tenant_id = :t AND "
                "permission_key = 'exam.schedule.read'",
                t=school,
            )
        )

    def indexed_document(
        self, school: uuid.UUID, *, status: str = "active", by_this_release: bool = False
    ) -> uuid.UUID:
        """A ready document with one passage, as an earlier release left it or as the worker of
        this one writes it."""
        doc, version = uuid.uuid4(), uuid.uuid4()
        owner = W.add_member(self.admin, school, ["owner"])
        ids = {"d": doc, "v": version, "t": school, "u": owner.user_id, "s": status}
        with self.admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO kb.documents (id, tenant_id, purpose, doc_type, title, "
                    "sensitivity, status, current_version_id, created_by) VALUES (:d, :t, "
                    "'circular', 'circular', 'Synthetic notice', 'C1', :s, :v, :u)"
                ),
                ids,
            )
            c.execute(
                text(
                    "INSERT INTO kb.document_versions (id, tenant_id, document_id, version_no, "
                    "object_key, sha256, mime_type, size_bytes, status, created_by) VALUES (:v, "
                    ":t, :d, 1, :k, :h, 'application/pdf', 10, 'ready', :u)"
                ),
                {**ids, "k": f"t/{school}/docs/{doc}/v1/original.pdf", "h": b"\0" * 32},
            )
        if by_this_release:
            index = VersionIndex(
                document_id=doc,
                version_id=version,
                version_no=1,
                embedding_model="fake",
                filters=ChunkFilters("circular", "Synthetic notice", None, None, "C1"),
                acl=ChunkAcl(),
                is_latest=True,
                chunks=(IndexedChunk(Chunk(0, PASSAGE, "", (), 1, 1, 8, "en"), (0.1,) * 1024),),
            )
            with core_db.tenant_session(school) as s:
                SqlChunkStore().replace_version(s, index)
            return doc
        with self.admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO kb.document_chunks (id, tenant_id, document_id, version_id, "
                    "chunk_no, content, token_count, embedding, embedding_model, doc_type, "
                    "sensitivity, is_latest) VALUES (gen_random_uuid(), :t, :d, :v, 0, :c, 8, "
                    "CAST(:e AS halfvec(1024)), 'fake', 'circular', 'C1', :s = 'active')"
                ),
                {**ids, "c": PASSAGE, "e": json.dumps([0.1] * 1024)},
            )
        return doc

    def queued(self, school: uuid.UUID) -> list[str]:
        with self.admin.connect() as c:
            rows: Iterable[object] = c.execute(
                text(
                    "SELECT payload ->> 'document_id' FROM ops.outbox WHERE tenant_id = :t "
                    "AND event_type = :e"
                ),
                {"t": school, "e": hooks.READY_EVENT},
            ).scalars()
            return sorted(str(r) for r in list(rows))


@pytest.fixture
def env(test_database: Any) -> Iterator[Env]:
    migrator_url = test_database.create_at_head(DB)
    settings = Settings(
        env=Environment.CI,
        key_wrapper=KeyWrapperKind.LOCAL_DEV,
        local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
        migrator_database_url=SecretStr(migrator_url),
    )
    engines = {
        "app": create_engine(test_database.url_for("sos_app", "test-app-pw", DB)),
        "platform": create_engine(test_database.url_for("sos_platform", "test-platform-pw", DB)),
    }
    admin = create_engine(
        make_url(test_database.admin_url).set(database=DB).render_as_string(hide_password=False)
    )
    saved = {kind: core_db.get_engine(kind) for kind in engines}
    for kind, engine in engines.items():
        core_db.set_engine(kind, engine)
    try:
        yield Env(admin, settings, sorted((W.provision_school() for _ in range(2)), key=str))
    finally:
        for kind, engine in saved.items():
            core_db.set_engine(kind, engine)
        for engine in [*engines.values(), admin]:
            engine.dispose()


def test_FR_REL_001_check_reads_only_and_apply_is_done_once(env: Env) -> None:
    a, b = env.schools
    assert env.run("check")[0] == release.EXIT_OK
    env.take_grant_away(a)
    doc = env.indexed_document(b)
    archived = env.indexed_document(b, status="archived")
    events = env.scalar("SELECT count(*) FROM audit.events")

    code, out, _ = env.run("check")
    assert code == release.EXIT_TO_DO
    assert "to do: roles, knowledge" in out
    assert f"tenant={b} result=pending documents=2 pruned=0" in out
    assert env.scalar("SELECT count(*) FROM audit.events") == events
    assert (env.grants(a), env.queued(b)) == (0, [])

    # While the previous release still runs: the roles only (an old worker would index again
    # under the old rules).
    code, out, err = env.run("apply", "--before-restart")
    assert code == release.EXIT_OK, out + err
    assert "step=knowledge" not in out
    assert env.grants(a) == env.grants(b) > 0
    assert env.queued(b) == []
    assert env.run("check")[0] == release.EXIT_TO_DO

    code, out, err = env.run("apply")
    assert code == release.EXIT_OK, out + err
    assert env.queued(b) == sorted([str(doc), str(archived)])
    assert env.queued(a) == []
    assert env.events(b, backfill.RULES_ACTION) == [{"index_rules": 1, "documents": 2, "pruned": 0}]

    events = env.scalar("SELECT count(*) FROM audit.events")
    assert env.run("check")[0] == release.EXIT_OK
    assert env.run("apply")[0] == release.EXIT_OK
    assert env.scalar("SELECT count(*) FROM audit.events") == events
    assert len(env.queued(b)) == 2
    # Ids, keys and counts only.
    assert "Synthetic" not in out
    assert PASSAGE not in out


def test_FR_REL_003_wider_rules_queue_every_indexed_document_once_more(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, _ = env.schools
    doc = env.indexed_document(a)
    assert env.run("apply")[0] == release.EXIT_OK
    wider = load_chunking_config().model_copy(update={"index_rules": 2})
    monkeypatch.setattr(store, "load_chunking_config", lambda: wider)
    assert env.run("check")[0] == release.EXIT_TO_DO
    assert env.run("apply")[0] == release.EXIT_OK
    assert env.run("check")[0] == release.EXIT_OK
    assert env.queued(a) == [str(doc), str(doc)]
    assert [e["index_rules"] for e in env.events(a, backfill.RULES_ACTION)] == [1, 2]


def test_FR_REL_003_a_school_that_joined_after_the_release_has_nothing_to_do(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its first passages are written under these rules. Found in R1: every new school made the next
    shared release red until an operator indexed it again for nothing."""
    a, b = env.schools
    env.indexed_document(a, by_this_release=True)
    env.indexed_document(a, by_this_release=True)
    assert env.run("check")[0] == release.EXIT_OK
    assert env.events(a, store.RULES_ACTION) == [
        {"index_rules": 1, "documents": 0, "pruned": 0, "new_index": True}
    ]
    # A school with older passages is not marked by a new document.
    env.indexed_document(b)
    env.indexed_document(b, by_this_release=True)
    assert env.run("check")[0] == release.EXIT_TO_DO
    assert env.run("apply")[0] == release.EXIT_OK
    assert (len(env.queued(a)), len(env.queued(b))) == (0, 2)
    # Wider rules reach the new school like every other.
    wider = load_chunking_config().model_copy(update={"index_rules": 2})
    monkeypatch.setattr(store, "load_chunking_config", lambda: wider)
    assert env.run("apply")[0] == release.EXIT_OK
    assert len(env.queued(a)) == 2


def test_FR_REL_002_two_hosts_at_once_do_the_work_once(env: Env) -> None:
    a, b = env.schools
    env.take_grant_away(a)
    env.take_grant_away(b)
    env.indexed_document(a)
    codes: list[int] = []
    threads = [threading.Thread(target=lambda: codes.append(env.run("apply")[0])) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert codes == [release.EXIT_OK] * 3
    for school in (a, b):
        assert len(env.events(school, "role.system_sync_applied")) == 1
    assert len(env.events(a, backfill.RULES_ACTION)) == 1
    assert len(env.queued(a)) == 1


def test_FR_REL_002_a_run_that_waits_too_long_changes_nothing(env: Env) -> None:
    a, _ = env.schools
    env.take_grant_away(a)
    with release.release_lock(core_db.get_engine("app")):
        code, _, err = env.run("apply", wait=0)
        # Reading is always possible.
        assert env.run("check")[0] == release.EXIT_TO_DO
    assert (code, err) == (release.EXIT_REFUSED, "refused: another_release_is_running\n")
    assert env.grants(a) == 0
    assert env.run("apply", wait=0)[0] == release.EXIT_OK  # the lock was given back


def test_FR_REL_004_a_dedicated_host_handles_only_its_school(env: Env) -> None:
    a, b = env.schools
    env.take_grant_away(a)
    env.take_grant_away(b)
    env.indexed_document(b)
    host = env.settings.model_copy(
        update={"deployment_mode": DeploymentMode.DEDICATED, "dedicated_tenant_id": str(a)}
    )
    assert env.run("apply", settings=host)[0] == release.EXIT_OK
    assert env.grants(a) > 0
    assert env.grants(b) == 0
    assert env.queued(b) == []
    assert env.run("check", settings=host)[0] == release.EXIT_OK


def test_FR_REL_001_one_failing_school_does_not_stop_the_others(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = env.schools
    env.indexed_document(a)
    env.indexed_document(b)
    real = backfill.reindex_school

    def fails_for_a(tenant_id: uuid.UUID, *, apply: bool) -> backfill.SchoolReindex:
        if tenant_id == a:
            raise RuntimeError("synthetic failure")
        return real(tenant_id, apply=apply)

    monkeypatch.setattr(backfill, "reindex_school", fails_for_a)
    code, out, _ = env.run("apply")
    assert code == release.EXIT_TO_DO
    assert "step=knowledge result=failed" in out
    assert "synthetic failure" not in out
    assert len(env.queued(b)) == 1
    monkeypatch.undo()
    assert env.run("apply")[0] == release.EXIT_OK
    assert len(env.queued(a)) == 1


def test_FR_REL_001_refuses_a_role_that_row_level_security_does_not_bind(env: Env) -> None:
    core_db.set_engine("app", env.admin)
    code, _, err = env.run("check")
    assert (code, err) == (release.EXIT_REFUSED, "refused: db_role_bypasses_rls\n")


def test_FR_REL_001_schema_is_not_checked_without_the_migrator_address(env: Env) -> None:
    """The api and worker never get the migrator's address: the step says so instead of failing."""
    prod = env.settings.model_copy(
        update={
            "env": Environment.STAGING,
            "migrator_database_url": Settings.model_fields["migrator_database_url"].default,
        }
    )
    assert release.schema_state(prod) == release.NOT_CHECKED
    assert release.schema_state(env.settings) == release.DONE


def test_FR_REL_001_invalid_arguments() -> None:
    assert release.main([]) == release.EXIT_INVALID
    assert release.main(["check", "--before-restart"]) == release.EXIT_INVALID
