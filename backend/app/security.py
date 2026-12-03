"""Guard rails around the whole API: a limit on request size, safe response headers, and a limit on wrong passcodes."""

import ipaddress
import math
import os
import threading
import time
from collections import deque

from fastapi import HTTPException
from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse

MAX_BODY_BYTES = 256 * 1024  # a full event batch is the largest thing anyone sends
TOO_LARGE = "That request is too large"


def on_render() -> bool:
    """Render sets RENDER on every service it runs."""
    return bool(os.environ.get("RENDER"))


class Guard:
    """ASGI middleware. A request body over MAX_BODY_BYTES is refused before it fills the memory (also when it comes
    without a Content-Length), and every answer carries headers that stop browsers guessing its type, framing it, or
    keeping a copy of personal data. WebSockets pass through untouched."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope["path"]

        async def send_guarded(message) -> None:
            if message["type"] == "http.response.start":
                self._add_headers(MutableHeaders(scope=message), path)
            await send(message)

        length = next((value for name, value in scope["headers"] if name == b"content-length"), b"")
        if length.isdigit() and (len(length) > 12 or int(length) > MAX_BODY_BYTES):
            await JSONResponse({"detail": TOO_LARGE}, status_code=413)(scope, receive, send_guarded)
            return

        received = 0

        async def receive_limited():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_BODY_BYTES:
                    raise HTTPException(status_code=413, detail=TOO_LARGE)
            return message

        await self.app(scope, receive_limited, send_guarded)

    @staticmethod
    def _add_headers(headers: MutableHeaders, path: str) -> None:
        if path != "/events":  # nobody reads that answer when a page closes; with nosniff browsers then cut the connection
            headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Referrer-Policy", "no-referrer")
        if not path.startswith("/sdk/"):  # the tracking script may be cached, what the API answers may not
            headers.setdefault("Cache-Control", "no-store")
        if headers.get("content-type", "").startswith("application/json"):
            headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        if on_render():
            headers.setdefault("Strict-Transport-Security", "max-age=31536000")


# ---------------------------------------------------------------- guessing the passcode


def caller_address(conn: HTTPConnection) -> str:
    """Where a sign-in attempt comes from, in a form the caller can't make up.

    On Render, Cloudflare sets CF-Connecting-IP itself. Anywhere else no header can be trusted, so the address of the
    connection counts (unlike utils.client_ip, which also reads X-Forwarded-For for the visitor's details). An IPv6
    network hands out a whole /64 to one household, so that is one caller."""
    address = (conn.headers.get("cf-connecting-ip") or "").strip() if on_render() else ""
    address = address or (conn.client.host if conn.client else "unknown")
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address[:64]
    return str(ipaddress.ip_network(f"{parsed}/64", strict=False)) if parsed.version == 6 else str(parsed)


class WrongPasscodes:
    """At most `limit` wrong passcodes from one address in `window_s` seconds; after that it has to wait. Kept in memory,
    so it assumes one server process (as realtime.py does). Hold `lock` around a check and what follows from it."""

    def __init__(self, limit: int, window_s: float) -> None:
        self.limit, self.window_s = limit, window_s
        self.lock = threading.Lock()
        self._tries: dict[str, deque[float]] = {}

    def wait(self, address: str) -> int:
        """Seconds until this address may try again, 0 when it may try now."""
        tries = self._tries.get(address)
        now = time.monotonic()
        while tries and now - tries[0] >= self.window_s:
            tries.popleft()
        if not tries or len(tries) < self.limit:
            return 0
        return max(1, math.ceil(self.window_s - (now - tries[0])))

    def add(self, address: str) -> None:
        now = time.monotonic()
        if len(self._tries) > 10_000:  # forget addresses that have gone quiet, so memory stays small
            self._tries = {key: tries for key, tries in self._tries.items() if tries and now - tries[-1] < self.window_s}
        self._tries.setdefault(address, deque()).append(now)

    def forget(self, address: str) -> None:
        self._tries.pop(address, None)

    def clear(self) -> None:
        with self.lock:
            self._tries.clear()
