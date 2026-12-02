"""FastAPI application factory."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import jobs, system, videos
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, request_id_var

logger = logging.getLogger("app.http")

DESCRIPTION = """
StreamForge ingests video, transcodes it into an H.264/AAC ladder (360p → 1080p) with
keyframe-aligned fMP4 segments, and publishes **both** an HLS master playlist and an
MPEG-DASH manifest from the same segments.

Typical flow: `POST /videos/upload` → `POST /jobs` → poll `GET /jobs/{id}` (or subscribe to
`GET /jobs/{id}/events`) → play `hls_url` / `dash_url` from `GET /videos/{id}`.

All errors share one envelope: `{"error": {"code", "message", "details"}}`.
"""


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    logger.info("api starting", extra={"env": get_settings().app_env})
    yield
    logger.info("api stopping")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)

    app = FastAPI(
        title="StreamForge API",
        version="1.0.0",
        description=DESCRIPTION,
        lifespan=lifespan,
        openapi_tags=[
            {"name": "videos", "description": "Upload, list, inspect and delete videos"},
            {"name": "jobs", "description": "Encoding jobs: submit, track, retry, cancel"},
            {"name": "system", "description": "Liveness and readiness probes"},
            {
                "name": "network simulation (demo)",
                "description": "Throttle the media path through Toxiproxy to watch ABR react",
            },
        ],
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = rid
        if request.url.path not in ("/health", "/api/v1/health"):
            logger.info(
                "request",
                extra={
                    "request_id": rid,
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                },
            )
        return response

    register_exception_handlers(app)

    api = APIRouter(prefix="/api/v1")
    api.include_router(videos.router)
    api.include_router(jobs.router)
    api.include_router(system.router)
    api.include_router(system.network_router)
    app.include_router(api)
    # Un-prefixed probes for container healthchecks / load balancers.
    app.include_router(system.router, include_in_schema=False)
    return app


app = create_app()
