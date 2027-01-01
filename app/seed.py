"""Two fictional patients, added only when the database is empty."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import service
from app.models import Patient
from app.schemas import PatientCreate

DEMO_PATIENTS = [
    {
        "first_name": "Maria", "last_name": "Delgado", "date_of_birth": "04/12/1988",
        "sex": "Female", "phone_number": "2125550143", "address_line_1": "48 Linden Street",
        "address_line_2": "Apt 3B", "city": "New York", "state": "NY", "zip_code": "10003",
        "insurance_provider": "Example Health", "insurance_member_id": "EXH1049382",
        "preferred_language": "Spanish",
    },
    {
        "first_name": "James", "last_name": "O'Connor", "date_of_birth": "11/03/1965",
        "sex": "Male", "phone_number": "7325550187", "address_line_1": "210 Maple Avenue",
        "city": "Somerset", "state": "NJ", "zip_code": "08873",
        "emergency_contact_name": "Ellen O'Connor", "emergency_contact_phone": "7325550188",
    },
]


def seed_if_empty(session: Session) -> None:
    if session.scalar(select(func.count()).select_from(Patient)) == 0:
        for record in DEMO_PATIENTS:
            service.create_patient(session, PatientCreate(**record))
