"""Typed final replies distinguish documented guidance from conversational context."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class ReplyKind(StrEnum):
    """Distinguish evidence-requiring guidance from supported conversational reply categories."""

    MANUAL_ANSWER = "manual_answer"
    CLARIFICATION = "clarification"
    UNAVAILABLE_INFORMATION = "unavailable_information"
    DEVICE_INFORMATION = "device_information"
    SOCIAL = "social"


class Reply(BaseModel):
    """Validate the provider's structured human-facing text and reply category."""

    model_config = ConfigDict(extra="forbid")

    kind: ReplyKind
    text: str
