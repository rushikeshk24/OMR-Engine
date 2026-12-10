from datetime import timedelta

import jwt
import pytest

from app.core.security import (
    create_access_token,
    decode_access_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    verify_password,
)


def test_password_hashing_and_verification() -> None:
    hashed = hash_password("OrgMind-Secret-Pass!")
    assert hashed != "OrgMind-Secret-Pass!"
    assert verify_password("OrgMind-Secret-Pass!", hashed) is True
    assert verify_password("wrong-password", hashed) is False


def test_jwt_create_decode_and_expiry() -> None:
    token = create_access_token(
        "user_123",
        workspace_id="ws_abc",
        role="Admin",
        expires_delta=timedelta(minutes=5),
    )
    claims = decode_access_token(token)
    assert claims["sub"] == "user_123"
    assert claims["workspace_id"] == "ws_abc"
    assert claims["role"] == "Admin"

    expired = create_access_token(
        "user_123",
        workspace_id="ws_abc",
        role="Admin",
        expires_delta=timedelta(seconds=-10),
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(expired)


def test_fernet_secret_encryption_roundtrip() -> None:
    raw = "xoxb-oauth-token-example"
    ciphertext = encrypt_secret(raw)
    assert ciphertext != raw
    assert decrypt_secret(ciphertext) == raw
