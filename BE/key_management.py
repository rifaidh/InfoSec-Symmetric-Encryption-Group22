"""Key-management primitives for temporary bank-review copies.

Customer-owned files continue to use Hooks/ciphers. This module handles only
the separate, short-lived copies prepared for account-application review.
"""
import base64
import hashlib
import hmac
import json
import os
import re

from Crypto.Cipher import AES, PKCS1_OAEP
from Crypto.Hash import SHA256
from Crypto.PublicKey import RSA
from Crypto.Random import get_random_bytes


PRIVATE_MAGIC = b"RPK1"
REVIEW_MAGIC = b"RVD1"
PACKAGE_VERSION = 1
DEK_BYTES = 32
NONCE_BYTES = 12
TAG_BYTES = 16
MAX_PACKAGE_BYTES = 32 * 1024


class KeyManagementError(ValueError):
    """Invalid key, package, or encrypted review document."""


def _secret_key() -> bytes:
    value = os.environ.get("BANK_REVIEW_KEY_ENCRYPTION_KEY", "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise KeyManagementError(
            "BANK_REVIEW_KEY_ENCRYPTION_KEY must be 64 hexadecimal characters"
        )
    for other_name in ("MASTER_KEY", "LOOKUP_KEY"):
        other_value = os.environ.get(other_name, "").strip()
        if other_value and hmac.compare_digest(value.lower(), other_value.lower()):
            raise KeyManagementError(
                "Reviewer key-encryption secret must differ from " + other_name
            )
    return bytes.fromhex(value)


def _private_aad(admin_id: int, key_id: str) -> bytes:
    return f"ruang-admin-private-v1|{admin_id}|{key_id}".encode()


def generate_admin_keypair(admin_id: int, key_id: str):
    """Return public PEM and AES-GCM encrypted private PEM."""
    secret = _secret_key()
    key = RSA.generate(3072)
    public_pem = key.public_key().export_key(format="PEM")
    private_pem = key.export_key(format="PEM")
    nonce = get_random_bytes(NONCE_BYTES)
    cipher = AES.new(secret, AES.MODE_GCM, nonce=nonce)
    cipher.update(_private_aad(admin_id, key_id))
    ciphertext, tag = cipher.encrypt_and_digest(private_pem)
    return public_pem, PRIVATE_MAGIC + nonce + tag + ciphertext


def load_admin_private_key(encrypted_blob: bytes, admin_id: int, key_id: str):
    if not encrypted_blob.startswith(PRIVATE_MAGIC) or len(encrypted_blob) < 32:
        raise KeyManagementError("Encrypted reviewer private key has invalid format")
    nonce = encrypted_blob[4:16]
    tag = encrypted_blob[16:32]
    ciphertext = encrypted_blob[32:]
    cipher = AES.new(_secret_key(), AES.MODE_GCM, nonce=nonce)
    cipher.update(_private_aad(admin_id, key_id))
    try:
        private_pem = cipher.decrypt_and_verify(ciphertext, tag)
        return RSA.import_key(private_pem)
    except (ValueError, IndexError) as exc:
        raise KeyManagementError("Could not unlock reviewer private key") from exc


def new_dek() -> bytes:
    return get_random_bytes(DEK_BYTES)


def encrypt_review_document(dek: bytes, plaintext: bytes, *, application_id: int,
                            user_id: int, kind: str) -> bytes:
    nonce = get_random_bytes(NONCE_BYTES)
    aad = f"ruang-review-v{PACKAGE_VERSION}|{application_id}|{user_id}|{kind}".encode()
    cipher = AES.new(dek, AES.MODE_GCM, nonce=nonce)
    cipher.update(aad)
    ciphertext, tag = cipher.encrypt_and_digest(plaintext)
    return REVIEW_MAGIC + nonce + tag + ciphertext


