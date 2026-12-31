"""Saving what visitors do (events, enquiries), reading it back for the dashboard, and the sales team's changes to it."""

import hashlib
import re
import secrets
import time
import uuid
from collections.abc import Callable
from datetime import date, timedelta
from typing import TypeVar

from pydantic import ValidationError
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import SessionLocal
from .listings import get_listing, home_on_record, locality_index
from .models import ChatMessage, Event, Feedback, Lead, Nudge, Score, SiteVisit, Visitor, VisitSession
from .retention import erase_visitors, is_erased
from .schemas import (
    SALES_SOURCE,
    BuyerDetailsIn,
    ChatMessageOut,
    EventBatchIn,
    EventOut,
    LeadChange,
    LeadCheckOut,
    LeadIn,
    LeadOut,
    LeadRemoved,
    ManualLeadIn,
    NudgeRecordOut,
    OtpOut,
    OtpResult,
    ScoreOut,
    SessionOut,
    StatsOut,
    VerdictOut,
    VisitIn,
    VisitOut,
    VisitorDetailOut,
    VisitorOut,
    VisitUpdate,
)
from .scoring.model import current_model
from .scoring.rules import check_email, check_phone, lead_checks, phone_digits
from .utils import automation_hints, device_from_ua, short_day, today_ist, utcnow

DETAIL_EVENT_LIMIT = 200
MAX_VISIT_DAYS = 60  # how far ahead a site visit can be booked
MAX_OTP_TRIES = 5
MAX_OPEN_VISITS = 10  # site visits to come that one visitor may have booked; the sales team can add more
# The server makes these IDs itself: a buyer the sales team added by hand, an enquiry that came without the tracking script,
# and simulated traffic. A browser may not claim one, or a bot could pass for any of them.
SALES_PREFIX, NO_SDK_PREFIX, SIM_PREFIX = "sales-", "nosdk-", "sim-"
T = TypeVar("T")


def reserved_id(visitor_id: str | None) -> bool:
    return (visitor_id or "").startswith((SALES_PREFIX, NO_SDK_PREFIX, SIM_PREFIX))


def run_in_session(work: Callable[[Session], T]) -> T:
    """Run work(db) in a fresh session. Retries once if two requests race: two first requests that create the same visitor,
    or an erasure while the visitor is still browsing."""
    for attempt in range(2):
        with SessionLocal() as db:
            try:
                return work(db)
            except IntegrityError:
                db.rollback()
                if attempt == 1:
                    raise
    raise AssertionError("unreachable")


def score_out(saved: dict | None) -> ScoreOut | None:
    """The saved score without its full breakdown (that comes with GET /visitors/{id} as score_detail)."""
    if not saved:
        return None
    try:
        return ScoreOut.model_validate({key: value for key, value in saved.items() if key != "detail"})
    except ValidationError:  # saved by an older version: rescoring fixes it
        return None


def lead_out(lead: Lead, label: str | None = None, verdict: str | None = None) -> LeadOut:
    fields = {"phone": lead.phone, "email": lead.email, "name": lead.name, "message": lead.message,
              "honeypot": lead.honeypot, "form_fill_ms": lead.form_fill_ms, "phone_verified": lead.phone_verified}
    checks = [] if is_erased(lead) else [LeadCheckOut(**check) for check in lead_checks(fields)]
    extra = {"label": label, "checks": checks, "source": lead.source or "form", "verdict": verdict, "phone_verified": bool(lead.phone_verified)}
    return LeadOut.model_validate(lead).model_copy(update=extra)


def visitor_out(visitor: Visitor) -> VisitorOut:
    return VisitorOut(
        id=visitor.id,
        site=visitor.site,
        first_seen=visitor.first_seen,
        last_seen=visitor.last_seen,
        session_count=visitor.session_count,
        page_views=visitor.page_views,
        event_count=visitor.event_count,
        lead_count=visitor.lead_count,
        chat_count=visitor.chat_count,
        last_path=visitor.last_path,
        last_ip=visitor.last_ip,
        device=device_from_ua(visitor.user_agent),
        automation_hints=[] if visitor.id.startswith(SALES_PREFIX) else automation_hints(visitor.user_agent, visitor.context or {}),
        profile=visitor.profile or {},
        label=visitor.label,
        test_label=(visitor.context or {}).get("test_label"),
        score=score_out(visitor.score),
        feedback=VerdictOut(label=visitor.feedback_label, note=visitor.feedback_note, created_at=visitor.feedback_at) if visitor.feedback_label else None,
    )


