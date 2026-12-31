"""Database tables.

Visitor -> VisitSession -> Event hold what the tracking SDK sends, Lead holds enquiry-form submissions and
ChatMessage holds assistant conversations. A visitor's latest score lives on the Visitor row; Score keeps every
label change (scoring engine) and Feedback holds sales verdicts (Week 3 feedback loop).
New columns on existing tables are added at startup by db.init_db(), so existing databases keep working.
"""

from datetime import date, datetime

from sqlalchemy import JSON, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .utils import utcnow


class Visitor(Base):
    """One browser, identified by the anonymous ID the SDK keeps in localStorage."""

    __tablename__ = "visitors"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    site: Mapped[str | None] = mapped_column(String(100))
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    last_ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(Text)
    last_path: Mapped[str | None] = mapped_column(String(500))
    # Latest browser details from the SDK: webdriver flag, screen, time zone, languages, ...
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    # Buyer details gathered in chat: city, locality, bhk, budget_min/max, timeline_months, loan_needed, language.
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    session_count: Mapped[int] = mapped_column(Integer, default=0)
    page_views: Mapped[int] = mapped_column(Integer, default=0)
    event_count: Mapped[int] = mapped_column(Integer, default=0)
    lead_count: Mapped[int] = mapped_column(Integer, default=0)
    chat_count: Mapped[int] = mapped_column(Integer, default=0)  # messages the visitor sent to the assistant
    # The latest score (scoring/engine.py). Every label change is also kept in the scores table.
    label: Mapped[str | None] = mapped_column(String(10), index=True)  # Bot / Junk / Review / Cold / Warm / Hot
    intent_score: Mapped[int | None] = mapped_column(Integer)  # 0-100
    human_prob: Mapped[float | None] = mapped_column(Float)  # 0-1, from the ML human check
    score: Mapped[dict | None] = mapped_column(JSON)  # reasons, visitor type, model version and the full breakdown
    scored_at: Mapped[datetime | None] = mapped_column(DateTime)
    # end_buyer / investor / tenant / broker / spam from the visitor's messages: {type, confidence, reason, source}
    visitor_type: Mapped[dict | None] = mapped_column(JSON)
    # The sales team's latest verdict (every verdict is also kept in the feedback table).
    feedback_label: Mapped[str | None] = mapped_column(String(20))  # genuine / fake / converted
    feedback_note: Mapped[str | None] = mapped_column(Text)
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime)
    brief: Mapped[dict | None] = mapped_column(JSON)  # the LLM-written brief, kept until the visitor's score changes

    sessions: Mapped[list["VisitSession"]] = relationship(back_populates="visitor")

    @classmethod
    def new(cls, visitor_id: str, **fields) -> "Visitor":
        """A visitor with every counter at zero (column defaults only apply once the row is saved)."""
        now = utcnow()
        values = {
            "first_seen": now,
            "last_seen": now,
            "context": {},
            "profile": {},
            "session_count": 0,
            "page_views": 0,
            "event_count": 0,
            "lead_count": 0,
            "chat_count": 0,
        }
        values.update(fields)
        return cls(id=visitor_id, **values)


