"""Request and response shapes: the shared contracts between the SDK, the frontend and the backend.

docs/CONTRACTS.md explains them. Adding a field is fine; renaming or removing one needs the owner's
agreement. Live docs for every route: http://localhost:8000/docs
"""

import re
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, PlainSerializer, field_validator, model_validator

from .utils import iso

UTCDateTime = Annotated[datetime, PlainSerializer(iso, return_type=str)]

# IDs made by the SDK (UUIDs) or the server: letters, digits, '-' and '_' only.
ClientId = Annotated[str, Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]

TEST_LABELS = ("genuine", "junk", "bot")  # what a tester link can mark a visit as
LEAD_SOURCES = ("form", "assistant_offer", "chat")  # where a visitor's enquiry came from
SALES_SOURCE = "sales"  # an enquiry the sales team added by hand: a walk-in or a phone call


def _storable(text: str) -> str:
    """Without what a database or a JSON answer can't hold: NUL characters and halves of Unicode characters."""
    return text.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")


def _clip(limit: int) -> AfterValidator:
    """Cut long text instead of rejecting the whole request (a long page title shouldn't drop a batch)."""
    return AfterValidator(lambda value: _storable(value)[:limit] if isinstance(value, str) else value)


# Numbers from browsers are kept only when they fit their database column, so an odd value never loses a batch.
BrowserTime = Annotated[int | None, AfterValidator(lambda value: value if value is not None and abs(value) < 2**53 else None)]
Milliseconds = Annotated[int | None, Field(ge=0), AfterValidator(lambda value: None if value is None else min(value, 2_000_000_000))]
RowId = Annotated[int, Field(ge=1, le=2**31 - 1)]  # an ID the database can hold

_JSON_DEPTH, _JSON_ITEMS, _JSON_TEXT = 4, 60, 1000