def decrypt_review_document(dek: bytes, blob: bytes, *, application_id: int,
                            user_id: int, kind: str) -> bytes:
    if len(blob) < len(REVIEW_MAGIC) + NONCE_BYTES + TAG_BYTES:
        raise KeyManagementError("Encrypted review document is incomplete")
    if not blob.startswith(REVIEW_MAGIC):
        raise KeyManagementError("Unknown review document format")
    offset = len(REVIEW_MAGIC)
    nonce = blob[offset:offset + NONCE_BYTES]
    tag = blob[offset + NONCE_BYTES:offset + NONCE_BYTES + TAG_BYTES]
    ciphertext = blob[offset + NONCE_BYTES + TAG_BYTES:]
    aad = f"ruang-review-v{PACKAGE_VERSION}|{application_id}|{user_id}|{kind}".encode()
    cipher = AES.new(dek, AES.MODE_GCM, nonce=nonce)
    cipher.update(aad)
    try:
        return cipher.decrypt_and_verify(ciphertext, tag)
    except ValueError as exc:
        raise KeyManagementError("Review document integrity check failed") from exc


def wrap_dek(public_pem: bytes, dek: bytes) -> bytes:
    try:
        key = RSA.import_key(public_pem)
        return PKCS1_OAEP.new(key, hashAlgo=SHA256).encrypt(dek)
    except (ValueError, TypeError) as exc:
        raise KeyManagementError("Could not wrap application key") from exc


def unwrap_dek(private_key, wrapped_dek: bytes) -> bytes:
    try:
        dek = PKCS1_OAEP.new(private_key, hashAlgo=SHA256).decrypt(wrapped_dek)
    except (ValueError, TypeError) as exc:
        raise KeyManagementError("Could not unwrap application key") from exc
    if len(dek) != DEK_BYTES:
        raise KeyManagementError("Unwrapped application key has invalid length")
    return dek


def make_key_package(application_id: int, key_id: str, wrapped_dek: bytes) -> bytes:
    package = {
        "format": "ruang-account-review-key",
        "version": PACKAGE_VERSION,
        "application_id": application_id,
        "key_id": key_id,
        "algorithm": "RSA-OAEP-SHA256",
        "key_encryption": "AES-256-GCM",
        "wrapped_dek": base64.b64encode(wrapped_dek).decode("ascii"),
        "fingerprint": hashlib.sha256(wrapped_dek).hexdigest(),
    }
    return json.dumps(package, separators=(",", ":"), sort_keys=True).encode("utf-8")


def parse_key_package(raw: bytes) -> dict:
    if not raw or len(raw) > MAX_PACKAGE_BYTES:
        raise KeyManagementError("Key package is empty or too large")
    try:
        package = json.loads(raw.decode("utf-8"))
        if not isinstance(package, dict):
            raise ValueError("package must be an object")
        allowed = {
            "format", "version", "application_id", "key_id", "algorithm",
            "key_encryption", "wrapped_dek", "fingerprint",
        }
        if set(package) != allowed:
            raise ValueError("unexpected package fields")
        if package.get("format") != "ruang-account-review-key":
            raise ValueError("unknown format")
        if package.get("version") != PACKAGE_VERSION:
            raise ValueError("unsupported version")
        app_id = package.get("application_id")
        key_id = package.get("key_id")
        if not isinstance(app_id, int) or isinstance(app_id, bool) or app_id < 1:
            raise ValueError("invalid application id")
        if not isinstance(key_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", key_id):
            raise ValueError("invalid key id")
        wrapped = base64.b64decode(package.get("wrapped_dek", ""), validate=True)
        fingerprint = package.get("fingerprint", "")
        expected = hashlib.sha256(wrapped).hexdigest()
        if not hmac.compare_digest(str(fingerprint), expected):
            raise ValueError("fingerprint mismatch")
        if package.get("algorithm") != "RSA-OAEP-SHA256":
            raise ValueError("unsupported wrapping algorithm")
        if package.get("key_encryption") != "AES-256-GCM":
            raise ValueError("unsupported data encryption algorithm")
        return {
            "application_id": app_id,
            "key_id": key_id,
            "wrapped_dek": wrapped,
            "fingerprint": expected,
        }
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError) as exc:
        raise KeyManagementError("Invalid key package") from exc
