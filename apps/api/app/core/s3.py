"""``HeadObject`` as the roles of staging and production see it (NFR-PRD-004).

S3 answers ``HeadObject`` for a key that does not exist with 404 only when the caller may list the
whole bucket, and with 403 otherwise (Amazon S3 API reference, HeadObject, "Permissions"). Our
task roles may list one prefix at a time (``s3:prefix`` condition), so "not there" arrives as
403. Locally and in CI it is a 404.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

_ABSENT = frozenset({"404", "NoSuchKey", "NotFound"})
_FORBIDDEN = frozenset({"403", "AccessDenied", "Forbidden"})


def head_object(client: Any, bucket: str, key: str) -> dict[str, Any] | None:
    """The ``HeadObject`` answer, or ``None`` when there is no such object. A 403 is checked with
    a listing of exactly this key (allowed by the role's condition): an object that exists and
    may not be read, or a listing that is refused too, stays the error it is."""
    try:
        response: dict[str, Any] = client.head_object(Bucket=bucket, Key=key)
        return response
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if code in _ABSENT:
            return None
        if code not in _FORBIDDEN:
            raise
        page = client.list_objects_v2(Bucket=bucket, Prefix=key, MaxKeys=1)
        # Keys are listed in order, and the key itself sorts before every longer one.
        if any(o.get("Key") == key for o in page.get("Contents", [])):
            raise
        return None


__all__ = ["head_object"]
