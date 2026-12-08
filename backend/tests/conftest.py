import os
import shutil
import tempfile

# Configure the app for tests *before* it is imported.
_storage = tempfile.mkdtemp(prefix="pdfapp-test-")
os.environ.setdefault("DATABASE_URL", os.environ.get("TEST_DATABASE_URL",
                                                     "postgresql+psycopg://pdfapp:pdfapp@localhost:5432/pdfapp_test"))
os.environ["STORAGE_ROOT"] = _storage
os.environ["TASK_BACKEND"] = "sync"
os.environ["SECRET_KEY"] = "test-secret-key-123456"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _database():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)
    shutil.rmtree(_storage, ignore_errors=True)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        r = c.post("/api/auth/register", json={"email": "admin@example.com", "password": "Sup3rSecret!",
                                                "full_name": "Admin"})
        assert r.status_code == 200, r.text
        yield c
