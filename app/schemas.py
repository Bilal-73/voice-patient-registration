"""Input validation and output shapes, shared by the REST API and the voice agent.

Error messages are written to be spoken: the agent uses them to re-prompt for a field.
"""

import re
import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_serializer,
    model_validator,
)

STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL",
    "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI",
    "minnesota": "MN", "mississippi": "MS", "missouri": "MO", "montana": "MT",
    "nebraska": "NE", "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ",
    "new mexico": "NM", "new york": "NY", "north carolina": "NC", "north dakota": "ND",
    "ohio": "OH", "oklahoma": "OK", "oregon": "OR", "pennsylvania": "PA",
    "rhode island": "RI", "south carolina": "SC", "south dakota": "SD", "tennessee": "TN",
    "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
}
STATE_CODES = set(STATES.values())
OLDEST_AGE_YEARS = 130


def _text(value: object) -> str:
    """Require a string, drop control characters and collapse whitespace."""
    if not isinstance(value, str):
        raise ValueError("must be text")
    cleaned = "".join(ch if ch.isprintable() else " " for ch in value)
    return " ".join(cleaned.split())


def _blank_to_none(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


def parse_name(value: object) -> str:
    name = _text(value).replace("\u2019", "'")
    if not 1 <= len(name) <= 50:
        raise ValueError("must be between 1 and 50 characters")
    # Single inner spaces are allowed so "De La Cruz" works.
    if not re.fullmatch(r"[^\W\d_]+(?:[ '-][^\W\d_]+)*", name):
        raise ValueError("can only contain letters, hyphens and apostrophes")
    return name


def parse_date_of_birth(value: object) -> date:
    if isinstance(value, datetime):
        value = value.date()
    if not isinstance(value, date):
        text = _text(value)
        for pattern in ("%m/%d/%Y", "%Y-%m-%d"):
            try:
                value = datetime.strptime(text, pattern).date()
                break
            except ValueError:
                continue
        else:
            raise ValueError("must be a real calendar date in MM/DD/YYYY format")
    today = date.today()
    if value > today:
        raise ValueError("cannot be in the future")
    if value.year < today.year - OLDEST_AGE_YEARS:
        raise ValueError("is too far in the past; please check the year")
    return value


def parse_phone(value: object) -> str:
    text = _text(value)
    if re.search(r"[^\d\s().+-]", text):
        raise ValueError("must be a 10-digit U.S. phone number")
    digits = re.sub(r"\D", "", text)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        raise ValueError(f"must be a 10-digit U.S. phone number, but {len(digits)} digits were given")
    if not re.fullmatch(r"[2-9]\d{2}[2-9]\d{6}", digits):
        raise ValueError("is not a valid U.S. phone number; please check the area code and prefix")
    return digits


def parse_sex(value: object) -> str:
    options = {
        "male": "Male", "female": "Female", "other": "Other",
        "decline to answer": "Decline to Answer",
    }
    match = options.get(_text(value).lower())
    if not match:
        raise ValueError("must be Male, Female, Other, or Decline to Answer")
    return match


def parse_state(value: object) -> str:
    text = _text(value)
    code = STATES.get(text.lower(), text.upper())
    if code not in STATE_CODES:
        raise ValueError("must be a valid U.S. state")
    return code


def parse_zip(value: object) -> str:
    text = _text(value)
    if re.fullmatch(r"[0-9]{9}", text):
        text = f"{text[:5]}-{text[5:]}"
    if not re.fullmatch(r"[0-9]{5}(-[0-9]{4})?", text):
        raise ValueError("must be a 5-digit ZIP code or ZIP+4")
    return text


def parse_email(value: object) -> str:
    text = _text(value).lower()
    pattern = r"[a-z0-9_%+-]+(\.[a-z0-9_%+-]+)*@([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}"
    if len(text) > 254 or not re.fullmatch(pattern, text):
        raise ValueError("must be a valid email address")
    return text


def parse_member_id(value: object) -> str:
    text = re.sub(r"[\s-]", "", _text(value)).upper()
    if not re.fullmatch(r"[A-Z0-9]{1,50}", text):
        raise ValueError("can only contain letters and numbers")
    return text


def _bounded(limit: int):
    def parse(value: object) -> str:
        text = _text(value)
        if not 1 <= len(text) <= limit:
            raise ValueError(f"must be between 1 and {limit} characters")
        return text

    return parse


def _optional(parser):
    """Blank or null means 'not provided'; anything else must pass the parser."""

    def parse(value: object):
        value = _blank_to_none(value)
        return None if value is None else parser(value)

    return BeforeValidator(parse)


Name = Annotated[str, BeforeValidator(parse_name)]
DateOfBirth = Annotated[date, BeforeValidator(parse_date_of_birth)]
Sex = Annotated[
    Literal["Male", "Female", "Other", "Decline to Answer"], BeforeValidator(parse_sex)
]
Phone = Annotated[str, BeforeValidator(parse_phone)]
Street = Annotated[str, BeforeValidator(_bounded(200))]
City = Annotated[str, BeforeValidator(_bounded(100))]
State = Annotated[str, BeforeValidator(parse_state)]
Zip = Annotated[str, BeforeValidator(parse_zip)]


class OptionalPatientFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Annotated[str | None, _optional(parse_email)] = None
    address_line_2: Annotated[str | None, _optional(_bounded(100))] = None
    insurance_provider: Annotated[str | None, _optional(_bounded(100))] = None
    insurance_member_id: Annotated[str | None, _optional(parse_member_id)] = None
    preferred_language: Annotated[str | None, _optional(_bounded(50))] = None
    emergency_contact_name: Annotated[str | None, _optional(_bounded(100))] = None
    emergency_contact_phone: Annotated[str | None, _optional(parse_phone)] = None


class PatientCreate(OptionalPatientFields):
    first_name: Name
    last_name: Name
    date_of_birth: DateOfBirth = Field(description="MM/DD/YYYY", examples=["04/12/1988"])
    sex: Sex
    phone_number: Phone
    address_line_1: Street
    city: City
    state: State
    zip_code: Zip


class PatientUpdate(OptionalPatientFields):
    """Partial update: only the fields that are sent are changed."""

    # Typed as non-null: a required field can be left out, but not cleared.
    first_name: Name = None
    last_name: Name = None
    date_of_birth: DateOfBirth = None
    sex: Sex = None
    phone_number: Phone = None
    address_line_1: Street = None
    city: City = None
    state: State = None
    zip_code: Zip = None

    @model_validator(mode="after")
    def _language_falls_back_to_default(self):
        if "preferred_language" in self.model_fields_set and self.preferred_language is None:
            self.preferred_language = "English"
        return self


class PatientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    patient_id: uuid.UUID
    first_name: str
    last_name: str
    date_of_birth: date
    sex: str
    phone_number: str
    email: str | None
    address_line_1: str
    address_line_2: str | None
    city: str
    state: str
    zip_code: str
    insurance_provider: str | None
    insurance_member_id: str | None
    preferred_language: str
    emergency_contact_name: str | None
    emergency_contact_phone: str | None
    created_at: datetime
    updated_at: datetime

    @field_serializer("date_of_birth")
    def _format_date_of_birth(self, value: date) -> str:
        return value.strftime("%m/%d/%Y")


class CallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    call_id: str
    patient_id: uuid.UUID | None
    caller_number: str | None
    draft: dict
    ended_reason: str | None
    transcript: str | None
    summary: str | None
    created_at: datetime
    ended_at: datetime | None


def field_errors(errors: list[dict]) -> dict[str, str]:
    """Turn Pydantic errors into {"field": "readable message"}."""
    result = {}
    for error in errors:
        location = [str(part) for part in error["loc"] if part not in ("body", "query", "path")]
        name = ".".join(location) or "body"
        if error["type"] == "missing":
            message = "is required"
        elif error["type"] == "extra_forbidden":
            message = "is not a recognized field"
        else:
            message = error["msg"].removeprefix("Value error, ")
        result[name] = message
    return result
