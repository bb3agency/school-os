"""The audit events of a school's encryption keys name the key in a form the audit summary check
always accepts (FR-TEN-003, SEC-012, FR-AUD-001). The checks of the form itself are in
``tests/audit/test_summary_references.py``."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.audit.schemas import LONG_DIGIT_RUN_RE
from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper, key_reference
from app.core.db import tenant_session
from app.tenancy import service as tenancy

from .conftest import MakeTenant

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


class _Kms:
    """A wrapper that names its key as KMS does; the wrapping itself is the local one."""

    def __init__(self, inner: LocalDevKeyWrapper) -> None:
        self.key_id = KMS_ARN
        self.wrap = inner.wrap
        self.unwrap = inner.unwrap


@pytest.mark.db
@pytest.mark.parametrize("kind", ["kms", "local_dev"])
def test_FR_TEN_003_school_keys_are_created_rotated_and_audited(
    make_tenant: MakeTenant, admin_engine: Engine, kind: str
) -> None:
    """Staging and production use a KMS ARN, whose account number is 12 digits: creating a
    school's first key (and so every provisioning) failed on its own audit event."""
    local = _wrapper_with_a_number_like_key_id()
    wrapper: Any = _Kms(local) if kind == "kms" else local
    tenant_id = make_tenant("provisioning")
    version, key_id = tenancy.initialise_tenant(tenant_id, wrapper=wrapper)
    assert (version, key_id) == (1, wrapper.key_id)  # the stored reference stays exact
    with admin_engine.begin() as c:
        c.execute(text("UPDATE core.tenants SET status = 'active' WHERE id = :t"), {"t": tenant_id})
    with tenant_session(tenant_id) as s:
        tenancy.create_key_version(s, tenant_id, wrapper=wrapper)
        events = s.execute(
            text(
                "SELECT action, summary->>'key_id' AS key_id FROM audit.events "
                "WHERE action IN ('tenant.key.created', 'tenant.key.rotated') ORDER BY seq"
            )
        ).all()
    assert [(e.action, e.key_id) for e in events] == [
        ("tenant.key.created", key_reference(wrapper.key_id)),
        ("tenant.key.rotated", key_reference(wrapper.key_id)),
    ]
