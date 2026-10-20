"""ETag / 304 for JSON GETs, so pollers (dashboard every 5 s, citizen app sync) pay nothing when
nothing changed.

Pure ASGI: the JSON body is buffered, hashed (BLAKE2b, 16 bytes) and tagged. If the request's
If-None-Match carries the same tag, a bodiless 304 goes back instead. Works for any client that
keeps the tag (the dashboard's getFresh, the Flutter app's sync, curl). Responses stay
`Cache-Control: no-cache`: browsers and proxies must always ask, but may reuse the body on 304.
GZip (added outside this) then compresses whatever body is left.
"""
from __future__ import annotations

import hashlib


class ETagMiddleware:
    def __init__(self, app, prefix: str = "/api/", max_bytes: int = 8 * 1024 * 1024):
        self.app = app
        self.prefix = prefix
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "GET" or not scope["path"].startswith(self.prefix):
            return await self.app(scope, receive, send)
        inm = None
        for k, v in scope.get("headers", []):
            if k == b"if-none-match":
                inm = v.decode("latin-1")
                break
        start: dict | None = None
        chunks: list[bytes] = []
        passthrough = False

        async def wrapped(message):
            nonlocal start, passthrough
            if passthrough:
                return await send(message)
            if message["type"] == "http.response.start":
                ctype = next((v for k, v in message.get("headers", []) if k == b"content-type"), b"")
                if message["status"] != 200 or not ctype.startswith(b"application/json"):
                    passthrough = True
                    return await send(message)
                start = message
                return None
            if message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
                if message.get("more_body"):
                    if sum(map(len, chunks)) > self.max_bytes:       # too big to buffer: give up tagging
                        passthrough = True
                        await send(start)
                        await send({"type": "http.response.body", "body": b"".join(chunks), "more_body": True})
                    return None
                body = b"".join(chunks)
                # Weak tag: the same JSON may go out gzipped or not.
                tag = 'W/"' + hashlib.blake2b(body, digest_size=16).hexdigest() + '"'
                headers = [(k, v) for k, v in start.get("headers", []) if k not in (b"content-length", b"etag", b"cache-control")]
                headers += [(b"etag", tag.encode()), (b"cache-control", b"no-cache")]
                if inm and tag[2:] in [t.strip().removeprefix("W/") for t in inm.split(",")]:
                    keep = [(k, v) for k, v in headers if k in (b"etag", b"cache-control")]
                    await send({"type": "http.response.start", "status": 304, "headers": keep})
                    return await send({"type": "http.response.body", "body": b""})
                await send({**start, "headers": headers + [(b"content-length", str(len(body)).encode())]})
                return await send({"type": "http.response.body", "body": body})
            return await send(message)

        await self.app(scope, receive, wrapped)


class ClockHeaderMiddleware:
    """Every /api/ answer carries the command center's clock: `X-Clock: <epoch ms>;<speed>`.
    Phones stamp their fixes in server time (the Michaung replay runs in Dec 2023 and the demo
    director can jump it hours ahead); reading it from each answer keeps them right within one
    sync instead of one clock poll every 10 min. Added outside the ETag layer, so 304s carry it too."""

    def __init__(self, app, prefix: str = "/api/"):
        self.app = app
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(self.prefix):
            return await self.app(scope, receive, send)
        from .services import clock

        async def wrapped(msg):
            if msg["type"] == "http.response.start":
                st = clock.status()
                ms = int(clock.now().timestamp() * 1000)
                msg = dict(msg)
                msg["headers"] = [*msg.get("headers", []), (b"x-clock", f"{ms};{st.get('speed', 1.0)}".encode())]
            await send(msg)
        return await self.app(scope, receive, wrapped)


class TimingMiddleware:
    """Server-side time per route (from the request reaching the app to the last byte of the answer),
    kept in memory: GET /api/ops/perf. The stress test reads it, so its numbers do not include the
    test client's own delays."""

    KEEP = 4000

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        import time
        t0 = time.perf_counter()
        status = {"code": 0}

        async def wrapped(msg):
            if msg["type"] == "http.response.start":
                status["code"] = msg["status"]
            await send(msg)
        try:
            await self.app(scope, receive, wrapped)
        finally:
            route = scope.get("route")
            name = f'{scope["method"]} {getattr(route, "path", scope["path"])}'
            if "wait=" in scope.get("query_string", b"").decode("latin-1"):
                name += " (long-poll)"
            PERF.setdefault(name, []).append((time.perf_counter() - t0, status["code"]))
            if len(PERF[name]) > self.KEEP:
                del PERF[name][: len(PERF[name]) - self.KEEP]


PERF: dict[str, list[tuple[float, int]]] = {}
_epoch = {"at": 0.0}


def perf_share(session_factory) -> None:
    """Several worker processes: each saves its timings every 5 s (app_state "perf:<pid>") so
    GET /api/ops/perf shows all of them. A reset (app_state "perf_epoch") clears every process's own."""
    import os
    import threading
    import time

    def loop():
        from sqlalchemy import select
        from . import models as m
        while True:
            time.sleep(5)
            try:
                with session_factory() as db:
                    ep = db.get(m.AppState, "perf_epoch")
                    at = float((ep.value or {}).get("at", 0)) if ep else 0.0
                    if at > _epoch["at"]:
                        PERF.clear()
                        _epoch["at"] = at
                    row = db.get(m.AppState, f"perf:{os.getpid()}") or m.AppState(key=f"perf:{os.getpid()}")
                    row.value = {"t": time.time(), "r": {k: [[round(t * 1000, 1), c] for t, c in v[-2000:]] for k, v in PERF.items()}}
                    db.add(row)
                    db.commit()
            except Exception:
                pass
    threading.Thread(target=loop, name="perf-share", daemon=True).start()


def perf_all(db) -> dict[str, list[tuple[float, int]]]:
    """This process's timings plus the other processes' last saved ones."""
    import os
    import time
    from sqlalchemy import select
    from . import models as m
    merged = {k: list(v) for k, v in PERF.items()}
    for row in db.scalars(select(m.AppState).where(m.AppState.key.startswith("perf:"))).all():
        if row.key == f"perf:{os.getpid()}" or time.time() - (row.value or {}).get("t", 0) > 60:
            continue
        for k, xs in (row.value or {}).get("r", {}).items():
            merged.setdefault(k, []).extend((t / 1000, c) for t, c in xs)
    return merged


def perf_reset(db) -> None:
    import time
    from . import models as m
    PERF.clear()
    row = db.get(m.AppState, "perf_epoch") or m.AppState(key="perf_epoch")
    row.value = {"at": time.time()}
    _epoch["at"] = row.value["at"]
    db.add(row)
    from sqlalchemy import delete
    db.execute(delete(m.AppState).where(m.AppState.key.startswith("perf:")))
    db.commit()


def perf_summary(source: dict | None = None) -> list[dict]:
    out = []
    for name, xs in (PERF if source is None else source).items():
        ts = sorted(t for t, _ in xs)
        n = len(ts)
        pick = lambda p: round(ts[min(n - 1, int(n * p))] * 1000, 1)
        out.append({"route": name, "n": n, "p50_ms": pick(0.5), "p95_ms": pick(0.95), "p99_ms": pick(0.99),
                    "max_ms": round(ts[-1] * 1000, 1), "errors": sum(1 for _, c in xs if c >= 500)})
    return sorted(out, key=lambda x: -x["p95_ms"])
