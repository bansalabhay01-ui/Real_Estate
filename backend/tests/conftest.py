"""Test setup: a throwaway SQLite database and template mode, so tests never call a real LLM.

To run the same tests against Postgres, as production uses, point TEST_DATABASE_URL at an empty database.
"""

import os
import tempfile
from pathlib import Path

# Set before the app is imported: real environment variables win over backend/.env.
_TMP = Path(tempfile.mkdtemp(prefix="leadops-tests-"))
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{(_TMP / 'test.db').as_posix()}"
os.environ["LLM_PROVIDER"] = "none"
os.environ["DASHBOARD_PASSCODE"] = PASSCODE = "tests-only-passcode"
os.environ.pop("RENDER", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth  # noqa: E402
from app.api.chat import MESSAGES_PER_IP  # noqa: E402
from app.main import app  # noqa: E402
from app.ai.llm_client import CALLS_PER_PERSON  # noqa: E402
from app.utils import ENQUIRIES_PER_IP, EVENTS_PER_IP  # noqa: E402


@pytest.fixture(scope="session")
def client():
    """The sales team: every request carries the passcode (the routes visitors use ignore it)."""
    with TestClient(app, headers={"X-LeadOps-Passcode": PASSCODE}) as test_client:  # runs startup, which creates the tables
        yield test_client


@pytest.fixture(scope="session")
def visitor(client):
    """Someone on the website: no passcode, no session."""
    return TestClient(app)  # startup has already run


@pytest.fixture
def live_feed(client):
    """Opens the dashboard's WebSocket the way the dashboard does, with its session in the handshake."""
    return lambda: client.websocket_connect("/ws/dashboard", subprotocols=[auth.SUBPROTOCOL, auth.new_session()[0]])


@pytest.fixture(autouse=True)
def _fresh_limits():
    """Every request in the suite comes from the same test client, so each test starts with the limits unused."""
    MESSAGES_PER_IP.clear()
    ENQUIRIES_PER_IP.clear()
    EVENTS_PER_IP.clear()
    CALLS_PER_PERSON.clear()
    auth.WRONG.clear()
