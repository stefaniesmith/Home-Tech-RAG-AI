"""Account transactions, hashed sessions, and single-use household invitations."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hometech.core.config import Settings
from hometech.core.limits import MAX_TOKEN_CHARACTERS
from hometech.core.security import (
    DUMMY_PASSWORD_HASH,
    new_token,
    password_hasher,
    token_hash,
    verify_password,
)
from hometech.db.models import AuthSession, Household, HouseholdInvitation, HouseholdMember, User
from hometech.models.auth import AuthContext as AuthContext
from hometech.models.auth import (
    HouseholdMemberView,
    HouseholdView,
    InvitationPreviewView,
    InvitationView,
    SessionView,
    UserView,
)
from hometech.services.errors import ApplicationError


def authenticate(db: Session, cookie: str | None) -> AuthContext:
    """Resolve a live session and current membership without committing the transaction."""
    if not cookie or len(cookie) > MAX_TOKEN_CHARACTERS:
        raise ApplicationError(401, "Please sign in to continue.")
    row = db.execute(
        select(AuthSession, HouseholdMember.household_id)
        .join(HouseholdMember, HouseholdMember.user_id == AuthSession.user_id)
        .where(
            AuthSession.token_hash == token_hash(cookie), AuthSession.expires_at > datetime.now(UTC)
        )
    ).first()
    if row is None:
        raise ApplicationError(401, "Your session has expired. Please sign in again.")
    session, household_id = row
    return AuthContext(session.user_id, household_id, session.token_hash, session.csrf_token)


def session_view(db: Session, context: AuthContext) -> SessionView:
    """Present current account/household details without exposing another member's email."""
    user = db.get(User, context.user_id)
    household = db.get(Household, context.household_id)
    count = db.scalar(
        select(func.count())
        .select_from(HouseholdMember)
        .where(HouseholdMember.household_id == context.household_id)
    )
    if user is None or household is None:
        raise ApplicationError(401, "Your session has expired. Please sign in again.")
    assert count is not None
    return SessionView(
        user=UserView(
            id=user.id,
            name=user.name,
            email=user.email,
            first_name=user.first_name,
            last_name=user.last_name,
        ),
        household=HouseholdView(id=household.id, name=household.name, member_count=count),
        csrf_token=context.csrf_token,
    )


def issue_session(db: Session, user: User, settings: Settings, previous_cookie: str | None) -> str:
    """Stage a new hashed session and retire stale tokens; the caller commits."""
    if previous_cookie:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash(previous_cookie)))
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= datetime.now(UTC)))
    cookie = new_token()
    session = AuthSession(
        token_hash=token_hash(cookie),
        user_id=user.id,
        csrf_token=new_token(),
        expires_at=datetime.now(UTC) + timedelta(hours=settings.session_ttl_hours),
    )
    db.add(session)
    db.flush()
    return cookie


def register(
    db: Session,
    settings: Settings,
    *,
    first_name: str,
    last_name: str,
    email: str,
    password: str,
    invitation_token: str | None,
    previous_cookie: str | None,
) -> tuple[str, SessionView]:
    """Commit account, membership, invitation consumption, and session as one transaction."""
    if previous_cookie:
        try:
            authenticate(db, previous_cookie)
        except ApplicationError:
            pass
        else:
            raise ApplicationError(
                409,
                "Sign out before registering a new account. Existing accounts cannot join another household.",
            )
    user = User(
        name=f"{first_name} {last_name}",
        first_name=first_name,
        last_name=last_name,
        email=email,
        password_hash=password_hasher.hash(password),
    )
    try:
        db.add(user)
        db.flush()
        if invitation_token:
            now = datetime.now(UTC)
            household_id = db.scalar(
                update(HouseholdInvitation)
                .where(
                    HouseholdInvitation.token_hash == token_hash(invitation_token),
                    HouseholdInvitation.used_at.is_(None),
                    HouseholdInvitation.expires_at > now,
                )
                .values(used_at=now)
                .returning(HouseholdInvitation.household_id)
            )
            if household_id is None:
                raise ApplicationError(410, "This invitation is unavailable. Ask for a new link.")
        else:
            household = Household(name="My household")
            db.add(household)
            db.flush()
            household_id = household.id
        db.add(HouseholdMember(user_id=user.id, household_id=household_id))
        cookie = issue_session(db, user, settings, previous_cookie)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        # The account insert's uniqueness check also handles concurrent registrations.
        if db.scalar(select(User.id).where(User.email == email)):
            raise ApplicationError(
                409,
                "An account already uses this email. Sign in instead. Invitations are for new accounts only.",
            ) from error
        raise
    return cookie, session_view(db, authenticate(db, cookie))


