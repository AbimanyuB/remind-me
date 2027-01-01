"""Settings read from environment variables. Startup fails if a required one is missing."""

import hashlib
import hmac
import os

ON_VERCEL = bool(os.getenv("VERCEL"))


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Environment variable {name} is required, see .env.example")
    return value


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        if ON_VERCEL:
            raise RuntimeError("DATABASE_URL is required on Vercel: its disk is not persistent")
        return "sqlite:///remind-me.db"
    # Providers hand out postgres:// or postgresql://; SQLAlchemy needs the driver name.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


GOOGLE_CLIENT_ID = _required("GOOGLE_CLIENT_ID")
ALLOWED_EMAILS = frozenset(
    email.strip().lower() for email in _required("ALLOWED_EMAILS").split(",") if email.strip()
)
SESSION_SECRET = _required("SESSION_SECRET")
if len(SESSION_SECRET) < 32:
    raise RuntimeError("SESSION_SECRET must be at least 32 characters")
VAPID_PRIVATE_KEY = _required("VAPID_PRIVATE_KEY")
DATABASE_URL = _database_url()

# On Vercel nothing runs between requests, so QStash calls /api/wake when an alarm is due.
# Locally a background loop does the same job and these stay empty.
QSTASH_URL = _required("QSTASH_URL").rstrip("/") if ON_VERCEL else ""
QSTASH_TOKEN = _required("QSTASH_TOKEN") if ON_VERCEL else ""
PUBLIC_URL = f"https://{_required('VERCEL_PROJECT_PRODUCTION_URL')}" if ON_VERCEL else ""
WAKE_SECRET = hmac.new(SESSION_SECRET.encode(), b"wake", hashlib.sha256).hexdigest()
