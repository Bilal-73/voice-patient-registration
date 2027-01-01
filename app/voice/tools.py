"""Tools the LLM can call during a phone call.

Each handler returns a plain dict. Nothing here raises to the caller: a failed save becomes a
result that tells the agent what to say, so the person on the phone never hears silence.
"""

import json
import logging
import uuid

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import service
from app.schemas import (
    DateOfBirth,
    PatientCreate,
    PatientOut,
    PatientUpdate,
    Phone,
    field_errors,
)

logger = logging.getLogger("app.voice")

SAVE_FAILED = {
    "status": "error",
    "instruction": (
        "A system problem occurred and nothing was saved. Apologize, tell the caller their "
        "details are not saved yet, and offer to try again."
    ),
}


def _provided(fields: dict) -> dict:
    """LLMs often send null or "" for things the caller never mentioned. Drop those."""
    return {
        key: value
        for key, value in fields.items()
        if value is not None and not (isinstance(value, str) and not value.strip())
    }


def _invalid(error: ValidationError) -> dict:
    return {
        "status": "invalid",
        "invalid_fields": field_errors(error.errors()),
        "instruction": "Ask the caller again for these fields only. Keep everything else.",
    }


def validate_fields(session: Session, call_id: str, args: dict) -> dict:
    fields = _provided(args)
    invalid: dict[str, str] = {}
    try:
        valid = PatientUpdate(**fields)
    except ValidationError as error:
        invalid = field_errors(error.errors())
        valid = PatientUpdate(**{k: v for k, v in fields.items() if k not in invalid})
    accepted = valid.model_dump(mode="json", exclude_unset=True)
    if valid.date_of_birth:
        accepted["date_of_birth"] = valid.date_of_birth.strftime("%m/%d/%Y")

    try:
        service.save_draft(session, call_id, accepted)
    except SQLAlchemyError:
        # The draft is only a convenience; the conversation can go on without it.
        session.rollback()
        logger.exception("Could not save draft call_id=%s", call_id)

    result = {"status": "invalid" if invalid else "valid", "accepted": accepted}
    if "last_name" in accepted:
        # Given as letters so the agent reads back what is stored, not what it thinks it heard.
        result["last_name_letters"] = ", ".join(accepted["last_name"].upper())
    if invalid:
        result["invalid_fields"] = invalid
        result["instruction"] = "Ask the caller again for the invalid fields only."
    return result


def lookup_patient(session: Session, call_id: str, args: dict) -> dict:
    try:
        phone = TypeAdapter(Phone).validate_python(args.get("phone_number"))
    except ValidationError as error:
        message = error.errors()[0]["msg"].removeprefix("Value error, ")
        return {
            "status": "invalid",
            "invalid_fields": {"phone_number": message},
            "instruction": "Ask the caller again for their phone number.",
        }
    matches = service.list_patients(session, phone_number=phone)
    if not matches:
        return {"status": "not_found", "phone_number": phone}
    # Names only: the caller has not proved who they are yet.
    return {
        "status": "found",
        "phone_number": phone,
        "matches": [
            {
                "patient_id": str(patient.patient_id),
                "first_name": patient.first_name,
                "last_name": patient.last_name,
            }
            for patient in matches
        ],
    }


def create_patient(session: Session, call_id: str, args: dict) -> dict:
    fields = _provided(args)
    if fields.pop("caller_confirmed", None) is not True:
        return {
            "status": "not_confirmed",
            "instruction": "Read all details back and get a clear yes before saving.",
        }
    try:
        data = PatientCreate(**fields)
    except ValidationError as error:
        return _invalid(error)
    patient = service.create_patient(session, data, call_id=call_id)
    _log_saved("created", call_id, patient)
    return {"status": "saved", "first_name": patient.first_name}


def update_patient(session: Session, call_id: str, args: dict) -> dict:
    fields = _provided(args)
    confirmed = fields.pop("caller_confirmed", None)
    given_birth_date = fields.pop("verify_date_of_birth", None)
    try:
        patient = service.get_patient(session, uuid.UUID(str(fields.pop("patient_id", ""))))
    except ValueError:
        patient = None
    if patient is None:
        return {
            "status": "not_found",
            "instruction": "Call lookup_patient again to get the right patient_id.",
        }
    try:
        birth_date = TypeAdapter(DateOfBirth).validate_python(given_birth_date)
    except ValidationError:
        birth_date = None
    if birth_date != patient.date_of_birth:
        return {
            "status": "verification_failed",
            "instruction": (
                "The date of birth does not match our record. Do not reveal the one on file. "
                "Allow one more try, then refer the caller to the office."
            ),
        }
    if confirmed is not True:
        return {
            "status": "not_confirmed",
            "instruction": "Read the changes back and get a clear yes before saving.",
        }
    try:
        data = PatientUpdate(**fields)
    except ValidationError as error:
        return _invalid(error)
    if not data.model_fields_set:
        return {"status": "no_changes", "instruction": "Ask the caller what they want to change."}
    service.update_patient(session, patient, data, call_id=call_id)
    _log_saved("updated", call_id, patient)
    return {
        "status": "saved",
        "first_name": patient.first_name,
        "updated_fields": sorted(data.model_fields_set),
    }


def start_over(session: Session, call_id: str, args: dict) -> dict:
    service.clear_draft(session, call_id)
    return {"status": "cleared", "instruction": "Begin again by asking for the name."}


HANDLERS = {
    "validate_fields": validate_fields,
    "lookup_patient": lookup_patient,
    "create_patient": create_patient,
    "update_patient": update_patient,
    "start_over": start_over,
}


def run_tool(session: Session, call_id: str, name: str, args: dict) -> dict:
    handler = HANDLERS.get(name)
    if handler is None:
        logger.error("Unknown tool %s call_id=%s", name, call_id)
        return {"status": "error", "instruction": "That tool does not exist. Carry on without it."}
    try:
        result = handler(session, call_id, args)
    except Exception:
        session.rollback()
        logger.exception("Tool %s failed call_id=%s", name, call_id)
        result = SAVE_FAILED
    logger.info("tool=%s call_id=%s status=%s", name, call_id, result["status"])
    return result


def _log_saved(action: str, call_id: str, patient) -> None:
    payload = PatientOut.model_validate(patient).model_dump(mode="json")
    logger.info("patient_%s call_id=%s payload=%s", action, call_id, json.dumps(payload))
