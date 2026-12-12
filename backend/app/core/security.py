import base64
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import bcrypt
import jwt
from cryptography.fernet import Fernet

from app.core.config import get_settings


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against its bcrypt hash."""
    return bcrypt.checkpw(
        plain_password.encode("utf-8"),
        hashed_password.encode("utf-8"),
    )


def create_access_token(
    subject: str,
    *,
    workspace_id: str,
    role: str,
    token_version: int = 1,
    expires_delta: timedelta | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """Create a signed JWT access token containing user id, workspace_id, role, and version."""
    settings = get_settings()
    now = datetime.now(UTC)
    expire = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.jwt_access_token_expire_minutes)
    )
    payload: dict[str, Any] = {
        "sub": subject,
        "workspace_id": workspace_id,
        "role": role,
        "token_version": token_version,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def hash_invite_token(raw_token: str) -> str:
    """Return deterministic SHA-256 hex digest of an invitation token for storage."""
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a signed JWT access token."""
    settings = get_settings()
    return jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
    )


def _get_fernet() -> Fernet:
    """Return a Fernet instance from TOKEN_ENCRYPTION_KEY (or derive a 32-byte key)."""
    settings = get_settings()
    raw_key = settings.token_encryption_key.strip()
    if raw_key:
        try:
            return Fernet(raw_key.encode("utf-8"))
        except ValueError:
            digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
            return Fernet(base64.urlsafe_b64encode(digest))
    digest = hashlib.sha256(settings.jwt_secret_key.encode("utf-8")).digest()
    derived = base64.urlsafe_b64encode(digest)
    return Fernet(derived)


def encrypt_secret(plaintext: str) -> str:
    """Encrypt OAuth connector tokens before persisting to PostgreSQL."""
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt OAuth connector tokens from PostgreSQL."""
    return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def create_oauth_state_token(
    *,
    workspace_id: str,
    user_id: str,
    source_type: str,
    connection_id: str,
    expires_minutes: int = 10,
) -> str:
    """Create a signed, short-lived OAuth state token for CSRF protection."""
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "purpose": "oauth_state",
        "nonce": str(uuid4()),
        "workspace_id": workspace_id,
        "user_id": user_id,
        "source_type": source_type,
        "connection_id": connection_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def verify_oauth_state_token(state_token: str, *, expected_source_type: str) -> dict[str, Any]:
    """Validate OAuth CSRF state signature, expiry, and source type."""
    settings = get_settings()
    claims = jwt.decode(
        state_token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
    )
    if claims.get("purpose") != "oauth_state":
        raise ValueError("Invalid OAuth state purpose")
    if claims.get("source_type") != expected_source_type:
        raise ValueError("OAuth state source_type mismatch")
    if not claims.get("workspace_id") or not claims.get("connection_id"):
        raise ValueError("OAuth state missing required workspace or connection claims")
    return claims
