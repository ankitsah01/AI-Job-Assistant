import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Ensure backend package is importable when pytest runs from project root
BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings  # noqa: E402
from app.database.seed import seed_initial_data  # noqa: E402
from app.database.session import Base, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.auth_service import hash_password  # noqa: E402


TEST_PASSWORD = "test-only-password-123"


@pytest.fixture(autouse=True)
def configure_test_settings(monkeypatch):
    monkeypatch.setattr(settings, "owner_email", "ankitraj727706@gmail.com")
    monkeypatch.setattr(settings, "owner_password_hash", hash_password(TEST_PASSWORD))
    monkeypatch.setattr(settings, "jwt_secret_key", "test-only-jwt-secret-key-0123456789abcdef")
    monkeypatch.setattr(settings, "token_encryption_key", Fernet.generate_key().decode("utf-8"))
    monkeypatch.setattr(settings, "gmail_send_enabled", True)
    monkeypatch.setattr(settings, "enable_background_scheduler", False)
    monkeypatch.setattr(settings, "google_client_id", "")
    monkeypatch.setattr(settings, "google_client_secret", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")


@pytest.fixture()
def db_session(tmp_path):
    db_file = tmp_path / "test_agent.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestingSessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    seed_initial_data(session)
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db_session):
    app = create_app()

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