def tidy_json(value: Any, depth: int = 0) -> Any:
    """What a browser put in `props` or `context`, made safe to store, score and show: no NaN, Infinity or numbers too big
    for a calculation, no NUL characters, and not too long or too deep. Odd parts become null; the rest is kept."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value if abs(value) < 2**53 else None  # false for NaN and Infinity too
    if isinstance(value, str):
        return _storable(value)[:_JSON_TEXT]
    if depth >= _JSON_DEPTH:
        return None
    if isinstance(value, list):
        return [tidy_json(item, depth + 1) for item in value[:_JSON_ITEMS]]
    if isinstance(value, dict):
        return {_storable(str(key))[:100]: tidy_json(item, depth + 1) for key, item in list(value.items())[:_JSON_ITEMS]}
    return None


# ---------------------------------------------------------------- listings


class Listing(BaseModel):
    id: str
    title: str
    project: str
    city: str
    locality: str
    bhk: int
    property_type: str  # Apartment / Villa
    price_inr: int
    area_sqft: int
    status: str  # Ready to move / Under construction
    possession: str  # "Ready", or a month such as "Jun 2027"
    floor: str | None = None
    facing: str | None = None
    amenities: list[str] = []
    highlights: list[str] = []
    tags: list[str] = []
    description: str


def _lines(items: int, length: int) -> AfterValidator:
    """A list of short texts: trimmed, without blanks and repeats, and not too many."""

    def tidy(values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        cleaned = [_storable(value).strip()[:length] for value in values]
        return list(dict.fromkeys(value for value in cleaned if value))[:items]

    return AfterValidator(tidy)


def _needs_text(value: str | None) -> str | None:
    if value is None:
        return None
    value = _storable(value).strip()
    if not value:
        raise ValueError("This can't be empty")
    return value


_Text = AfterValidator(_needs_text)


class HomeIn(BaseModel):
    """A home the sales team adds (POST /listings). Its ID comes from the city and is never used again."""

    project: Annotated[str, Field(max_length=60), _Text]
    city: Literal["Pune", "Bengaluru", "Hyderabad", "Mumbai", "Noida"]
    locality: Annotated[str, Field(max_length=60), _Text]
    bhk: int = Field(ge=1, le=6)
    property_type: Literal["Apartment", "Villa", "Row house", "Penthouse"] = "Apartment"
    price_inr: int = Field(ge=500_000, le=1_000_000_000)
    area_sqft: int = Field(ge=100, le=50_000)
    status: Literal["Ready to move", "Under construction"] = "Ready to move"
    possession: Annotated[str, Field(max_length=30), _Text] = "Ready"
    floor: Annotated[str | None, Field(max_length=30)] = None
    facing: Annotated[str | None, Field(max_length=20)] = None
    amenities: Annotated[list[str], _lines(15, 40)] = []
    highlights: Annotated[list[str], _lines(8, 120)] = []
    tags: Annotated[list[str], _lines(8, 30)] = []
    description: Annotated[str, Field(max_length=1500), _Text]


class HomeChange(BaseModel):
    """PATCH /listings/{id}: only the fields that are sent change. null clears floor or facing. A home keeps its city, because
    its ID starts with the city's code."""

    model_config = ConfigDict(extra="forbid")

    project: Annotated[str | None, Field(max_length=60), _Text] = None
    locality: Annotated[str | None, Field(max_length=60), _Text] = None
    bhk: Annotated[int | None, Field(ge=1, le=6)] = None
    property_type: Literal["Apartment", "Villa", "Row house", "Penthouse"] | None = None
    price_inr: Annotated[int | None, Field(ge=500_000, le=1_000_000_000)] = None
    area_sqft: Annotated[int | None, Field(ge=100, le=50_000)] = None
    status: Literal["Ready to move", "Under construction"] | None = None
    possession: Annotated[str | None, Field(max_length=30), _Text] = None
    floor: Annotated[str | None, Field(max_length=30)] = None
    facing: Annotated[str | None, Field(max_length=20)] = None
    amenities: Annotated[list[str] | None, _lines(15, 40)] = None
    highlights: Annotated[list[str] | None, _lines(8, 120)] = None
    tags: Annotated[list[str] | None, _lines(8, 30)] = None
    description: Annotated[str | None, Field(max_length=1500), _Text] = None


class HomeRemoved(BaseModel):
    ok: bool = True


# ---------------------------------------------------------------- tracking SDK -> POST /events


class ClientContext(BaseModel):
    """Browser details the SDK sends with every batch. Extra fields are kept as they are."""

    model_config = ConfigDict(extra="allow")

    user_agent: Annotated[str | None, _clip(500)] = None
    language: Annotated[str | None, _clip(35)] = None
    languages: int | None = None  # how many languages the browser lists (0 is a headless-browser hint)
    timezone: Annotated[str | None, _clip(64)] = None
    screen: Annotated[str | None, _clip(20)] = None  # "1920x1080"
    viewport: Annotated[str | None, _clip(20)] = None
    pixel_ratio: float | None = None
    touch_points: int | None = None
    hardware_concurrency: int | None = None
    webdriver: bool | None = None  # true when an automation tool drives the browser
    referrer: Annotated[str | None, _clip(500)] = None
    utm: dict[str, str] | None = None
    # Only on test sessions opened through a tester link (?lo_test=genuine&lo_tester=t01). Scoring never reads
    # them; ml/train.py uses them to build the real test set.
    test_label: str | None = None  # genuine / junk / bot
    tester: Annotated[str | None, _clip(40)] = None  # a tester code, not a name

    @model_validator(mode="before")
    @classmethod
    def _tidy(cls, value: Any) -> Any:
        return tidy_json(value) if isinstance(value, dict) else value

    @field_validator("test_label", mode="before")
    @classmethod
    def _known_test_label(cls, value: Any) -> str | None:
        """An unknown label is dropped rather than rejected, so a mistyped link never loses a batch."""
        label = value.strip().lower() if isinstance(value, str) else None
        return label if label in TEST_LABELS else None