def get_or_create_visitor(
    db: Session, visitor_id: str, *, site: str | None = None, ip: str | None = None, user_agent: str | None = None
) -> Visitor:
    visitor = db.get(Visitor, visitor_id)
    if visitor is None:
        visitor = Visitor.new(visitor_id, site=site, last_ip=ip, user_agent=user_agent)
        db.add(visitor)
        db.flush()  # insert it now: rows added next (events, leads, chat) point to it
    return visitor


def own_session_id(db: Session, visitor_id: str, session_id: str) -> str:
    """The ID to file this visitor's session under. A session belongs to one visitor, so a batch that names someone else's
    session (by accident or on purpose) gets one of its own: otherwise erasing either visitor would break the other's."""
    session = db.get(VisitSession, session_id)
    if session is None or session.visitor_id == visitor_id:
        return session_id
    return hashlib.sha256(f"{visitor_id}/{session_id}".encode()).hexdigest()[:36]


def store_event_batch(batch: EventBatchIn, ip: str | None, user_agent: str | None) -> VisitorOut:
    def work(db: Session) -> VisitorOut:
        now = utcnow()
        visitor = get_or_create_visitor(db, batch.visitor_id, site=batch.site, ip=ip, user_agent=user_agent)
        session_id = own_session_id(db, visitor.id, batch.session_id)
        session = db.get(VisitSession, session_id)
        if session is None:
            session = VisitSession(
                id=session_id,
                visitor_id=visitor.id,
                started_at=now,
                last_seen=now,
                ip=ip,
                user_agent=user_agent,
                referrer=batch.context.referrer,
                landing_path=batch.events[0].path,
                utm=batch.context.utm or {},
                page_views=0,
                event_count=0,
            )
            db.add(session)
            db.flush()  # insert it before the events that point to it
            visitor.session_count += 1

        db.add_all(
            Event(
                visitor_id=visitor.id,
                session_id=session.id,
                type=item.type,
                path=item.path,
                url=item.url,
                title=item.title,
                props=item.props,
                client_ts=item.ts,
                received_at=now,
            )
            for item in batch.events
        )
        page_views = sum(1 for item in batch.events if item.type == "page_view")
        session.last_seen = now
        session.page_views += page_views
        session.event_count += len(batch.events)
        visitor.last_seen = now
        visitor.page_views += page_views
        visitor.event_count += len(batch.events)
        visitor.site = batch.site or visitor.site
        visitor.last_ip = ip or visitor.last_ip
        # Once a browser has shown that a script drives it, a later batch that says otherwise doesn't clear it.
        before = visitor.context or {}
        if "automation_user_agent" not in automation_hints(visitor.user_agent, {}):
            visitor.user_agent = user_agent or visitor.user_agent
        visitor.context = batch.context.model_dump(exclude_none=True) | ({"webdriver": True} if before.get("webdriver") else {})
        last_path = next((item.path for item in reversed(batch.events) if item.path), None)
        if last_path:
            visitor.last_path = last_path
        db.commit()
        return visitor_out(visitor)

    return run_in_session(work)


def store_lead(payload: LeadIn, ip: str | None, user_agent: str | None) -> tuple[LeadOut, VisitorOut]:
    # A form posted without the SDK (for example by a bot calling the API directly) gets a visitor record of
    # its own: an enquiry with no browsing at all is itself a strong bot signal.
    visitor_id = payload.visitor_id or f"{NO_SDK_PREFIX}{uuid.uuid4().hex}"

    def work(db: Session) -> tuple[LeadOut, VisitorOut]:
        now = utcnow()
        visitor = get_or_create_visitor(db, visitor_id, ip=ip, user_agent=user_agent)
        lead = Lead(
            visitor_id=visitor.id,
            session_id=payload.session_id,
            listing_id=payload.listing_id,
            name=payload.name,
            phone=payload.phone,
            email=payload.email or None,
            message=payload.message or None,
            consent=payload.consent,
            honeypot=payload.honeypot or None,
            form_fill_ms=payload.form_fill_ms,
            page_url=payload.page_url,
            ip=ip,
            user_agent=user_agent,
            client_ts=payload.client_ts,
            status="new",
            source=payload.source or "form",
            untracked=payload.untracked,
            created_at=now,
        )
        db.add(lead)
        visitor.lead_count += 1
        visitor.last_seen = now
        visitor.last_ip = ip or visitor.last_ip
        db.commit()
        return lead_out(lead, visitor.label, visitor.feedback_label), visitor_out(visitor)

    return run_in_session(work)


