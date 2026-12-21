"""FastAPI application entry point.

Run the whole application (API + web interface):
    python scripts/run_app.py
Run the API alone (single process: the analysis worker lives in it; do not use --workers > 1):
    uvicorn backend.app.main:app

See docs/backend/SETUP_GUIDE.md and docs/APPLICATION_GUIDE.md.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app.database import SessionLocal, init_db
from backend.app.routers import (
    analysis,
    analytics,
    auth,
    bulk,
    comments,
    concerns,
    policies,
    public,
    reports,
    retrieval,
    review,
    stance,
    system,
)
from backend.app.schemas.common import ErrorDetail, ErrorResponse
from backend.app.services.analysis_jobs import AnalysisJobRunner

log = logging.getLogger("policylens")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    runner = AnalysisJobRunner(SessionLocal)
    interrupted = runner.recover_interrupted()  # jobs a previous process left queued/running
    if interrupted:
        log.warning("marked %d unfinished analysis job(s) from an earlier run as interrupted", interrupted)
    runner.start()
    app.state.job_runner = runner
    yield
    runner.stop()


app = FastAPI(
    title="PolicyLens API",
    description="Public policy feedback analysis: comment submission, stance, concern grouping, and reports.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Cache-Control", "no-store")  # responses can hold comment text
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse(error=ErrorDetail(code=str(exc.status_code), message=str(exc.detail))).model_dump(),
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    # jsonable_encoder is required here: exc.errors() embeds raw exception
    # objects in each error's "ctx" (e.g. the ValueError from a Pydantic
    # field_validator), which plain json.dumps cannot serialize.
    body = ErrorResponse(error=ErrorDetail(code="422", message="Request validation failed")).model_dump()
    body["details"] = jsonable_encoder(exc.errors())
    return JSONResponse(status_code=422, content=body)


@app.get("/health", tags=["health"])
def health() -> dict:
    return {"status": "ok"}


app.include_router(auth.router)
app.include_router(public.router)
app.include_router(policies.router)
app.include_router(comments.router)
app.include_router(stance.router)
app.include_router(concerns.router)
app.include_router(reports.router)
app.include_router(bulk.router)
app.include_router(retrieval.router)
app.include_router(analytics.router)
app.include_router(review.router)
app.include_router(analysis.router)
app.include_router(system.router)
