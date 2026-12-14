"""Domain values whose existing database and JSON spellings are stable contracts."""

from enum import StrEnum


class DocumentStatus(StrEnum):
    """Upload and ingestion lifecycle states, including accepted pending manuals."""

    UPLOADING = "uploading"
    AWAITING_PROCESSING = "awaiting_processing"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class JobStatus(StrEnum):
    """Durable ingestion queue states; distinct from document readiness."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Ownership(StrEnum):
    """Device access scope; no ownership transfer is supported."""

    HOUSEHOLD = "household"
    PERSONAL = "personal"


class ToolName(StrEnum):
    """The assistant's supported tool names."""

    GET_USER_DEVICES = "get_user_devices"
    SEARCH_MANUAL = "search_manual"
