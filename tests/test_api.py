import uuid

import pytest


def create(client, data):
    response = client.post("/patients", json=data)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def test_create_and_fetch(client, jane):
    created = create(client, jane)
    assert created["phone_number"] == "7325550199"
    assert created["state"] == "NJ"
    assert created["date_of_birth"] == "02/14/1990"
    assert created["preferred_language"] == "English"
    assert created["created_at"].endswith("Z")
    response = client.get(f"/patients/{created['patient_id']}")
    assert response.status_code == 200
    assert response.json() == {"data": created, "error": None}


@pytest.mark.parametrize(
    "field,value",
    [
        ("first_name", ""), ("first_name", "J4ne"), ("last_name", "x" * 51),
        ("last_name", "<script>"), ("date_of_birth", "01/01/2999"),
        ("date_of_birth", "02/30/1990"), ("date_of_birth", "01/01/1800"),
        ("sex", "Unknown"), ("phone_number", "123"), ("phone_number", "0325550199"),
        ("phone_number", 7325550199), ("email", "nope@"), ("state", "ZZ"), ("city", " "),
        ("zip_code", "123"), ("emergency_contact_phone", "911"), ("insurance_member_id", "a_b!"),
        ("patient_id", "x"), ("first_name", None),
    ],
)
def test_invalid_field_is_named(client, jane, field, value):
    response = client.post("/patients", json={**jane, field: value})
    assert response.status_code == 422
    assert response.json()["data"] is None
    assert list(response.json()["error"]["fields"]) == [field]


@pytest.mark.parametrize("name", ["O'Connor", "Smith-Jones", "De La Cruz", "Muñoz"])
def test_real_names_are_accepted(client, jane, name):
    assert create(client, {**jane, "last_name": name})["last_name"] == name


def test_missing_required_field(client, jane):
    del jane["city"]
    response = client.post("/patients", json=jane)
    assert response.status_code == 422
    assert response.json()["error"]["fields"] == {"city": "is required"}


def test_malformed_json_is_400(client):
    response = client.post(
        "/patients", content="{oops", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 400
    assert response.json()["data"] is None


def test_filters(client, jane):
    create(client, jane)
    create(client, {**jane, "last_name": "Smith", "phone_number": "2125550100"})

    def names(**params):
        response = client.get("/patients", params=params)
        return sorted(p["last_name"] for p in response.json()["data"])

    assert names() == ["Doe", "Smith"]
    assert names(last_name="doe") == ["Doe"]
    assert names(phone_number="212-555-0100") == ["Smith"]
    assert names(date_of_birth="02/14/1990") == ["Doe", "Smith"]
    assert names(date_of_birth="1990-02-15") == []
    assert client.get("/patients?date_of_birth=soon").status_code == 400


def test_partial_update(client, jane):
    created = create(client, {**jane, "email": "jane@example.com"})
    url = f"/patients/{created['patient_id']}"
    updated = client.put(url, json={"city": "Edison"}).json()["data"]
    assert updated["city"] == "Edison"
    assert updated["email"] == "jane@example.com"
    assert updated["updated_at"] > created["updated_at"]
    assert client.put(url, json={"email": None}).json()["data"]["email"] is None
    assert client.put(url, json={"city": None}).status_code == 422
    assert client.put(url, json={"state": "ZZ"}).status_code == 422
    assert client.put(url, json={}).status_code == 400


def test_soft_delete(client, jane):
    from app.database import SessionLocal
    from app.models import Patient

    patient_id = create(client, jane)["patient_id"]
    url = f"/patients/{patient_id}"
    assert client.delete(url).status_code == 200
    assert client.get(url).status_code == 404
    assert client.put(url, json={"city": "Edison"}).status_code == 404
    assert client.delete(url).status_code == 404
    assert client.get("/patients").json()["data"] == []
    with SessionLocal() as session:
        assert session.get(Patient, uuid.UUID(patient_id)).deleted_at is not None


def test_unknown_and_bad_ids(client):
    assert client.get(f"/patients/{uuid.uuid4()}").status_code == 404
    assert client.get("/patients/not-a-uuid").status_code == 400
    assert client.get("/nowhere").json()["data"] is None


def test_unexpected_failure_is_a_clean_500(client, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr("app.service.list_patients", broken)
    response = client.get("/patients")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret detail" not in response.text


def test_optional_api_key(client, monkeypatch):
    monkeypatch.setenv("API_KEY", "k")
    assert client.get("/patients").status_code == 401
    assert client.get("/patients", headers={"X-API-Key": "k"}).status_code == 200


def test_health_and_dashboard(client):
    assert client.get("/health").json()["data"]["status"] == "ok"
    assert "Patient registrations" in client.get("/").text
