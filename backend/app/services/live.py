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


_version = 0      # bumped on every change that can alter what readers see: caches (services/memo.py) and
                  # waiting long-polls key on it
# A location fix or a logged SMS changes nothing a cache or another phone shows right away (people's
# statuses are rebuilt on a short TTL anyway). Counting them made every ping invalidate every cache and
# wake every waiting phone: 100 phones sending fixes stalled the API (scripts/stress_test.py, 20 Oct).
MINOR = frozenset({"ping_wire", "ping_sms", "sms", "team_pos"})
# Waiting phones (long-poll) look again on a city-wide change (`phone_version`) or a change for them
# (`woken`): services/wake.py decides which an event is. An SOS wakes its household, not the city.
_phone_version = 0
_woken: dict[int, int] = {}


def version() -> int:
    return _version


def phone_version() -> int:
    return _phone_version


def woken(citizen_id: int) -> int:
    return _woken.get(citizen_id, 0)


def publish(event: str, data: dict | None = None, wake: tuple | list | set = ()) -> None:
    """Safe to call from sync route handlers (they run in a worker thread). `wake`: citizen ids whose
    waiting long-poll should look again even though nothing global changed."""
    global _version, _phone_version
    ids: set | None = set(wake)
    if event not in MINOR:
        _version += 1
        from .wake import resolve
        who = resolve(event, data or {})
        ids = None if who is None else ids | who
    if ids is None:
        _phone_version += 1
    else:
        for c in ids:
            _woken[c] = _woken.get(c, 0) + 1
    if _loop is None or not _clients:
        return
    msg = json.dumps({"event": event, "data": data or {}}, default=str)
    asyncio.run_coroutine_threadsafe(_send_all(msg), _loop)
