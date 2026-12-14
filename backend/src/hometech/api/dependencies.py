"""Request-scoped authorization, CSRF checks, database sessions, and throttling."""

import secrets
import time
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import case, delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from hometech.core.limits import RATE_RETENTION_WINDOWS, RATE_WINDOW_SECONDS
from hometech.core.security import COOKIE_NAME, token_hash
from hometech.db.models import AuthRateLimit
from hometech.services.auth import AuthContext, authenticate
from hometech.services.errors import ApplicationError


def get_db(request: Request) -> Iterator[Session]:
    """Close the request session and roll back uncommitted work on exit."""
    with Session(request.app.state.engine, expire_on_commit=False) as session:
        yield session


Database = Annotated[Session, Depends(get_db)]


def require_origin(request: Request) -> None:
    """Reject browser mutations whose Origin is outside the configured application origins."""
    origin = request.headers.get("origin")
    if origin not in request.app.state.settings.app_origins:
        raise ApplicationError(403, "This request must come from the application.")


def get_context(request: Request, db: Database) -> AuthContext:
    """Resolve the request cookie against current session and household membership."""
    return authenticate(db, request.cookies.get(COOKIE_NAME))


CurrentUser = Annotated[AuthContext, Depends(get_context)]


def require_csrf(
    request: Request, context: CurrentUser, _: Annotated[None, Depends(require_origin)]
) -> None:
    """Require an allowed Origin and compare the session CSRF secret in constant time."""
    token = request.headers.get("x-csrf-token", "")
    if not secrets.compare_digest(token.encode(), context.csrf_token.encode()):
        raise ApplicationError(
            403, "Your security token is missing or invalid. Refresh and try again."
        )


def throttle(
    request: Request, db: Session, action: str, limit: int, *, identity: str | None = None
) -> None:
    # Never trust a user-supplied forwarding header; use the server's client address.
    """Commit an atomic identity/action counter before enforcing the per-window limit."""
    address = identity or (request.client.host if request.client else "unknown")
    now = int(time.time()) // RATE_WINDOW_SECONDS
    statement = insert(AuthRateLimit).values(
        key=token_hash(action + ":" + address), window=now, attempts=1
    )
    upsert = statement.on_conflict_do_update(
        index_elements=[AuthRateLimit.key],
        set_={
            "window": now,
            "attempts": case((AuthRateLimit.window == now, AuthRateLimit.attempts + 1), else_=1),
        },
    ).returning(AuthRateLimit.attempts)
    attempts = db.scalar(upsert)
    db.execute(delete(AuthRateLimit).where(AuthRateLimit.window < now - RATE_RETENTION_WINDOWS))
    db.commit()
    assert attempts is not None
    if attempts > limit:
        raise ApplicationError(429, "Too many attempts. Please try again in a minute.")


OriginCheck = Annotated[None, Depends(require_origin)]
CsrfCheck = Annotated[None, Depends(require_csrf)]
