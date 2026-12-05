"""密钥派生与清单加解密（PBKDF2-HMAC-SHA256 + AES-256-GCM）。"""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from core.errors import CryptoError

KDF_NAME = "PBKDF2-HMAC-SHA256"
KDF_ITERATIONS = 600_000
SALT_BYTES = 16
NONCE_BYTES = 12
KEY_BYTES = 32
AAD = b"cfm-manifest-v1"
VERIFIER_TEXT = b"cfm-verifier-v1"


def new_salt() -> bytes:
    return os.urandom(SALT_BYTES)


def derive_key(password: str, salt: bytes, iterations: int = KDF_ITERATIONS) -> bytes:
    if not password:
        raise CryptoError("密码不能为空")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=KEY_BYTES,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(password.encode("utf-8"))


def seal(key: bytes, plaintext: bytes, aad: bytes = AAD) -> bytes:
    """返回 nonce(12) || ciphertext+tag。"""
    nonce = os.urandom(NONCE_BYTES)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def open_sealed(key: bytes, blob: bytes, aad: bytes = AAD) -> bytes:
    nonce, ciphertext = blob[:NONCE_BYTES], blob[NONCE_BYTES:]
    if len(nonce) != NONCE_BYTES or not ciphertext:
        raise CryptoError("密文格式非法")
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, aad)
    except Exception as exc:  # cryptography 抛 InvalidTag
        raise CryptoError("密码错误或清单已损坏") from exc


def make_header_and_key(password: str) -> tuple[dict, bytes]:
    salt = new_salt()
    key = derive_key(password, salt)
    header = {
        "kdf": {
            "name": KDF_NAME,
            "iterations": KDF_ITERATIONS,
            "salt": base64.b64encode(salt).decode("ascii"),
        },
        "verifier": base64.b64encode(seal(key, VERIFIER_TEXT)).decode("ascii"),
    }
    return header, key


def make_header(password: str) -> dict:
    header, _ = make_header_and_key(password)
    return header


def unlock_header(header: dict, password: str) -> bytes:
    if not password:
        raise CryptoError("需要密码才能读取清单")
    try:
        kdf = header["kdf"]
        salt = base64.b64decode(kdf["salt"])
        iterations = int(kdf["iterations"])
        verifier = base64.b64decode(header["verifier"])
    except (KeyError, TypeError, ValueError) as exc:
        raise CryptoError("清单头部格式非法") from exc
    if kdf.get("name") != KDF_NAME:
        raise CryptoError(f"不支持的 KDF: {kdf.get('name')!r}")
    key = derive_key(password, salt, iterations)
    if open_sealed(key, verifier) != VERIFIER_TEXT:
        raise CryptoError("密码错误")
    return key
