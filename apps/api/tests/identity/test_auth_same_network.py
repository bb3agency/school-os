"""Somebody on the school's own network types wrong names (X1 review; FR-ACC-076, FR-ACC-077).

A school office is often one address. The wait per address must not let one person there stop
everybody from signing in, and what it lets through must not weaken the other limits or tell more
than it has to. The last tests write down what it does tell.
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core import ratelimit
from app.core.config import get_settings
from app.identity import hashing, throttle

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
A = sys.modules["sos_test_auth_support"]
P = sys.modules["sos_test_people_support"]
GOOD, OTHER = A.GOOD_PASSWORD, A.OTHER_PASSWORD
USERS = "/api/v1/users"

api = W.api
office = P.office


class Clock:
    def __init__(self) -> None:
        self.ms = 1_800_000_000_000.0

    def __call__(self) -> float:
        return self.ms

    def advance(self, seconds: float) -> None:
        self.ms += seconds * 1000


class CountingStore(ratelimit.InMemoryRateLimitStore):
    """Which store operations each sign-in made."""

    def __init__(self, clock: Clock) -> None:
        super().__init__(clock=clock)
        self.calls: list[str] = []

    def acquire(self, blocks: Any, buckets: Any) -> Any:
        self.calls.append("acquire")
        return super().acquire(blocks, buckets)

    def count(self, count_key: str) -> int:
        self.calls.append("count")
        return super().count(count_key)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(clock: Clock) -> Iterator[CountingStore]:
    made = CountingStore(clock)
    key = ratelimit._hash_key(get_settings())
    ratelimit.set_rate_limiter(ratelimit.RateLimiter(ratelimit.load_config(), made, hash_key=key))
    yield made
    ratelimit.set_rate_limiter(None)


@pytest.fixture
def argon(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    real = hashing.check_password

    def counted(password: str, stored: Any) -> Any:
        seen.append("x")
        return real(password, stored)

    monkeypatch.setattr("app.identity.sign_in.check_password", counted)
    return seen


def nobody() -> str:
    return f"nobody.{uuid.uuid4().hex[:8]}"


def make_it_wait(browser: Any, clock: Clock) -> int:
    """Wrong names from this address until it waits for minutes. Returns the wait in seconds."""
    numbers = ratelimit.load_config().auth_failures.sign_in_address
    limiter = ratelimit.get_rate_limiter()
    ip = limiter.ip_hash(browser.address)
    for _ in range(numbers.free_failures + 7):
        limiter.count_failure("sign_in_address", ip)
    res = browser.sign_in(nobody(), GOOD)
    assert res.status_code == 429, res.text
    wait = int(res.json()["retry_after_s"])
    assert wait > 120
    return wait


def test_FR_ACC_076_who_signed_in_from_here_before_still_gets_in(
    make_bff: Callable[..., Any], store: CountingStore, clock: Clock
) -> None:
    browser = make_bff()
    known, with_code, newcomer = A.person(), A.person(), A.person()
    browser.signed_in(known.sign_in_name, GOOD)
    app, _ = browser.enrol(browser.signed_in(with_code.sign_in_name, GOOD)["access_token"])
    make_it_wait(browser, clock)

    browser.signed_in(known.sign_in_name, GOOD)
    ticket = browser.sign_in(with_code.sign_in_name, GOOD).json()["ticket"]
    done = browser.post("/auth/mfa", {"ticket": ticket, "code": app.code()})
    assert done.json()["status"] == "signed_in"
    # Nobody signed in with this name from here: it waits, as before.
    assert browser.sign_in(newcomer.sign_in_name, GOOD).status_code == 429
    # And being known in one place opens no other.
    elsewhere = make_bff()
    make_it_wait(elsewhere, clock)
    assert elsewhere.sign_in(known.sign_in_name, GOOD).status_code == 429


def test_FR_ACC_076_the_web_servers_own_wait_follows_the_same_rule(
    make_bff: Callable[..., Any], store: CountingStore, clock: Clock
) -> None:
    """The BFF counts failures per address too and asks with ``address_wait_s``."""
    browser, known, newcomer = make_bff(), A.person(), A.person()
    browser.signed_in(known.sign_in_name, GOOD)

    def ask(name: str, wait: int = 400) -> Any:
        body = {"realm": "staff", "identifier": name, "password": GOOD, "address_wait_s": wait}
        return browser.post("/auth/sign-in", body)

    assert ask(known.sign_in_name).json()["status"] == "signed_in"
    for name in (newcomer.sign_in_name, nobody()):
        refused = ask(name)
        assert (refused.status_code, refused.json()["code"]) == (429, "too_many_attempts")
        assert refused.json()["retry_after_s"] == 400
    assert ask(known.sign_in_name, wait=-1).status_code == 422


def test_FR_ACC_076_one_wrong_password_ends_it_for_an_hour(
    make_bff: Callable[..., Any], store: CountingStore, clock: Clock, argon: list[str]
) -> None:
    """Someone in the office guesses at a colleague while the address waits: one guess."""
    browser, who = make_bff(), A.person()
    browser.signed_in(who.sign_in_name, GOOD)
    make_it_wait(browser, clock)
    argon.clear()
    assert browser.sign_in(who.sign_in_name, OTHER).status_code == 401
    for _ in range(5):
        assert browser.sign_in(who.sign_in_name, GOOD).status_code == 429
    assert len(argon) == 1
    memory = ratelimit.load_config().auth_failures.password_address.reset_after_s
    clock.advance(memory + 1)
    make_it_wait(browser, clock)
    browser.signed_in(who.sign_in_name, GOOD)


def test_FR_ACC_076_a_small_fixed_number_of_times(
    make_bff: Callable[..., Any], store: CountingStore, clock: Clock
) -> None:
    browser, who = make_bff(), A.person()
    browser.signed_in(who.sign_in_name, GOOD)
    quota = ratelimit.load_config().policy(throttle.KNOWN_PASSES).quota
    assert quota == 5
    make_it_wait(browser, clock)
    codes = [browser.sign_in(who.sign_in_name, GOOD).status_code for _ in range(quota + 2)]
    assert codes == [200] * quota + [429] * 2


def test_FR_ACC_076_the_limits_per_name_stay(
    make_bff: Callable[..., Any], store: CountingStore, clock: Clock
) -> None:
    """The pair's own wait, and the attempts a minute, hold for a pair that passes as well; the
    failures still count per name, per address and overall."""
    browser, who, other = make_bff(), A.person(), A.person()
    for person in (who, other):
        browser.signed_in(person.sign_in_name, GOOD)
    limiter = ratelimit.get_rate_limiter()
    key = throttle_key(who.sign_in_name)
    ip = limiter.ip_hash(browser.address)
    make_it_wait(browser, clock)
    before = {
        "password": limiter.failures("password", key),
        "sign_in_address": limiter.failures("sign_in_address", ip),
        "sign_in_overall": limiter.failures("sign_in_overall", "all"),
    }
    browser.sign_in(who.sign_in_name, OTHER)
    after = {
        "password": limiter.failures("password", key),
        "sign_in_address": limiter.failures("sign_in_address", ip),
        "sign_in_overall": limiter.failures("sign_in_overall", "all"),
    }
    assert after == {scope: n + 1 for scope, n in before.items()}

    bucket = ratelimit.Bucket(
        limiter.config.policy(throttle.ATTEMPTS), f"{throttle_key(other.sign_in_name)}:{ip}", 10
    )
    assert limiter.check([bucket]).allowed
    assert browser.sign_in(other.sign_in_name, GOOD).status_code == 429


def throttle_key(name: str) -> str:
    from app.identity import accounts

    return accounts.identifier_partition("staff", name)


def test_FR_ACC_076_what_somebody_on_the_same_network_can_learn(
    make_bff: Callable[..., Any], store: CountingStore, clock: Clock, argon: list[str]
) -> None:
    """Written down, so that a change of it is a decision. While the address waits, the first wrong
    password for a name that signed in from here in the last 30 days is 401, and for any other name,
    real or not, 429. The second one is 429 for every name. Nothing can be told between a real name
    that never signed in from here and one that does not exist, and from another address nothing at
    all."""
    browser = make_bff()
    known, real = A.person(), A.person()
    browser.signed_in(known.sign_in_name, GOOD)
    make_it_wait(browser, clock)

    def ask(at: Any, name: str) -> tuple[Any, ...]:
        store.calls.clear()
        argon.clear()
        res = at.sign_in(name, OTHER)
        body = {k: v for k, v in res.json().items() if k != "request_id"}
        return res.status_code, body, list(store.calls), len(argon)

    waiting = ask(browser, real.sign_in_name)
    assert waiting[0] == 429
    assert ask(browser, nobody()) == waiting, "a real name and none: one answer, the same reads"
    first, second = ask(browser, known.sign_in_name), ask(browser, known.sign_in_name)
    assert (first[0], first[3]) == (401, 1), "this is what can be learned"
    assert first[2] == waiting[2], "the same reads before the password is looked at"
    # Its failure made the address wait longer, for everybody alike.
    assert second == ask(browser, nobody())
    assert second[0] == 429

    stranger = make_bff()
    make_it_wait(stranger, clock)
    answers = [ask(stranger, n) for n in (known.sign_in_name, real.sign_in_name, nobody())]
    assert answers[0] == answers[1] == answers[2]
    # Without a wait the answer and the work are one for all, as before.
    fresh = [ask(make_bff(), n) for n in (real.sign_in_name, nobody())]
    assert fresh[0] == fresh[1]


def test_FR_ACC_077_one_persons_wait_is_ended_a_few_times_a_day(
    office: Any,
    make_bff: Callable[..., Any],
    store: CountingStore,
    clock: Clock,
    admin_engine: Engine,
) -> None:
    """An admin who works together with whoever guesses would make the waits worth nothing."""
    person, _ = P.settled(office, make_bff())
    path = f"{USERS}/{person['id']}/sign-in-unlock"
    name = person["credential"]["sign_in_name"]
    quota = ratelimit.load_config().policy(throttle.UNLOCKS).quota
    assert quota == 5
    second = W.add_member(admin_engine, office.tenant_id, ["office_admin"])
    for n in range(quota):
        # Counts are cleared also when nothing is locked yet, so that counts as well.
        who = (office.clerk, second)[n % 2]
        assert office.call("POST", path, who=who).status_code == 200
    guesser = make_bff()
    for _ in range(6):
        guesser.sign_in(name, OTHER)
    assert guesser.sign_in(name, GOOD).status_code == 429
    refused = office.call("POST", path, who=office.owner)
    assert (refused.status_code, refused.json()["code"]) == (429, "sign_in_unlock_limit")
    assert "5 times in the last day" in refused.json()["detail"]
    assert int(refused.headers["Retry-After"]) > 60
    assert len(office.events("auth.login.unlocked")) == quota
    assert guesser.sign_in(name, GOOD).status_code == 429, "still waiting"

    # Nobody else's number, and refused requests cost nothing.
    colleague, _ = P.settled(office, make_bff(), "Synthetic Colleague")
    theirs = f"{USERS}/{colleague['id']}/sign-in-unlock"
    assert office.call("POST", theirs, auth_age_s=3600).status_code == 428
    assert office.call("POST", theirs).status_code == 200
    # A new one-time password still helps at once.
    assert P.change(office, "password-reset", person["id"]).status_code == 200
    clock.advance(86_401)
    assert office.call("POST", path).status_code == 200
