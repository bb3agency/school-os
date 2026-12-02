"""The provider staging and production use for WhatsApp, :class:`MetaCloudProvider`, through the
service and the database (wave P1-1, D108; NFR-PRD-005, FR-MSG-001..006, FR-MSG-016). Every other
messaging test runs the fake provider, whose ids and answers are ours. Here the Graph API's own
shapes arrive (15 to 17 digit ids, ``wamid`` with base64, ``TIER_250``, ``rejected_reason: NONE``,
paging, error bodies) over ``httpx.MockTransport``. Synthetic values only."""

from __future__ import annotations

import datetime as dt
import json
import sys
import uuid
from collections.abc import Iterator
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import Engine

from app.core.config import Settings
from app.core.db import tenant_session
from app.messaging import catalogue as cat
from app.messaging import service
from app.messaging.providers import set_provider
from app.messaging.providers.base import ProviderError
from app.messaging.providers.meta_cloud import MetaCloudProvider
from app.messaging.schemas import EmbeddedSignupIn

pytestmark = pytest.mark.db
M = sys.modules["sos_test_messaging_support"]

TOKEN = "EAAGsyntheticBusinessToken" + "Zx9" * 60  # about 200 characters, as Meta's are
APP_SECRET = "0123456789abcdef0123456789abcdef"
WAMID = "wamid.HBgMOTE5MDAwMDAwMTIzFQIAERgSQzVDNDFDMDQyQjA5RkM4NjA5AA=="


class Graph:
    """The Graph API endpoints the provider calls."""

    def __init__(self, waba: str, number: str) -> None:
        self.waba, self.number = waba, number
        self.requests: list[httpx.Request] = []
        self.templates: dict[tuple[str, str], dict[str, Any]] = {}
        self.error: tuple[int, dict[str, Any]] | None = None

    def provider(self) -> MetaCloudProvider:
        settings = Settings(meta_app_id="1234567890123456", meta_app_secret=SecretStr(APP_SECRET))
        transport = httpx.MockTransport(self.handle)
        return MetaCloudProvider(settings, client=httpx.Client(transport=transport))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.url.host == "graph.facebook.com"
        _, version, path = request.url.path.split("/", 2)
        assert version == "v23.0"
        if path == "oauth/access_token":
            assert request.url.params["client_secret"] == APP_SECRET
            assert "authorization" not in request.headers
            return httpx.Response(200, json={"access_token": TOKEN, "token_type": "bearer"})
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        if self.error is not None:
            return httpx.Response(self.error[0], json={"error": self.error[1]})
        return httpx.Response(200, json=self.answer(request, path))

    def answer(  # noqa: PLR0911 - one answer per endpoint
        self, request: httpx.Request, path: str
    ) -> dict[str, Any]:
        if path in (f"{self.number}/register", f"{self.waba}/subscribed_apps"):
            return {"success": True}
        if path == self.number:
            return {
                "display_phone_number": "+91 90000 00123",
                "verified_name": "Synthetic Model School",
                "quality_rating": "GREEN",
                "messaging_limit_tier": "TIER_250",
                "status": "CONNECTED",
                "id": self.number,
            }
        if path == self.waba:
            return {
                "name": "Synthetic Model School",
                "currency": "INR",
                "account_review_status": "APPROVED",
                "id": self.waba,
            }
        if path == f"{self.waba}/message_templates" and request.method == "POST":
            body = json.loads(request.content)
            row = {"id": "9" + M.digits(15), "status": "PENDING", "category": body["category"]}
            self.templates[(body["name"], body["language"])] = row
            return row
        if path == f"{self.waba}/message_templates":
            rows = [
                {
                    **row,
                    "name": n,
                    "language": lang,
                    "status": "APPROVED",
                    "rejected_reason": "NONE",
                }
                for (n, lang), row in sorted(self.templates.items())
            ]
            half = len(rows) // 2
            if "after" in request.url.params:
                cursors = {"before": "QVFIUsecond", "after": "QVFIUlast"}
                return {"data": rows[half:], "paging": {"cursors": cursors}}
            return {
                "data": rows[:half],
                "paging": {
                    "cursors": {"before": "QVFIUfirst", "after": "QVFIUmiddle"},
                    "next": "https://graph.facebook.com/v23.0/next-page",
                },
            }
        assert path == f"{self.number}/messages"
        to = json.loads(request.content)["to"]
        return {
            "messaging_product": "whatsapp",
            "contacts": [{"input": to, "wa_id": to}],
            "messages": [{"id": WAMID, "message_status": "accepted"}],
        }


@pytest.fixture
def graph(world: Any) -> Iterator[Graph]:
    M.SW.configure_keyring()
    M.disconnect(world.a)
    fake = Graph("1" + M.digits(14), "1" + M.digits(16))
    set_provider(fake.provider())
    try:
        yield fake
    finally:
        M.disconnect(world.a)
        set_provider(None)


def _connect(school: Any, graph: Graph) -> Any:
    owner = school.people["owner"]
    with tenant_session(school.tenant_id, owner.user_id) as db:
        return service.connect_embedded_signup(
            db,
            M.owner_ctx(school),
            EmbeddedSignupIn(
                code="AQBsynthetic-code_" + "x" * 300,
                waba_id=graph.waba,
                phone_number_id=graph.number,
                business_id="2" + M.digits(15),
            ),
        )


