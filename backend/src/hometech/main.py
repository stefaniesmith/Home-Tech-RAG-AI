"""Build the API and own process-lifetime database, storage, and HTTP clients."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from hometech.api.routes.auth import router as auth_router
from hometech.api.routes.conversations import router as conversations_router
from hometech.api.routes.devices import router as devices_router
from hometech.api.routes.health import router as health_router
from hometech.api.routes.retrieval import router as retrieval_router
from hometech.core.config import Settings
from hometech.core.limits import HEALTH_TIMEOUT_SECONDS, RATE_WINDOW_SECONDS
from hometech.core.tracing import initialize
from hometech.db.session import create_database_engine
from hometech.services.errors import ApplicationError
from hometech.storage.s3 import create_s3_client


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build an isolated application; external resources are opened only during lifespan."""
    configured = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Open application clients and release them when the server stops."""
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
        app.state.settings = configured
        app.state.engine = create_database_engine(configured)
        app.state.s3 = create_s3_client(configured)
        app.state.http = httpx.Client(
            base_url=configured.qdrant_url, timeout=HEALTH_TIMEOUT_SECONDS
        )
        close_tracing = initialize(configured)
        try:
            yield
        finally:
            app.state.http.close()
            app.state.s3.close()
            app.state.engine.dispose()
            close_tracing()

    app = FastAPI(title="Home Tech Help API", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(ApplicationError)
    async def application_error(request: Request, error: ApplicationError) -> JSONResponse:
        """Expose sanitized application failures and a retry delay for throttled requests."""
        headers = {"Cache-Control": "no-store"}
        if error.status_code == 429:
            headers["Retry-After"] = str(RATE_WINDOW_SECONDS)
        return JSONResponse(
            status_code=error.status_code, content={"detail": error.detail}, headers=headers
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        # FastAPI's default includes submitted input values, including passwords.
        """Report invalid field names without echoing passwords or submitted values."""
        fields = [str(item["loc"][-1]) for item in error.errors()]
        return JSONResponse(
            status_code=422,
            content={
                "detail": "Check the following fields: " + ", ".join(dict.fromkeys(fields)) + "."
            },
            headers={"Cache-Control": "no-store"},
        )

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(devices_router)
    app.include_router(retrieval_router)
    app.include_router(conversations_router)
    return app


app = create_app()
