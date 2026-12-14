"""HTTP adapters for account sessions and household invitations."""

from fastapi import APIRouter, Request, Response
from sqlalchemy import delete

from hometech.api.dependencies import CsrfCheck, CurrentUser, Database, OriginCheck, throttle
from hometech.api.schemas.auth import (
    Credentials,
    InvitationPreview,
    InvitationPreviewView,
    InvitationView,
    Registration,
    SessionView,
)
from hometech.core.limits import INVITATION_PREVIEW_RATE_LIMIT, INVITATION_RATE_LIMIT
from hometech.core.security import COOKIE_NAME
from hometech.db.models import AuthSession
from hometech.models.auth import HouseholdMemberView, ProfileUpdate
from hometech.services import auth

router = APIRouter(prefix="/api", tags=["account"])


def set_session_cookie(response: Response, cookie: str, request: Request) -> None:
    """Set the opaque HttpOnly session cookie and disable caching of account responses."""
    settings = request.app.state.settings
    response.set_cookie(
        COOKIE_NAME,
        cookie,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"


@router.post("/auth/register", response_model=SessionView, status_code=201)
def register(
    body: Registration, request: Request, response: Response, db: Database, _: OriginCheck
) -> SessionView:
    """Rate-limit account creation and return a fresh protected session cookie."""
    settings = request.app.state.settings
    throttle(request, db, "register", settings.auth_register_limit)
    cookie, view = auth.register(
        db,
        settings,
        first_name=body.first_name,
        last_name=body.last_name,
        email=str(body.email),
        password=body.password,
        invitation_token=body.invitation_token,
        previous_cookie=request.cookies.get(COOKIE_NAME),
    )
    set_session_cookie(response, cookie, request)
    return view


@router.post("/auth/login", response_model=SessionView)
def login(
    body: Credentials, request: Request, response: Response, db: Database, _: OriginCheck
) -> SessionView:
    """Rate-limit credential verification and attach the newly committed session."""
    settings = request.app.state.settings
    throttle(request, db, "login", settings.auth_login_limit)
    cookie, view = auth.login(
        db,
        settings,
        email=str(body.email),
        password=body.password,
        previous_cookie=request.cookies.get(COOKIE_NAME),
    )
    set_session_cookie(response, cookie, request)
    return view


@router.get("/auth/session", response_model=SessionView)
def session(response: Response, db: Database, context: CurrentUser) -> SessionView:
    """Present current identity without allowing browser caching."""
    response.headers["Cache-Control"] = "no-store"
    return auth.session_view(db, context)


@router.post("/auth/logout", status_code=204)
def logout(
    response: Response, request: Request, db: Database, context: CurrentUser, _: CsrfCheck
) -> None:
    """Commit session revocation and expire the browser cookie with matching attributes."""
    db.execute(delete(AuthSession).where(AuthSession.token_hash == context.session_hash))
    db.commit()
    response.delete_cookie(
        COOKIE_NAME,
        path="/",
        httponly=True,
        secure=request.app.state.settings.auth_cookie_secure,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"


@router.post("/household/invitations", response_model=InvitationView, status_code=201)
def invite(
    request: Request, response: Response, db: Database, context: CurrentUser, _: CsrfCheck
) -> InvitationView:
    """Rate-limit and create a single-use invitation for the authorized household."""
    throttle(request, db, "invite", INVITATION_RATE_LIMIT, identity=str(context.user_id))
    response.headers["Cache-Control"] = "no-store"
    return auth.create_invitation(db, request.app.state.settings, context)


@router.post("/invitations/preview", response_model=InvitationPreviewView)
def preview(
    body: InvitationPreview, request: Request, response: Response, db: Database, _: OriginCheck
) -> InvitationPreviewView:
    """Rate-limit invitation inspection without consuming the token."""
    throttle(request, db, "preview", INVITATION_PREVIEW_RATE_LIMIT)
    response.headers["Cache-Control"] = "no-store"
    return auth.preview_invitation(db, body.token)


@router.get("/household/members")
def household_members(
    response: Response, db: Database, context: CurrentUser
) -> list[HouseholdMemberView]:
    """List authorized household members without exposing private account details."""
    response.headers["Cache-Control"] = "no-store"
    return auth.household_members(db, context)


@router.patch("/auth/profile", response_model=SessionView)
def update_profile(
    body: ProfileUpdate, response: Response, db: Database, context: CurrentUser, _: CsrfCheck
) -> SessionView:
    """Update only the signed-in user's profile with CSRF protection."""
    response.headers["Cache-Control"] = "no-store"
    return auth.update_profile(db, context, **body.model_dump())
