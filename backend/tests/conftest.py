import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from hometech.core.config import Settings
from hometech.db import models  # noqa: F401
from hometech.db.session import Base
from hometech.main import create_app

ORIGIN = "http://localhost:5173"


@pytest.fixture
def app_db():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run isolated PostgreSQL integration tests")
    admin = create_engine(url)
    schema = "test_" + uuid4().hex
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    isolated_url = make_url(url).update_query_dict({"options": f"-csearch_path={schema}"})
    engine = create_engine(isolated_url)
    Base.metadata.create_all(engine)
    settings = Settings(
        _env_file=None,
        database_url=isolated_url.render_as_string(hide_password=False),
        auth_register_limit=100,
        auth_login_limit=100,
    )
    try:
        yield create_app(settings), engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def client(app_db):
    app, _ = app_db
    with TestClient(app, headers={"Origin": ORIGIN}) as client:
        yield client


@pytest.fixture(autouse=True)
def no_openai_requests(monkeypatch):
    """The suite must never send PDFs or queries to the OpenAI API."""
    from openai.resources.embeddings import Embeddings

    def forbidden(*args, **kwargs):
        raise AssertionError("Live OpenAI requests are forbidden in automated tests")

    monkeypatch.setattr(Embeddings, "create", forbidden)
    from openai.resources.chat.completions import Completions
    from openai.resources.responses import Responses

    monkeypatch.setattr(Completions, "create", forbidden)
    monkeypatch.setattr(Responses, "create", forbidden)


def pytest_addoption(parser):
    parser.addoption("--require-postgres", action="store_true", help="Require TEST_DATABASE_URL")
    parser.addoption("--require-qdrant", action="store_true", help="Require both integration URLs")
    parser.addoption("--run-recovery", action="store_true", help="Include Docker recovery tests")


def pytest_ignore_collect(collection_path, config):
    recovery = Path(__file__).parent / "recovery"
    if not config.getoption("--run-recovery") and collection_path == recovery:
        return True
    return None


def pytest_configure(config):
    required = []
    if config.getoption("--require-postgres") or config.getoption("--require-qdrant"):
        required.append("TEST_DATABASE_URL")
    if config.getoption("--require-qdrant"):
        required.append("TEST_QDRANT_URL")
    for name in required:
        if not os.environ.get(name):
            raise pytest.UsageError(f"{name} is required for this integration run")


def pytest_sessionfinish(session, exitstatus):
    # Required tiers must never become green through skipped cases.
    config = session.config
    if (
        config.getoption("--require-postgres")
        or config.getoption("--require-qdrant")
        or config.getoption("--run-recovery")
    ):
        reporter = config.pluginmanager.get_plugin("terminalreporter")
        if reporter and reporter.stats.get("skipped") and exitstatus == 0:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
