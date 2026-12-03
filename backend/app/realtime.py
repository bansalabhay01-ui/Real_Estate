"""Live updates for the sales dashboard over WebSocket.

Connections live in memory, so run a single server process (fine for the hackathon).
Message shapes are in docs/CONTRACTS.md.
"""

import asyncio
from contextlib import suppress
from typing import Any

from fastapi import WebSocket

SEND_TIMEOUT_S = 5  # a dashboard that can't keep up (a sleeping laptop) must not hold up the visitor being tracked


class DashboardHub:
    def __init__(self) -> None:
        self._sockets: set[WebSocket] = set()

    def add(self, ws: WebSocket) -> None:
        """Start sending updates to an accepted connection."""
        self._sockets.add(ws)

    def remove(self, ws: WebSocket) -> None:
        self._sockets.discard(ws)

    async def broadcast(self, message: dict[str, Any]) -> None:
        if self._sockets:
            await asyncio.gather(*(self._send(ws, message) for ws in list(self._sockets)))

    async def _send(self, ws: WebSocket, message: dict[str, Any]) -> None:
        try:
            await asyncio.wait_for(ws.send_json(message), SEND_TIMEOUT_S)
        except Exception:  # the dashboard tab closed mid-send, or is too slow: it reconnects and gets a fresh snapshot
            self.remove(ws)
            with suppress(Exception):
                await asyncio.wait_for(ws.close(code=1013), 1)


hub = DashboardHub()
