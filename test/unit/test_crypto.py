from __future__ import annotations

import pytest

from core import crypto
from core.errors import CryptoError


def test_header_unlock(password: str) -> None:
    header, key = crypto.make_header_and_key(password)
    assert header["kdf"]["name"] == crypto.KDF_NAME
    assert crypto.unlock_header(header, password) == key


def test_wrong_password(password: str) -> None:
    header = crypto.make_header(password)
    with pytest.raises(CryptoError):
        crypto.unlock_header(header, "wrong-password")


def test_seal_roundtrip(password: str) -> None:
    key = crypto.derive_key(password, crypto.new_salt())
    blob = crypto.seal(key, b"payload")
    assert blob != b"payload"
    assert crypto.open_sealed(key, blob) == b"payload"


def test_tamper_detected(password: str) -> None:
    key = crypto.derive_key(password, crypto.new_salt())
    blob = bytearray(crypto.seal(key, b"payload"))
    blob[-1] ^= 0xFF
    with pytest.raises(CryptoError):
        crypto.open_sealed(key, bytes(blob))


def test_empty_password_rejected() -> None:
    with pytest.raises(CryptoError):
        crypto.derive_key("", crypto.new_salt())
