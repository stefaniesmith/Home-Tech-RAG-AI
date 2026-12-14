"""Validated account contracts and immutable per-request identity."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator

from hometech.models.base import StrictModel


class Credentials(StrictModel):
    """Validate login input without exposing passwords in public validation responses."""

    email: EmailStr = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """Normalize email case before account lookup and uniqueness checks."""
        return value.casefold()


class Registration(Credentials):
    """Require identifying data and a stronger password for new accounts."""

    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=15, max_length=128)
    invitation_token: str | None = Field(default=None, min_length=32, max_length=128)

    @field_validator("first_name", "last_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        """Trim names and reject whitespace-only account identities."""
        value = value.strip()
        if not value:
            raise ValueError("Enter a name.")
        return value


class InvitationPreview(StrictModel):
    """Bound the opaque token submitted for an invitation preview."""

    token: str = Field(min_length=32, max_length=128)


class UserView(BaseModel):
    """Expose only the authenticated user's identifying account fields."""

    id: UUID
    name: str
    email: str
    first_name: str
    last_name: str


class HouseholdView(BaseModel):
    """Present the shared boundary name and current membership count."""

    id: UUID
    name: str
    member_count: int


class SessionView(BaseModel):
    """Return account identity and the CSRF secret independently of the cookie token."""

    user: UserView
    household: HouseholdView
    csrf_token: str


class InvitationView(BaseModel):
    """Return the newly created fragment capability and its server expiry."""

    url: str
    expires_at: datetime


class InvitationPreviewView(BaseModel):
    """Describe the inviting household without exposing its members or consuming the link."""

    household_name: str
    expires_at: datetime


@dataclass(frozen=True)
class AuthContext:
    """Per-request identity; live membership and session validity must still be rechecked."""

    user_id: UUID
    household_id: UUID
    session_hash: str
    csrf_token: str


class HouseholdMemberView(BaseModel):
    """Public member identity; other members' email addresses are intentionally omitted."""

    id: UUID
    name: str
    is_you: bool


class ProfileUpdate(StrictModel):
    """Validate the authenticated user's editable identity."""

    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(max_length=80)
    email: EmailStr = Field(max_length=254)

    @field_validator("first_name", "last_name", mode="before")
    @classmethod
    def trim_names(cls, value: object) -> object:
        """Trim surrounding whitespace before length validation."""
        return value.strip() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """Match the normalization used during registration and login."""
        return value.casefold()
