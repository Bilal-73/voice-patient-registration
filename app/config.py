"""Runtime configuration. Everything comes from environment variables."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        # Railway exposes the mount path of an attached volume; files there survive deploys.
        folder = Path(os.getenv("RAILWAY_VOLUME_MOUNT_PATH") or ".")
        return f"sqlite:///{folder / 'patients.db'}"
    # Hosts hand out postgres:// URLs; SQLAlchemy needs the driver name.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def storage_may_be_ephemeral() -> bool:
    """True when SQLite is used on a host whose disk does not survive a redeploy."""
    hosted = any(os.getenv(name) for name in ("VERCEL", "RENDER", "RAILWAY_ENVIRONMENT_NAME"))
    return bool(
        hosted
        and database_url().startswith("sqlite")
        and not os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
    )


def webhook_secret() -> str:
    return os.getenv("VAPI_WEBHOOK_SECRET", "").strip()


def api_key() -> str:
    return os.getenv("API_KEY", "").strip()


def seed_demo_data() -> bool:
    return os.getenv("SEED_DEMO_DATA", "true").lower() in {"1", "true", "yes"}
