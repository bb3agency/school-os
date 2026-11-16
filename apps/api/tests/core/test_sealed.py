"""Sealed envelopes (ADR-0070 decision 3; FR-MSG-093; SEC-053): what the relay stores opens
only with the host's private key and only in its own place. No database."""

from __future__ import annotations

import pytest

from app.core import sealed

AAD = b"sos-wa-relay|deployment|envelope"


def test_SEC_053_round_trip_and_fresh_ciphertext_each_time() -> None:
    private = sealed.generate_private_key()
    public = sealed.public_key_of(private)
    body = b'{"object":"whatsapp_business_account","synthetic":"919000000000"}'
    one, two = sealed.seal(public, body, AAD), sealed.seal(public, body, AAD)
    assert one != two  # a fresh ephemeral key and nonce per envelope
    assert body not in one
    assert b"919000000000" not in one
    assert sealed.open_sealed(private, one, AAD) == body
    assert sealed.open_sealed(private, two, AAD) == body


def test_SEC_053_the_sender_cannot_open_without_the_private_key() -> None:
    private = sealed.generate_private_key()
    blob = sealed.seal(sealed.public_key_of(private), b"synthetic", AAD)
    with pytest.raises(sealed.SealedError, match="does_not_open"):
        sealed.open_sealed(sealed.generate_private_key(), blob, AAD)


def test_SEC_053_an_envelope_moved_to_another_place_does_not_open() -> None:
    private = sealed.generate_private_key()
    blob = sealed.seal(sealed.public_key_of(private), b"synthetic", AAD)
    with pytest.raises(sealed.SealedError):
        sealed.open_sealed(private, blob, b"sos-wa-relay|deployment|other-envelope")


@pytest.mark.parametrize("position", [0, 1, 40, -1])
def test_SEC_053_tampering_is_detected(position: int) -> None:
    private = sealed.generate_private_key()
    blob = bytearray(sealed.seal(sealed.public_key_of(private), b"synthetic body", AAD))
    blob[position] ^= 0x01
    with pytest.raises(sealed.SealedError):
        sealed.open_sealed(private, bytes(blob), AAD)


def test_SEC_053_malformed_input_and_bad_keys_are_refused() -> None:
    private = sealed.generate_private_key()
    with pytest.raises(sealed.SealedError, match="malformed"):
        sealed.open_sealed(private, b"\x01short", AAD)
    with pytest.raises(sealed.SealedError, match="bad_public_key"):
        sealed.seal(b"\x00" * 31, b"x", AAD)
    with pytest.raises(sealed.SealedError, match="bad_private_key"):
        sealed.public_key_of(b"\x00" * 5)
    with pytest.raises(sealed.SealedError):
        sealed.b64decode("***")


def test_SEC_053_fingerprint_is_stable_and_short() -> None:
    public = sealed.public_key_of(sealed.generate_private_key())
    fp = sealed.fingerprint(public)
    assert fp == sealed.fingerprint(public)
    assert len(fp) == 19
    assert all(c in "0123456789abcdef-" for c in fp)
    assert sealed.b64decode(sealed.b64encode(public)) == public
    assert len(sealed.b64encode(public)) == 43


def test_NFR_SEC_013_display_fingerprint_never_looks_like_a_number() -> None:
    """The shown form passes the audit summary check for every key, including hex forms the
    redactor reads as an Aadhaar or mobile number (the stored form stays hex)."""
    import random

    from app.audit.schemas import _clean_string

    assert sealed.display_fingerprint("4f27-3263-5119-8613") == "gvdk-fdjf-hccn-mjcf"
    rng = random.Random(13)
    for _ in range(3000):
        fp = sealed.fingerprint(sealed.public_key_of(rng.randbytes(32)))
        shown = sealed.display_fingerprint(fp)
        assert len(shown) == 19
        assert not any(c.isdigit() for c in shown)
        assert _clean_string(shown, "key_fingerprint") == shown