def login(
    db: Session, settings: Settings, *, email: str, password: str, previous_cookie: str | None
) -> tuple[str, SessionView]:
    """Verify credentials at equal cost for unknown users and commit a fresh session."""
    user = db.scalar(select(User).where(User.email == email))
    valid = verify_password(user.password_hash if user else DUMMY_PASSWORD_HASH, password)
    if user is None or not valid:
        raise ApplicationError(401, "The email or password is incorrect.")
    if password_hasher.check_needs_rehash(user.password_hash):
        user.password_hash = password_hasher.hash(password)
    cookie = issue_session(db, user, settings, previous_cookie)
    db.commit()
    return cookie, session_view(db, authenticate(db, cookie))


def create_invitation(db: Session, settings: Settings, context: AuthContext) -> InvitationView:
    """Commit a hashed invitation and return its raw token only in a URL fragment."""
    token = new_token()
    expires_at = datetime.now(UTC) + timedelta(hours=settings.invitation_ttl_hours)
    db.add(
        HouseholdInvitation(
            token_hash=token_hash(token),
            household_id=context.household_id,
            created_by_user_id=context.user_id,
            expires_at=expires_at,
        )
    )
    db.commit()
    # Fragments are not sent to the web server or included in HTTP referrers.
    return InvitationView(
        url=f"{settings.public_app_url.rstrip('/')}/#invite={token}", expires_at=expires_at
    )


def preview_invitation(db: Session, token: str) -> InvitationPreviewView:
    """Read an unused, unexpired invitation without consuming or committing it."""
    row = db.execute(
        select(Household.name, HouseholdInvitation.expires_at)
        .join(HouseholdInvitation, HouseholdInvitation.household_id == Household.id)
        .where(
            HouseholdInvitation.token_hash == token_hash(token),
            HouseholdInvitation.used_at.is_(None),
            HouseholdInvitation.expires_at > datetime.now(UTC),
        )
    ).first()
    if row is None:
        raise ApplicationError(410, "This invitation is unavailable. Ask for a new link.")
    return InvitationPreviewView(household_name=row.name, expires_at=row.expires_at)


def household_members(db: Session, context: AuthContext) -> list[HouseholdMemberView]:
    """Return only member names in the authorized household, never their emails."""
    rows = db.execute(
        select(User.id, User.name)
        .join(HouseholdMember, HouseholdMember.user_id == User.id)
        .where(HouseholdMember.household_id == context.household_id)
        .order_by(User.created_at)
    )
    return [
        HouseholdMemberView(id=id, name=name, is_you=id == context.user_id) for id, name in rows
    ]


def update_profile(
    db: Session, context: AuthContext, *, first_name: str, last_name: str, email: str
) -> SessionView:
    """Commit edits to the current account, preserving email uniqueness."""
    user = db.get(User, context.user_id)
    if user is None:
        raise ApplicationError(401, "Please sign in to continue.")
    name = " ".join(part for part in (first_name, last_name) if part)
    if len(name) > 80:
        raise ApplicationError(422, "Your full name must be 80 characters or fewer.")
    user.first_name = first_name
    user.last_name = last_name
    user.name = name
    user.email = email
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if db.scalar(select(User.id).where(User.email == email, User.id != context.user_id)):
            raise ApplicationError(409, "An account already uses this email.") from error
        raise
    return session_view(db, context)
