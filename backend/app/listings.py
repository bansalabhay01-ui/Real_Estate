"""The homes on the demo site, shared by the API, the assistant and scoring.

They live in the database (the `homes` table), so the sales team can add, change and remove them. At startup the sample
homes in data/listings.json are added if they aren't there yet. Everything reads a copy kept in memory, refreshed after each
change, so it assumes one server process (as realtime.py does). Scripts that never start the app, such as ml/train.py and
ml/simulator.py, use the sample homes.
"""

import json
import re
import threading
from functools import lru_cache

from sqlalchemy import func, select

from .config import BACKEND_DIR
from .db import SessionLocal
from .models import Home, SiteVisit
from .schemas import HomeChange, HomeIn, Listing
from .utils import today_ist, utcnow

LISTINGS_FILE = BACKEND_DIR / "data" / "listings.json"
LAKH = 100_000
CRORE = 10_000_000
CITY_CODES = {"Pune": "PUN", "Bengaluru": "BLR", "Hyderabad": "HYD", "Mumbai": "MUM", "Noida": "NOI"}


@lru_cache(maxsize=1)
def _sample_homes() -> tuple[Listing, ...]:
    raw = json.loads(LISTINGS_FILE.read_text(encoding="utf-8"))
    return tuple(Listing.model_validate(item) for item in raw)


class _Catalogue:
    """The homes in memory. `version` goes up with every change, for anything worked out from them."""

    def __init__(self) -> None:
        self.current: tuple[Listing, ...] | None = None  # None until the app has started
        self.by_id: dict[str, Listing] = {}  # removed homes too, so old records can still name them
        self.version = 0


_catalogue = _Catalogue()
_changing = threading.Lock()  # one change at a time, so two new homes never get the same ID


def _load() -> None:
    with SessionLocal() as db:
        rows = db.scalars(select(Home).order_by(Home.position, Home.id)).all()
    homes = [(Listing.model_validate({**row.data, "id": row.id}), row.removed) for row in rows]
    _catalogue.by_id = {home.id: home for home, _ in homes}
    _catalogue.current = tuple(home for home, removed in homes if not removed)
    _catalogue.version += 1


def open_catalogue() -> None:
    """At startup: add the sample homes that aren't in the database yet, then read them all."""
    with SessionLocal() as db:
        known = set(db.scalars(select(Home.id)))
        for position, home in enumerate(_sample_homes()):
            if home.id not in known:
                db.add(Home(id=home.id, data=home.model_dump(exclude={"id"}), position=position))
        db.commit()
    _load()


def all_listings() -> tuple[Listing, ...]:
    """Every home on the site, in the site's order."""
    return _sample_homes() if _catalogue.current is None else _catalogue.current


def catalogue_version() -> int:
    return _catalogue.version


def get_listing(listing_id: str) -> Listing | None:
    wanted = listing_id.strip().upper()
    return next((item for item in all_listings() if item.id == wanted), None)


def home_on_record(listing_id: str) -> Listing | None:
    """A home that may have been taken off the site since: old enquiries and visits still show its name."""
    return get_listing(listing_id) or _catalogue.by_id.get(listing_id.strip().upper())


# ---------------------------------------------------------------- changes by the sales team


