"""One replaceable embedding boundary; constructing the client makes no requests."""

from openai import OpenAI

from hometech.core.config import Settings
from hometech.core.limits import EMBEDDING_BATCH_SIZE, PROVIDER_TIMEOUT_SECONDS
from hometech.core.tracing import observed
from hometech.services.errors import ApplicationError


def require_rag(settings: Settings) -> None:
    """Reject missing configuration before a job is claimed or a provider is constructed."""
    if (
        not settings.openai_api_key
        or not settings.openai_api_key.get_secret_value().strip()
    ):
        raise ApplicationError(503, "Manual processing and search are not configured yet.")


class OpenAIEmbedder:
    """Batch embeddings with explicit ordering, dimensions, and no automatic SDK retries."""

    def __init__(self, settings: Settings) -> None:
        """Validate configuration and create an SDK client without sending text."""
        require_rag(settings)
        if settings.openai_api_key is None:
            raise ValueError(
                "Configure an OpenAI API key before constructing the embedding provider"
            )
        self.settings = settings
        self.client = OpenAI(
            api_key=settings.openai_api_key.get_secret_value(),
            timeout=PROVIDER_TIMEOUT_SECONDS,
            max_retries=0,
        )

    @observed("sdk.embedding", "EMBEDDING")
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return vectors in input order and reject incomplete provider batches."""
        vectors: list[list[float]] = []
        for offset in range(0, len(texts), EMBEDDING_BATCH_SIZE):
            batch = texts[offset : offset + EMBEDDING_BATCH_SIZE]
            response = self.client.embeddings.create(
                model=self.settings.embedding_model,
                dimensions=self.settings.embedding_dimensions,
                input=batch,
            )
            ordered = sorted(response.data, key=lambda item: item.index)
            if len(ordered) != len(batch) or [x.index for x in ordered] != list(range(len(batch))):
                raise ValueError("The embedding provider returned an incomplete batch")
            vectors.extend(item.embedding for item in ordered)
        return vectors

    def close(self) -> None:
        """Release the owned embedding client HTTP pool."""
        self.client.close()
