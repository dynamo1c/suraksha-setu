"""Suraksha Setu backend.

Run locally:   uvicorn app.main:app --reload
API docs:      http://localhost:8000/docs
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from .config import settings
from .db import SessionLocal, init_db
from .http_cache import ClockHeaderMiddleware, ETagMiddleware, TimingMiddleware
from .routers import broadcast, citizens, data, demo, evacuation, facilities, gateway, modes, official, rescue, shelter_ops
from .routers.common import official_key_ok
from .services import clock, engine, leader, live, live_feeds, scenario

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("suraksha")


def _detector_tick() -> None:
    if not leader.is_leader():
        return
    db = SessionLocal()
    try:
        em = engine.active_emergency(db)
        if em:
            live.publish("rescue", engine.run_detector(db, em))
            from .services import evacuation
            evacuation.tick(db)                  # wave 2 of evacuation warnings when its time comes
    except Exception:
        log.exception("detector run failed")
    finally:
        db.close()


def _privacy_tick() -> None:
    if not leader.is_leader():
        return
    from .services import privacy
    db = SessionLocal()
    try:
        done = privacy.purge_due(db)
        if done:
            log.info("location data deleted for emergencies %s (retention over)", done)
    except Exception:
        log.exception("privacy purge failed")
    finally:
        db.close()


async def _privacy_loop() -> None:
    """Location data of ended emergencies is deleted when its retention time is over (checked hourly)."""
    while True:
        await asyncio.to_thread(_privacy_tick)
        await asyncio.sleep(3600)


def _demo_tick() -> None:
    if not leader.is_leader():
        return
    from .services import demo as demo_sim
    db = SessionLocal()
    try:
        demo_sim.tick(db)
    except Exception:
        log.exception("demo tick failed")
    finally:
        db.close()


async def _demo_loop() -> None:
    """Simulated rescue teams (services/demo.py) move on the replay clock: a short loop, cheap when idle."""
    while True:
        await asyncio.sleep(5)
        await asyncio.to_thread(_demo_tick)


async def _detector_loop() -> None:
    """While an emergency is active, re-score everyone every `detector_interval_s` seconds."""
    while True:
        await asyncio.sleep(settings.detector_interval_s)
        await asyncio.to_thread(_detector_tick)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with SessionLocal() as db:
        engine.load_clock(db)          # resume a replay that was running before a restart
        scenario.load(db)              # live monitor or which past disaster
    live_feeds.warm()
    log.info("mode: %s, clock: %s", scenario.current(), clock.status())
    live.bind_loop(asyncio.get_running_loop())
    live.start_peers(settings.database_url)     # several worker processes: share change signals and the clock
    leader.start(settings.database_url)         # ... and only one of them runs the loops below
    import os
    if int(os.environ.get("SURAKSHA_WORKERS", "1")) > 1:
        from .http_cache import perf_share
        perf_share(SessionLocal)
    # Sync handlers run in anyio's thread pool (40 threads by default). Phones' uplinks and long-poll
    # recomputes share it with the dashboard: give it as many threads as the DB pool has connections.
    import anyio
    import os as _os
    anyio.to_thread.current_default_thread_limiter().total_tokens = (
        int(_os.environ.get("DB_POOL", "30")) + int(_os.environ.get("DB_OVERFLOW", "50")))
    task = asyncio.create_task(_detector_loop())
    purge_task = asyncio.create_task(_privacy_loop())
    demo_task = asyncio.create_task(_demo_loop())
    log.info("Suraksha Setu API ready")
    yield
    task.cancel()
    purge_task.cancel()
    demo_task.cancel()


app = FastAPI(title="Suraksha Setu API", version="0.1.0", lifespan=lifespan,
              description="Integrated cyclone & flood disaster management: shelters, safe routes, "
                          "stranded-person detection, SMS fallback and field sensors.")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins.split(","),
                   allow_methods=["*"], allow_headers=["*"], expose_headers=["ETag"])
# Inner to outer: CORS, ETag/304 (hashes the plain JSON), GZip (compresses what is left to send).
app.add_middleware(ETagMiddleware)
app.add_middleware(ClockHeaderMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
app.add_middleware(TimingMiddleware)
app.include_router(citizens.router)
app.include_router(official.router)
app.include_router(gateway.router)
app.include_router(data.router)
app.include_router(modes.router)
app.include_router(facilities.router)
app.include_router(rescue.router)
app.include_router(evacuation.router)
app.include_router(shelter_ops.router)
app.include_router(broadcast.router)
app.include_router(demo.router)


@app.get("/api/health")
def health():
    return {"ok": True, "clock": clock.status()}


@app.websocket("/ws")
async def ws(websocket: WebSocket, key: str | None = None):
    # Live events carry names and phone numbers (SOS), so the socket needs the official passcode too.
    if not official_key_ok(key):
        await websocket.close(code=4401)
        return
    await live.connect(websocket)
    try:
        while True:
            await websocket.receive_text()     # dashboards only listen; this keeps the socket open
    except (WebSocketDisconnect, Exception):
        live.disconnect(websocket)
