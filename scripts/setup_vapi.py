"""Create or update the Vapi assistant and attach a free US phone number.

Usage (from the project folder, with .env filled in):  python -m scripts.setup_vapi
Safe to run again: it updates the existing assistant and reuses its number.
"""

import os
import sys
import time

import httpx
from dotenv import load_dotenv

from app.voice.assistant import ASSISTANT_NAME, build_assistant

AREA_CODES = ["732", "908", "551", "848", "989", "447", "564", "656"]


def require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        sys.exit(f"{name} is missing. Add it to your .env file.")
    return value


def call(client: httpx.Client, method: str, path: str, **kwargs):
    response = client.request(method, path, **kwargs)
    if response.is_error:
        sys.exit(f"Vapi rejected {method} {path} ({response.status_code}): {response.text}")
    return response.json()


def check_server(base_url: str, secret: str) -> None:
    """Catch a wrong URL or mismatched secret now, not during a reviewer's call."""
    try:
        response = httpx.post(
            f"{base_url}/vapi/webhook",
            json={"message": {"type": "setup-check"}},
            headers={"X-Vapi-Secret": secret},
            timeout=30,
        )
    except httpx.HTTPError as error:
        sys.exit(f"Could not reach {base_url}: {error}")
    if response.status_code in (401, 503):
        sys.exit("VAPI_WEBHOOK_SECRET on the server is missing or differs from your .env file.")
    if response.status_code != 200:
        sys.exit(f"Unexpected reply from {base_url}/vapi/webhook: {response.status_code}")


def save_assistant(client: httpx.Client, config: dict) -> str:
    existing = next(
        (a for a in call(client, "GET", "/assistant") if a.get("name") == ASSISTANT_NAME), None
    )
    if existing:
        call(client, "PATCH", f"/assistant/{existing['id']}", json=config)
        return existing["id"]
    return call(client, "POST", "/assistant", json=config)["id"]


def get_number(client: httpx.Client, assistant_id: str) -> str | None:
    numbers = call(client, "GET", "/phone-number")
    number = next((n for n in numbers if n.get("assistantId") == assistant_id), None)
    if number is None:
        preferred = os.getenv("VAPI_AREA_CODE", "").strip()
        errors = []
        for area_code in ([preferred] if preferred else []) + AREA_CODES:
            response = client.post(
                "/phone-number",
                json={
                    "provider": "vapi",
                    "name": ASSISTANT_NAME,
                    "assistantId": assistant_id,
                    "numberDesiredAreaCode": area_code,
                },
            )
            if response.is_success:
                number = response.json()
                break
            errors.append(f"  {area_code}: {response.text}")
            if response.status_code in (401, 402, 403):
                break
        if number is None:
            print("Could not create a number automatically:", *errors, sep="\n")
            return None
    for _ in range(20):  # a new number can take a moment to activate
        if number.get("number"):
            return number["number"]
        time.sleep(3)
        number = call(client, "GET", f"/phone-number/{number['id']}")
    return None


def main() -> None:
    load_dotenv()
    api_key = require("VAPI_API_KEY")
    base_url = require("PUBLIC_BASE_URL").rstrip("/")
    secret = require("VAPI_WEBHOOK_SECRET")
    model = os.getenv("VAPI_LLM_MODEL", "").strip() or "gpt-5.6-luna"

    check_server(base_url, secret)
    print("Server reachable and secret matches.")

    headers = {"Authorization": f"Bearer {api_key}"}
    with httpx.Client(base_url="https://api.vapi.ai", headers=headers, timeout=30) as client:
        assistant_id = save_assistant(client, build_assistant(base_url, secret, model))
        print(f"Assistant ready: {assistant_id}")
        number = get_number(client, assistant_id)
    if number:
        print(f"Phone number: {number}")
    else:
        print(
            "No number yet. In dashboard.vapi.ai open Phone Numbers, create a Free Vapi Number "
            f'and choose the "{ASSISTANT_NAME}" assistant for inbound calls.'
        )


if __name__ == "__main__":
    main()