def _queue(school: Any, api: Any, owner: Any) -> tuple[uuid.UUID, str]:
    student, guardian, mobile = M.guardian(school)
    assert M.opt_in(api, owner, guardian, "attendance").status_code == 201
    with tenant_session(school.tenant_id) as db:
        queued = service.queue_message(
            db,
            purpose="absence_alert",
            guardian_id=guardian,
            student_id=student,
            source_type="attendance_day",
            source_id=uuid.uuid4(),
            dedupe_key=dt.datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
            variables={
                "school_name": "Synthetic Model School",
                "child_first_name": "Synthetica",
                "date": "2 Dec 2026",
            },
        )
    assert queued is not None
    return queued.message_id, mobile


def test_NFR_PRD_005_connect_templates_send_and_status_with_metas_own_shapes(
    world: Any, api: Any, admin_engine: Engine, graph: Graph
) -> None:
    school = world.a
    out = _connect(school, graph)
    assert (out.status, out.quality_rating, out.messaging_limit) == ("active", "GREEN", "TIER_250")
    assert out.display_phone == "+91 90000 00123"
    stored = M.rows(
        admin_engine, "SELECT token_ciphertext FROM msg.accounts WHERE id = :i", i=out.id
    )
    assert TOKEN.encode() not in bytes(stored[0]["token_ciphertext"])

    made = service.provision_templates(school.tenant_id, out.id)
    assert made.get("created"), made
    assert service.sync_templates(school.tenant_id)["synced"] == len(graph.templates)
    rows = M.rows(
        admin_engine,
        "SELECT status, rejected_reason, provider_template_id, provider_category "
        "FROM msg.templates WHERE account_id = :i AND provider_template_id IS NOT NULL",
        i=out.id,
    )
    assert len(rows) == len(graph.templates)
    assert {r["status"] for r in rows} == {"approved"}
    # Meta writes "NONE" for a template it did not reject: that is not a reason to show.
    assert {r["rejected_reason"] for r in rows} == {None}

    message_id, mobile = _queue(school, api, world.person("office_staff"))
    assert service.deliver(school.tenant_id, message_id) == "sent"
    sent = json.loads(graph.requests[-1].content)
    assert (sent["to"], sent["type"]) == ("91" + mobile, "template")
    assert sent["template"]["name"].startswith("sos_absence_alert_v")
    assert sent["template"]["language"]["code"] == cat.meta_language("en")

    M.deliver_webhook(api, school, M.status(graph.waba, WAMID, "delivered"))
    row = M.rows(
        admin_engine,
        "SELECT status, provider_message_id FROM msg.messages WHERE id = :m",
        m=message_id,
    )[0]
    assert (row["status"], row["provider_message_id"]) == ("delivered", WAMID)


@pytest.mark.parametrize(
    ("status", "meta_code", "outcome"),
    [
        (400, 131026, "failed"),  # message undeliverable
        (400, 130429, "queued"),  # Cloud API rate limit hit
        (500, 131000, "queued"),  # something went wrong
    ],
)
def test_NFR_PRD_005_metas_errors_are_stored_as_codes(  # noqa: PLR0917 - fixtures and cases
    world: Any,
    api: Any,
    admin_engine: Engine,
    graph: Graph,
    status: int,
    meta_code: int,
    outcome: str,
) -> None:
    school = world.a
    out = _connect(school, graph)
    service.provision_templates(school.tenant_id, out.id)
    service.sync_templates(school.tenant_id)
    message_id, mobile = _queue(school, api, world.person("office_staff"))
    graph.error = (
        status,
        {
            "message": f"(#{meta_code}) Synthetic message about 91{mobile}",
            "type": "OAuthException",
            "code": meta_code,
            "error_data": {"messaging_product": "whatsapp", "details": f"91{mobile}"},
            "fbtrace_id": "Az8or2yhqkZfEZ-_4Qn_Bam",
        },
    )
    assert service.deliver(school.tenant_id, message_id) == outcome
    row = M.rows(
        admin_engine, "SELECT status, error_code FROM msg.messages WHERE id = :m", m=message_id
    )[0]
    assert (row["status"], row["error_code"]) == (outcome, f"meta:{meta_code}")
    graph.error = (401, {"message": "Error validating access token", "code": 190, "type": "x"})
    assert service.sync_account(school.tenant_id) == "failed"


@pytest.mark.parametrize(
    "failure", [httpx.ReadTimeout("synthetic"), httpx.ConnectError("synthetic"), None]
)
def test_NFR_PRD_005_no_usable_answer_from_meta_is_transient_or_refused(
    failure: Exception | None,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if failure is not None:
            raise failure
        return httpx.Response(502, text="<html>Bad gateway</html>")

    provider = MetaCloudProvider(
        Settings(), client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ProviderError) as caught:
        provider.send_text(TOKEN, "1", "919000000123", "Synthetic")
    assert (caught.value.code, caught.value.transient) == ("unavailable", True)
