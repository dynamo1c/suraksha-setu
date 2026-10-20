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
