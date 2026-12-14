"""Isolated service-level evaluation setup and guaranteed teardown."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from functools import partial
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from hometech.core.config import Settings
from hometech.db.models import Document, IngestionJob
from hometech.db.session import Base, create_database_engine
from hometech.evaluation import inspect_dataset
from hometech.ingestion.worker import process_one
from hometech.models.devices import DeviceCreate
from hometech.models.evaluation import EvaluationCase
from hometech.retrieval.embeddings import OpenAIEmbedder, require_rag
from hometech.retrieval.index import VectorIndex
from hometech.services import auth, devices, manuals
from hometech.storage.s3 import create_s3_client


@contextmanager
def prepared_account(
    cases: list[EvaluationCase], directory: Path, settings: Settings
) -> Iterator[tuple[Settings, str]]:
    """Provision a private schema and remove owned external data even on setup failure.

    Uses application services rather than HTTP; requires CREATE SCHEMA privileges.
    Cleanup failures fail the run, after attempting every remaining cleanup action.
    """
    inspect_dataset(cases, directory, settings)
    require_rag(settings)
    schema = "evaluation_" + uuid4().hex
    with ExitStack() as resources:
        admin = create_database_engine(
            settings.model_copy(update={"database_url": settings.admin_database_url})
        )
        resources.callback(admin.dispose)
        with admin.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))

        def drop_schema() -> None:
            with admin.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))

        resources.callback(drop_schema)
        url = make_url(settings.admin_database_url).update_query_dict(
            {"options": f"-csearch_path={schema}"}
        )
        isolated = settings.model_copy(
            update={"database_url": url.render_as_string(hide_password=False)}
        )
        engine = create_engine(url)
        resources.callback(engine.dispose)
        Base.metadata.create_all(engine)
        s3 = create_s3_client(isolated)
        resources.callback(s3.close)
        embedder = OpenAIEmbedder(isolated)
        resources.callback(embedder.close)
        index = VectorIndex(isolated)
        resources.callback(index.close)

        def cleanup_external() -> None:
            errors: list[Exception] = []
            with Session(engine) as db:
                documents = list(db.scalars(select(Document)))
                for document in documents:
                    actions: list[Callable[[], object]] = [
                        *[
                            partial(index.cleanup, collection, document.id, [])
                            for collection in db.scalars(
                                select(IngestionJob.collection)
                                .where(IngestionJob.document_id == document.id)
                                .distinct()
                            )
                        ],
                        partial(
                            s3.delete_object, Bucket=isolated.s3_bucket, Key=document.staging_key
                        ),
                        partial(
                            s3.delete_object, Bucket=isolated.s3_bucket, Key=document.storage_key
                        ),
                    ]
                    for action in actions:
                        try:
                            action()
                        except Exception as error:
                            errors.append(error)
            if errors:
                raise ExceptionGroup("Evaluation external cleanup failed", errors)

        resources.callback(cleanup_external)
        email = f"{schema}@example.com"
        with Session(engine) as db:
            cookie, _ = auth.register(
                db,
                isolated,
                first_name="Evaluation",
                last_name="User",
                email=email,
                password=uuid4().hex,
                invitation_token=None,
                previous_cookie=None,
            )
            context = auth.authenticate(db, cookie)
            for filename in dict.fromkeys(case.source for case in cases):
                device = devices.create(
                    db,
                    context,
                    DeviceCreate(
                        name=Path(filename).stem[:120], category="Other", manufacturer="Evaluation"
                    ),
                )
                data = (directory / filename).read_bytes()
                ticket = manuals.begin_upload(
                    db, context, device.id, isolated, filename=filename, file_size=len(data)
                )
                document = db.get(Document, ticket.document_id)
                assert document is not None
                s3.put_object(
                    Bucket=isolated.s3_bucket,
                    Key=document.staging_key,
                    Body=data,
                    ContentType="application/pdf",
                )
                manuals.complete_upload(db, context, ticket.document_id, isolated, s3)
                db.commit()
                if not process_one(engine, isolated, s3, embedder, index):
                    raise RuntimeError(f"No ingestion job for {filename}")
        yield isolated, email
