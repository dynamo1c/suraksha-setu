"""Tiny result cache for read endpoints that are polled far more often than their data changes.

An entry is reused while it is younger than `ttl_s` AND nothing was published on the live bus
since it was built (every write in the API calls live.publish, which bumps live.version()).
"""
from __future__ import annotations

import threading
import time
from typing import Callable, TypeVar

from . import live

T = TypeVar("T")
_store: dict[str, tuple[int, float, object]] = {}
_lock = threading.Lock()


def cached(key: str, ttl_s: float, build: Callable[[], T]) -> T:
    v, now = live.version(), time.monotonic()
    hit = _store.get(key)
    if hit and hit[0] == v and now - hit[1] < ttl_s:
        return hit[2]  # type: ignore[return-value]
    value = build()
    with _lock:
        _store[key] = (v, now, value)
    return value


def clear() -> None:
    with _lock:
        _store.clear()