def list_visitors(limit: int = 50, offset: int = 0, *, label: str | None = None, sort: str = "recent") -> list[VisitorOut]:
    """sort: "recent" (latest activity first) or "intent" (highest intent score first)."""
    query = select(Visitor)
    if label:
        query = query.where(Visitor.label == label)
    if sort == "intent":
        query = query.order_by(Visitor.intent_score.desc().nulls_last(), Visitor.last_seen.desc())
    else:
        query = query.order_by(Visitor.last_seen.desc())
    with SessionLocal() as db:
        return [visitor_out(row) for row in db.scalars(query.limit(limit).offset(offset))]


def visitor_detail(visitor_id: str) -> VisitorDetailOut | None:
    with SessionLocal() as db:
        visitor = db.get(Visitor, visitor_id)
        if visitor is None:
            return None
        sessions = db.scalars(
            select(VisitSession).where(VisitSession.visitor_id == visitor_id).order_by(VisitSession.started_at.desc())
        )
        events = db.scalars(
            select(Event).where(Event.visitor_id == visitor_id).order_by(Event.id.desc()).limit(DETAIL_EVENT_LIMIT)
        )
        leads = db.scalars(select(Lead).where(Lead.visitor_id == visitor_id).order_by(Lead.id.desc()))
        chat = db.scalars(select(ChatMessage).where(ChatMessage.visitor_id == visitor_id).order_by(ChatMessage.id))
        return VisitorDetailOut(
            visitor=visitor_out(visitor),
            user_agent=visitor.user_agent,
            context=visitor.context or {},
            sessions=[SessionOut.model_validate(row) for row in sessions],
            events=[EventOut.model_validate(row) for row in events],
            leads=[lead_out(row, visitor.label, visitor.feedback_label) for row in leads],
            chat=[ChatMessageOut.model_validate(row) for row in chat],
            site_visits=_visits_of(db, visitor_id),
            nudges=[NudgeRecordOut.model_validate(row) for row in db.scalars(
                select(Nudge).where(Nudge.visitor_id == visitor_id).order_by(Nudge.created_at.desc())
            )],  # fmt: skip
            score_detail=(visitor.score or {}).get("detail"),
        )


# ---------------------------------------------------------------- the phone check after an enquiry (mocked: no SMS is sent)


_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")  # a Hindi or Marathi keyboard's digits


