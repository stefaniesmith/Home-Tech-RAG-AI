"""Run the production ingestion loop with deterministic offline embeddings."""

from hometech.core.config import Settings
from hometech.db.session import create_database_engine
from hometech.ingestion.worker import run_worker
from hometech.retrieval.index import VectorIndex
from hometech.storage.s3 import create_s3_client


class OfflineEmbeddings:
    """Produce stable vectors without accessing an external provider."""

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0] + [0.0] * (self.dimensions - 1) for _ in texts]

    def close(self) -> None:
        pass


def main() -> None:
    settings = Settings()
    engine = create_database_engine(settings)
    s3 = create_s3_client(settings)
    index = VectorIndex(settings)
    embedder = OfflineEmbeddings(settings.embedding_dimensions)
    try:
        run_worker(engine, settings, s3, embedder, index)
    finally:
        index.close()
        embedder.close()
        s3.close()
        engine.dispose()


if __name__ == "__main__":
    main()
