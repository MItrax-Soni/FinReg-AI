"""FinReg AI — FastAPI application entry point."""
from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# Make the shared ``ai_engine`` package importable when running from backend/.
_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from app.api.v1 import (admin, assessments, audits, auth, copilot, ingestion, integrations, misc, obligations,  # noqa: E402
                        policies, regulations, risks)
from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.core.middleware import CSRFMiddleware, RateLimitMiddleware, RequestContextMiddleware  # noqa: E402
from app.services.bootstrap import bootstrap  # noqa: E402

settings = get_settings()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("finreg")


@asynccontextmanager
async def lifespan(app: FastAPI):
    with SessionLocal() as db:
        bootstrap(db)
    if settings.environment != "test":
        if settings.build_index_on_startup:
            from app.services.index import build_in_background

            build_in_background()
        if settings.scheduler_enabled:
            from app.services.monitoring import start_scheduler

            start_scheduler()
    log.info("FinReg AI API started (env=%s, db=%s)", settings.environment, "sqlite" if settings.is_sqlite else "postgresql")
    yield


app = FastAPI(
    title="FinReg AI API",
    version="1.0.0",
    description="Regulatory intelligence, compliance gap detection, monitoring and risk analytics (India & US). "
                "Outputs are decision support, not legal advice or regulatory approval.",
    docs_url="/api/docs", redoc_url="/api/redoc", openapi_url="/api/openapi.json", lifespan=lifespan,
)

# Middleware order: last added runs first.
app.add_middleware(RateLimitMiddleware)
app.add_middleware(CSRFMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   allow_headers=["Content-Type", "Authorization", "X-Requested-With", "X-Request-ID"])
app.add_middleware(RequestContextMiddleware)

for r in (auth, regulations, ingestion, copilot, policies, assessments, obligations, risks, audits, misc, admin, integrations):
    app.include_router(r.router, prefix="/api/v1")


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    # Do not echo submitted values (may include passwords or document text) back to the client.
    errors = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
    return JSONResponse({"detail": "Validation error", "errors": errors}, status_code=422)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Internal server error", "request_id": getattr(request.state, "request_id", None)},
                        status_code=500)


@app.get("/api/health", tags=["health"])
def health():
    from app.services.index import index_status

    return {"status": "ok", "index": index_status()["status"]}
