"""Settings, read from environment variables and backend/.env.

Real environment variables win over backend/.env, so a deployment (or a test run) can override any value.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent

load_dotenv(BACKEND_DIR / ".env", override=False)


def _database_url(raw: str) -> str:
    """Normalise DATABASE_URL.

    - A relative SQLite path ("sqlite:///./leadops.db") lands inside backend/, whichever folder uvicorn runs from.
    - Postgres URLs as Neon/Supabase print them ("postgres://...") get the psycopg driver SQLAlchemy needs.
    """
    if raw.startswith("sqlite:///"):
        path = raw.removeprefix("sqlite:///")
        if path and path != ":memory:" and not path.startswith("/") and not Path(path).is_absolute():
            return "sqlite:///" + (BACKEND_DIR / path).resolve().as_posix()
        return raw
    for prefix in ("postgres://", "postgresql://"):
        if raw.startswith(prefix):
            return "postgresql+psycopg://" + raw.removeprefix(prefix)
    return raw


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


_PASSCODE_NAMES = ("DASHBOARDPASSCODE", "DASHBOARDPASSKEY", "DASHBOARDPASSWORD", "DASHBOARDPASSPHRASE", "PASSCODE", "PASSKEY")


def _letters(name: str) -> str:
    return re.sub("[^A-Z]", "", name.upper())


def _typed_value(raw: str) -> str:
    """Without quotes around it, and without the name if the whole NAME=value was pasted as the value."""
    value = raw.strip()
    name, equals, rest = value.partition("=")
    if equals and _letters(name) in _PASSCODE_NAMES:
        value = rest.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value


def read_passcode(environ: Mapping[str, str]) -> tuple[str, str]:
    """(the dashboard passcode, what is wrong: "", "missing" or "empty").

    The right name is DASHBOARD_PASSCODE. It is typed by hand into a hosting service, so a small slip doesn't lock the sales
    team out: lower case, a space or dash, PASSKEY or PASSWORD, quotes, or NAME=value pasted as the value."""
    found: dict[str, str] = {}
    for name, raw in environ.items():
        if _letters(name) in _PASSCODE_NAMES:
            found[_letters(name)] = _typed_value(raw) or found.get(_letters(name), "")
    passcode = next((found[name] for name in _PASSCODE_NAMES if found.get(name)), "")
    return passcode, "" if passcode else "empty" if found else "missing"


@dataclass(frozen=True)
class Settings:
    database_url: str
    cors_origins: list[str]
    llm_provider: str  # auto | anthropic | gemini | groq | none
    llm_model: str  # empty means the provider's default model
    anthropic_api_key: str
    gemini_api_key: str
    groq_api_key: str
    llm_daily_limit: int  # LLM calls allowed in any 24 hours, so a flood of chat messages can't run up the bill; 0: no limit
    llm_person_daily_limit: int  # of those, how many one IP address may use, so one visitor can't use them all up; 0: no limit
    llm_timeout_seconds: int  # how long one LLM call may take before a template answers instead
    llm_retries: int  # how often a Claude call that failed is tried again; 0 on a stage, where waiting is worse than a template
    dashboard_passcode: str  # empty: the dashboard stays locked (auth.py)
    dashboard_passcode_problem: str  # why it is empty: "missing" or "empty"
    retention_days: int  # personal data older than this is removed; 0 keeps it


def _whole_number(name: str, default: int) -> int:
    try:
        return max(0, int(_env(name, str(default))))
    except ValueError:
        return default


settings = Settings(
    database_url=_database_url(_env("DATABASE_URL", "sqlite:///./leadops.db")),
    cors_origins=[origin.strip() for origin in _env("CORS_ORIGINS", "*").split(",") if origin.strip()],
    llm_provider=_env("LLM_PROVIDER", "auto").lower(),
    llm_model=_env("LLM_MODEL"),
    anthropic_api_key=_env("ANTHROPIC_API_KEY"),
    gemini_api_key=_env("GEMINI_API_KEY"),
    groq_api_key=_env("GROQ_API_KEY"),
    llm_daily_limit=_whole_number("LLM_DAILY_LIMIT", 1000),
    llm_person_daily_limit=_whole_number("LLM_PERSON_DAILY_LIMIT", 60),
    llm_timeout_seconds=max(1, _whole_number("LLM_TIMEOUT_SECONDS", 15)),
    llm_retries=_whole_number("LLM_RETRIES", 1),
    dashboard_passcode=read_passcode(os.environ)[0],
    dashboard_passcode_problem=read_passcode(os.environ)[1],
    retention_days=_whole_number("RETENTION_DAYS", 180),
)
