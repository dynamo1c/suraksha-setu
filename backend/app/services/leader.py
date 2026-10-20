"""One API process runs the background loops (detector, demo bots, privacy purge).

With several worker processes each would otherwise run every loop: the detector N times a minute,
the simulated teams moving N times as fast. The process holding a PostgreSQL session advisory lock on
its own connection is the leader; if it dies, its connection closes, the lock is released and another
process takes over within LEADER_RETRY_S.
"""
from __future__ import annotations

import logging
import os
import threading
import time

log = logging.getLogger(__name__)
LEADER_LOCK = 724_003
LEADER_RETRY_S = 10
_leader = threading.Event()


def is_leader() -> bool:
    return _leader.is_set()


def start(database_url: str) -> None:
    if int(os.environ.get("SURAKSHA_WORKERS", "1")) <= 1:
        _leader.set()                          # one process: it does everything
        return
    dsn = database_url.replace("postgresql+psycopg://", "postgresql://")
    threading.Thread(target=_hold, args=(dsn,), name="leader", daemon=True).start()


def _hold(dsn: str) -> None:
    import psycopg
    while True:
        try:
            with psycopg.connect(dsn, autocommit=True) as conn:
                while True:
                    if not _leader.is_set():
                        if conn.execute("SELECT pg_try_advisory_lock(%s)", (LEADER_LOCK,)).fetchone()[0]:
                            _leader.set()
                            log.info("leader: pid %s runs the background loops", os.getpid())
                    else:
                        conn.execute("SELECT 1")       # keep the connection (and so the lock) alive
                    time.sleep(LEADER_RETRY_S)
        except Exception:
            if _leader.is_set():
                log.warning("leader: lost the lock connection (pid %s)", os.getpid())
            _leader.clear()
            time.sleep(2)