class HomeProblem(Exception):
    """A change to a home that can't be made: the status code and a sentence for the salesperson."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _checked(fields: dict) -> dict:
    """Fields that depend on each other: a ready home has no possession month, and the title follows the project."""
    if fields["status"] == "Ready to move":
        fields["possession"] = "Ready"
    elif fields["possession"].strip().casefold() == "ready":
        raise HomeProblem(422, "Give the possession month of a home under construction, such as Jun 2028")
    fields["title"] = f"{fields['project']} {fields['bhk']} BHK"
    for key in ("floor", "facing"):
        fields[key] = (fields.get(key) or "").replace("\x00", "").strip() or None
    return fields


def _next_id(taken: list[str], city: str) -> str:
    code = CITY_CODES[city]
    numbers = [int(match.group(1)) for item in taken if (match := re.fullmatch(rf"{code}-(\d+)", item))]
    return f"{code}-{max(numbers, default=0) + 1:03d}"


def add_home(payload: HomeIn) -> Listing:
    """A new home, shown first on the site."""
    fields = _checked(payload.model_dump())
    with _changing:
        with SessionLocal() as db:
            home_id = _next_id(list(db.scalars(select(Home.id))), payload.city)
            first = db.scalar(select(func.min(Home.position))) or 0
            db.add(Home(id=home_id, data=fields, position=first - 1))
            db.commit()
        _load()
    return _catalogue.by_id[home_id]


def change_home(listing_id: str, change: HomeChange) -> Listing:
    with _changing:
        with SessionLocal() as db:
            row = db.get(Home, listing_id.strip().upper())
            if row is None or row.removed:
                raise HomeProblem(404, "Listing not found")
            sent = change.model_dump(exclude_unset=True)
            clearable = {"floor", "facing"}
            fields = {**row.data, **{key: value for key, value in sent.items() if value is not None or key in clearable}}
            if sent.get("status") == "Under construction" and "possession" not in sent and row.data["possession"] == "Ready":
                raise HomeProblem(422, "Give the possession month of a home under construction, such as Jun 2028")
            row.data, row.updated_at = _checked(fields), utcnow()
            db.commit()
        _load()
    return _catalogue.by_id[row.id]


def remove_home(listing_id: str) -> None:
    """Take a home off the site. Not while buyers are still due to visit it."""
    with _changing:
        with SessionLocal() as db:
            row = db.get(Home, listing_id.strip().upper())
            if row is None or row.removed:
                raise HomeProblem(404, "Listing not found")
            upcoming = db.scalar(select(func.count()).select_from(SiteVisit).where(
                SiteVisit.listing_id == row.id, SiteVisit.status.in_(("requested", "confirmed")), SiteVisit.day >= today_ist(),
            )) or 0  # fmt: skip
            if upcoming:
                noun = "1 site visit is" if upcoming == 1 else f"{upcoming} site visits are"
                raise HomeProblem(409, f"{noun} still booked for this home. Move or cancel {'it' if upcoming == 1 else 'them'} first.")
            row.removed, row.updated_at = True, utcnow()
            db.commit()
        _load()


# ---------------------------------------------------------------- searching


def filter_listings(
    *,
    city: str | None = None,
    locality: str | None = None,
    bhk: int | None = None,
    min_price: int | None = None,
    max_price: int | None = None,
) -> list[Listing]:
    """Listings that match every filter given; None means 'any'."""
    city_key = city.casefold() if city else None
    locality_key = locality.casefold() if locality else None
    return [
        item
        for item in all_listings()
        if (city_key is None or item.city.casefold() == city_key)
        and (locality_key is None or item.locality.casefold() == locality_key)
        and (bhk is None or item.bhk == bhk)
        and (min_price is None or item.price_inr >= min_price)
        and (max_price is None or item.price_inr <= max_price)
    ]


def search_text(item: Listing) -> str:
    """Everything a keyword search can match, lower-cased."""
    parts = [item.title, item.project, item.city, item.locality, item.property_type, item.status, item.description]
    return " ".join([*parts, *item.amenities, *item.highlights, *item.tags]).casefold()


def locality_index() -> dict[str, Listing]:
    """Locality name (lower-case) -> a listing in it, so the assistant can find the city of a locality."""
    return {item.locality.casefold(): item for item in all_listings()}


def format_rupees(amount: float) -> str:
    """Indian digit grouping: 52345 -> '₹52,345', 1234567 -> '₹12,34,567'."""
    digits = str(int(round(amount)))
    if len(digits) <= 3:
        return f"₹{digits}"
    head, groups = digits[:-3], [digits[-3:]]
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join(groups)


def monthly_emi(principal: float, annual_rate_pct: float, years: int) -> float:
    """The EMI calculator's formula: P x r x (1 + r)^n / ((1 + r)^n - 1), r the monthly rate, n the months."""
    months = years * 12
    if principal <= 0 or months <= 0:
        return 0.0
    rate = annual_rate_pct / 12 / 100
    if rate == 0:
        return principal / months
    growth = (1 + rate) ** months
    return principal * rate * growth / (growth - 1)


def format_price(inr: int) -> str:
    """Indian style: 8600000 -> '₹86 L', 14500000 -> '₹1.45 Cr'."""
    if inr >= CRORE:
        value, unit = inr / CRORE, "Cr"
    else:
        value, unit = inr / LAKH, "L"
    return f"₹{value:.2f}".rstrip("0").rstrip(".") + f" {unit}"