_EVENT_TYPE_JUNK = re.compile(r"[^a-z0-9_.:-]+")


class EventIn(BaseModel):
    type: str = Field(min_length=1, max_length=80)
    ts: BrowserTime = None  # browser clock, ms since epoch
    path: Annotated[str | None, _clip(500)] = None
    url: Annotated[str | None, _clip(2000)] = None
    title: Annotated[str | None, _clip(300)] = None
    props: dict[str, Any] = Field(default_factory=dict)

    @field_validator("props")
    @classmethod
    def _tidy_props(cls, value: dict[str, Any]) -> dict[str, Any]:
        return tidy_json(value)

    @field_validator("type")
    @classmethod
    def _normalise_type(cls, value: str) -> str:
        """'EMI Used' becomes 'emi_used', so custom event names from any site group together."""
        return _EVENT_TYPE_JUNK.sub("_", value.strip().lower()).strip("_")[:50] or "custom"


class EventBatchIn(BaseModel):
    visitor_id: ClientId
    session_id: ClientId
    site: Annotated[str | None, _clip(100)] = None
    sdk_version: Annotated[str | None, _clip(20)] = None
    sent_at: BrowserTime = None  # browser clock when the batch was sent, ms since epoch
    context: ClientContext = Field(default_factory=ClientContext)
    events: list[EventIn] = Field(min_length=1, max_length=100)


class NudgeOut(BaseModel):
    """An offer from the assistant, sent back with an event batch. The SDK hands it to the website (LeadOps.onNudge)."""

    id: str
    kind: str  # floor_plan / emi_plan / site_visit / shortlist
    text: str  # the offer, in the visitor's language
    cta: str  # the words on the accept button
    listing_id: str | None = None
    project: str | None = None
    language: str = "en"
    ask: str = ""  # what accepting means, in words for the sales team: send it as the enquiry's message


class EventsAccepted(BaseModel):
    ok: bool = True
    accepted: int
    nudge: NudgeOut | None = None  # only when the assistant has an offer for this visitor


# ---------------------------------------------------------------- visitors (dashboard)


class ScoreOut(BaseModel):
    """A visitor's latest score from the scoring engine (docs/CONTRACTS.md, section 6)."""

    label: str  # Bot / Junk / Review / Cold / Warm / Hot
    intent_score: int  # 0-100
    human_prob: float  # 0-1, from the ML human check
    visitor_type: str | None = None  # end_buyer / investor / tenant / broker / spam, once known
    reasons: list[str]  # plain-language reasons, most important first
    summary: str  # one line: "Hot: 3 visits over 2 days; ..."
    model_version: str
    scored_at: str  # ISO 8601 UTC


class VerdictOut(BaseModel):
    """The sales team's latest verdict on a visitor."""

    label: str  # genuine / fake / converted
    note: str | None = None
    created_at: UTCDateTime | None = None


class VisitorOut(BaseModel):
    id: str
    site: str | None
    first_seen: UTCDateTime
    last_seen: UTCDateTime
    session_count: int
    page_views: int
    event_count: int
    lead_count: int
    chat_count: int
    last_path: str | None
    last_ip: str | None
    device: str  # desktop / mobile / tablet / unknown
    automation_hints: list[str]  # raw bot signals, e.g. "webdriver"
    profile: dict[str, Any]  # buyer details from chat
    label: str | None = None  # Bot / Junk / Review / Cold / Warm / Hot, set by the scoring engine
    test_label: str | None = None  # genuine / junk / bot on test sessions from a tester link
    score: ScoreOut | None = None  # None until the visitor has been scored
    feedback: VerdictOut | None = None  # the sales team's latest verdict


class NextStepOut(BaseModel):
    text: str  # "Call now: asked for a site visit this Saturday."
    urgency: Literal["now", "today", "this_week", "none"]
    action: Literal["call", "offer", "whatsapp", "review", "confirm_visit", "none"]


