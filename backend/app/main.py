#LeadOps API.
"""
Run from the backend folder:  uvicorn app.main:app --reload
Interactive API docs:          http://localhost:8000/docs
"""

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .ai.llm_client import llm
from .api import api_router
from .config import REPO_DIR, settings
from .db import init_db
from . import auth
from .listings import all_listings, open_catalogue
from .retention import retention_loop
from .scoring.model import current_model
from .security import Guard


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    open_catalogue()  # the homes; fail at startup, not on the first request, if listings.json is broken
    current_model()  # load the scoring model now, not on the first event (falls back to a formula if missing)
    auth.announce()
    clean_up = asyncio.create_task(retention_loop())
    yield
    clean_up.cancel()


app = FastAPI(title="LeadOps API", version="0.1.0", lifespan=lifespan)
app.add_middleware(Guard)
app.add_middleware(  # added last, so it is outermost: a refusal from Guard can be read by the site too
    CORSMiddleware,
    allow_origins=settings.cors_origins,  # "*" by default: the SDK is meant to run on any site
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)


@app.exception_handler(RequestValidationError)
async def refuse_bad_input(_request: Request, problem: RequestValidationError) -> JSONResponse:
    """422 with what is wrong, but never with what was sent: that can be a passcode or a phone number, and it can hold
    values (NaN, half a Unicode character) that can't be sent back as JSON at all."""
    detail = [
        {"type": error["type"], "loc": [str(part).encode("utf-8", "replace").decode() for part in error["loc"]], "msg": error["msg"]}
        for error in problem.errors()
    ]
    return JSONResponse({"detail": detail}, status_code=422)


# Serves the tracking script (and its plain-HTML demo), so any site can add
# <script src="http://localhost:8000/sdk/leadops.js"></script>
_SDK_DIR = REPO_DIR / "sdk"
if _SDK_DIR.is_dir():
    app.mount("/sdk", StaticFiles(directory=_SDK_DIR), name="sdk")


@app.get("/health", tags=["meta"])
def health() -> dict:
    """Quick check that the API is up, which LLM (or template mode) the assistant uses and which scoring model."""
    return {
        "status": "ok",
        "llm": llm.describe(),
        "listings": len(all_listings()),
        "model": current_model().version,
        "retention_days": settings.retention_days,
        "dashboard_locked": True,  # always: without a passcode nobody can sign in
        "dashboard_passcode_set": bool(settings.dashboard_passcode),
        "dashboard_passcode_problem": settings.dashboard_passcode_problem or None,  # "missing" or "empty"
    }
