import json

from sqlalchemy.exc import OperationalError

from app.voice.assistant import build_assistant
from app.voice.tools import HANDLERS

HEADERS = {"X-Vapi-Secret": "test-secret"}


def tool(client, name, args, call_id="call-1", as_string=False):
    arguments = json.dumps(args) if as_string else args
    message = {
        "type": "tool-calls",
        "call": {"id": call_id},
        "toolCallList": [
            {"id": "t1", "type": "function", "function": {"name": name, "arguments": arguments}}
        ],
    }
    response = client.post("/vapi/webhook", json={"message": message}, headers=HEADERS)
    assert response.status_code == 200
    (result,) = response.json()["results"]
    assert result["toolCallId"] == "t1"
    assert "\n" not in result["result"]
    return json.loads(result["result"])


def end_call(client, call_id="call-1", reason="customer-ended-call"):
    message = {
        "type": "end-of-call-report",
        "call": {"id": call_id},
        "customer": {"number": "+17325550199"},
        "endedReason": reason,
        "artifact": {"transcript": "AI: Hi\nUser: Jane Doe"},
        "analysis": {"summary": "Jane registered."},
    }
    assert client.post(
        "/vapi/webhook", json={"message": message}, headers=HEADERS
    ).status_code == 200


def patients(client):
    return client.get("/patients").json()["data"]


def test_webhook_requires_secret(client, monkeypatch):
    body = {"message": {"type": "tool-calls"}}
    assert client.post("/vapi/webhook", json=body).status_code == 401
    assert client.post(
        "/vapi/webhook", json=body, headers={"X-Vapi-Secret": "no"}
    ).status_code == 401
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "")
    assert client.post("/vapi/webhook", json=body, headers=HEADERS).status_code == 503


def test_full_registration_then_second_call(client, jane):
    assert tool(client, "validate_fields", {"first_name": "Jane"})["status"] == "valid"
    assert tool(client, "lookup_patient", {"phone_number": "7325550199"})["status"] == "not_found"
    saved = tool(client, "create_patient", {**jane, "email": "", "caller_confirmed": True})
    assert saved == {"status": "saved", "first_name": "Jane"}
    end_call(client)

    found = tool(client, "lookup_patient", {"phone_number": "7325550199"}, call_id="call-2")
    assert found["matches"][0]["first_name"] == "Jane"
    assert set(found["matches"][0]) == {"patient_id", "first_name", "last_name"}

    (call,) = client.get(f"/calls?patient_id={patients(client)[0]['patient_id']}").json()["data"]
    assert call["transcript"].startswith("AI: Hi")
    assert call["summary"] == "Jane registered."


def test_invalid_values_reprompt_only_those_fields(client):
    result = tool(
        client, "validate_fields",
        {"first_name": "Jane", "date_of_birth": "01/01/2999", "phone_number": "123"},
    )
    assert set(result["invalid_fields"]) == {"date_of_birth", "phone_number"}
    assert result["accepted"] == {"first_name": "Jane"}
    assert "3 digits" in result["invalid_fields"]["phone_number"]


def test_last_name_is_returned_as_letters_for_the_read_back(client):
    result = tool(client, "validate_fields", {"last_name": "Davis"})
    assert result["last_name_letters"] == "D, A, V, I, S"


def test_nothing_is_saved_without_confirmation(client, jane):
    assert tool(client, "create_patient", jane)["status"] == "not_confirmed"
    assert tool(
        client, "create_patient", {**jane, "caller_confirmed": False}
    )["status"] == "not_confirmed"
    assert patients(client) == []


def test_repeated_create_in_one_call_is_harmless(client, jane):
    args = {**jane, "caller_confirmed": True}
    tool(client, "create_patient", args)
    tool(client, "create_patient", args, as_string=True)
    assert len(patients(client)) == 1
    tool(client, "create_patient", {**args, "first_name": "Tom"})  # family member, same call
    assert len(patients(client)) == 2


def test_update_requires_matching_birth_date(client, jane):
    tool(client, "create_patient", {**jane, "caller_confirmed": True})
    patient_id = patients(client)[0]["patient_id"]
    change = {"patient_id": patient_id, "city": "Edison", "caller_confirmed": True}

    wrong = tool(client, "update_patient", {**change, "verify_date_of_birth": "01/01/1991"})
    assert wrong["status"] == "verification_failed"
    assert "1990" not in json.dumps(wrong)
    assert tool(client, "update_patient", change)["status"] == "verification_failed"
    assert patients(client)[0]["city"] == "Somerset"

    right = tool(client, "update_patient", {**change, "verify_date_of_birth": "02/14/1990"})
    assert right["status"] == "saved"
    assert patients(client)[0]["city"] == "Edison"


def test_database_failure_gives_the_agent_something_to_say(client, jane, monkeypatch):
    def broken(*args, **kwargs):
        raise OperationalError("INSERT", {}, Exception("disk full"))

    monkeypatch.setattr("app.service.create_patient", broken)
    result = tool(client, "create_patient", {**jane, "caller_confirmed": True})
    assert result["status"] == "error"
    assert "not saved" in result["instruction"]


def test_dropped_call_keeps_what_was_collected(client):
    tool(client, "validate_fields", {"first_name": "Jane", "last_name": "Doe"})
    end_call(client)
    end_call(client)  # duplicate delivery
    (call,) = client.get("/calls").json()["data"]
    assert call["patient_id"] is None
    assert call["draft"] == {"first_name": "Jane", "last_name": "Doe"}
    assert patients(client) == []


def test_start_over_clears_the_draft(client):
    tool(client, "validate_fields", {"first_name": "Jane"})
    assert tool(client, "start_over", {})["status"] == "cleared"
    assert client.get("/calls").json()["data"][0]["draft"] == {}


def test_requests_without_a_call_id_are_kept_apart(client):
    for _ in range(2):
        body = {"message": {"type": "tool-calls", "toolCallList": [
            {"id": "t1", "function": {"name": "validate_fields", "arguments": {"city": "Edison"}}}
        ]}}
        assert client.post("/vapi/webhook", json=body, headers=HEADERS).status_code == 200
    assert len(client.get("/calls").json()["data"]) == 2


def test_unknown_tool_does_not_crash(client):
    assert tool(client, "nope", {})["status"] == "error"


def test_assistant_tools_match_handlers():
    assistant = build_assistant("https://example.test/", "s", "gpt-5.6-luna")
    functions = [t for t in assistant["model"]["tools"] if t["type"] == "function"]
    assert {t["function"]["name"] for t in functions} == set(HANDLERS)
    for function in functions:
        types = [message["type"] for message in function["messages"]]
        assert types == ["request-start", "request-failed"]
    assert assistant["server"]["url"] == "https://example.test/vapi/webhook"