class BriefOut(BaseModel):
    """What a salesperson needs at a glance."""

    lines: list[str]  # three plain lines: what they want, what they did, what to watch for
    next_step: NextStepOut
    mode: Literal["llm", "template"]


class FollowUpIn(BaseModel):
    channel: Literal["whatsapp", "email"] = "whatsapp"
    language: Literal["auto", "en", "hinglish", "hi", "mr"] = "auto"  # auto: the language the buyer has been using


class FollowUpOut(BaseModel):
    channel: str
    language: str
    subject: str  # for email
    text: str
    mode: Literal["llm", "template"]
    whatsapp_number: str | None = None  # country code and digits
    whatsapp_url: str | None = None  # a wa.me click-to-chat link with the text filled in
    email: str | None = None
    mailto_url: str | None = None


class StatsOut(BaseModel):
    """Headline numbers for the dashboard."""

    visitors: int
    active_now: int  # seen in the last 2 minutes
    leads: int
    chatting_visitors: int  # visitors who talked to the assistant
    labels: dict[str, int] = {}  # visitors per label, e.g. {"Hot": 4, "Bot": 120}
    assistant_leads: int = 0  # enquiries that came from an offer by the assistant
    offers_sent: int = 0  # offers that reached a visitor's browser
    offers_accepted: int = 0
    model_version: str = "fallback"  # the human-check model in use
    model_verdicts: int = 0  # how many sales verdicts that model learned from


class FunnelStep(BaseModel):
    step: str  # visitors / people / contacts / hot
    label: str
    count: int


class DailyTraffic(BaseModel):
    day: date
    kept: int  # people worth the sales team's time: Cold, Warm, Hot and Review
    junk: int
    bots: int


class AnalyticsOut(BaseModel):
    """The analytics page. Everything counts visitors first seen in the chosen period."""

    days: int
    include_simulated: bool
    visitors: int
    funnel: list[FunnelStep]
    labels: dict[str, int]
    enquiries: int
    enquiries_filtered: int  # enquiries from visitors labelled Bot or Junk
    hours_saved: float  # an estimate: enquiries_filtered x minutes_per_enquiry
    minutes_per_enquiry: int
    found_by_assistant: int
    offers_sent: int
    offers_accepted: int
    site_visits: int
    daily: list[DailyTraffic]


class RescoreOut(BaseModel):
    ok: bool = True
    visitors: int  # how many visitors are being rescored


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    started_at: UTCDateTime
    last_seen: UTCDateTime
    landing_path: str | None
    referrer: str | None
    utm: dict[str, Any]
    page_views: int
    event_count: int
    ip: str | None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: str
    type: str
    path: str | None
    title: str | None
    props: dict[str, Any]
    client_ts: int | None
    received_at: UTCDateTime


# ---------------------------------------------------------------- enquiry form -> POST /leads


class LeadIn(BaseModel):
    """The enquiry form. honeypot and form_fill_ms feed the Week 2 bot checks."""

    visitor_id: ClientId | None = None
    session_id: ClientId | None = None
    listing_id: Annotated[str | None, _clip(32)] = None
    name: Annotated[str, Field(min_length=1), _clip(100), _Text]
    phone: Annotated[str, Field(min_length=1), _clip(32), _Text]
    email: Annotated[str | None, _clip(200)] = None
    message: Annotated[str | None, _clip(2000)] = None
    consent: bool = False  # "I agree to be contacted" (DPDP Act 2023)
    honeypot: Annotated[str | None, _clip(500)] = None  # value of the hidden field; people leave it empty
    form_fill_ms: Milliseconds = None  # first touch of the form until submit
    client_ts: BrowserTime = None
    page_url: Annotated[str | None, _clip(2000)] = None
    source: str | None = None  # form (the default) / assistant_offer / chat
    untracked: bool = False  # the visitor declined tracking or blocks the script, so there are no page views to expect

    @field_validator("source", mode="before")
    @classmethod
    def _known_source(cls, value: Any) -> str | None:
        """An unknown source is dropped rather than rejected, so a site's typo never loses an enquiry."""
        return value if value in LEAD_SOURCES else None


