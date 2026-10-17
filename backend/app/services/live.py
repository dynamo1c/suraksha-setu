"""Push live updates to connected dashboards over WebSocket."""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import WebSocket

log = logging.getLogger(__name__)
_clients: set[WebSocket] = set()
_loop: asyncio.AbstractEventLoop | None = None


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _loop
    _loop = loop


async def connect(ws: WebSocket) -> None:
    await ws.accept()
    _clients.add(ws)


def disconnect(ws: WebSocket) -> None:
    _clients.discard(ws)


async def _send_all(message: str) -> None:
    dead = []
    for ws in list(_clients):
        try:
            await ws.send_text(message)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _clients.discard(ws)


_version = 0      # bumped on every published change: server-side caches key on it (services/memo.py)


def version() -> int:
    return _version


def publish(event: str, data: dict | None = None) -> None:
    """Safe to call from sync route handlers (they run in a worker thread)."""
    global _version
    _version += 1
    if _loop is None or not _clients:
        return
    msg = json.dumps({"event": event, "data": data or {}}, default=str)
    asyncio.run_coroutine_threadsafe(_send_all(msg), _loop)
