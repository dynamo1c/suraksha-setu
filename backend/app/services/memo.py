"""Tiny result cache for read endpoints that are polled far more often than their data changes.

An entry is reused while it is younger than `ttl_s`, its `tag` is the same (e.g. the replay clock's
minute) AND nothing was published on the live bus since it was built (every write in the API calls
live.publish, which bumps live.version()).

Single flight: when an entry is out of date, ONE caller rebuilds it; callers arriving meanwhile get
the previous value (a moment old) instead of all rebuilding at once. Without this, the people-status
rebuild (every ping of the emergency) ran in dozens of threads at once under load and took 61 % of
the API's CPU (scripts/stress_test.py, 20 Oct). A caller with nothing to fall back on waits for the
builder.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Callable, Hashable, TypeVar

from . import live

T = TypeVar("T")
MAX_ENTRIES = 5000           # phones' sync states are cached per phone (services/uplink.py)
_store: "OrderedDict[Hashable, tuple[int, float, Hashable, object]]" = OrderedDict()
_locks: dict[Hashable, threading.Lock] = {}
_guard = threading.Lock()


def cached(key: Hashable, ttl_s: float, build: Callable[[], T], tag: Hashable = None, versioned: bool = True) -> T:
    """versioned=False: valid while the tag and the TTL hold, whatever was published (the caller's tag
    already says what matters to it)."""
    v, now = (live.version() if versioned else 0), time.monotonic()
    hit = _store.get(key)
    if hit and hit[0] == v and hit[2] == tag and now - hit[1] < ttl_s:
        return hit[3]  # type: ignore[return-value]
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    if hit is not None and not lock.acquire(blocking=False):
        return hit[3]  # type: ignore[return-value]   # being rebuilt right now: the previous answer will do
    if hit is None:
        lock.acquire()
    try:
        again = _store.get(key)                 # built by another caller while we waited?
        if again is not None and again is not hit and again[0] == (live.version() if versioned else 0) and again[2] == tag:
            return again[3]  # type: ignore[return-value]
        v = live.version() if versioned else 0
        value = build()
        with _guard:
            _store[key] = (v, time.monotonic(), tag, value)
            _store.move_to_end(key)
            while len(_store) > MAX_ENTRIES:
                old, _ = _store.popitem(last=False)
                _locks.pop(old, None)
        return value
    finally:
        lock.release()


def clear() -> None:
    with _guard:
        _store.clear()
