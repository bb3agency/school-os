"""Production settings with stand-ins at the network edge only (wave P1-1, D108; NFR-PRD-003).

Tests that use this module run the classes staging and production run: the KMS key wrapper and
signer, the S3 stores (virtual-hosted, SSE-KMS, multipart), Amazon SES, the clamd client, the
Cognito token verifiers and the Valkey stores. Nothing is replaced inside the application. What
is replaced is the other end of the wire:

- :class:`FakeAws` answers the HTTP requests the real boto3 clients send, with the shapes AWS
  documents: 12-digit account numbers in ARNs, KMS ciphertext bound to its key and encryption
  context, S3 version ids and XML errors, presigned POST policies that are really checked. boto3
  never opens a socket.
- :class:`Clamd` speaks ``INSTREAM`` on a loopback port.
- :func:`cognito_claims` are the claims of a Cognito user-pool access token.

Synthetic values only (invariant 11): account 111122223333 is AWS's documentation account.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import socketserver
import struct
import threading
import time
import urllib.parse
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import escape

import boto3
import pytest
from botocore.awsrequest import AWSResponse
from botocore.exceptions import EndpointConnectionError, ReadTimeoutError
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ACCOUNT = "111122223333"
REGION = "ap-south-1"
DATA_KEY_ARN = f"arn:aws:kms:{REGION}:{ACCOUNT}:key/7d1f0c52-9f4e-4b7a-8a51-230984617705"
SIGNING_KEY_ARN = f"arn:aws:kms:{REGION}:{ACCOUNT}:key/mrk-1234567890ab4c1d9e0f1a2b3c4d5e6f"
FILES_BUCKET = f"sos-prod-files-{ACCOUNT}"
AUDIT_BUCKET = f"sos-prod-audit-archive-{ACCOUNT}"
FILES_ORIGIN = f"https://{FILES_BUCKET}.s3.{REGION}.amazonaws.com"
STAFF_ISSUER = f"https://cognito-idp.{REGION}.amazonaws.com/{REGION}_Ab1Cd2Ef3"
OPERATOR_ISSUER = f"https://cognito-idp.{REGION}.amazonaws.com/{REGION}_Zy9Xw8Vu7"
# Cognito app client ids are 26 lowercase letters and digits.
STAFF_CLIENT = "4v5j1q2k3l6m7n8p9r0s1t2u3v"
OPERATOR_CLIENT = "7h2k9m4p1q8r5s0t3u6v2w9x4y"
SUPPORT_CLIENT = "1a3b5c7d9e2f4g6h8j0k1l3m5n"
APP_ORIGIN = "https://app.schoolos-synthetic.in"
TLS = "?sslmode=verify-full&sslrootcert=/etc/ssl/rds/global-bundle.pem"
RDS = f"sos-prod.c9akciq32rgf.{REGION}.rds.amazonaws.com:5432/schoolos{TLS}"


def api_environment(**overrides: str | None) -> dict[str, str]:
    """The ``SOS_*`` environment of the shared tier's api/worker tasks (Terraform
    ``modules/shared_platform``), complete and production-shaped. ``None`` removes a name."""
    env: dict[str, str | None] = {
        "AWS_REGION": REGION,
        "SOS_ENV": "prod",
        "SOS_DEPLOYMENT_MODE": "shared",
        "SOS_VERSION": "2026.12.1",
        "SOS_SERVICE_NAME": "api",
        "SOS_LOG_LEVEL": "INFO",
        "SOS_DATABASE_URL": f"postgresql+psycopg://sos_app:Xk2-synthetic-app@{RDS}",
        "SOS_PLATFORM_DATABASE_URL": f"postgresql+psycopg://sos_platform:Qp7-synthetic@{RDS}",
        "SOS_REDIS_URL": (
            "rediss://api:synthetic-valkey-password@master.sos-prod.abc123.aps1.cache.amazonaws.com"
            ":6379/0?ssl_cert_reqs=required"
        ),
        "SOS_SERVICE_TOKEN_KEY": "Zr4synthetic-service-token-key-of-48-characters-x",
        "SOS_TRUSTED_PROXIES": "10.20.0.0/16",
        "SOS_S3_BUCKET_FILES": FILES_BUCKET,
        "SOS_S3_BUCKET_AUDIT": AUDIT_BUCKET,
        "SOS_S3_KMS_KEY_ID": DATA_KEY_ARN,
        "SOS_KEY_WRAPPER": "kms",
        "SOS_KMS_DATA_KEY_ARN": DATA_KEY_ARN,
        "SOS_AUDIT_SIGNING_KEY_ARN": SIGNING_KEY_ARN,
        "SOS_OIDC_ISSUER": STAFF_ISSUER,
        "SOS_OIDC_AUDIENCE": STAFF_CLIENT,
        "SOS_PLATFORM_OIDC_ISSUER": OPERATOR_ISSUER,
        "SOS_PLATFORM_OIDC_AUDIENCE": OPERATOR_CLIENT,
        "SOS_SUPPORT_OIDC_AUDIENCE": SUPPORT_CLIENT,
        "SOS_COGNITO_AUTH_EVENTS_SECRET": "synthetic-cognito-events-secret-0123456789",
        "SOS_BILLING_SUPPLIER_LEGAL_NAME": "Synthetic Supplier Private Limited",
        "SOS_BILLING_SUPPLIER_GSTIN": "37ABCDE1234F1Z5",
        "SOS_BILLING_SUPPLIER_STATE_CODE": "37",
        "SOS_BILLING_SUPPLIER_ADDRESS": "Synthetic Plot 1; Synthetic Road; Vijayawada 520001",
        "SOS_ANTHROPIC_ZDR_CONFIRMED": "false",
        "SOS_AV_SCANNER": "clamav",
        "SOS_CLAMAV_HOST": "clamav",
        "SOS_EMAIL_PROVIDER": "ses",
        "SOS_EMAIL_FROM": "SchoolOS <no-reply@mail.schoolos-synthetic.in>",
        "SOS_EMAIL_APP_URL": APP_ORIGIN,
        "SOS_EMAIL_SES_CONFIGURATION_SET": "sos-prod-email",
    }
    env.update(overrides)
    return {k: v for k, v in env.items() if v is not None}


def set_environment(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
    """Exactly ``env`` and the credentials an ECS task role gives boto3 (with a session token)."""
    for name in list(os.environ):
        if name.startswith(("SOS_", "AWS_")) and name != "SOS_TEST_ADMIN_DATABASE_URL":
            monkeypatch.delenv(name)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "ASIASYNTHETICEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "synthetic-secret-access-key-not-real")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "IQoJsynthetic/session+token==")
    monkeypatch.setenv("AWS_CONFIG_FILE", os.devnull)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", os.devnull)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")


# --- AWS ------------------------------------------------------------------------------------


@dataclass
class _Version:
    id: str
    data: bytes | None
    """``None`` is a delete marker."""
    headers: dict[str, str] = field(default_factory=dict)
    tags: dict[str, str] = field(default_factory=dict)
    at: dt.datetime = field(default_factory=lambda: dt.datetime.now(dt.UTC))

    @property
    def etag(self) -> str:
        return self.headers.get("ETag", "")


class _Raw:
    """The part of a urllib3 response botocore reads (whole bodies and streams)."""

    def __init__(self, data: bytes, broken: bool) -> None:
        self._data = data
        self._broken = broken

    def stream(self, amt: int = 1024, **_: Any) -> Iterator[bytes]:
        while chunk := self.read(amt):
            yield chunk

    def read(self, amt: int | None = None, **_: Any) -> bytes:
        size = len(self._data) if amt is None else amt
        if self._broken:
            if not self._data:
                raise ReadTimeoutError(endpoint_url="https://synthetic")
            self._broken = len(self._data) > size
            chunk, self._data = self._data[:size], self._data[size:]
            self._broken = True
            return chunk
        chunk, self._data = self._data[:size], self._data[size:]
        return chunk

    def close(self) -> None:
        self._data = b""

    def release_conn(self) -> None: ...


class AwsError(Exception):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def _metadata(request: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, value in request.headers.items():
        out[name.lower()] = value.decode() if isinstance(value, bytes) else str(value)
    return out


def _body(request: Any, headers: dict[str, str]) -> bytes:
    raw = request.body
    if hasattr(raw, "read"):
        raw = raw.read()
    data = raw.encode() if isinstance(raw, str) else bytes(raw or b"")
    if "aws-chunked" not in headers.get("content-encoding", ""):
        return data
    out = b""
    while data:
        size, _, data = data.partition(b"\r\n")
        n = int(size.split(b";")[0], 16)
        if n == 0:
            break
        out, data = out + data[:n], data[n + 2 :]
    assert len(out) == int(headers["x-amz-decoded-content-length"])
    return out


type _S3Call = tuple[Any, str, str, dict[str, str], dict[str, str], bytes]
"""Request, bucket, key, query, headers, body."""
type _Answer = tuple[str, tuple[int, dict[str, str], bytes]]
"""Operation, then status, headers and body."""


class FakeAws:
    """KMS, S3 and SES as far as SchoolOS uses them, behind the real boto3 clients."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.emails: list[dict[str, Any]] = []
        self.buckets: dict[str, dict[str, list[_Version]]] = {FILES_BUCKET: {}, AUDIT_BUCKET: {}}
        self._uploads: dict[str, tuple[str, dict[str, str], dict[int, bytes]]] = {}
        self._kek = AESGCM(secrets.token_bytes(32))
        self._signing = ec.generate_private_key(ec.SECP256R1())
        # operation prefix -> what happens instead ("kms.Decrypt" -> AwsError / "timeout")
        self.fail: dict[str, AwsError | str] = {}
        self.refuse_delete: set[str] = set()
        self.break_body: set[str] = set()

    # wiring

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        real: Callable[..., Any] = boto3.session.Session().client

        def client(service: str, *args: Any, **kwargs: Any) -> Any:
            made = real(service, *args, **kwargs)
            made.meta.events.register(f"before-send.{service}", self._send)
            return made

        monkeypatch.setattr(boto3, "client", client)
        monkeypatch.setattr(time, "sleep", lambda _s: None)  # botocore's retry back-off

    def _send(self, request: Any, **_: Any) -> AWSResponse:
        headers = _metadata(request)
        host = urllib.parse.urlsplit(request.url).hostname or ""
        data = _body(request, headers)
        broken = False
        out: dict[str, str] = {}
        status = 200
        try:
            if host == f"kms.{REGION}.amazonaws.com":
                name = "kms." + headers["x-amz-target"].rsplit(".", 1)[1]
                self._trip(name, request.url)
                body = json.dumps(self._kms(name, json.loads(data))).encode()
            elif host == f"email.{REGION}.amazonaws.com":
                self._trip("ses.SendEmail", request.url)
                self.emails.append(json.loads(data))
                body = json.dumps(
                    {"MessageId": f"0109019{secrets.token_hex(4)}{int(time.time())}-a-000000"}
                ).encode()
            else:
                bucket, _dot, rest = host.partition(".")
                assert rest == f"s3.{REGION}.amazonaws.com", f"unexpected host {host}"
                name, (status, out, body) = self._s3(request, bucket, headers, data)
                broken = name == "s3.GetObject" and "*" in self.break_body
        except AwsError as exc:
            kind = "json" if host.startswith(("kms.", "email.")) else "xml"
            status = exc.status
            out = {"x-amzn-ErrorType": exc.code} if kind == "json" else {}
            body = (
                json.dumps({"__type": exc.code, "message": "synthetic"}).encode()
                if kind == "json"
                else b""
                if request.method == "HEAD"
                else f"<Error><Code>{exc.code}</Code><Message>synthetic</Message></Error>".encode()
            )
        out.setdefault("x-amzn-RequestId", str(uuid.uuid4()))
        if "Content-Length" not in out:
            out["Content-Length"] = str(len(body))
        answer: Any = out  # botocore accepts any mapping here
        return AWSResponse(request.url, status, answer, _Raw(body, broken))

    def _trip(self, name: str, url: str) -> None:
        self.calls.append(name)
        failure = self.fail.get(name) or self.fail.get(name.split(".", maxsplit=1)[0] + ".*")
        if isinstance(failure, AwsError):
            raise failure
        if failure == "timeout":
            raise ReadTimeoutError(endpoint_url=url)
        if failure == "unreachable":
            raise EndpointConnectionError(endpoint_url=url)

    # KMS

    @staticmethod
    def _context(payload: dict[str, Any]) -> bytes:
        return json.dumps(payload.get("EncryptionContext", {}), sort_keys=True).encode()

    def _kms(self, name: str, payload: dict[str, Any]) -> dict[str, Any]:
        key = payload["KeyId"]
        if name == "kms.Encrypt":
            assert key == DATA_KEY_ARN
            nonce = secrets.token_bytes(12)
            sealed = self._kek.encrypt(
                nonce, base64.b64decode(payload["Plaintext"]), self._context(payload)
            )
            # A real blob starts with a version byte and carries the key's metadata (about 170
            # bytes for a 32-byte key).
            blob = b"\x01\x02\x02\x00x" + secrets.token_bytes(87) + nonce + sealed
            return {"CiphertextBlob": base64.b64encode(blob).decode(), "KeyId": key}
        if name == "kms.Decrypt":
            if key != DATA_KEY_ARN:
                raise AwsError(400, "IncorrectKeyException")
            blob = base64.b64decode(payload["CiphertextBlob"])
            try:
                plain = self._kek.decrypt(blob[92:104], blob[104:], self._context(payload))
            except Exception as exc:
                raise AwsError(400, "InvalidCiphertextException") from exc
            return {"Plaintext": base64.b64encode(plain).decode(), "KeyId": key}
        assert key == SIGNING_KEY_ARN, f"{name} with {key}"
        if name == "kms.GetPublicKey":
            der = self._signing.public_key().public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            return {"KeyId": key, "PublicKey": base64.b64encode(der).decode()}
        assert name == "kms.Sign"
        assert payload["MessageType"] == "DIGEST"
        sig = self._signing.sign(
            base64.b64decode(payload["Message"]), ec.ECDSA(Prehashed(hashes.SHA256()))
        )
        return {"KeyId": key, "Signature": base64.b64encode(sig).decode()}

    # S3

    def current(self, bucket: str, key: str) -> _Version | None:
        versions = self.buckets[bucket].get(key, [])
        return versions[-1] if versions and versions[-1].data is not None else None

    def keys(self, bucket: str = FILES_BUCKET, prefix: str = "") -> list[str]:
        return sorted(
            k for k in self.buckets[bucket] if k.startswith(prefix) and self.current(bucket, k)
        )

    def _store(
        self,
        bucket: str,
        key: str,
        data: bytes,
        headers: dict[str, str],
    ) -> _Version:
        sse = headers.get("x-amz-server-side-encryption")
        if bucket == FILES_BUCKET:
            # docs/07 §10: every write of the application names the key of the school files.
            assert sse == "aws:kms", f"{key} written without SSE-KMS"
            assert headers["x-amz-server-side-encryption-aws-kms-key-id"] == DATA_KEY_ARN
        out = {
            "ETag": f'"{secrets.token_hex(16)}"',  # with SSE-KMS the ETag is not the MD5
            "Content-Type": headers.get("content-type", "binary/octet-stream"),
            "x-amz-server-side-encryption": sse or "aws:kms",
            "x-amz-server-side-encryption-aws-kms-key-id": DATA_KEY_ARN,
        }
        out.update({k: v for k, v in headers.items() if k.startswith("x-amz-meta-")})
        for name in ("x-amz-object-lock-mode", "x-amz-object-lock-retain-until-date"):
            if name in headers:
                out[name] = headers[name]
        tags = dict(urllib.parse.parse_qsl(headers.get("x-amz-tagging", "")))
        version = _Version(secrets.token_urlsafe(24), data, out, tags)
        self.buckets[bucket].setdefault(key, []).append(version)
        return version

    def _s3(self, request: Any, bucket: str, headers: dict[str, str], data: bytes) -> _Answer:
        if bucket not in self.buckets:
            raise AwsError(404, "NoSuchBucket")
        parts = urllib.parse.urlsplit(request.url)
        key = urllib.parse.unquote(parts.path.lstrip("/"))
        query = dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
        handlers: dict[str, Callable[[_S3Call], _Answer]] = {
            "PUT": self._s3_put,
            "GET": self._s3_get,
            "HEAD": self._s3_get,
            "POST": self._s3_post,
            "DELETE": self._s3_delete,
        }
        handler = handlers[request.method]
        return handler((request, bucket, key, query, headers, data))

    def _find(self, bucket: str, key: str, version_id: str | None = None) -> _Version:
        if version_id is not None:
            for v in self.buckets[bucket].get(key, []):
                if v.id == version_id:
                    return v
            raise AwsError(404, "NoSuchVersion")
        found = self.current(bucket, key)
        if found is None:
            raise AwsError(404, "NoSuchKey")
        return found

    def _s3_put(self, call: _S3Call) -> _Answer:
        request, bucket, key, query, headers, data = call
        if "tagging" in query:
            self._trip("s3.PutObjectTagging", request.url)
            version = self._find(bucket, key, query.get("versionId"))
            pairs = re.findall(r"<Key>(.*?)</Key><Value>(.*?)</Value>", data.decode())
            version.tags = dict(pairs)
            return "s3.PutObjectTagging", (200, {}, b"")
        if "uploadId" in query:
            self._trip("s3.UploadPart", request.url)
            if query["uploadId"] not in self._uploads:
                raise AwsError(404, "NoSuchUpload")
            number = int(query["partNumber"])
            self._uploads[query["uploadId"]][2][number] = data
            return "s3.UploadPart", (200, {"ETag": f'"{secrets.token_hex(16)}"'}, b"")
        if "x-amz-copy-source" in headers:
            self._trip("s3.CopyObject", request.url)
            src_bucket, _, src = urllib.parse.unquote(
                headers["x-amz-copy-source"].lstrip("/")
            ).partition("/")
            source = self._find(src_bucket, src)
            wanted = headers.get("x-amz-copy-source-if-match")
            if wanted is not None and wanted.strip('"') != source.etag.strip('"'):
                raise AwsError(412, "PreconditionFailed")
            made = self._store(bucket, key, source.data or b"", headers)
            body = f"<CopyObjectResult><ETag>{escape(made.etag)}</ETag></CopyObjectResult>"
            return "s3.CopyObject", (200, {"x-amz-version-id": made.id}, body.encode())
        self._trip("s3.PutObject", request.url)
        made = self._store(bucket, key, data, headers)
        return "s3.PutObject", (200, {"ETag": made.etag, "x-amz-version-id": made.id}, b"")

    def _s3_get(self, call: _S3Call) -> _Answer:
        request, bucket, key, query, headers, data = call
        del data
        if "versions" in query:
            self._trip("s3.ListObjectVersions", request.url)
            return "s3.ListObjectVersions", (200, {}, self._list_versions(bucket, query))
        if query.get("list-type") == "2":
            self._trip("s3.ListObjectsV2", request.url)
            after = query.get("start-after", "")
            found = [k for k in self.keys(bucket, query.get("prefix", "")) if k > after]
            rows = "".join(f"<Contents><Key>{escape(k)}</Key></Contents>" for k in found)
            xml = f"<ListBucketResult><IsTruncated>false</IsTruncated>{rows}</ListBucketResult>"
            return "s3.ListObjectsV2", (200, {}, xml.encode())
        name = "s3.HeadObject" if request.method == "HEAD" else "s3.GetObject"
        self._trip(name, request.url)
        try:
            version = self._find(bucket, key, query.get("versionId"))
        except AwsError as exc:
            # The task roles may list a prefix, not the bucket: S3 does not say "not there".
            raise AwsError(403, "AccessDenied") from exc
        body = version.data or b""
        out = {
            **version.headers,
            "x-amz-version-id": version.id,
            "Last-Modified": version.at.strftime("%a, %d %b %Y %H:%M:%S GMT"),
        }
        status = 200
        if m := re.fullmatch(r"bytes=(\d+)-(\d+)", headers.get("range", "")):
            body, status = body[int(m[1]) : int(m[2]) + 1], 206
        out["Content-Length"] = str(len(body))
        return name, (status, out, b"" if name == "s3.HeadObject" else body)

    def _list_versions(self, bucket: str, query: dict[str, str]) -> bytes:
        rows = ""
        for key, versions in sorted(self.buckets[bucket].items()):
            if not key.startswith(query.get("prefix", "")):
                continue
            for v in reversed(versions):
                tag = "DeleteMarker" if v.data is None else "Version"
                rows += (
                    f"<{tag}><Key>{escape(key)}</Key><VersionId>{v.id}</VersionId>"
                    f"<IsLatest>{'true' if v is versions[-1] else 'false'}</IsLatest></{tag}>"
                )
        return (
            f"<ListVersionsResult><IsTruncated>false</IsTruncated>{rows}</ListVersionsResult>"
        ).encode()

    def _delete(self, bucket: str, key: str) -> None:
        self.buckets[bucket].setdefault(key, []).append(_Version(secrets.token_urlsafe(24), None))

    def _s3_post(self, call: _S3Call) -> _Answer:
        request, bucket, key, query, headers, data = call
        if "delete" in query:
            self._trip("s3.DeleteObjects", request.url)
            errors = ""
            for name in re.findall(r"<Key>(.*?)</Key>", data.decode()):
                if name in self.refuse_delete:
                    errors += f"<Error><Key>{escape(name)}</Key><Code>AccessDenied</Code></Error>"
                else:
                    self._delete(bucket, name)
            return "s3.DeleteObjects", (200, {}, f"<DeleteResult>{errors}</DeleteResult>".encode())
        if "uploads" in query:
            self._trip("s3.CreateMultipartUpload", request.url)
            upload = secrets.token_urlsafe(32)
            self._uploads[upload] = (key, headers, {})
            xml = f"<InitiateMultipartUploadResult><UploadId>{upload}</UploadId>"
            return "s3.CreateMultipartUpload", (
                200,
                {},
                (xml + "</InitiateMultipartUploadResult>").encode(),
            )
        self._trip("s3.CompleteMultipartUpload", request.url)
        _, created, chunks = self._uploads.pop(query["uploadId"])
        numbers = [int(n) for n in re.findall(r"<PartNumber>(\d+)</PartNumber>", data.decode())]
        assert numbers == sorted(chunks)
        assert all(len(chunks[n]) >= 5 * 1024 * 1024 for n in numbers[:-1]), "EntityTooSmall"
        made = self._store(bucket, key, b"".join(chunks[n] for n in numbers), created)
        xml = f"<CompleteMultipartUploadResult><ETag>{escape(made.etag)}</ETag>"
        return "s3.CompleteMultipartUpload", (
            200,
            {},
            (xml + "</CompleteMultipartUploadResult>").encode(),
        )

    def _s3_delete(self, call: _S3Call) -> _Answer:
        request, bucket, key, query, headers, data = call
        del headers, data
        if "uploadId" in query:
            self._trip("s3.AbortMultipartUpload", request.url)
            self._uploads.pop(query["uploadId"], None)
            return "s3.AbortMultipartUpload", (204, {}, b"")
        self._trip("s3.DeleteObject", request.url)
        self._delete(bucket, key)
        return "s3.DeleteObject", (204, {}, b"")

    # the browser

    def browser_post(self, url: str, fields: dict[str, str], data: bytes) -> int:
        """A browser's multipart POST with presigned fields: the policy is checked as S3 does."""
        assert url == FILES_ORIGIN + "/"  # the origin the CSP and the bucket's CORS rule allow
        policy = json.loads(base64.b64decode(fields["policy"]))
        if dt.datetime.fromisoformat(policy["expiration"]) <= dt.datetime.now(dt.UTC):
            return 403
        bucket = key = ""
        for condition in policy["conditions"]:
            if isinstance(condition, list):
                assert condition[0] == "content-length-range"
                if not condition[1] <= len(data) <= condition[2]:
                    return 400
                continue
            ((name, value),) = condition.items()
            if name == "bucket":
                bucket = value
            elif fields.get(name) != value:
                return 403
            key = value if name == "key" else key
        assert fields["x-amz-security-token"], "a task role's credentials need their session token"
        self._store(bucket, key, data, {k.lower(): v for k, v in fields.items()})
        return 204

    def browser_get(self, url: str) -> tuple[bytes, dict[str, str]]:
        """A browser following a presigned GET: ``(body, response headers)``."""
        parts = urllib.parse.urlsplit(url)
        assert f"{parts.scheme}://{parts.netloc}" == FILES_ORIGIN
        query = dict(urllib.parse.parse_qsl(parts.query))
        assert query["X-Amz-Security-Token"]
        assert int(query["X-Amz-Expires"]) <= 300
        version = self._find(FILES_BUCKET, urllib.parse.unquote(parts.path.lstrip("/")))
        return version.data or b"", {
            "Content-Type": query["response-content-type"],
            "Content-Disposition": query["response-content-disposition"],
            "Cache-Control": query["response-cache-control"],
        }


