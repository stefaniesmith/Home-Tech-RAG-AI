"""Password hashing and opaque token primitives, independent of HTTP handling."""

import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from hometech.core.limits import TOKEN_BYTES

COOKIE_NAME = "hometech_session"
password_hasher = PasswordHasher()
# Equal-cost verification for an unknown account avoids a quick-exit timing path.
DUMMY_PASSWORD_HASH = password_hasher.hash(secrets.token_urlsafe(TOKEN_BYTES))


def token_hash(token: str) -> str:
    """Hash opaque tokens before persistence; raw credentials never enter token tables."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    """Generate a URL-safe random secret for a session, CSRF token, or invitation."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def verify_password(encoded: str, password: str) -> bool:
    """Verify an Argon2 hash and treat malformed or incorrect credentials as failures."""
    try:
        return password_hasher.verify(encoded, password)
    except VerificationError:
        return False
