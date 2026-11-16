"""A register person's phone under the school's key (C3; ADR-0067; docs/05 §9).

Stored only as AES-256-GCM ciphertext under the school's DEK with associated data
``tenant_id|ops.staff_members|phone_ciphertext|<row id>`` (a ciphertext moved to another row or
school fails to decrypt), like guardian phones, plus its last four digits for lists. Plaintext
leaves this module only to the service that shows it to holders of ``staff.manage``; never
logged, audited or sent to an AI provider. :func:`reencrypt_batch` is the re-encryptor for DEK
rotation (registered by ``app.staff.service`` as ``staff_phones``).
"""

from __future__ import annotations

import uuid
from typing import Final

from sqlalchemy.orm import Session

from app.core.crypto import ciphertext_key_version
from app.staff import repository as repo
from app.students import crypto

TABLE: Final = "ops.staff_members"
COLUMN: Final = "phone_ciphertext"


def encrypt_phone(
    session: Session, phone: str | None, staff_id: uuid.UUID
) -> tuple[bytes | None, int | None, str | None]:
    """``(ciphertext, key version, last four digits)``; all ``None`` without a phone."""
    if phone is None:
        return None, None, None
    blob, version = crypto.encrypt_value(
        session, phone, table=TABLE, column=COLUMN, row_id=staff_id
    )
    return blob, version, phone[-4:]


def decrypt_phone(session: Session, blob: bytes | None, staff_id: uuid.UUID) -> str | None:
    if blob is None:
        return None
    return crypto.decrypt_value(session, bytes(blob), table=TABLE, column=COLUMN, row_id=staff_id)


def reencrypt_batch(
    session: Session, keyring: crypto.TenantKeyring, target_version: int, limit: int
) -> int:
    """DEK rotation (``app.students.rotation.Reencryptor``): at most ``limit`` phones under
    another key version are re-encrypted to ``target_version`` with the same associated data
    (rows locked, ``SKIP LOCKED``); returns how many."""
    done = 0
    for row in repo.stale_phones(session, target_version, limit):
        raw = row.phone_ciphertext
        if raw is None:  # pragma: no cover - the query selects rows with a phone
            continue
        blob = bytes(raw)
        if ciphertext_key_version(blob) != target_version:
            blob = crypto.reencrypt_value(
                session,
                blob,
                table=TABLE,
                column=COLUMN,
                row_id=row.id,
                key_version=target_version,
                keyring=keyring,
            )
        repo.set_phone_ciphertext(session, row.id, blob, target_version)
        done += 1
    return done


__all__ = ["COLUMN", "TABLE", "decrypt_phone", "encrypt_phone", "reencrypt_batch"]
