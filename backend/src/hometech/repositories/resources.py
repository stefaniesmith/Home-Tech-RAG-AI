"""Authorization scopes are applied in SQL before any resource is returned."""

from uuid import UUID

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from hometech.db.models import Conversation, Device
from hometech.services.errors import ApplicationError


def accessible_devices(user_id: UUID, household_id: UUID) -> Select[Device]:
    """Build the household-or-personal ownership predicate before loading device data."""
    return select(Device).where(
        or_(Device.household_id == household_id, Device.owner_user_id == user_id)
    )


def get_device(
    db: Session, device_id: UUID, *, user_id: UUID, household_id: UUID, lock: bool = False
) -> Device:
    """Return an authorized device or 404; optionally hold its publication lock."""
    statement = accessible_devices(user_id, household_id).where(Device.id == device_id)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    device = db.scalar(statement)
    if device is None:
        raise ApplicationError(404, "Device not found.")
    return device


def get_conversation(db: Session, conversation_id: UUID, *, user_id: UUID) -> Conversation:
    """Return only the current user's conversation, hiding unauthorized IDs with 404."""
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user_id
        )
    )
    if conversation is None:
        raise ApplicationError(404, "Conversation not found.")
    return conversation
