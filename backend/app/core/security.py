"""Password hashing and opaque-token helpers (sessions now, upload links later)."""

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()  # argon2id with the library's current recommended parameters


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Return True only for a matching password. Never raises on a bad/foreign hash."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def generate_token(nbytes: int = 32) -> str:
    """URL-safe random token (256 bits). Show it once; store only its hash."""
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """SHA-256 hex digest. Fast hashing is fine here because tokens are high-entropy random
    values, unlike passwords, so there is nothing to brute-force."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def derive_csrf_token(session_token: str, secret_key: str) -> str:
    """CSRF token bound to one session: HMAC(secret_key, session_token).

    Stateless (nothing extra to store) and unguessable without the server secret, so a
    forged cross-site request cannot supply it. The browser app reads it from /auth/me
    and sends it in the X-CSRF-Token header on every state-changing request.
    """
    return hmac.new(secret_key.encode(), session_token.encode(), hashlib.sha256).hexdigest()


def tokens_match(a: str, b: str) -> bool:
    """Constant-time comparison (avoids leaking how many leading characters matched)."""
    return hmac.compare_digest(a.encode(), b.encode())


MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128


def validate_new_password(password: str) -> None:
    """Policy for *new* passwords: length over composition rules. Raises ValueError."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_LENGTH} characters long")
