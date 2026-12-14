"""Device input and presentation contracts shared by services and HTTP routes."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from hometech.models.base import StrictModel
from hometech.models.enums import DocumentStatus, Ownership

Category = Literal[
    "Kitchen appliances", "Laundry appliances", "Home electronics", "Heating and cooling", "Other"
]

DeviceIcon = Literal[
    "tv-minimal",
    "microwave",
    "refrigerator",
    "blender",
    "robot-vacuum",
    "washing-machine",
    "air-vent",
    "heater",
    "fan",
    "coffee",
    "router",
    "laptop",
    "printer",
    "smartphone",
    "plug",
]


class DeviceFields(StrictModel):
    """Validate editable identifying fields, excluding ownership and storage internals."""

    name: str = Field(min_length=1, max_length=120)
    category: Category
    icon: DeviceIcon | None = None
    manufacturer: str = Field(min_length=1, max_length=120)
    model_number: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=4000)

    @field_validator("name", "manufacturer")
    @classmethod
    def required_text(cls, value: str) -> str:
        """Trim required text and reject whitespace-only values."""
        value = value.strip()
        if not value:
            raise ValueError("Enter a value.")
        return value

    @field_validator("model_number", "notes")
    @classmethod
    def optional_text(cls, value: str | None) -> str | None:
        """Normalize empty optional identifying fields to null."""
        return value.strip() or None if value is not None else None


class DeviceCreate(DeviceFields):
    """Add an immutable initial ownership choice to validated device fields."""

    ownership: Ownership = Ownership.HOUSEHOLD


class UploadRequest(StrictModel):
    """Validate the PDF name and claimed size before issuing an upload capability."""

    filename: str = Field(min_length=1, max_length=255)
    file_size: int = Field(gt=0)

    @field_validator("filename")
    @classmethod
    def clean_filename(cls, value: str) -> str:
        """Strip path components and reject control characters or non-PDF names."""
        value = value.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if not value.lower().endswith(".pdf") or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Choose a PDF file.")
        return value


class DocumentView(BaseModel):
    """Authorized manual metadata, excluding storage keys and passage text."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    file_size: int
    page_count: int | None
    processing_status: DocumentStatus
    processing_error: str | None
    created_at: datetime


class DeviceView(BaseModel):
    """Present an authorized device and its active, replacement, and upload metadata."""

    id: UUID
    name: str
    category: str
    icon: DeviceIcon | None
    manufacturer: str
    model_number: str | None
    notes: str | None
    ownership: Ownership
    manual: DocumentView | None
    replacement: DocumentView | None
    upload: DocumentView | None


class UploadPolicy(BaseModel):
    """Public upload limits; never reveal storage credentials."""

    max_bytes: int
    max_pages: int


class UploadTicket(BaseModel):
    """Short-lived staging upload capability returned to an authorized owner."""

    document_id: UUID
    upload_url: str
    headers: dict[str, str]
    expires_at: datetime

    @field_serializer("expires_at", when_used="json")
    def serialize_expiry(self, value: datetime) -> str:
        """Preserve the existing HTTP timestamp representation."""
        return value.isoformat()


class DownloadTicket(BaseModel):
    """Authorized short-lived manual download URL."""

    url: str