# --- clamd ----------------------------------------------------------------------------------


class _ClamdHandler(socketserver.BaseRequestHandler):
    def _exactly(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            part = self.request.recv(n - len(out))
            if not part:
                raise ConnectionError
            out += part
        return out

    def handle(self) -> None:
        with contextlib.suppress(ConnectionError):
            assert self._exactly(10) == b"zINSTREAM\0"
            data = b""
            while size := struct.unpack("!L", self._exactly(4))[0]:
                data += self._exactly(size)
            server: Any = self.server
            server.scanned.append(hashlib.sha256(data).digest())
            self.request.sendall(b"stream: OK\0")


class Clamd(socketserver.ThreadingTCPServer):
    """A clamd that finds every file clean; :attr:`scanned` holds the digests it was given."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _ClamdHandler)
        self.scanned: list[bytes] = []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def port(self) -> int:
        return int(self.server_address[1])


# --- Cognito --------------------------------------------------------------------------------


def cognito_claims(
    issuer: str, client_id: str, subject: str, *, mfa: bool = True, auth_age: int = 30
) -> dict[str, Any]:
    """The claims of a Cognito user-pool access token (with the pre-token Lambda's ``sos:mfa``)."""
    now = int(time.time())
    claims: dict[str, Any] = {
        "sub": subject,
        "iss": issuer,
        "version": 2,
        "client_id": client_id,
        "origin_jti": str(uuid.uuid4()),
        "event_id": str(uuid.uuid4()),
        "token_use": "access",
        "scope": "openid profile email",
        "auth_time": now - auth_age,
        "exp": now + 900,
        "iat": now,
        "jti": str(uuid.uuid4()),
        "username": subject,
    }
    if mfa:
        claims["sos:mfa"] = "true"
    return claims


def digits(text: str) -> int:
    """The longest run of digits in ``text`` (audit summaries refuse 10 and more)."""
    return max((len(m) for m in re.findall(r"\d+", text)), default=0)


def decode_b64url(value: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except binascii.Error:
        return b""
