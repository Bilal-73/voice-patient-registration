"""Business logic. The REST API and the voice agent both go through this module."""

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import utc_now
from app.models import Call, Patient
from app.schemas import PatientCreate, PatientUpdate


# --- Patients ---------------------------------------------------------------

def list_patients(
    session: Session,
    last_name: str | None = None,
    date_of_birth: date | None = None,
    phone_number: str | None = None,
) -> list[Patient]:
    query = select(Patient).where(Patient.deleted_at.is_(None))
    if last_name:
        query = query.where(func.lower(Patient.last_name) == last_name.strip().lower())
    if date_of_birth:
        query = query.where(Patient.date_of_birth == date_of_birth)
    if phone_number:
        query = query.where(Patient.phone_number == phone_number)
    return list(session.scalars(query.order_by(Patient.created_at.desc())))


def get_patient(session: Session, patient_id: uuid.UUID) -> Patient | None:
    patient = session.get(Patient, patient_id)
    return patient if patient and patient.deleted_at is None else None


def create_patient(session: Session, data: PatientCreate, call_id: str | None = None) -> Patient:
    if call_id:
        # A retried tool call must not register the same person twice.
        existing = session.scalar(
            select(Patient).where(
                Patient.source_call_id == call_id,
                Patient.first_name == data.first_name,
                Patient.last_name == data.last_name,
                Patient.date_of_birth == data.date_of_birth,
                Patient.deleted_at.is_(None),
            )
        )
        if existing:
            return existing

    values = data.model_dump()
    values["preferred_language"] = values["preferred_language"] or "English"
    patient = Patient(**values, source_call_id=call_id)
    session.add(patient)
    session.flush()
    if call_id:
        _link_call(session, call_id, patient)
    session.commit()
    return patient


def update_patient(
    session: Session, patient: Patient, data: PatientUpdate, call_id: str | None = None
) -> Patient:
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(patient, field, value)
    if call_id:
        _link_call(session, call_id, patient)
    session.commit()
    return patient


def soft_delete_patient(session: Session, patient: Patient) -> None:
    patient.deleted_at = utc_now()
    session.commit()


# --- Calls ------------------------------------------------------------------

def list_calls(session: Session, patient_id: uuid.UUID | None = None) -> list[Call]:
    query = select(Call).order_by(Call.created_at.desc())
    if patient_id:
        query = query.where(Call.patient_id == patient_id)
    return list(session.scalars(query))


def get_or_create_call(session: Session, call_id: str, caller_number: str | None = None) -> Call:
    call = session.get(Call, call_id)
    if call is None:
        try:
            with session.begin_nested():
                call = Call(call_id=call_id, caller_number=caller_number, draft={})
                session.add(call)
        except IntegrityError:  # another webhook for this call got there first
            call = session.get(Call, call_id)
    return call


def save_draft(session: Session, call_id: str, fields: dict) -> None:
    call = get_or_create_call(session, call_id)
    call.draft = {**call.draft, **fields}
    session.commit()


def clear_draft(session: Session, call_id: str) -> None:
    get_or_create_call(session, call_id).draft = {}
    session.commit()


def finish_call(
    session: Session,
    call_id: str,
    caller_number: str | None,
    ended_reason: str | None,
    transcript: str | None,
    summary: str | None,
) -> Call:
    """Safe to run twice: the webhook may be delivered more than once."""
    call = get_or_create_call(session, call_id, caller_number)
    call.caller_number = caller_number or call.caller_number
    call.ended_reason = ended_reason
    call.transcript = transcript
    call.summary = summary
    call.ended_at = call.ended_at or utc_now()
    session.commit()
    return call


def _link_call(session: Session, call_id: str, patient: Patient) -> None:
    get_or_create_call(session, call_id).patient_id = patient.patient_id
