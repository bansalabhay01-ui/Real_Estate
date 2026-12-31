"""Site visits: requested through the assistant, or booked, changed and deleted by the sales team from the dashboard."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from fastapi.concurrency import run_in_threadpool

from ..ai.assistant import visit_confirmation
from ..auth import DASHBOARD_ONLY, is_sales
from ..realtime import hub
from ..schemas import VisitIn, VisitOut, VisitRemoved, VisitUpdate
from ..scoring.engine import publish, score_safely
from ..tracking import VisitProblem, list_site_visits, remove_site_visit, request_visit, reserved_id, update_site_visit
from ..utils import ENQUIRIES_PER_IP, TOO_MANY_ENQUIRIES, client_ip

router = APIRouter(tags=["visits"])
VisitId = Annotated[int, Path(ge=1, le=2**31 - 1)]


def for_visitor(visit: VisitOut) -> VisitOut:
    """What the website gets back: never a name or number, because all it takes to ask is a browser's anonymous ID."""
    return visit.model_copy(update={"name": None, "phone": None})


@router.post("/visits", response_model=VisitOut, status_code=201)
async def create_visit(payload: VisitIn, request: Request) -> VisitOut:
    """Book a site visit. A visitor who hasn't left contact details sends them here, and they become an enquiry. Only the
    sales team can book as `dashboard`, and only they get the buyer's name and number back."""
    sales = is_sales(request)
    if not sales:
        hidden = {"visitor_id": None} if reserved_id(payload.visitor_id) else {}
        payload = payload.model_copy(update={"source": "assistant", **hidden})
        if payload.phone and not ENQUIRIES_PER_IP.allow(client_ip(request) or "unknown"):  # new contact details become an enquiry
            raise HTTPException(status_code=429, detail=TOO_MANY_ENQUIRIES)
    try:
        visit, lead = await run_in_threadpool(request_visit, payload, client_ip(request), request.headers.get("user-agent"))
    except VisitProblem as problem:
        raise HTTPException(status_code=problem.status, detail=problem.detail) from None
    update = await run_in_threadpool(score_safely, visit.visitor_id)
    if lead:
        label = update.visitor.label if update else lead.label
        await hub.broadcast({"type": "lead_created", "lead": lead.model_copy(update={"label": label}).model_dump(mode="json")})
    await publish(None, update)
    await hub.broadcast({"type": "visit_booked", "visit": visit.model_dump(mode="json")})
    visit = visit.model_copy(update={"confirmation": visit_confirmation(payload.language, visit)})
    return visit if sales else for_visitor(visit)


@router.get("/visits", response_model=list[VisitOut], dependencies=DASHBOARD_ONLY)
def get_visits(
    limit: int = Query(50, ge=1, le=200),
    status: Literal["requested", "confirmed", "done", "cancelled"] | None = Query(None),
) -> list[VisitOut]:
    """Visits still to come, soonest first, then past ones."""
    return list_site_visits(limit=limit, status=status)


@router.patch("/visits/{visit_id}", response_model=VisitOut, dependencies=DASHBOARD_ONLY)
async def change_visit(visit_id: VisitId, change: VisitUpdate) -> VisitOut:
    """Confirm, move or cancel a visit. A cancelled visit stops counting towards the visitor's intent."""
    try:
        visit = await run_in_threadpool(update_site_visit, visit_id, change)
    except VisitProblem as problem:
        raise HTTPException(status_code=problem.status, detail=problem.detail) from None
    if visit is None:
        raise HTTPException(status_code=404, detail="Site visit not found")
    await publish(None, await run_in_threadpool(score_safely, visit.visitor_id))
    await hub.broadcast({"type": "visit_updated", "visit": visit.model_dump(mode="json")})
    return visit


@router.delete("/visits/{visit_id}", response_model=VisitRemoved, dependencies=DASHBOARD_ONLY)
async def delete_visit(visit_id: VisitId) -> VisitRemoved:
    """Delete a visit for good. Cancelling it instead keeps it on record."""
    visitor_id = await run_in_threadpool(remove_site_visit, visit_id)
    if visitor_id is None:
        raise HTTPException(status_code=404, detail="Site visit not found")
    await publish(None, await run_in_threadpool(score_safely, visitor_id))
    await hub.broadcast({"type": "visit_deleted", "visit_id": visit_id, "visitor_id": visitor_id})
    return VisitRemoved()
