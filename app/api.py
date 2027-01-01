"""REST endpoints. HTTP concerns only; the work happens in app.service."""

import hmac
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app import config, service
from app.database import get_session
from app.models import Patient
from app.responses import ApiError, ok
from app.schemas import (
    CallOut,
    PatientCreate,
    PatientOut,
    PatientUpdate,
    parse_date_of_birth,
    parse_phone,
)


def require_api_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
    """Enforced only when API_KEY is set, so reviewers can use the demo without one."""
    expected = config.api_key()
    if expected and not hmac.compare_digest((x_api_key or "").encode(), expected.encode()):
        raise ApiError(401, "unauthorized", "Send a valid X-API-Key header.")


router = APIRouter(dependencies=[Depends(require_api_key)])
Db = Annotated[Session, Depends(get_session)]


def _parse_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ApiError(400, "bad_request", "patient_id must be a UUID.") from None


def _parse_filter(name: str, value: str | None, parser):
    if not value:
        return None
    try:
        return parser(value)
    except ValueError as error:
        raise ApiError(400, "bad_request", f"{name} {error}", {name: str(error)}) from None


def _find(session: Session, patient_id: str) -> Patient:
    patient = service.get_patient(session, _parse_id(patient_id))
    if patient is None:
        raise ApiError(404, "not_found", "Patient not found.")
    return patient


@router.get("/patients")
def list_patients(
    session: Db,
    last_name: str | None = None,
    date_of_birth: str | None = None,
    phone_number: str | None = None,
):
    patients = service.list_patients(
        session,
        last_name=last_name,
        date_of_birth=_parse_filter("date_of_birth", date_of_birth, parse_date_of_birth),
        phone_number=_parse_filter("phone_number", phone_number, parse_phone),
    )
    return ok([PatientOut.model_validate(patient) for patient in patients])


@router.get("/patients/{patient_id}")
def get_patient(patient_id: str, session: Db):
    return ok(PatientOut.model_validate(_find(session, patient_id)))


@router.post("/patients", status_code=201)
def create_patient(data: PatientCreate, session: Db):
    return ok(PatientOut.model_validate(service.create_patient(session, data)))


@router.put("/patients/{patient_id}")
def update_patient(patient_id: str, data: PatientUpdate, session: Db):
    patient = _find(session, patient_id)
    if not data.model_fields_set:
        raise ApiError(400, "bad_request", "Send at least one field to update.")
    return ok(PatientOut.model_validate(service.update_patient(session, patient, data)))


@router.delete("/patients/{patient_id}")
def delete_patient(patient_id: str, session: Db):
    patient = _find(session, patient_id)
    service.soft_delete_patient(session, patient)
    return ok({"patient_id": patient.patient_id, "deleted_at": patient.deleted_at})


@router.get("/calls")
def list_calls(session: Db, patient_id: str | None = None):
    calls = service.list_calls(session, _parse_id(patient_id) if patient_id else None)
    return ok([CallOut.model_validate(call) for call in calls])
