"""Keeping personal data no longer than needed (DPDP Act 2023): erasure on request, and a daily clean-up.

After RETENTION_DAYS (default 180, because buying a home can take months) browsing events, sessions and chat are deleted,
visitors who never enquired are removed entirely, and older enquiries lose every personal detail but stay as counts.
"""

import asyncio
import logging
from datetime import timedelta

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from .config import settings
from .db import SessionLocal
from .models import ChatMessage, Event, Feedback, Lead, Nudge, Score, SiteVisit, Visitor, VisitSession
from .utils import utcnow

log = logging.getLogger("leadops.retention")

_CHUNK = 500  # databases limit how many values one IN (...) may hold
_DAY_SECONDS = 86_400
ERASED_NAME, ERASED_PHONE = "Deleted", "deleted"


def is_erased(lead: Lead) -> bool:
    """An enquiry past the retention period: kept as a count, without any personal detail."""
    return lead.phone == ERASED_PHONE


def erase_visitors(db: Session, visitor_ids: list[str]) -> int:
    """Delete these visitors and everything linked to them. Returns how many visitors were removed.

    Rows are found by the visitor, and also by the visitor's enquiries and sessions: one row filed under somebody else but
    pointing at an enquiry or a session that goes must not stop the whole erasure."""
    removed = 0
    for start in range(0, len(visitor_ids), _CHUNK):
        chunk = visitor_ids[start : start + _CHUNK]
        leads = select(Lead.id).where(Lead.visitor_id.in_(chunk))
        sessions = select(VisitSession.id).where(VisitSession.visitor_id.in_(chunk))
        for table in (Feedback, Score, SiteVisit):
            db.execute(delete(table).where(or_(table.visitor_id.in_(chunk), table.lead_id.in_(leads))))
        db.execute(delete(Event).where(or_(Event.visitor_id.in_(chunk), Event.session_id.in_(sessions))))
        for table in (Nudge, ChatMessage, Lead, VisitSession):
            db.execute(delete(table).where(table.visitor_id.in_(chunk)))
        removed += db.execute(delete(Visitor).where(Visitor.id.in_(chunk))).rowcount
    db.commit()
    return removed


def purge_old(days: int) -> dict[str, int]:
    """Remove what has passed the retention period. Returns how many rows of each kind went."""
    cutoff = utcnow() - timedelta(days=days)
    with SessionLocal() as db:
        with_enquiries = select(Lead.visitor_id)
        forgotten = list(db.scalars(select(Visitor.id).where(Visitor.last_seen < cutoff, Visitor.id.not_in(with_enquiries))))
        visitors = erase_visitors(db, forgotten)

        events = db.execute(delete(Event).where(Event.received_at < cutoff)).rowcount
        chat = db.execute(delete(ChatMessage).where(ChatMessage.created_at < cutoff)).rowcount
        still_used = select(Event.session_id)
        sessions = db.execute(delete(VisitSession).where(VisitSession.last_seen < cutoff, VisitSession.id.not_in(still_used))).rowcount
        enquiries = db.execute(
            update(Lead).where(Lead.created_at < cutoff, Lead.name != ERASED_NAME).values(
                name=ERASED_NAME, phone=ERASED_PHONE, email=None, message=None, honeypot=None, page_url=None, ip=None, user_agent=None,
                otp_code=None, otp_token=None,
            )
        ).rowcount  # fmt: skip
        db.execute(update(Feedback).where(Feedback.created_at < cutoff).values(note=None))
        db.execute(update(Visitor).where(Visitor.last_seen < cutoff).values(
            profile={}, context={}, last_ip=None, user_agent=None, feedback_note=None, brief=None,
        ))  # fmt: skip
        # Reasons can repeat what a buyer told us, so the old ones go too. The label and the numbers stay.
        db.execute(update(Score).where(Score.created_at < cutoff).values(reasons=[]))
        for visitor in db.scalars(select(Visitor).where(Visitor.last_seen < cutoff, Visitor.label.is_not(None))):
            if visitor.score and visitor.score.get("reasons"):
                kept = {key: value for key, value in visitor.score.items() if key != "detail"}
                visitor.score = {**kept, "reasons": [], "summary": visitor.label}
        db.commit()
    return {"visitors": visitors, "events": events, "chat": chat, "sessions": sessions, "enquiries": enquiries}


async def retention_loop() -> None:
    """Runs at startup and then once a day. RETENTION_DAYS=0 switches it off."""
    while settings.retention_days > 0:
        try:
            removed = await run_in_threadpool(purge_old, settings.retention_days)
            if any(removed.values()):
                log.info("Removed data past the retention period: %s", removed)
        except Exception:
            log.exception("The retention clean-up failed")
        await asyncio.sleep(_DAY_SECONDS)
