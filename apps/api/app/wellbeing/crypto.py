"""Follow-up note text under the school's key (C3; ADR-0062; docs/05 §9).

The optional follow-up note is stored only as AES-256-GCM ciphertext under the school's DEK with
associated data ``tenant_id|sis.wellbeing_referrals|note_ciphertext|<row id>`` (a ciphertext
moved to another row or school fails to decrypt). Plaintext leaves this module only to the
service that shows it to the principal or the designated counsellor; never logged, audited or
sent to an AI provider. :func:`reencrypt_batch` is the re-encryptor for DEK rotation (registered
by ``app.wellbeing.service`` as ``wellbeing_referrals``).
"""

from __future__ import annotations

import uuid
from typing import Final

from sqlalchemy.orm import Session

from app.core.crypto import ciphertext_key_version
from app.students import crypto
from app.wellbeing import repository as repo

TABLE: Final = "sis.wellbeing_referrals"
COLUMN: Final = "note_ciphertext"


def encrypt_note(
    session: Session, text: str | None, referral_id: uuid.UUID
) -> tuple[bytes | None, int | None]:
    if text is None:
        return None, None
    blob, version = crypto.encrypt_value(
        session, text, table=TABLE, column=COLUMN, row_id=referral_id
    )
    return blob, version


def decrypt_note(session: Session, blob: bytes | None, referral_id: uuid.UUID) -> str | None:
    if blob is None:
        return None
    return crypto.decrypt_value(
        session, bytes(blob), table=TABLE, column=COLUMN, row_id=referral_id
    )


def reencrypt_batch(
    session: Session, keyring: crypto.TenantKeyring, target_version: int, limit: int
) -> int:
    """DEK rotation (``app.students.rotation.Reencryptor``): at most ``limit`` notes under
    another key version are re-encrypted to ``target_version`` with the same associated data
    (rows locked, ``SKIP LOCKED``); returns how many."""
    done = 0
    for row in repo.stale_notes(session, target_version, limit):
        raw = row.note_ciphertext
        if raw is None:  # pragma: no cover - the query selects rows with a note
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
        repo.set_note_ciphertext(session, row.id, blob, target_version)
        done += 1
    return done


__all__ = ["COLUMN", "TABLE", "decrypt_note", "encrypt_note", "reencrypt_batch"]
