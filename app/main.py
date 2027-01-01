"""Application entry point: wiring, error handling, health check and dashboard."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException

from app import config
from app.api import router as patients_router
from app.database import Base, SessionLocal, engine
from app.responses import ApiError, fail, ok
from app.schemas import field_errors
from app.seed import seed_if_empty
from app.voice.webhook import router as voice_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("app")
DASHBOARD = Path(__file__).parent / "static" / "dashboard.html"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)
    if config.seed_demo_data():
        with SessionLocal() as session:
            seed_if_empty(session)
    if config.storage_may_be_ephemeral():
        logger.warning("SQLite on temporary disk: patients will be LOST on redeploy. Set DATABASE_URL.")
    if not config.webhook_secret():
        logger.warning("VAPI_WEBHOOK_SECRET is not set: voice webhooks will be rejected.")
    yield


app = FastAPI(title="Voice Patient Registration", version="1.0.0", lifespan=lifespan)
app.include_router(patients_router)
app.include_router(voice_router)


@app.exception_handler(ApiError)
async def handle_api_error(_request, error: ApiError):
    return fail(error.status, error.code, error.message, error.fields)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(_request, error: RequestValidationError):
    if any(item["type"] == "json_invalid" for item in error.errors()):
        return fail(400, "bad_request", "The request body is not valid JSON.")
    fields = field_errors(error.errors())
    return fail(422, "validation_error", "One or more fields are invalid.", fields)


@app.exception_handler(HTTPException)
async def handle_http_error(_request, error: HTTPException):
    return fail(error.status_code, "http_error", str(error.detail))


@app.exception_handler(Exception)
async def handle_unexpected_error(_request, _error: Exception):
    # Starlette logs the traceback; the client only gets a generic message.
    return fail(500, "internal_error", "Something went wrong on our side.")


@app.get("/health")
def health():
    with SessionLocal() as session:
        session.execute(text("SELECT 1"))
    return ok(
        {
            "status": "ok",
            "database": engine.dialect.name,
            "persistent_storage": not config.storage_may_be_ephemeral(),
            "voice_webhook_configured": bool(config.webhook_secret()),
        }
    )


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/dashboard")


@app.get("/dashboard", include_in_schema=False)
def dashboard():
    return FileResponse(DASHBOARD)
