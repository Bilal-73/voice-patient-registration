"""The Vapi assistant definition: model, voice, transcriber and tool schemas."""

from app.voice.prompt import FIRST_MESSAGE, SYSTEM_PROMPT

ASSISTANT_NAME = "Patient Registration"


def _string(description: str, **extra) -> dict:
    return {"type": "string", "description": description, **extra}


PATIENT_FIELDS = {
    "first_name": _string("First name"),
    "last_name": _string("Last name, exactly as the caller spelled it"),
    "date_of_birth": _string("MM/DD/YYYY"),
    "sex": _string("Sex", enum=["Male", "Female", "Other", "Decline to Answer"]),
    "phone_number": _string("The digits the caller gave, even if there are too few"),
    "email": _string("Email address, e.g. jane@example.com"),
    "address_line_1": _string("Street number and name"),
    "address_line_2": _string("Apartment, suite or unit"),
    "city": _string("City"),
    "state": _string("Two-letter U.S. state abbreviation"),
    "zip_code": _string("5 digits, or ZIP+4 such as 08873-1234"),
    "insurance_provider": _string("Insurance company"),
    "insurance_member_id": _string("Member ID, letters and numbers"),
    "preferred_language": _string("Preferred language in English, e.g. Spanish"),
    "emergency_contact_name": _string("Emergency contact's full name"),
    "emergency_contact_phone": _string("Emergency contact's 10-digit phone number"),
}
REQUIRED_FIELDS = [
    "first_name", "last_name", "date_of_birth", "sex", "phone_number",
    "address_line_1", "city", "state", "zip_code",
]
CONFIRMED = {
    "type": "boolean",
    "description": "True only if the caller clearly said yes after hearing the details read back",
}


def _tool(name: str, description: str, properties: dict, required: list[str], server: dict,
          on_failure: str, on_start: str = "") -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
        "server": server,
        "messages": [
            # Empty means silent. Without it, Vapi says "Give me a moment" on every call.
            {"type": "request-start", "content": on_start},
            # Spoken by Vapi if our server cannot be reached at all.
            {"type": "request-failed", "content": on_failure},
        ],
    }


def build_assistant(base_url: str, secret: str, model: str) -> dict:
    server = {
        "url": f"{base_url.rstrip('/')}/vapi/webhook",
        "headers": {"X-Vapi-Secret": secret},
        "timeoutSeconds": 20,
    }
    check_failed = "Sorry, my system is a little slow right now. Let's keep going."
    save_failed = (
        "I'm sorry, I'm having trouble reaching our system, so your details aren't saved yet."
    )
    saving = "Great, let me save that."
    tools = [
        _tool("validate_fields", "Check newly collected details. Send only the new ones.",
              PATIENT_FIELDS, [], server, check_failed),
        _tool("lookup_patient", "Check whether a phone number already has a patient record.",
              {"phone_number": PATIENT_FIELDS["phone_number"]}, ["phone_number"], server,
              check_failed),
        _tool("create_patient", "Save a new patient after the caller confirmed the read-back.",
              {**PATIENT_FIELDS, "caller_confirmed": CONFIRMED},
              [*REQUIRED_FIELDS, "caller_confirmed"], server, save_failed, saving),
        _tool("update_patient", "Update an existing patient. Send only the changed fields.",
              {
                  "patient_id": _string("patient_id from lookup_patient"),
                  "verify_date_of_birth": _string(
                      "Date of birth the caller gave to verify identity, MM/DD/YYYY"),
                  **PATIENT_FIELDS,
                  "caller_confirmed": CONFIRMED,
              },
              ["patient_id", "verify_date_of_birth", "caller_confirmed"], server, save_failed,
              saving),
        _tool("start_over", "Discard everything collected when the caller wants to start over.",
              {}, [], server, check_failed),
        {"type": "endCall"},
    ]
    return {
        "name": ASSISTANT_NAME,
        "firstMessage": FIRST_MESSAGE,
        "model": {
            "provider": "openai",
            "model": model,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}],
            "tools": tools,
        },
        # Flux decides when the caller has finished from what they said, not just from silence.
        # The high threshold stops the agent cutting in while someone reads out digits or
        # spells a name. Limiting languages keeps accents from being heard as a third language.
        "transcriber": {
            "provider": "deepgram",
            "model": "flux-general-multi",
            "languages": ["en", "es"],
            "eotThreshold": 0.8,
            "eotTimeoutMs": 4000,
        },
        # Multilingual voice, so the agent can switch to Spanish mid-call.
        "voice": {"provider": "vapi", "voiceId": "Savannah", "version": 2, "language": "auto"},
        "server": server,
        # status-update arrives as the call starts, which wakes a sleeping free-tier server
        # before the first tool call needs it.
        "serverMessages": ["status-update", "tool-calls", "end-of-call-report"],
        "maxDurationSeconds": 900,
    }
