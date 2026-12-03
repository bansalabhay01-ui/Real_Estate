"""WebSocket feed for the sales dashboard: a snapshot on connect, then live updates."""

import asyncio
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool

from ..auth import SUBPROTOCOL, session_end
from ..realtime import hub
from ..tracking import list_leads, list_visitors

router = APIRouter(tags=["dashboard"])
SIGN_IN_AGAIN = 4401


@router.websocket("/ws/dashboard")
async def dashboard_feed(ws: WebSocket) -> None:
    """The browser offers two subprotocols, "leadops" and its session, which a WebSocket can't send as a header. Without a
    good session the connection is refused before it opens, and it closes when the session ends."""
    ends = next((end for offer in ws.scope.get("subprotocols") or [] if (end := session_end(offer))), None)
    if ends is None:
        await ws.close(code=SIGN_IN_AGAIN)
        return
    await ws.accept(subprotocol=SUBPROTOCOL)
    try:
        visitors = await run_in_threadpool(list_visitors, 50)
        leads = await run_in_threadpool(list_leads, 20)
        await ws.send_json(
            {
                "type": "snapshot",
                "visitors": [visitor.model_dump(mode="json") for visitor in visitors],
                "leads": [lead.model_dump(mode="json") for lead in leads],
            }
        )
        hub.add(ws)
        while (left := ends - time.time()) > 0:
            # The dashboard never sends anything: this waits until it disconnects or its session is over.
            message = await asyncio.wait_for(ws.receive(), timeout=left)
            if message["type"] == "websocket.disconnect":
                return
        await ws.close(code=SIGN_IN_AGAIN)
    except TimeoutError:
        await ws.close(code=SIGN_IN_AGAIN)
    except WebSocketDisconnect:
        pass
    finally:
        hub.remove(ws)
