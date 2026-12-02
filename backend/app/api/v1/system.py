from __future__ import annotations

import asyncio

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from app.api.deps import SessionDep, SettingsDep, StorageDep
from app.core.errors import ServiceUnavailableError
from app.schemas import HealthOut, NetworkPreset, NetworkProfileIn, NetworkProfileOut, ReadyOut
from app.services.network import PRESETS, ToxiproxyClient

router = APIRouter(tags=["system"])
network_router = APIRouter(prefix="/network", tags=["network simulation (demo)"])


@router.get("/health", response_model=HealthOut, summary="Liveness probe")
async def health() -> HealthOut:
    return HealthOut(status="ok")


@router.get(
    "/ready",
    response_model=ReadyOut,
    summary="Readiness probe (database, Redis, storage)",
    responses={503: {"model": ReadyOut, "description": "A dependency is unavailable"}},
)
async def ready(
    session: SessionDep, settings: SettingsDep, storage: StorageDep
) -> ReadyOut | JSONResponse:
    checks: dict[str, str] = {}

    try:
        await asyncio.wait_for(session.execute(text("SELECT 1")), timeout=3)
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {type(exc).__name__}"

    try:
        redis = Redis.from_url(settings.redis_url, socket_connect_timeout=2)
        try:
            await asyncio.wait_for(redis.ping(), timeout=3)
        finally:
            await redis.aclose()
        checks["redis"] = "ok"
    except Exception as exc:
        checks["redis"] = f"error: {type(exc).__name__}"

    try:
        await asyncio.wait_for(run_in_threadpool(storage.ping), timeout=5)
        checks["storage"] = "ok"
    except Exception as exc:
        checks["storage"] = f"error: {type(exc).__name__}"

    ok = all(v == "ok" for v in checks.values())
    body = ReadyOut(status="ok" if ok else "degraded", checks=checks)
    return body if ok else JSONResponse(status_code=503, content=body.model_dump())


def _presets() -> list[NetworkPreset]:
    return [
        NetworkPreset(id=p.id, label=p.label, kbps=p.kbps, latency_ms=p.latency_ms) for p in PRESETS
    ]


@network_router.get(
    "/profile", response_model=NetworkProfileOut, summary="Current media bandwidth profile"
)
async def get_profile(settings: SettingsDep) -> NetworkProfileOut:
    if not settings.toxiproxy_enabled:
        return NetworkProfileOut(enabled=False, active="unthrottled", presets=_presets())
    active = await ToxiproxyClient(settings).active_preset()
    return NetworkProfileOut(enabled=True, active=active, presets=_presets())


@network_router.put(
    "/profile",
    response_model=NetworkProfileOut,
    summary="Throttle the media path via Toxiproxy (demo only)",
    responses={422: {"description": "Unknown preset"}, 503: {"description": "Toxiproxy down"}},
)
async def set_profile(body: NetworkProfileIn, settings: SettingsDep) -> NetworkProfileOut:
    if not settings.toxiproxy_enabled:
        raise ServiceUnavailableError("Network simulation is disabled (TOXIPROXY_ENABLED=false)")
    preset = await ToxiproxyClient(settings).apply(body.preset)
    return NetworkProfileOut(enabled=True, active=preset.id, presets=_presets())
