import os
from pathlib import Path
from tempfile import TemporaryDirectory

test_workspace = TemporaryDirectory(prefix="interview-backend-tests-")
test_root = Path(test_workspace.name)
os.environ["DATABASE_URL"] = f"sqlite:///{test_root / 'test.db'}"
os.environ["STORAGE_LOCAL_ROOT"] = str(test_root / "uploads")
os.environ["STORAGE_ENDPOINT"] = ""
os.environ["JWT_SECRET"] = "test-secret-with-enough-length"
os.environ["APP_ENV"] = "development"
os.environ["LLM_PROVIDER"] = "mock"
os.environ["GROQ_TRANSCRIPTION_ENABLED"] = "false"
os.environ["AUTH_EMAIL_PROVIDER"] = "disabled"
os.environ["AUTH_REQUIRE_VERIFIED_EMAIL"] = "false"
os.environ["AUTH_REQUIRE_EXISTING_EMAIL_VERIFICATION"] = "false"
os.environ["AUTH_REQUIRE_ADMIN_MFA"] = "false"
os.environ["AUTH_COOKIE_SECURE"] = "false"
os.environ["AUTH_COOKIE_SAMESITE"] = "lax"
os.environ["ELEVENLABS_API_KEY"] = ""

import pytest
from fastapi.testclient import TestClient

from app.db.database import Base, engine
from app.main import app


@pytest.fixture(autouse=True)
def reset_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client
