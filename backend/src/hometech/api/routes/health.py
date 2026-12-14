"""Read-only liveness and dependency readiness probes without model requests."""

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("/live")
def live() -> dict[str, str]:
    """Report process liveness without consulting external dependencies."""
    return {"status": "ok"}


@router.get("/ready")
def ready(request: Request) -> JSONResponse:
    """Probe SQL, object storage, and vector readiness without touching user content."""
    checks: dict[str, str] = {}
    try:
        with request.app.state.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception:
        logger.exception("PostgreSQL readiness check failed")
        checks["postgres"] = "unavailable"
    try:
        request.app.state.s3.head_bucket(Bucket=request.app.state.settings.s3_bucket)
        checks["storage"] = "ok"
    except Exception:
        logger.exception("Object storage readiness check failed")
        checks["storage"] = "unavailable"
    try:
        request.app.state.http.get("/readyz").raise_for_status()
        checks["qdrant"] = "ok"
    except Exception:
        logger.exception("Qdrant readiness check failed")
        checks["qdrant"] = "unavailable"
    healthy = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ready" if healthy else "unavailable", "checks": checks},
    )
