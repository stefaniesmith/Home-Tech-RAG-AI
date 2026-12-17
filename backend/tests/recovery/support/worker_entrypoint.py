"""Run the production ingestion loop with deterministic offline embeddings."""

import os
from datetime import UTC, datetime

from control import Controls

from hometech.core.config import Settings
from hometech.db.session import create_database_engine
from hometech.ingestion.worker import run_worker
from hometech.retrieval.index import VectorIndex
from hometech.storage.s3 import create_s3_client


class OfflineEmbeddings:
    def __init__(self, dimensions, controls, context):
        self.dimensions = dimensions
        self.controls = controls
        self.context = context

    def embed(self, texts):
        self.controls.checkpoint(self.context, "embedding_started")
        return [[1.0] + [0.0] * (self.dimensions - 1) for _ in texts]

    def close(self):
        pass


class ControlledIndex(VectorIndex):
    def __init__(self, settings, controls, context):
        super().__init__(settings)
        self.controls = controls
        self.context = context

    def upsert(self, collection, chunks, vectors, device):
        super().upsert(collection, chunks, vectors, device)
        self.controls.checkpoint(self.context, "vectors_written")


def main():
    settings = Settings()
    engine = create_database_engine(settings)
    s3 = create_s3_client(settings)
    controls = Controls()
    context = {"worker": os.environ["RECOVERY_WORKER"]}
    index = ControlledIndex(settings, controls, context)
    embedder = OfflineEmbeddings(settings.embedding_dimensions, controls, context)

    def on_claim(job):
        context.update(
            job_id=str(job.id),
            document_id=str(job.document_id),
            generation=str(job.lease_token),
            attempt=job.attempts,
        )
        controls.event(context, "claimed")

    def on_idle():
        with controls.locked():
            controls.write(
                f"idle-{context['worker']}.json", {"time": datetime.now(UTC).isoformat()}
            )

    try:
        run_worker(engine, settings, s3, embedder, index, on_claim=on_claim, on_idle=on_idle)
    finally:
        index.close()
        embedder.close()
        s3.close()
        engine.dispose()


if __name__ == "__main__":
    main()
