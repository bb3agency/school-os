"""The AWS clients staging and production use, when AWS answers badly or not at all (wave P1-1,
D108; NFR-PRD-001, NFR-PRD-002, NFR-PRD-004). The real boto3 clients and classes run against the
stand-in of ``tests/prod_support.py``; the whole life of a school on them is
``tests/api/test_journey_production.py``."""

from __future__ import annotations

import base64
import datetime as dt
import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.audit import archive
from app.audit import tasks as audit_tasks
from app.audit.hashing import canonical_bytes
from app.core.config import Settings
from app.core.crypto import (
    CryptoError,
    KeyServiceUnavailable,
    KmsKeyWrapper,
    get_key_wrapper,
    unwrap_bound,
    wrap_bound,
)
from app.core.errors import install_error_handlers
from app.core.middleware import install_middleware
from app.core.s3 import head_object
from app.documents import storage
from app.notifications import email
from app.platform import invoice_storage

TENANT = uuid.UUID("0192a0de-0000-7000-8000-00000000a001")
KEY = f"t/{TENANT}/docs/0192a0de-0000-7000-8000-0000000000f1/v1/original.pdf"
NO_ANSWER = ("timeout", "unreachable")


def _load() -> ModuleType:
    name, path = "sos_test_prod_support", Path(__file__).resolve().parents[1] / "prod_support.py"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


PS = _load()


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Any:
    fake = PS.FakeAws()
    fake.install(monkeypatch)
    PS.set_environment(monkeypatch, PS.api_environment())
    return fake


@pytest.fixture
def settings(aws: Any) -> Settings:
    del aws
    return Settings()


# --- KMS ------------------------------------------------------------------------------------


def test_NFR_PRD_001_kms_wraps_and_unwraps_bound_to_the_school_and_the_row(
    settings: Settings,
) -> None:
    kms = get_key_wrapper(settings)
    assert isinstance(kms, KmsKeyWrapper)
    sealed = wrap_bound(kms, b"s" * 40, tenant_id=TENANT, resource="deployment/1")
    assert unwrap_bound(kms, sealed, tenant_id=TENANT, resource="deployment/1") == b"s" * 40
    for tenant, resource in ((uuid.uuid4(), "deployment/1"), (TENANT, "deployment/2")):
        with pytest.raises(CryptoError):
            unwrap_bound(kms, sealed, tenant_id=tenant, resource=resource)


@pytest.mark.parametrize(
    "failure",
    [
        *NO_ANSWER,
        "ThrottlingException",
        "KMSInternalException",
        "DependencyTimeoutException",
        "AccessDeniedException",
        "KMSInvalidStateException",
        "ExpiredTokenException",
    ],
)
def test_NFR_PRD_001_kms_without_an_answer_is_not_an_unreadable_value(
    aws: Any, settings: Settings, failure: str
) -> None:
    kms = get_key_wrapper(settings)
    wrapped = kms.wrap(b"d" * 32, tenant_id=TENANT)
    outage = failure if failure in NO_ANSWER else PS.AwsError(400, failure)
    aws.fail = {"kms.Decrypt": outage, "kms.Encrypt": outage}
    for call in (kms.unwrap, kms.wrap):
        with pytest.raises(KeyServiceUnavailable) as caught:
            call(wrapped, tenant_id=TENANT)
        assert PS.ACCOUNT not in str(caught.value)  # the code only, never the ARN in the message
    assert not issubclass(KeyServiceUnavailable, CryptoError)
    aws.fail = {}
    assert kms.unwrap(wrapped, tenant_id=TENANT) == b"d" * 32


def test_NFR_PRD_001_the_api_answers_503_when_kms_does_not(settings: Settings) -> None:
    app = FastAPI()
    install_error_handlers(app)
    install_middleware(app, settings)

    @app.get("/api/v1/synthetic")
    def synthetic() -> None:
        raise KeyServiceUnavailable("ThrottlingException")

    res = TestClient(app, raise_server_exceptions=False).get("/api/v1/synthetic")
    assert (res.status_code, res.json()["code"]) == (503, "service_unavailable")
    assert "Throttling" not in res.text


# --- S3 -------------------------------------------------------------------------------------


def _write(store: storage.S3ObjectStore) -> None:
    writer = store.open_writer(KEY, "application/pdf")
    writer.write(b"x")
    writer.close()


STORE_CALLS: dict[str, Any] = {
    "s3.HeadObject": lambda s: s.head(KEY),
    "s3.GetObject": lambda s: s.read_range(KEY, 0, 4),
    "s3.PutObject": lambda s: s.put(KEY, b"x", "application/pdf"),
    "s3.CopyObject": lambda s: s.copy(KEY, KEY + "x", if_match="e", content_type="application/pdf"),
    "s3.DeleteObject": lambda s: s.delete(KEY),
    "s3.ListObjectsV2": lambda s: s.count_prefix(f"t/{TENANT}/"),
    "s3.ListObjectVersions": lambda s: s.discard(KEY),
    "s3.PutObjectTagging": lambda s: s.discard(KEY),
    "s3.DeleteObjects": lambda s: s.delete_prefix(f"t/{TENANT}/docs/"),
    "s3.CreateMultipartUpload": _write,
    "s3.UploadPart": _write,
    "s3.CompleteMultipartUpload": _write,
}


