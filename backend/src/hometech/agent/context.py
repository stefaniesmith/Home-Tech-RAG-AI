"""Live dependencies supplied per turn, never serialized into checkpoints."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Engine

from hometech.core.config import Settings
from hometech.models.providers import ChatProvider, EmbeddingProvider, IndexProvider
from hometech.services.auth import AuthContext


@dataclass
class ToolContext:
    """Carry live authorization and borrowed provider dependencies for one graph turn."""

    engine: Engine
    auth: AuthContext
    settings: Settings
    device_id: UUID | None
    embedder: EmbeddingProvider
    index: IndexProvider
    model: ChatProvider
