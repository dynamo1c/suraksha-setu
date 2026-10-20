"""Change signals: push live updates to connected dashboards over WebSocket, and tell caches and
waiting phones that something changed.

With several API processes (uvicorn --workers N, env SURAKSHA_WORKERS), every change is also sent to
the other processes through PostgreSQL LISTEN/NOTIFY (channel "suraksha_live"): each process applies
its own changes at once and the others' a few milliseconds later, so caches, long-polls, WebSocket
dashboards and the replay clock agree whichever process a request lands on.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time

from fastapi import WebSocket

log = logging.getLogger(__name__)
_clients: set[WebSocket] = set()
_loop: asyncio.AbstractEventLoop | None = None
CHANNEL = "suraksha_live"
_PID = os.getpid()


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
# Events after which the replay clock / mode may have changed: their message carries both.
CLOCKY = frozenset({"clock", "scenario", "demo", "emergency_declared", "emergency_ended"})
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


def _apply(event: str, data: dict, minor: bool, ids: set | None) -> None:
    global _version, _phone_version
    if not minor:
        _version += 1
    if ids is None:
        _phone_version += 1
    else:
        for c in ids:
            _woken[c] = _woken.get(c, 0) + 1
    if _loop is None or not _clients:
        return
    msg = json.dumps({"event": event, "data": data}, default=str)
    asyncio.run_coroutine_threadsafe(_send_all(msg), _loop)


def publish(event: str, data: dict | None = None, wake: tuple | list | set = ()) -> None:
    """Safe to call from sync route handlers (they run in a worker thread). `wake`: citizen ids whose
    waiting long-poll should look again even though nothing global changed."""
    data = data or {}
    minor = event in MINOR
    ids: set | None = set(wake)
    if not minor:
        from .wake import resolve
        who = resolve(event, data)
        ids = None if who is None else ids | who
    _apply(event, data, minor, ids)
    if _peers.enabled:
        _peers.send(event, data, minor, ids)


# ---------- other API processes ----------

class _Peers:
    """NOTIFY to / LISTEN from the other worker processes (only when SURAKSHA_WORKERS > 1)."""

    def __init__(self) -> None:
        self.enabled = False
        self.dsn = ""
        self._conn = None
        self._lock = threading.Lock()

    def start(self, database_url: str) -> None:
        if int(os.environ.get("SURAKSHA_WORKERS", "1")) <= 1:
            return
        self.dsn = database_url.replace("postgresql+psycopg://", "postgresql://")
        self.enabled = True
        threading.Thread(target=self._listen, name="live-listen", daemon=True).start()
        log.info("live: sharing changes with the other API processes (pid %s)", _PID)

    def send(self, event: str, data: dict, minor: bool, ids: set | None) -> None:
        msg = {"o": _PID, "e": event, "m": minor, "w": sorted(ids) if ids is not None else None, "d": data}
        if event in CLOCKY:
            from . import clock, scenario
            msg["c"], msg["s"] = clock.state(), scenario.current()
        text = json.dumps(msg, default=str, separators=(",", ":"))
        if len(text) > 7800:                         # NOTIFY payloads stop at 8000 bytes
            msg["d"] = {}
            if msg["w"] is not None and len(msg["w"]) > 900:
                msg["w"] = None                      # too many people to list: everyone looks again
            text = json.dumps(msg, default=str, separators=(",", ":"))
        for attempt in (1, 2):
            try:
                with self._lock:
                    if self._conn is None or self._conn.closed:
                        import psycopg
                        self._conn = psycopg.connect(self.dsn, autocommit=True)
                    self._conn.execute("SELECT pg_notify(%s, %s)", (CHANNEL, text))
                return
            except Exception:
                log.exception("live: notify failed (try %d)", attempt)
                self._conn = None

    def _listen(self) -> None:
        import psycopg
        while True:
            try:
                with psycopg.connect(self.dsn, autocommit=True) as conn:
                    conn.execute(f"LISTEN {CHANNEL}")
                    for n in conn.notifies():
                        self._receive(n.payload)
            except Exception:
                log.exception("live: listener lost its connection; retrying")
                time.sleep(2)

    def _receive(self, payload: str) -> None:
        try:
            msg = json.loads(payload)
        except ValueError:
            return
        if msg.get("o") == _PID:
            return
        if "c" in msg:                               # the clock / mode changed in another process
            from . import clock, scenario
            clock.restore(msg["c"])
            scenario.set_current(msg.get("s"))
        w = msg.get("w")
        _apply(msg["e"], msg.get("d") or {}, bool(msg.get("m")), None if w is None else set(w))


_peers = _Peers()


def start_peers(database_url: str) -> None:
    _peers.start(database_url)