class OtpProblem(Exception):
    """A verify request that can't be accepted: the status code and a sentence for the visitor."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _hidden_phone(phone: str) -> str:
    digits = phone_digits(phone)
    if len(digits) == 10:
        return f"+91 {digits[:2]}xxx xx{digits[-3:]}"
    return f"{digits[:2]}xxxx{digits[-3:]}"


def start_otp(lead_id: int) -> OtpOut | None:
    """Make the code for this enquiry. A number that could never receive one gets no phone check."""
    with SessionLocal() as db:
        lead = db.get(Lead, lead_id)
        if lead is None or check_phone(lead.phone).kind not in ("mobile", "international"):
            return None
        lead.otp_code, lead.otp_token, lead.otp_tries = f"{secrets.randbelow(900_000) + 100_000}", secrets.token_hex(16), 0
        db.commit()
        return OtpOut(token=lead.otp_token, phone=_hidden_phone(lead.phone), demo_code=lead.otp_code)


def check_otp(lead_id: int, token: str, code: str) -> tuple[OtpResult, str]:
    """(the result, the visitor's ID). Five wrong codes end the check."""
    with SessionLocal() as db:
        lead = db.get(Lead, lead_id)
        if lead is None or not lead.otp_token or not secrets.compare_digest(lead.otp_token.encode(), token.encode()):
            raise OtpProblem(403, "This code can't be checked for that enquiry")
        if lead.phone_verified:
            return OtpResult(verified=True, tries_left=0), lead.visitor_id
        tries = lead.otp_tries or 0
        if tries >= MAX_OTP_TRIES:
            raise OtpProblem(429, "Too many wrong codes. The sales team will confirm your number on the call.")
        if secrets.compare_digest((lead.otp_code or "").encode(), code.strip().translate(_DEVANAGARI_DIGITS).encode()):
            lead.phone_verified, lead.otp_code = True, None
            db.commit()
            return OtpResult(verified=True, tries_left=0), lead.visitor_id
        lead.otp_tries = tries + 1
        db.commit()
        return OtpResult(verified=False, tries_left=MAX_OTP_TRIES - lead.otp_tries), lead.visitor_id


# ---------------------------------------------------------------- site visits


class VisitProblem(Exception):
    """A site-visit request that can't be booked: the status code and a sentence for the visitor."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def visit_out(visit: SiteVisit, lead: Lead | None) -> VisitOut:
    home = home_on_record(visit.listing_id)
    return VisitOut(
        id=visit.id, visitor_id=visit.visitor_id, lead_id=visit.lead_id, listing_id=visit.listing_id,
        project=home.project if home else visit.listing_id, locality=home.locality if home else "", city=home.city if home else "",
        day=visit.day, day_text=short_day(visit.day), slot=visit.slot, status=visit.status, source=visit.source,
        name=lead.name if lead else None, phone=lead.phone if lead else None, created_at=visit.created_at,
    )  # fmt: skip


def _visits_of(db: Session, visitor_id: str) -> list[VisitOut]:
    rows = db.scalars(select(SiteVisit).where(SiteVisit.visitor_id == visitor_id).order_by(SiteVisit.id.desc())).all()
    return [visit_out(row, db.get(Lead, row.lead_id) if row.lead_id else None) for row in rows]


def contact_lead_id(visitor_id: str | None) -> int | None:
    """The visitor's latest enquiry with a real-looking number, if they have left one."""
    if not visitor_id:
        return None
    with SessionLocal() as db:
        leads = db.scalars(select(Lead).where(Lead.visitor_id == visitor_id).order_by(Lead.id.desc())).all()
        return next((lead.id for lead in leads if check_phone(lead.phone).kind in ("mobile", "international")), None)


def save_site_visit(visitor_id: str, lead_id: int | None, listing_id: str, day: date, slot: str, source: str) -> VisitOut:
    """Book a visit. Asking again for the same home and day changes the slot instead of booking twice."""

    def work(db: Session) -> VisitOut:
        visit = db.scalar(select(SiteVisit).where(
            SiteVisit.visitor_id == visitor_id, SiteVisit.listing_id == listing_id, SiteVisit.day == day, SiteVisit.status != "cancelled",
        ))  # fmt: skip
        if visit is None:
            if source == "assistant" and len(_open_visits(db, visitor_id)) >= MAX_OPEN_VISITS:
                raise VisitProblem(422, "You already have many visits booked. The sales team will call you to plan them.")
            visit = SiteVisit(visitor_id=visitor_id, lead_id=lead_id, listing_id=listing_id, day=day, slot=slot, status="requested",
                              source=source, created_at=utcnow())  # fmt: skip
            db.add(visit)
        else:
            visit.slot = slot
        visitor = db.get(Visitor, visitor_id)
        if visitor is not None:
            visitor.last_seen = utcnow()
        db.commit()
        return visit_out(visit, db.get(Lead, visit.lead_id) if visit.lead_id else None)

    return run_in_session(work)


def _open_visits(db: Session, visitor_id: str) -> list[SiteVisit]:
    return list(db.scalars(select(SiteVisit).where(
        SiteVisit.visitor_id == visitor_id, SiteVisit.day >= today_ist(), SiteVisit.status.in_(("requested", "confirmed")),
    ).order_by(SiteVisit.day, SiteVisit.id)))  # fmt: skip


def open_visits(visitor_id: str | None) -> list[VisitOut]:
    """The visits this visitor still has to come, soonest first."""
    if not visitor_id:
        return []
    with SessionLocal() as db:
        return [visit_out(row, db.get(Lead, row.lead_id) if row.lead_id else None) for row in _open_visits(db, visitor_id)]


def change_own_visit(visitor_id: str, visit_id: int, **values) -> VisitOut | None:
    """A visitor cancels or moves a visit of their own through the assistant."""
    with SessionLocal() as db:
        visit = db.get(SiteVisit, visit_id)
        if visit is None or visit.visitor_id != visitor_id:
            return None
        for key, value in values.items():
            setattr(visit, key, value)
        db.commit()
        return visit_out(visit, db.get(Lead, visit.lead_id) if visit.lead_id else None)


def request_visit(payload: VisitIn, ip: str | None, user_agent: str | None) -> tuple[VisitOut, LeadOut | None]:
    """A visit from the chat widget or the dashboard. New contact details become an enquiry first."""
    home = get_listing(payload.listing_id)
    if home is None:
        raise VisitProblem(404, "We couldn't find that home")
    today = today_ist()
    if not today <= payload.day <= today + timedelta(days=MAX_VISIT_DAYS):
        raise VisitProblem(422, f"Pick a day in the next {MAX_VISIT_DAYS} days")
    lead_id = contact_lead_id(payload.visitor_id)
    new_lead = None
    visitor_id = payload.visitor_id
    if lead_id is None:
        if payload.source == "dashboard":
            raise VisitProblem(422, "This buyer has no valid mobile number yet. Add or correct their enquiry first.")
        if not (payload.name or "").strip() or not (payload.phone or "").strip():
            raise VisitProblem(422, "We need your name and mobile number to book the visit")
        if not payload.consent:
            raise VisitProblem(422, "Please agree to be contacted about this visit")
        details = LeadIn(
            visitor_id=payload.visitor_id, session_id=payload.session_id, listing_id=home.id, name=payload.name.strip(),
            phone=payload.phone.strip(), email=payload.email, message=f"Asked for a site visit to {home.project}", consent=True,
            honeypot=payload.honeypot, form_fill_ms=payload.form_fill_ms, client_ts=int(time.time() * 1000), source=payload.lead_source,
            untracked=payload.untracked,
        )  # fmt: skip
        new_lead, _ = store_lead(details, ip, user_agent)
        visitor_id, lead_id = new_lead.visitor_id, new_lead.id
    return save_site_visit(visitor_id, lead_id, home.id, payload.day, payload.slot, payload.source), new_lead


def list_site_visits(limit: int = 50, status: str | None = None) -> list[VisitOut]:
    """Visits still to come first, soonest first; then past ones, the latest first."""
    today = today_ist()
    query = select(SiteVisit)
    if status:
        query = query.where(SiteVisit.status == status)
    with SessionLocal() as db:
        rows = list(db.scalars(query.where(SiteVisit.day >= today).order_by(SiteVisit.day, SiteVisit.id.desc()).limit(limit)))
        if len(rows) < limit:
            past = query.where(SiteVisit.day < today).order_by(SiteVisit.day.desc(), SiteVisit.id.desc())
            rows += db.scalars(past.limit(limit - len(rows)))
        return [visit_out(row, db.get(Lead, row.lead_id) if row.lead_id else None) for row in rows]


def update_site_visit(visit_id: int, change: VisitUpdate) -> VisitOut | None:
    values = change.model_dump(exclude_none=True)
    today = today_ist()
    if "day" in values and not today - timedelta(days=MAX_VISIT_DAYS) <= values["day"] <= today + timedelta(days=MAX_VISIT_DAYS):
        raise VisitProblem(422, f"Pick a day within {MAX_VISIT_DAYS} days of today")
    if "listing_id" in values:
        home = get_listing(values["listing_id"])
        if home is None:
            raise VisitProblem(422, "Choose one of the homes on the site")
        values["listing_id"] = home.id
    with SessionLocal() as db:
        visit = db.get(SiteVisit, visit_id)
        if visit is None:
            return None
        for key, value in values.items():
            setattr(visit, key, value)
        db.commit()
        return visit_out(visit, db.get(Lead, visit.lead_id) if visit.lead_id else None)


def remove_site_visit(visit_id: int) -> str | None:
    """Delete a visit for good (cancelling keeps it on record). Returns whose visit it was."""
    with SessionLocal() as db:
        visit = db.get(SiteVisit, visit_id)
        if visit is None:
            return None
        visitor_id = visit.visitor_id
        db.delete(visit)
        db.commit()
        return visitor_id


# ---------------------------------------------------------------- enquiries and buyer details, changed by the sales team


class RecordProblem(Exception):
    """A change that can't be saved: the status code and a sentence for the salesperson."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _real_name(raw: str | None) -> str:
    if not (name := (raw or "").strip()):
        raise RecordProblem(422, "Enter the buyer's name")
    return name


def _real_phone(raw: str | None) -> str:
    phone = (raw or "").strip()
    if check_phone(phone).kind not in ("mobile", "international"):
        raise RecordProblem(422, f"That phone number can't be real: {check_phone(phone).reason}")
    return phone


def _real_email(raw: str | None) -> str | None:
    email = (raw or "").strip() or None
    if email and check_email(email).kind in ("invalid", "fake"):
        raise RecordProblem(422, "That email address isn't valid")
    return email


def _known_home(raw: str | None) -> str | None:
    if not (raw or "").strip():
        return None
    home = get_listing(raw)
    if home is None:
        raise RecordProblem(422, "Choose one of the homes on the site")
    return home.id


def add_lead(payload: ManualLeadIn) -> LeadOut:
    """An enquiry the sales team types in. A buyer who isn't on the dashboard yet gets a record of their own."""
    if not payload.consent:
        raise RecordProblem(422, "Ask the buyer first: tick the box once they agree to be contacted")
    values = {"name": _real_name(payload.name), "phone": _real_phone(payload.phone), "email": _real_email(payload.email),
              "listing_id": _known_home(payload.listing_id), "message": (payload.message or "").strip() or None}  # fmt: skip
    visitor_id = payload.visitor_id or f"{SALES_PREFIX}{uuid.uuid4().hex}"

    def work(db: Session) -> LeadOut:
        now = utcnow()
        if payload.visitor_id and db.get(Visitor, payload.visitor_id) is None:
            raise RecordProblem(404, "Visitor not found")
        visitor = get_or_create_visitor(db, visitor_id, site=None if payload.visitor_id else "Added by sales")
        lead = Lead(visitor_id=visitor.id, consent=True, status=payload.status, source=SALES_SOURCE, created_at=now, **values)
        db.add(lead)
        visitor.lead_count += 1
        visitor.last_seen = now
        db.commit()
        return lead_out(lead, visitor.label, visitor.feedback_label)

    return run_in_session(work)


def change_lead(lead_id: int, change: LeadChange) -> LeadOut | None:
    """Only the fields that were sent. A new number has not been verified, whatever the old one was."""
    sent = change.model_dump(exclude_unset=True)
    values: dict = {}
    if "name" in sent:
        values["name"] = _real_name(sent["name"])
    if "phone" in sent:
        values["phone"] = _real_phone(sent["phone"])
    if "email" in sent:
        values["email"] = _real_email(sent["email"])
    if "listing_id" in sent:
        values["listing_id"] = _known_home(sent["listing_id"])
    if "message" in sent:
        values["message"] = (sent["message"] or "").strip() or None
    if sent.get("status"):
        values["status"] = sent["status"]
    with SessionLocal() as db:
        lead = db.get(Lead, lead_id)
        if lead is None:
            return None
        if "phone" in values and phone_digits(values["phone"]) != phone_digits(lead.phone):
            values.update(phone_verified=False, otp_code=None, otp_token=None, otp_tries=None)
        for key, value in values.items():
            setattr(lead, key, value)
        db.commit()
        visitor = db.get(Visitor, lead.visitor_id)
        return lead_out(lead, visitor.label if visitor else None, visitor.feedback_label if visitor else None)


def remove_lead(lead_id: int) -> LeadRemoved | None:
    """Delete an enquiry. Its site visits move to the buyer's other enquiry, if they have one. When nothing else is known
    about the buyer (no browsing, no chat, no other enquiry), the whole record goes."""
    with SessionLocal() as db:
        lead = db.get(Lead, lead_id)
        if lead is None:
            return None
        visitor = db.get(Visitor, lead.visitor_id)
        visitor_id = lead.visitor_id
        others = db.scalars(select(Lead).where(Lead.visitor_id == visitor_id, Lead.id != lead_id).order_by(Lead.id.desc())).all()
        if not others and not visitor.event_count and not visitor.chat_count:
            erase_visitors(db, [visitor_id])
            return LeadRemoved(visitor_id=visitor_id, visitor_removed=True)
        contact = next((other.id for other in others if check_phone(other.phone).kind in ("mobile", "international")), None)
        db.execute(update(SiteVisit).where(SiteVisit.lead_id == lead_id).values(lead_id=contact))
        db.execute(update(Score).where(Score.lead_id == lead_id).values(lead_id=None))
        db.execute(update(Feedback).where(Feedback.lead_id == lead_id).values(lead_id=None))
        db.delete(lead)
        visitor.lead_count = len(others)
        db.commit()
        return LeadRemoved(visitor_id=visitor_id, visitor_removed=False)


def change_buyer_details(visitor_id: str, change: BuyerDetailsIn) -> bool:
    """Only the fields that were sent; null clears one. Returns False when there is no such visitor."""
    sent = change.model_dump(exclude_unset=True)
    if sent.get("locality"):
        home = locality_index().get(sent["locality"].strip().casefold())
        if home is None:
            raise RecordProblem(422, "Choose an area where we have homes")
        sent["locality"], sent["city"] = home.locality, home.city  # the area decides the city, as in the chat
    with SessionLocal() as db:
        visitor = db.get(Visitor, visitor_id)
        if visitor is None:
            return False
        profile = dict(visitor.profile or {})
        if "city" in sent and "locality" not in sent and sent["city"] != profile.get("city"):
            profile.pop("locality", None)  # the old area is in another city
        for key, value in sent.items():
            if value is None:
                profile.pop(key, None)
            else:
                profile[key] = value
        low, high = profile.get("budget_min"), profile.get("budget_max")
        if low and high and low > high:
            raise RecordProblem(422, "The lowest budget is above the highest one")
        visitor.profile = profile
        db.commit()
        return True


def clear_verdict(visitor_id: str) -> bool:
    """Forget the sales verdicts on this visitor, so the scoring engine decides again. False when there is no such visitor."""
    with SessionLocal() as db:
        visitor = db.get(Visitor, visitor_id)
        if visitor is None:
            return False
        own_leads = select(Lead.id).where(Lead.visitor_id == visitor_id)
        for row in db.scalars(select(Feedback).where(or_(Feedback.visitor_id == visitor_id, Feedback.lead_id.in_(own_leads)))):
            db.delete(row)
        visitor.feedback_label = visitor.feedback_note = visitor.feedback_at = None
        db.commit()
        return True


def dashboard_stats(active_minutes: int = 2) -> StatsOut:
    cutoff = utcnow() - timedelta(minutes=active_minutes)
    model = current_model()
    learned_from = ((model.info.get("data") or {}).get("sales_verdicts") or {}).get("trained_on", 0)
    with SessionLocal() as db:
        count = select(func.count()).select_from(Visitor)
        return StatsOut(
            visitors=db.scalar(count) or 0,
            active_now=db.scalar(count.where(Visitor.last_seen >= cutoff)) or 0,
            leads=db.scalar(select(func.count()).select_from(Lead)) or 0,
            chatting_visitors=db.scalar(count.where(Visitor.chat_count > 0)) or 0,
            labels=dict(
                db.execute(
                    select(Visitor.label, func.count()).where(Visitor.label.is_not(None)).group_by(Visitor.label)
                ).all()
            ),
            assistant_leads=db.scalar(select(func.count()).select_from(Lead).where(Lead.source == "assistant_offer")) or 0,
            offers_sent=db.scalar(select(func.count()).select_from(Nudge).where(Nudge.status != "pending")) or 0,
            offers_accepted=db.scalar(select(func.count()).select_from(Nudge).where(Nudge.status == "accepted")) or 0,
            model_version=model.version,
            model_verdicts=learned_from,
        )


def list_leads(limit: int = 50, offset: int = 0, q: str | None = None) -> list[LeadOut]:
    """Newest first. q finds a name, an email, a home or part of a phone number."""
    query = select(Lead, Visitor.label, Visitor.feedback_label).join(Visitor, Visitor.id == Lead.visitor_id)
    if words := (q or "").strip():
        like = f"%{_like(words)}%"
        matches = [Lead.name.ilike(like, escape="\\"), Lead.email.ilike(like, escape="\\"), Lead.listing_id.ilike(like, escape="\\")]
        if re.fullmatch(r"[\d\s()+-]{3,}", words) and (digits := phone_digits(words)):
            plain = func.replace(func.replace(Lead.phone, " ", ""), "-", "")  # numbers are kept as they were typed
            matches.append(plain.like(f"%{digits}%"))
        query = query.where(or_(*matches))
    with SessionLocal() as db:
        rows = db.execute(query.order_by(Lead.id.desc()).limit(limit).offset(offset)).all()
        return [lead_out(lead, label, verdict) for lead, label, verdict in rows]


def _like(text: str) -> str:
    """Typed text inside a LIKE pattern: its own % and _ mean themselves."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get_lead(lead_id: int) -> LeadOut | None:
    with SessionLocal() as db:
        lead = db.get(Lead, lead_id)
        if lead is None:
            return None
        visitor = db.get(Visitor, lead.visitor_id)
        return lead_out(lead, visitor.label if visitor else None, visitor.feedback_label if visitor else None)
