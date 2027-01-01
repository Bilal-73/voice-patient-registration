import os
import tempfile

# Must be set before the app is imported.
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["VAPI_WEBHOOK_SECRET"] = "test-secret"
os.environ["SEED_DEMO_DATA"] = "false"
os.environ["API_KEY"] = ""

import pytest
from fastapi.testclient import TestClient

from app.database import Base, engine
from app.main import app


@pytest.fixture
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def jane():
    return {
        "first_name": "Jane", "last_name": "Doe", "date_of_birth": "02/14/1990",
        "sex": "Female", "phone_number": "(732) 555-0199", "address_line_1": "1 Main St",
        "city": "Somerset", "state": "nj", "zip_code": "08873",
    }
