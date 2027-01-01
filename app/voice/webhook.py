"""Receives Vapi server messages and translates them to and from our tool handlers."""

import hmac
import json
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Header
from sqlalchemy.orm import Session

from app import config, service
from app.database import get_session
from app.responses import ApiError
from app.voice.tools import run_tool

logger = logging.getLogger("app.voice")


def require_vapi_secret(x_vapi_secret: Annotated[str | None, Header()] = None) -> None:
    """Fails closed: with no secret configured, nobody can write through the webhook."""
    expected = config.webhook_secret()
    if not expected:
        raise ApiError(503, "not_configured", "VAPI_WEBHOOK_SECRET is not set.")
    if not hmac.compare_digest((x_vapi_secret or "").encode(), expected.encode()):
        raise ApiError(401, "unauthorized", "Invalid webhook secret.")


router = APIRouter(dependencies=[Depends(require_vapi_secret)])


@router.post("/vapi/webhook", include_in_schema=False)
def vapi_webhook(
    payload: Annotated[dict, Body()], session: Annotated[Session, Depends(get_session)]
):
    message = payload.get("message") or {}
    call = message.get("call") or {}
    # Text chats have no call, so fall back to the chat id. Never share one id between callers.
    chat = message.get("chat") or {}
    call_id = call.get("id") or chat.get("id") or f"unidentified-{uuid.uuid4()}"

    if message.get("type") == "tool-calls":
        return {"results": [_answer(session, call_id, t) for t in message.get("toolCallList") or []]}
    if message.get("type") == "end-of-call-report":
        _store_report(session, call_id, call, message)
    return {}


def _answer(session: Session, call_id: str, tool_call: dict) -> dict:
    function = tool_call.get("function") or tool_call
    name = function.get("name") or ""
    args = function.get("arguments") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {}
    if not isinstance(args, dict):
        args = {}
    # Vapi expects the result as a single-line string.
    result = json.dumps(run_tool(session, call_id, name, args), ensure_ascii=False)
    return {"name": name, "toolCallId": tool_call.get("id"), "result": result}


def _store_report(session: Session, call_id: str, call: dict, message: dict) -> None:
    artifact = message.get("artifact") or {}
    customer = message.get("customer") or call.get("customer") or {}
    record = service.finish_call(
        session,
        call_id=call_id,
        caller_number=customer.get("number"),
        ended_reason=message.get("endedReason"),
        transcript=artifact.get("transcript") or message.get("transcript"),
        summary=(message.get("analysis") or {}).get("summary") or message.get("summary"),
    )
    outcome = "registered" if record.patient_id else "incomplete"
    logger.info(
        "call_ended call_id=%s outcome=%s reason=%s collected=%s transcript=%s",
        call_id, outcome, record.ended_reason, json.dumps(record.draft),
        json.dumps(record.transcript),
    )