@pytest.mark.parametrize("operation", sorted(STORE_CALLS))
@pytest.mark.parametrize("failure", [*NO_ANSWER, "SlowDown"])
def test_NFR_PRD_002_every_failed_s3_call_is_an_object_store_error(
    aws: Any, settings: Settings, operation: str, failure: str
) -> None:
    """Callers retry an ``ObjectStoreError`` (a person's erasure, a scan) or say "try again". A
    time-out came through as botocore's own exception: the deletion was given up at once."""
    store = storage.build_s3_store(settings)
    store.put(KEY, b"%PDF", "application/pdf")
    aws.fail = {operation: failure if failure in NO_ANSWER else PS.AwsError(503, failure)}
    with pytest.raises(storage.ObjectStoreError):
        STORE_CALLS[operation](store)


def test_NFR_PRD_002_a_body_that_breaks_off_is_an_object_store_error(
    aws: Any, settings: Settings
) -> None:
    store = storage.build_s3_store(settings)
    store.put(KEY, b"x" * 4096, "application/pdf")
    aws.break_body.add("*")
    with pytest.raises(storage.ObjectStoreError):
        list(store.iter_chunks(KEY, 1024))
    opened = store.open(KEY, 1024)
    with pytest.raises(storage.ObjectStoreError):
        list(opened.chunks)


def test_NFR_PRD_002_a_key_s3_refused_to_delete_is_not_counted_as_deleted(
    aws: Any, settings: Settings
) -> None:
    """``DeleteObjects`` answers 200 and lists the refused keys."""
    store = storage.build_s3_store(settings)
    store.put(KEY, b"x", "application/pdf")
    aws.refuse_delete.add(KEY)
    with pytest.raises(storage.ObjectStoreError):
        store.delete_prefix(f"t/{TENANT}/docs/")
    aws.refuse_delete.clear()
    assert store.delete_prefix(f"t/{TENANT}/docs/") == 1


@pytest.mark.parametrize("failure", [*NO_ANSWER, "SlowDown"])
def test_NFR_PRD_002_invoice_files_map_the_same_failures(
    aws: Any, settings: Settings, failure: str
) -> None:
    store = invoice_storage.build_s3_store(settings)
    outage = failure if failure in NO_ANSWER else PS.AwsError(503, failure)
    aws.fail = {"s3.*": outage}
    for call in (
        lambda: store.put("platform/invoices/2026-27/a/b.pdf", b"x"),
        lambda: store.exists("platform/invoices/2026-27/a/b.pdf"),
        lambda: store.delete("platform/invoices/2026-27/a/b.pdf"),
    ):
        with pytest.raises(invoice_storage.InvoiceStoreError):
            call()


# --- HEAD for a key that is not there ---------------------------------------------------------


def test_NFR_PRD_004_a_missing_object_is_missing_although_s3_says_403(
    aws: Any, settings: Settings
) -> None:
    """The task roles may list only a prefix, so S3 does not admit that a key is absent."""
    store = storage.build_s3_store(settings)
    assert store.head(KEY) is None
    assert aws.calls[-2:] == ["s3.HeadObject", "s3.ListObjectsV2"]
    store.put(KEY + ".sig", b"x", "application/pdf")  # a longer key with the same start
    assert store.head(KEY) is None
    assert invoice_storage.build_s3_store(settings).exists("platform/invoices/x.pdf") is False

    # An object that exists and may not be read stays an error, and so does a refused listing.
    store.put(KEY, b"x", "application/pdf")
    denied = PS.AwsError(403, "AccessDenied")
    aws.fail = {"s3.HeadObject": denied}
    with pytest.raises(storage.ObjectStoreError):
        store.head(KEY)
    aws.fail = {"s3.HeadObject": denied, "s3.ListObjectsV2": denied}
    with pytest.raises(storage.ObjectStoreError):
        store.head(KEY + ".absent")
    with pytest.raises(ClientError):
        head_object(audit_tasks.build_s3_client(settings), PS.AUDIT_BUCKET, "t/x")


def test_NFR_PRD_004_the_audit_archive_signs_with_kms_under_object_lock(settings: Settings) -> None:
    """The first archive of a day looks for a key that is not there yet."""
    s3, signer = audit_tasks.build_s3_client(settings), audit_tasks.build_signer(settings)
    key = archive.object_key(TENANT, dt.date(2026, 12, 1))
    assert head_object(s3, settings.s3_bucket_audit, key) is None
    signature = signer.sign(b"manifest")
    document: dict[str, Any] = {
        "manifest": {"algorithm": signer.algorithm, "key_id": signer.key_id},
        "signature": base64.b64encode(signature).decode(),
    }
    assert archive._signature_ok(document, signer) is False  # signed another message
    body = canonical_bytes(document["manifest"])
    document["signature"] = base64.b64encode(signer.sign(body)).decode()
    assert archive._signature_ok(document, signer)


# --- SES ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        ("unreachable", email.EmailUnavailable),
        ("timeout", email.EmailOutcomeUnknown),
        ("TooManyRequestsException", email.EmailUnavailable),
        ("MessageRejected", email.EmailRejected),
    ],
)
def test_NFR_PRD_002_ses_failures_are_retried_or_final_and_name_no_address(
    aws: Any, settings: Settings, failure: str, expected: type[Exception]
) -> None:
    sender = email.SesEmailSender(
        email._ses_client(settings),
        sender=settings.email_from or "",
        configuration_set=settings.email_ses_configuration_set,
    )
    message = email.EmailMessage(
        to="staff@example.test",
        subject="S",
        text="T",
        template_key="invitation.staff",
        language="en",
    )
    assert sender.send(message).startswith("0109019")
    assert aws.emails[0]["EmailTags"] == [{"Name": "template", "Value": "invitation-staff"}]
    aws.fail = {
        "ses.*": failure if failure in NO_ANSWER else PS.AwsError(400, failure),
    }
    with pytest.raises(expected) as caught:
        sender.send(message)
    assert type(caught.value) is expected
    assert "example.test" not in str(caught.value)
