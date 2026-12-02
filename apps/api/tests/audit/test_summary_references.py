"""References made of hashes and key names that go into audit summaries (Invariant 5, FR-AUD-001).

The summary check refuses runs of 10+ digits and anything ``redact`` would mask, so a plain hex
hash is refused now and then (about 3% of 16-hex values), which failed the audited action with a
500. Producers write such references without digits; the check itself stays as strict as it is.
"""

from __future__ import annotations

import random
import uuid

import pytest
from pydantic import SecretStr

from app.audit.schemas import LONG_DIGIT_RUN_RE, SummaryError, sanitize_summary
from app.breakglass import service as breakglass
from app.core import ratelimit
from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper, key_reference
from app.core.redaction import hex_as_letters
from app.dq import calendar as cal

KMS_ARN = "arn:aws:kms:ap-south-1:111122223333:key/0192a3b4-c5d6-7e8f-9012-3456789abcde"


def _wrapper_with_a_number_like_key_id() -> LocalDevKeyWrapper:
    """The first local key wrapper whose fingerprint has 10 digits in a row."""
    for n in range(2000):
        wrapper = LocalDevKeyWrapper(
            Settings(
                env=Environment.CI,
                key_wrapper=KeyWrapperKind.LOCAL_DEV,
                local_dev_master_key=SecretStr(f"synthetic-master-key-for-audit-tests-{n:06d}"),
            )
        )
        if LONG_DIGIT_RUN_RE.search(wrapper.key_id):
            return wrapper
    raise AssertionError("no such key in the range")  # pragma: no cover


def test_FR_AUD_001_a_raw_hash_is_still_refused() -> None:
    with pytest.raises(SummaryError):
        sanitize_summary({"ref": "ab12345678901234"})


def test_FR_AUD_001_hex_as_letters_never_reads_as_a_number() -> None:
    rng = random.Random(1)
    assert hex_as_letters("0123456789abcdef") == "abcdefghijklmnop"
    values = {hex_as_letters(rng.randbytes(8).hex()) for _ in range(2000)}
    assert len(values) == 2000  # one to one
    for value in values:
        assert sanitize_summary({"ref": value}) == {"ref": value}


def test_SEC_012_key_reference_names_the_key_without_the_account_number() -> None:
    assert key_reference(KMS_ARN) == "kms:ap-south-1:key/0192a3b4-c5d6-7e8f-9012-3456789abcde"
    multi = "arn:aws:kms:ap-south-1:111122223333:key/mrk-12345678901234567890123456789012"
    assert key_reference(multi) == "kms:ap-south-1:key/mrk-12345678-9012-3456-7890-123456789012"
    alias = "arn:aws:kms:ap-south-1:111122223333:alias/schoolos-prod-data"
    assert key_reference(alias) == "kms:ap-south-1:alias/schoolos-prod-data"
    for value in (KMS_ARN, multi, alias, _wrapper_with_a_number_like_key_id().key_id):
        ref = key_reference(value)
        assert sanitize_summary({"key_id": ref}) == {"key_id": ref}


def test_ADR_0023_session_reference_is_always_accepted() -> None:
    """``breakglass.session_started`` carries a hash of the IdP session."""
    refs = {breakglass._session_ref(f"synthetic-session-{n}") for n in range(2000)}
    assert len(refs) == 2000
    for ref in refs:
        assert ref is not None
        assert len(ref) == 16
        assert sanitize_summary({"session_ref": ref}) == {"session_ref": ref}


def test_FR_CERT_024_address_hash_is_always_accepted() -> None:
    """``certificate.verified_publicly`` carries ``ip_hash``: an unlucky address got a 500 on
    every certificate check."""
    limiter = ratelimit.RateLimiter(ratelimit.load_config(), ratelimit.InMemoryRateLimitStore())
    hashes = {limiter.ip_hash(f"198.51.{a}.{b}") for a in range(8) for b in range(250)}
    assert len(hashes) == 2000
    for value in hashes:
        assert len(value) == 16
        assert sanitize_summary({"ip_hash": value}) == {"ip_hash": value}


def test_FR_RDY_005_own_event_key_is_always_accepted() -> None:
    """``readiness.calendar.*`` carries the event key: digits in the label joined to a hash suffix
    of digits read as an Aadhaar or mobile number."""
    rng = random.Random(5)
    labels = ("SSC list 2026-27", "Round 9876", "Call 98765 43210", "Meeting")
    for _ in range(3000):
        salt = uuid.UUID(bytes=b"\0" * 13 + bytes.fromhex(f"{rng.randrange(10**6):06d}"))
        for label in labels:
            key = cal.own_event_key(label, salt=salt)
            assert sanitize_summary({"event_key": key}) == {"event_key": key}
