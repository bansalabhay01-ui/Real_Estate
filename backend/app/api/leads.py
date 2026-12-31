"""Enquiries: the website's form, the phone check, and the sales team adding, changing and deleting them."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Path, Query, Request
from fastapi.concurrency import run_in_threadpool

from ..auth import DASHBOARD_ONLY
from ..realtime import hub
from ..schemas import LeadAccepted, LeadChange, LeadIn, LeadOut, LeadRemoved, ManualLeadIn, OtpCheckIn, OtpResult
from ..scoring.engine import broadcast_snapshot, classify_in_background, publish, score_safely
from ..tracking import (
    OtpProblem,
    RecordProblem,
    add_lead,
    change_lead,
    check_otp,
    get_lead,
    list_leads,
    remove_lead,
    reserved_id,
    start_otp,
    store_lead,
)
from ..utils import ENQUIRIES_PER_IP, TOO_MANY_ENQUIRIES, client_ip

router = APIRouter(tags=["leads"])
LeadId = Annotated[int, Path(ge=1, le=2**31 - 1)]


@router.post("/leads", response_model=LeadAccepted, status_code=201)
async def create_lead(payload: LeadIn, request: Request, background: BackgroundTasks) -> LeadAccepted:
    """Save an enquiry. Bot-looking ones are saved too and get the same answer, so scoring can label them
    and bots get no hint that they were spotted. A message is classified (end buyer, broker, ...) afterwards.
    Without consent nothing is saved (`422`, DPDP Act 2023). More than 10 enquiries a minute from one IP address get a `429`."""
    if not payload.consent:
        raise HTTPException(status_code=422, detail="Please agree to be contacted about this enquiry")
    if not ENQUIRIES_PER_IP.allow(client_ip(request) or "unknown"):
        raise HTTPException(status_code=429, detail=TOO_MANY_ENQUIRIES)
    if reserved_id(payload.visitor_id):  # IDs only the server makes: keep the enquiry, under an ID of its own
        payload = payload.model_copy(update={"visitor_id": None})
    lead, visitor = await run_in_threadpool(store_lead, payload, client_ip(request), request.headers.get("user-agent"))
    update = await run_in_threadpool(score_safely, lead.visitor_id)
    if update:  # the enquiry reaches the dashboard with its visitor's new label
        lead = lead.model_copy(update={"label": update.visitor.label})
    await hub.broadcast({"type": "lead_created", "lead": lead.model_dump(mode="json")})
    await publish(visitor, update)
    if payload.message:
        background.add_task(classify_in_background, lead.visitor_id, client_ip(request) or "unknown")
    return LeadAccepted(lead_id=lead.id, otp=await run_in_threadpool(start_otp, lead.id))


@router.post("/leads/{lead_id}/verify", response_model=OtpResult)
async def verify_phone(lead_id: LeadId, payload: OtpCheckIn) -> OtpResult:
    """Check the 6-digit code. It is mocked for the demo: no SMS is sent, and the code comes back with the enquiry."""
    try:
        result, visitor_id = await run_in_threadpool(check_otp, lead_id, payload.token, payload.code)
    except OtpProblem as problem:
        raise HTTPException(status_code=problem.status, detail=problem.detail) from None
    if result.verified:
        await publish(None, await run_in_threadpool(score_safely, visitor_id))
    return result


@router.get("/leads", response_model=list[LeadOut], dependencies=DASHBOARD_ONLY)
def get_leads(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0, le=10_000_000),
    q: str | None = Query(None, max_length=100, description="a name, an email, a home's ID or part of a phone number"),
) -> list[LeadOut]:
    """Newest first."""
    return list_leads(limit=limit, offset=offset, q=q)


@router.get("/leads/{lead_id}", response_model=LeadOut, dependencies=DASHBOARD_ONLY)
def get_one_lead(lead_id: LeadId) -> LeadOut:
    lead = get_lead(lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


# ---------------------------------------------------------------- the sales team's changes


async def _attempt(work, *args):
    try:
        return await run_in_threadpool(work, *args)
    except RecordProblem as problem:
        raise HTTPException(status_code=problem.status, detail=problem.detail) from None


async def _share(kind: str, lead: LeadOut) -> LeadOut:
    """Rescore the buyer, then tell every open dashboard."""
    update = await run_in_threadpool(score_safely, lead.visitor_id)
    if update:
        lead = lead.model_copy(update={"label": update.visitor.label})
    await hub.broadcast({"type": kind, "lead": lead.model_dump(mode="json")})
    await publish(None, update)
    return lead


@router.post("/leads/manual", response_model=LeadOut, status_code=201, dependencies=DASHBOARD_ONLY)
async def add_lead_by_hand(payload: ManualLeadIn, background: BackgroundTasks) -> LeadOut:
    """Add a walk-in or a phone enquiry. Unlike the website's form, details that can't be real are refused."""
    lead = await _share("lead_created", await _attempt(add_lead, payload))
    if lead.message:
        background.add_task(classify_in_background, lead.visitor_id)
    return lead


@router.patch("/leads/{lead_id}", response_model=LeadOut, dependencies=DASHBOARD_ONLY)
async def edit_lead(lead_id: LeadId, change: LeadChange, background: BackgroundTasks) -> LeadOut:
    """Correct an enquiry or move its status: only the fields that are sent. A changed number is no longer verified."""
    lead = await _attempt(change_lead, lead_id, change)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    lead = await _share("lead_updated", lead)
    if "message" in change.model_fields_set:
        background.add_task(classify_in_background, lead.visitor_id)
    return lead


@router.delete("/leads/{lead_id}", response_model=LeadRemoved, dependencies=DASHBOARD_ONLY)
async def delete_lead(lead_id: LeadId) -> LeadRemoved:
    """Delete an enquiry. When nothing else is known about the buyer, their whole record goes with it."""
    removed = await run_in_threadpool(remove_lead, lead_id)
    if removed is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    await hub.broadcast({"type": "lead_deleted", "lead_id": lead_id, "visitor_id": removed.visitor_id})
    if removed.visitor_removed:
        await broadcast_snapshot()
    else:
        await publish(None, await run_in_threadpool(score_safely, removed.visitor_id))
    return removed
