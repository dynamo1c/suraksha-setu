"""Background allocation runs, off the request so the dashboard and the phones stay snappy."""
from __future__ import annotations

import logging
import threading

from ..db import SessionLocal
from . import engine, live

log = logging.getLogger(__name__)
DEBOUNCE_S = 2.0

_timer: threading.Timer | None = None
_lock = threading.Lock()


def rebalance_now(reason: str) -> None:
    """Re-run allocation for the active emergency and tell everyone listening."""
    db = SessionLocal()
    try:
        em = engine.active_emergency(db)
        if not em:
            return
        summary = engine.run_allocation(db, em)
        summary["reason"] = reason
        live.publish("allocation", summary)
    except Exception:
        log.exception("rebalance failed")
    finally:
        db.close()


def rebalance_soon(reason: str, delay_s: float = DEBOUNCE_S) -> None:
    """One allocation run a moment from now, however many callers ask meanwhile (e.g. 100 phones
    sending their first fix right after a declaration cause one run, not 100)."""
    global _timer
    with _lock:
        if _timer is not None and _timer.is_alive():
            return

        def run():
            global _timer
            with _lock:
                _timer = None
            rebalance_now(reason)

        _timer = threading.Timer(delay_s, run)
        _timer.daemon = True
        _timer.start()
