"""Who may use the dashboard. It shows names and phone numbers, so nobody gets in without the passcode.

Set DASHBOARD_PASSCODE. Without it the dashboard stays locked: on Render nobody can sign in until it is set, and on a laptop
the backend makes a temporary passcode for that run and prints it in its terminal.

POST /auth/login swaps the passcode for a session that lasts 12 hours. Dashboard routes take it as `Authorization: Bearer
<token>` and the live feed takes it in the WebSocket handshake, so neither the passcode nor the session is ever part of an
address, where servers log it. Scripts may send the passcode itself in X-LeadOps-Passcode. Five wrong passcodes from one
address mean a 10-minute wait; sessions already open carry on. What visitors use (events, enquiries, chat, site visits,
listings, the SDK) never needs any of this.
"""

import base64
import hashlib
import hmac
import logging
import os
import secrets
import time
from datetime import UTC, datetime
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.requests import HTTPConnection

from .config import settings
from .schemas import LoginIn, LoginOut
from .security import WrongPasscodes, caller_address, on_render

PASSCODE_HEADER = "x-leadops-passcode"
SUBPROTOCOL = "leadops"  # the live feed's WebSocket subprotocol; the session is offered next to it
SESSION_SECONDS = 12 * 3600
WEAK_PASSCODE = 12  # shorter ones get a warning in the log
WRONG = WrongPasscodes(limit=5, window_s=600)

log = logging.getLogger("uvicorn.error")
router = APIRouter(tags=["access"])


# ---------------------------------------------------------------- the passcode


@lru_cache(maxsize=1)
def _temporary_passcode() -> str:
    """For a laptop without DASHBOARD_PASSCODE: a new one each run, easy to read and type (no 0/o or 1/l)."""
    letters = "abcdefghjkmnpqrstuvwxyz23456789"
    return "-".join("".join(secrets.choice(letters) for _ in range(4)) for _ in range(3))


def current_passcode() -> str:
    """Empty means that nobody can sign in."""
    return settings.dashboard_passcode or ("" if on_render() else _temporary_passcode())


def announce() -> None:
    """Said once at startup, so a missing or weak passcode is never a surprise."""
    if not settings.dashboard_passcode:
        if on_render():
            similar = sorted(name for name in os.environ if "PASS" in name.upper())
            log.warning("The dashboard is locked: set DASHBOARD_PASSCODE to let the sales team sign in (it is %s; variables here with PASS in "
                        "their name: %s).", settings.dashboard_passcode_problem, ", ".join(similar) or "none")  # fmt: skip
        else:
            log.warning("DASHBOARD_PASSCODE is not set. The dashboard's passcode for this run: %s", current_passcode())
    elif len(settings.dashboard_passcode) < WEAK_PASSCODE:
        log.warning("DASHBOARD_PASSCODE is short: use at least %d characters.", WEAK_PASSCODE)


def check_passcode(given: str, conn: HTTPConnection) -> None:
    """Returns only if the passcode is right."""
    passcode = current_passcode()
    if not passcode:
        raise HTTPException(status_code=503, detail="The dashboard is locked: no passcode has been set on the server yet")
    address = caller_address(conn)
    with WRONG.lock:  # checked and counted in one go, so guesses sent side by side can't slip past the limit
        if wait := WRONG.wait(address):
            minutes = max(1, round(wait / 60))
            raise HTTPException(status_code=429, headers={"Retry-After": str(wait)},
                                detail=f"Too many wrong passcodes. Try again in {minutes} minute{'' if minutes == 1 else 's'}.")  # fmt: skip
        if not secrets.compare_digest(given.encode(), passcode.encode()):
            WRONG.add(address)
            raise HTTPException(status_code=401, detail="That passcode isn't right")
        WRONG.forget(address)


# ---------------------------------------------------------------- sessions


@lru_cache(maxsize=4)
def _signing_key(passcode: str) -> bytes:
    """Sessions are signed with a key made from the passcode, so a new passcode ends every session."""
    return hashlib.scrypt(passcode.encode(), salt=b"leadops-dashboard-session-v1", n=2**14, r=8, p=1, dklen=32)


def _signature(body: str) -> str:
    digest = hmac.new(_signing_key(current_passcode()), body.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def new_session() -> tuple[str, int]:
    """(the token, when it ends). Only letters, digits, '-', '_' and '.', so it also fits a WebSocket subprotocol."""
    ends = int(time.time()) + SESSION_SECONDS
    body = f"{ends}.{secrets.token_urlsafe(12)}"
    return f"{body}.{_signature(body)}", ends


def session_end(token: str | None) -> int | None:
    """When this session ends, or None when it isn't one of ours or is over."""
    body, _, signature = (token or "").rpartition(".")
    if not body or not current_passcode() or not hmac.compare_digest(signature.encode(), _signature(body).encode()):
        return None
    ends = int(body.split(".", 1)[0])  # we signed it, so it is a number
    return ends if ends > time.time() else None


def has_session(conn: HTTPConnection) -> bool:
    scheme, _, token = (conn.headers.get("authorization") or "").partition(" ")
    return scheme.lower() == "bearer" and session_end(token.strip()) is not None


# ---------------------------------------------------------------- what routes use


def require_dashboard(request: Request) -> None:
    if has_session(request):
        return
    given = request.headers.get(PASSCODE_HEADER)
    if given is None:
        raise HTTPException(status_code=401, detail="Sign in with the dashboard passcode")
    check_passcode(given, request)


def is_sales(request: Request) -> bool:
    """For routes that visitors use too: is this the sales team?"""
    try:
        require_dashboard(request)
    except HTTPException:
        return False
    return True


DASHBOARD_ONLY = [Depends(require_dashboard)]


@router.post("/auth/login", response_model=LoginOut)
async def sign_in(payload: LoginIn, request: Request) -> LoginOut:
    """The passcode for a session. `401` for a wrong one, `429` after five wrong ones, `503` when the server has none set."""
    check_passcode(payload.passcode, request)
    token, ends = new_session()
    return LoginOut(token=token, expires_at=datetime.fromtimestamp(ends, UTC).replace(tzinfo=None))
