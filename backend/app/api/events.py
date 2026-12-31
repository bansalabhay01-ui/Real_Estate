"""POST /events: behaviour events from the tracking SDK (sdk/leadops.js)."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError

from ..schemas import EventBatchIn, EventsAccepted
from ..scoring.engine import publish, score_safely
from ..scoring.nudge import next_offer
from ..tracking import reserved_id, store_event_batch
from ..utils import EVENT_UNIT_BYTES, EVENTS_PER_IP, client_ip

router = APIRouter(tags=["events"])


@router.post("/events", response_model=EventsAccepted, response_model_exclude_none=True)
async def ingest_events(request: Request) -> EventsAccepted:
    """Store a batch of events. The body is an EventBatchIn as JSON (see docs/CONTRACTS.md). When the assistant has an
    offer for this visitor, it comes back in the response as `nudge`.

    The SDK sends the JSON as text/plain, so browsers skip the CORS preflight and navigator.sendBeacon works
    when the page closes. That's why the body is parsed here rather than by FastAPI. security.Guard limits its size.
    Too many batches from one IP address in a minute get a 429 (utils.EVENTS_PER_IP).
    """
    body = await request.body()
    if not EVENTS_PER_IP.allow(client_ip(request) or "unknown", cost=1 + len(body) // EVENT_UNIT_BYTES):
        raise HTTPException(status_code=429, detail="Too many events at once")
    try:
        batch = EventBatchIn.model_validate_json(body)
    except ValidationError as exc:
        detail = exc.errors(include_url=False, include_context=False, include_input=False)
        raise HTTPException(status_code=422, detail=detail) from None
    if reserved_id(batch.visitor_id):
        raise HTTPException(status_code=422, detail="That visitor ID is reserved")

    visitor = await run_in_threadpool(store_event_batch, batch, client_ip(request), request.headers.get("user-agent"))
    update = await run_in_threadpool(score_safely, batch.visitor_id)  # rules + model: a few milliseconds
    await publish(visitor, update)
    offer = await run_in_threadpool(next_offer, batch)
    return EventsAccepted(accepted=len(batch.events), nudge=offer)