class OtpOut(BaseModel):
    """The phone check that follows an enquiry. It is mocked: no SMS is sent and the site shows demo_code on screen."""

    token: str  # proves the verify request comes from whoever sent this enquiry
    phone: str  # the number with most digits hidden, e.g. "+91 98xxx xx345"
    demo_code: str


class LeadAccepted(BaseModel):
    ok: bool = True
    lead_id: int
    otp: OtpOut | None = None  # only for a number that could receive a code


class OtpCheckIn(BaseModel):
    token: str = Field(min_length=8, max_length=64)
    code: str = Field(min_length=1, max_length=12)


class OtpResult(BaseModel):
    verified: bool
    tries_left: int


class LoginIn(BaseModel):
    passcode: str = Field(min_length=1, max_length=200)


class LoginOut(BaseModel):
    """A dashboard session. The browser sends the token back as `Authorization: Bearer <token>`."""

    token: str
    expires_at: UTCDateTime


class AccessOut(BaseModel):
    ok: bool = True


class ErasedOut(BaseModel):
    ok: bool = True


class LeadCheckOut(BaseModel):
    """One check on an enquiry's details, shown next to it on the dashboard."""

    check: str  # phone / email / name / message / honeypot / fill_time
    ok: bool
    text: str


class LeadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    visitor_id: str
    session_id: str | None
    listing_id: str | None
    name: str
    phone: str
    email: str | None
    message: str | None
    consent: bool
    honeypot: str | None
    form_fill_ms: int | None
    page_url: str | None
    ip: str | None
    status: str
    created_at: UTCDateTime
    label: str | None = None  # the visitor's current label
    checks: list[LeadCheckOut] = []
    source: str | None = "form"  # form / assistant_offer / chat
    verdict: str | None = None  # the sales team's latest verdict on this visitor
    phone_verified: bool | None = False  # the buyer entered the OTP


# ---------------------------------------------------------------- enquiries, changed by the sales team

LeadStatus = Literal["new", "contacted", "in_progress", "closed"]


class ManualLeadIn(BaseModel):
    """An enquiry the sales team adds by hand (POST /leads/manual): a walk-in, a phone call, a referral."""

    visitor_id: ClientId | None = None  # for a visitor already on the dashboard; otherwise they get a record of their own
    name: Annotated[str, Field(min_length=1), _clip(100)]
    phone: Annotated[str, Field(min_length=1), _clip(32)]
    email: Annotated[str | None, _clip(200)] = None
    listing_id: Annotated[str | None, _clip(32)] = None
    message: Annotated[str | None, _clip(2000)] = None
    status: LeadStatus = "new"
    consent: bool = False  # the buyer agreed to be contacted (DPDP Act 2023)


