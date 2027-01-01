# Voice Patient Registration

Call a US phone number, talk to an AI intake assistant, and the patient record is saved to a
database and available through a REST API.

| | |
|---|---|
| Phone number | +1 (732) 712-2465 |
| API base URL | https://voice-patient-registration-six.vercel.app |
| Dashboard | https://voice-patient-registration-six.vercel.app/dashboard |
| Interactive API docs | https://voice-patient-registration-six.vercel.app/docs |

Please use fictional details only. This demo is not HIPAA compliant.

## Architecture

```
Caller <-> Vapi (phone number, speech-to-text, LLM, text-to-speech)
              |  POST /vapi/webhook  (tool calls, end-of-call report)
              v
        app/voice/webhook.py   translates Vapi messages
        app/voice/tools.py     what the agent can do
              |
              v
REST -> app/api.py -> app/service.py -> app/models.py -> SQLite or PostgreSQL
                      (shared logic)    (constraints)
```

The voice agent and the REST API use the same validation (`app/schemas.py`) and the same service
layer (`app/service.py`), so a record saved by phone follows the same rules as one sent by HTTP.

| Path | Purpose |
|---|---|
| `app/voice/prompt.py` | System prompt, with the reasoning for each section |
| `app/voice/assistant.py` | Model, voice, transcriber and tool schemas |
| `scripts/setup_vapi.py` | Creates or updates the assistant and phone number from code |
| `app/static/dashboard.html` | Patient list and call transcripts |

### A call, step by step

1. The agent collects details in any order and checks them with `validate_fields`. Invalid values
   come back with a reason, and the agent asks again for only those fields.
2. `lookup_patient` checks the phone number. If there is a match, the agent offers an update.
3. The agent reads everything back. `create_patient` refuses to save unless the caller said yes.
4. The agent reports success or failure, then hangs up.
5. Vapi sends the transcript, which is stored with the patient.

## Tech stack

- **Vapi**: handles telephony, speech and interruptions, leaving the time for the prompt,
  tools and backend.
- **GPT-5.6 Luna through Vapi**: low latency and good tool calling. Change it with
  `VAPI_LLM_MODEL`. GPT-4.1 was avoided because OpenAI retires it on January 14, 2027.
- **Deepgram Flux (multilingual) and a Vapi multilingual voice**: Flux detects when a caller has
  really finished, so the agent waits while they read out digits. Both allow switching to Spanish.
- **FastAPI and Pydantic**: typed validation with errors per field, plus generated API docs.
- **PostgreSQL in production, SQLite locally**: serverless functions have no persistent disk, so
  live records go to Neon Postgres. SQLAlchemy lets local development use SQLite.
- **Vercel**: free HTTPS hosting that deploys from Git.

## Run locally

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env             # Windows: copy .env.example .env
python -m pytest
uvicorn app.main:app --reload
```

Open http://localhost:8000/dashboard.

## Deploy (Vercel and Neon, free)

1. Import this repository in Vercel. It finds the FastAPI app in `app/main.py`.
2. In the project's **Storage** tab, create a **Neon** Postgres database and connect it. This sets
   `DATABASE_URL`.
3. Under **Settings > Environment Variables**, add `VAPI_WEBHOOK_SECRET` (a long random string).
4. Redeploy, then open `/health`. `persistent_storage` and `voice_webhook_configured` should both
   be `true`.
5. In your local `.env`, set `VAPI_API_KEY` (Vapi private key), `PUBLIC_BASE_URL` and the same
   `VAPI_WEBHOOK_SECRET`, then run:

```bash
python -m scripts.setup_vapi
```

It checks the server, creates the assistant and prints the phone number. Run it again after
changing the prompt.

`render.yaml`, `railway.json` and the `Dockerfile` support Render, Railway and other hosts.

## Environment variables

| Variable | Where | Required | Purpose |
|---|---|---|---|
| `VAPI_WEBHOOK_SECRET` | server and local | yes | Authenticates Vapi's requests. Without it the webhook rejects everything. |
| `VAPI_API_KEY` | local only | for setup | Creates the assistant and number |
| `PUBLIC_BASE_URL` | local only | for setup | Deployed URL |
| `VAPI_AREA_CODE` | local only | no | Preferred US area code |
| `VAPI_LLM_MODEL` | local only | no | Defaults to `gpt-5.6-luna` |
| `DATABASE_URL` | server | no | Defaults to SQLite |
| `API_KEY` | server | no | If set, `/patients` and `/calls` require `X-API-Key` |
| `SEED_DEMO_DATA` | server | no | Adds two fictional patients to an empty database (default `true`) |

## API

| Method | Path | Notes |
|---|---|---|
| GET | `/patients` | Filters: `last_name`, `date_of_birth`, `phone_number` |
| GET | `/patients/{id}` | |
| POST | `/patients` | Returns 201 |
| PUT | `/patients/{id}` | Partial update |
| DELETE | `/patients/{id}` | Soft delete (sets `deleted_at`) |
| GET | `/calls` | Transcripts. Filter: `patient_id` |
| GET | `/health` | Database and configuration check |

Every response is `{ "data": ..., "error": ... }`. Status codes: 400 for malformed requests, 404
for missing records, 422 for invalid fields (named in `error.fields`), 500 for unexpected errors.

```bash
curl -X POST "$BASE_URL/patients" -H "Content-Type: application/json" -d '{
  "first_name": "Jane", "last_name": "Doe", "date_of_birth": "02/14/1990", "sex": "Female",
  "phone_number": "7325550199", "address_line_1": "1 Main St", "city": "Somerset",
  "state": "NJ", "zip_code": "08873"}'
```

## When things go wrong

| Situation | What happens |
|---|---|
| Invalid date of birth or phone number | The server explains why, and the agent asks for that field only |
| Call drops before saving | No patient is created. Validated details and the transcript stay on the call, shown as "Not completed" |
| Database write fails | The agent says the details are not saved and offers to retry |
| Server unreachable | Vapi speaks a fallback apology |
| Caller wants to start over | `start_over` clears what was collected |
| Save is sent twice | The second request returns the first record |
| Shared family phone | Several patients can have the same number |

## Logging

Saved payloads and end-of-call transcripts go to stdout. That suits fictional test data and
would have to be removed or redacted for real patients.

## Trade-offs and limitations

- The API and dashboard are open unless `API_KEY` is set, so reviewers can test them easily.
- Names may contain single spaces ("De La Cruz"), slightly looser than the written rule.
- A date of birth is a weak identity check for phone updates. Real use needs a stronger one.
- After an idle period, the function and database need a moment to start. Vapi's `status-update`
  at the start of a call wakes the server before the first tool call. If a tool call still times
  out, the agent speaks a fallback line.
- Tables are created at startup. There are no migrations yet.
- Free Vapi numbers are intended for callers in the US.

## Next steps

- Appointment scheduling after registration
- Resume an incomplete registration when the caller phones back
- Pagination for `/patients`, rate limiting and Alembic migrations
- Automated conversation tests against the live assistant