class Home(Base):
    """A property on the demo site. The 18 sample homes come from data/listings.json; the sales team can add, change and
    remove homes. A removed home keeps its row, so its ID is never given to another home."""

    __tablename__ = "homes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # PUN-002
    data: Mapped[dict] = mapped_column(JSON)  # the other fields of schemas.Listing
    position: Mapped[int] = mapped_column(Integer, default=0)  # the order on the site, lowest first
    removed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class VisitSession(Base):
    """One visit: activity from the same browser with no gap longer than 30 minutes (decided by the SDK)."""

    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    visitor_id: Mapped[str] = mapped_column(ForeignKey("visitors.id"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(Text)
    referrer: Mapped[str | None] = mapped_column(String(500))
    landing_path: Mapped[str | None] = mapped_column(String(500))
    utm: Mapped[dict] = mapped_column(JSON, default=dict)
    page_views: Mapped[int] = mapped_column(Integer, default=0)
    event_count: Mapped[int] = mapped_column(Integer, default=0)

    visitor: Mapped[Visitor] = relationship(back_populates="sessions")


class Event(Base):
    """One thing a visitor did: page view, click, scroll milestone, activity summary or custom event."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    visitor_id: Mapped[str] = mapped_column(ForeignKey("visitors.id"), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    type: Mapped[str] = mapped_column(String(50), index=True)
    path: Mapped[str | None] = mapped_column(String(500))
    url: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(String(300))
    props: Mapped[dict] = mapped_column(JSON, default=dict)
    client_ts: Mapped[int | None] = mapped_column(BigInteger)  # browser clock, ms since epoch
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Lead(Base):
    """An enquiry-form submission. Stored even when it looks like a bot, so scoring can label it."""

    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    visitor_id: Mapped[str] = mapped_column(ForeignKey("visitors.id"), index=True)
    session_id: Mapped[str | None] = mapped_column(String(64))
    listing_id: Mapped[str | None] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str] = mapped_column(String(32))
    email: Mapped[str | None] = mapped_column(String(200))
    message: Mapped[str | None] = mapped_column(Text)
    consent: Mapped[bool] = mapped_column(Boolean, default=False)
    honeypot: Mapped[str | None] = mapped_column(Text)  # the hidden field: people leave it empty, bots fill it
    form_fill_ms: Mapped[int | None] = mapped_column(Integer)  # first touch of the form until submit
    page_url: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(Text)
    client_ts: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(20), default="new")  # new / contacted / in_progress / closed
    source: Mapped[str | None] = mapped_column(String(20))  # form / assistant_offer / chat / sales (older rows: empty, a form)
    untracked: Mapped[bool | None] = mapped_column(Boolean)  # the website said tracking was declined or blocked
    phone_verified: Mapped[bool | None] = mapped_column(Boolean)  # the buyer entered the OTP (mocked in the demo)
    otp_code: Mapped[str | None] = mapped_column(String(6))
    otp_token: Mapped[str | None] = mapped_column(String(32))
    otp_tries: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class SiteVisit(Base):
    """A visitor's request to see a home, booked through the assistant or by the sales team."""

    __tablename__ = "site_visits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    visitor_id: Mapped[str] = mapped_column(ForeignKey("visitors.id"), index=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"))
    listing_id: Mapped[str] = mapped_column(String(32))
    day: Mapped[date] = mapped_column(Date)
    slot: Mapped[str] = mapped_column(String(12), default="morning")  # morning / afternoon / evening
    status: Mapped[str] = mapped_column(String(12), default="requested")  # requested / confirmed / done / cancelled
    source: Mapped[str] = mapped_column(String(12), default="assistant")  # assistant / dashboard
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Nudge(Base):
    """An offer from the assistant to an anonymous visitor (the smart engagement trigger), and what became of it."""

    __tablename__ = "nudges"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    visitor_id: Mapped[str] = mapped_column(ForeignKey("visitors.id"), index=True)
    session_id: Mapped[str | None] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # floor_plan / emi_plan / site_visit / shortlist
    listing_id: Mapped[str | None] = mapped_column(String(32))
    language: Mapped[str] = mapped_column(String(10), default="en")
    text: Mapped[str] = mapped_column(Text)
    cta: Mapped[str] = mapped_column(String(80))
    trigger: Mapped[str] = mapped_column(String(10), default="auto")  # auto, or sales when a salesperson sent it
    status: Mapped[str] = mapped_column(String(12), default="sent")  # pending / sent / shown / accepted / dismissed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)


class ChatMessage(Base):
    """One message in a conversation with the property assistant."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    visitor_id: Mapped[str] = mapped_column(ForeignKey("visitors.id"), index=True)
    session_id: Mapped[str | None] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(10))  # "user" or "assistant"
    text: Mapped[str] = mapped_column(Text)
    extracted: Mapped[dict] = mapped_column(JSON, default=dict)  # details found in a user message
    listing_ids: Mapped[list] = mapped_column(JSON, default=list)  # listings an assistant reply showed
    mode: Mapped[str | None] = mapped_column(String(10))  # "llm" or "template" for assistant replies
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Score(Base):
    """Output of the scoring engine (Week 2): one row per scoring run."""

    __tablename__ = "scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    visitor_id: Mapped[str] = mapped_column(ForeignKey("visitors.id"), index=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"))
    label: Mapped[str] = mapped_column(String(10))  # Bot / Junk / Cold / Warm / Hot / Review
    human_prob: Mapped[float | None] = mapped_column(Float)
    intent_score: Mapped[int | None] = mapped_column(Integer)  # 0-100
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    model_version: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Feedback(Base):
    """A salesperson's verdict on a lead or visitor; becomes training labels (Week 3)."""

    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    visitor_id: Mapped[str | None] = mapped_column(ForeignKey("visitors.id"), index=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"))
    label: Mapped[str] = mapped_column(String(20))  # genuine / fake / converted
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