class LeadChange(BaseModel):
    """PATCH /leads/{id}: only the fields that are sent change. null clears email, message or listing_id."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str | None, _clip(100)] = None
    phone: Annotated[str | None, _clip(32)] = None
    email: Annotated[str | None, _clip(200)] = None
    listing_id: Annotated[str | None, _clip(32)] = None
    message: Annotated[str | None, _clip(2000)] = None
    status: LeadStatus | None = None


class LeadRemoved(BaseModel):
    ok: bool = True
    visitor_id: str
    visitor_removed: bool  # nothing else was known about this buyer, so their record went too


class BuyerDetailsIn(BaseModel):
    """PATCH /visitors/{id}: what the sales team knows about a buyer. Only the fields that are sent change; null clears one."""

    model_config = ConfigDict(extra="forbid")

    city: Literal["Pune", "Bengaluru", "Hyderabad", "Mumbai", "Noida"] | None = None
    locality: Annotated[str | None, _clip(60)] = None
    bhk: Annotated[int | None, Field(ge=1, le=6)] = None
    budget_min: Annotated[int | None, Field(ge=500_000, le=1_000_000_000)] = None  # INR: 5 lakh to 100 crore
    budget_max: Annotated[int | None, Field(ge=500_000, le=1_000_000_000)] = None
    timeline_months: Annotated[int | None, Field(ge=0, le=60)] = None
    loan_needed: bool | None = None
    purpose: Literal["own_use", "investment"] | None = None
    language: Literal["en", "hinglish", "hi", "mr"] | None = None


# ---------------------------------------------------------------- site visits -> POST /visits


class VisitIn(BaseModel):
    """A site-visit request. Someone who hasn't left contact details yet sends them here too."""

    visitor_id: ClientId | None = None
    session_id: ClientId | None = None
    listing_id: Annotated[str, Field(min_length=1), _clip(32)]
    day: date
    slot: Literal["morning", "afternoon", "evening"] = "morning"
    source: Literal["assistant", "dashboard"] = "assistant"
    lead_source: Literal["chat", "assistant_offer"] = "chat"  # where new contact details came from
    language: Annotated[str | None, _clip(10)] = None  # the language of the confirmation message
    name: Annotated[str | None, _clip(100)] = None
    phone: Annotated[str | None, _clip(32)] = None
    email: Annotated[str | None, _clip(200)] = None
    consent: bool = False
    honeypot: Annotated[str | None, _clip(500)] = None
    form_fill_ms: Milliseconds = None
    untracked: bool = False  # as in LeadIn


class VisitUpdate(BaseModel):
    status: Literal["requested", "confirmed", "done", "cancelled"] | None = None
    day: date | None = None
    slot: Literal["morning", "afternoon", "evening"] | None = None
    listing_id: Annotated[str | None, _clip(32)] = None


class VisitRemoved(BaseModel):
    ok: bool = True


class VisitOut(BaseModel):
    id: int
    visitor_id: str
    lead_id: int | None
    listing_id: str
    project: str
    locality: str
    city: str
    day: date
    day_text: str  # "Sat 21 Nov"
    slot: str
    status: str
    source: str
    name: str | None = None  # from the visitor's enquiry; only the dashboard gets it
    phone: str | None = None  # only the dashboard gets it
    created_at: UTCDateTime
    confirmation: str | None = None  # a line for the visitor, in their language


# ---------------------------------------------------------------- property assistant -> POST /chat


class ChatIn(BaseModel):
    visitor_id: ClientId | None = None
    session_id: ClientId | None = None
    message: Annotated[str, Field(min_length=1, max_length=1000), _clip(1000)]
    listing_id: Annotated[str | None, _clip(32)] = None  # the property page the visitor is on, if any


class EmiOut(BaseModel):
    """An EMI the assistant worked out, with the EMI calculator's formula. listing_id and project are null when the visitor gave
    an amount of their own ("EMI for 80 lakh") instead of asking about a home."""

    listing_id: str | None = None
    project: str | None = None
    price_inr: int
    down_payment_pct: float
    loan_inr: int
    rate_pct: float
    years: int
    emi_inr: int
    total_interest_inr: int


class ChatAction(BaseModel):
    """Something the chat widget shows under the reply."""

    type: Literal["contact_form", "visit_booked"]
    purpose: Literal["site_visit", "callback"] | None = None  # what a contact_form is for
    listing_id: str | None = None
    project: str | None = None
    need_contact: bool = False  # the form asks for a name and mobile number
    day: date | None = None
    slot: str | None = None
    visit: VisitOut | None = None  # on visit_booked


class ChatOut(BaseModel):
    reply: str
    listings: list[Listing]  # shown as cards under the reply
    extracted: dict[str, Any]  # details found in this message
    profile: dict[str, Any]  # everything known about the buyer so far
    mode: Literal["llm", "template"]
    action: ChatAction | None = None  # a form or a booking to show under the reply
    emi: EmiOut | None = None  # an EMI worked out for this message


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    text: str
    extracted: dict[str, Any]
    listing_ids: list[str]
    mode: str | None
    created_at: UTCDateTime


