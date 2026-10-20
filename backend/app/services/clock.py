"""System clock with a replay mode.

For the demo we replay Cyclone Michaung (Dec 2023) as if it were happening
now. Setting a simulated time makes every timestamp, ping-silence check and
rescue score use that time instead of the real clock.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Optional

_offset: Optional[timedelta] = None
_speed: float = 1.0
_anchor_real: Optional[datetime] = None
_anchor_sim: Optional[datetime] = None


# A scheduled demo event (services/demo.py: an SMS due at 14:20 delivered after a time jump) runs as if it
# were 14:20: every timestamp it writes is its own. Per thread / task, never seen by other requests.
_at: ContextVar[Optional[datetime]] = ContextVar("clock_at", default=None)


@contextmanager
def at(t: datetime):
    token = _at.set(t)
    try:
        yield
    finally:
        _at.reset(token)


def now() -> datetime:
    o = _at.get()
    if o is not None:
        return o
    real = datetime.now(timezone.utc)
    if _anchor_real is None:
        return real
    return _anchor_sim + (real - _anchor_real) * _speed


def set_simulated(at: datetime, speed: float = 1.0) -> None:
    """Start replay: from now on, time flows from `at`, `speed` times faster than real."""
    global _anchor_real, _anchor_sim, _speed
    _anchor_real = datetime.now(timezone.utc)
    _anchor_sim = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    _speed = speed


def reset() -> None:
    global _anchor_real, _anchor_sim, _speed
    _anchor_real = _anchor_sim = None
    _speed = 1.0


def state() -> Optional[dict]:
    """What must be saved so a restarted API continues the same replay (None = real time)."""
    if _anchor_real is None:
        return None
    return {"anchor_real": _anchor_real.isoformat(), "anchor_sim": _anchor_sim.isoformat(), "speed": _speed}


def restore(saved: Optional[dict]) -> None:
    """Resume a saved replay. Time keeps flowing while the API was down, as it would live."""
    global _anchor_real, _anchor_sim, _speed
    if not saved:
        reset()
        return
    _anchor_real = datetime.fromisoformat(saved["anchor_real"])
    _anchor_sim = datetime.fromisoformat(saved["anchor_sim"])
    _speed = float(saved["speed"])


def status() -> dict:
    return {"now": now().isoformat(), "simulated": _anchor_real is not None, "speed": _speed}
