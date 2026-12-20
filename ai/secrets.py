from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from config import credential_secret


def _fernet() -> Fernet | None:
    secret = credential_secret()
    if not secret:
        return None
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_secret(value: str) -> str:
    if not value or value.startswith("enc:v1:"):
        return value
    fernet = _fernet()
    if fernet is None:
        return value
    token = fernet.encrypt(value.encode("utf-8")).decode("ascii")
    return f"enc:v1:{token}"


def decrypt_secret(value: str) -> str:
    if not value or not value.startswith("enc:v1:"):
        return value
    fernet = _fernet()
    if fernet is None:
        raise RuntimeError(
            "CREDENTIAL_SECRET is required to decrypt stored secrets"
        )
    try:
        return fernet.decrypt(value[len("enc:v1:") :].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise RuntimeError(
            "failed to decrypt stored secret (CREDENTIAL_SECRET changed?)"
        ) from exc