class NudgeRecordOut(BaseModel):
    """An offer made to this visitor, on their dashboard panel."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: str
    text: str
    trigger: str  # auto / sales
    status: str  # pending / sent / shown / accepted / dismissed
    created_at: UTCDateTime


class VisitorDetailOut(BaseModel):
    visitor: VisitorOut
    user_agent: str | None
    context: dict[str, Any]
    sessions: list[SessionOut]  # newest first
    events: list[EventOut]  # newest first, up to 200
    leads: list[LeadOut]  # newest first
    chat: list[ChatMessageOut]  # oldest first
    site_visits: list[VisitOut] = []  # newest first
    nudges: list[NudgeRecordOut] = []  # offers from the assistant, newest first
    score_detail: dict[str, Any] | None = None  # rules that fired, SHAP factors, intent points (docs/CONTRACTS.md)


# ---------------------------------------------------------------- sales feedback -> POST /feedback


class FeedbackIn(BaseModel):
    visitor_id: ClientId | None = None
    lead_id: RowId | None = None
    label: Literal["genuine", "fake", "converted"]
    note: Annotated[str | None, _clip(1000)] = None

    @model_validator(mode="after")
    def _needs_a_target(self) -> "FeedbackIn":
        if self.visitor_id is None and self.lead_id is None:
            raise ValueError("Give a visitor_id or a lead_id")
        return self


class FeedbackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    visitor_id: str | None
    lead_id: int | None
    label: str
    note: str | None
    created_at: UTCDateTime


# ---------------------------------------------------------------- live demo tools (dashboard)


class SimulateIn(BaseModel):
    bots: int = Field(200, ge=0, le=500)
    junk: int = Field(30, ge=0, le=200)
    genuine: int = Field(20, ge=0, le=200)
    seconds: float = Field(30, ge=0, le=120)  # the run is spread over this long, so an audience can watch it
    seed: int | None = None  # the same seed gives the same visitors

    @model_validator(mode="after")
    def _needs_visitors(self) -> "SimulateIn":
        if self.bots + self.junk + self.genuine == 0:
            raise ValueError("Ask for at least one visitor")
        return self


class SimulationStarted(BaseModel):
    ok: bool = True
    run_id: str
    total: int
    seconds: float


class SimulationKindOut(BaseModel):
    kind: str  # e.g. "bot/scraper", "genuine/serious"
    total: int
    labels: dict[str, int]


class ScoreboardOut(BaseModel):
    """How a simulated run was sorted: what each visitor really was against the label it got."""

    run_id: str
    total: int
    seconds: float
    bots_total: int
    bots_blocked: int  # labelled Bot or Junk
    junk_total: int
    junk_filtered: int  # labelled Bot or Junk
    genuine_total: int
    genuine_kept: int  # labelled anything but Bot or Junk
    genuine_labels: dict[str, int]  # e.g. {"Hot": 4, "Warm": 9, "Cold": 7}
    kinds: list[SimulationKindOut]


class DemoStatusOut(BaseModel):
    running: bool
    run_id: str | None = None
    sent: int = 0
    total: int = 0
    labels: dict[str, int] = {}  # visitors of this run per label so far
    scoreboard: ScoreboardOut | None = None  # the latest finished run
    simulated_visitors: int = 0  # visitors the button made that are still in the database
    bot_available: bool = False  # real Playwright bots only run where the backend's laptop has them installed
    bot_running: bool = False


class SimulatedRemoved(BaseModel):
    ok: bool = True
    removed: int


class BotRunIn(BaseModel):
    kind: Literal["naive", "stealth", "scraper"] = "stealth"
    site: Annotated[str, _clip(200)] = "http://localhost:5173"  # the demo site the bot opens
    headed: bool = True  # show the browser window (what an audience wants to see)


class BotRunStarted(BaseModel):
    ok: bool = True
    kind: str
