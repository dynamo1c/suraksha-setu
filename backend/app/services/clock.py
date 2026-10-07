"""System clock with a replay mode.

For the demo we replay Cyclone Michaung (Dec 2023) as if it were happening
now. Setting a simulated time makes every timestamp, ping-silence check and
rescue score use that time instead of the real clock.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

_offset: Optional[timedelta] = None
_speed: float = 1.0
_anchor_real: Optional[datetime] = None
_anchor_sim: Optional[datetime] = None


def now() -> datetime:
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


def status() -> dict:
    return {"now": now().isoformat(), "simulated": _anchor_real is not None, "speed": _speed}
