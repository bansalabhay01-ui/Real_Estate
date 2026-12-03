"""Property listings for the demo site. The assistant reads the same data. The sales team can add, change and remove homes."""

from fastapi import APIRouter, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from ..auth import DASHBOARD_ONLY
from ..listings import HomeProblem, add_home, change_home, filter_listings, get_listing, remove_home, search_text
from ..schemas import HomeChange, HomeIn, HomeRemoved, Listing

router = APIRouter(tags=["listings"])
MAX_RUPEES = 10**12


@router.get("/listings", response_model=list[Listing])
def get_listings(
    city: str | None = Query(None, max_length=60),
    bhk: int | None = Query(None, ge=1, le=10),
    min_price: int | None = Query(None, ge=0, le=MAX_RUPEES, description="INR"),
    max_price: int | None = Query(None, ge=0, le=MAX_RUPEES, description="INR"),
    q: str | None = Query(None, max_length=100, description="Keywords, e.g. 'pool metro'"),
) -> list[Listing]:
    items = filter_listings(city=city, bhk=bhk, min_price=min_price, max_price=max_price)
    if q:
        words = q.casefold().split()
        items = [item for item in items if all(word in search_text(item) for word in words)]
    return items


@router.get("/listings/{listing_id}", response_model=Listing)
def get_one_listing(listing_id: str) -> Listing:
    item = get_listing(listing_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Listing not found")
    return item


async def _change(work, *args):
    try:
        return await run_in_threadpool(work, *args)
    except HomeProblem as problem:
        raise HTTPException(status_code=problem.status, detail=problem.detail) from None


@router.post("/listings", response_model=Listing, status_code=201, dependencies=DASHBOARD_ONLY)
async def create_home(payload: HomeIn) -> Listing:
    """Add a home. It is on the site and in the assistant's answers at once, with an ID from its city, such as PUN-005."""
    return await _change(add_home, payload)


@router.patch("/listings/{listing_id}", response_model=Listing, dependencies=DASHBOARD_ONLY)
async def edit_home(listing_id: str, change: HomeChange) -> Listing:
    """Change a home: only the fields that are sent."""
    return await _change(change_home, listing_id, change)


@router.delete("/listings/{listing_id}", response_model=HomeRemoved, dependencies=DASHBOARD_ONLY)
async def delete_home(listing_id: str) -> HomeRemoved:
    """Take a home off the site. `409` while site visits are still booked for it."""
    await _change(remove_home, listing_id)
    return HomeRemoved()
