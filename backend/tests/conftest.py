import pytest
from fastapi.testclient import TestClient

from app import db, main


@pytest.fixture(autouse=True)
def temp_database(tmp_path, monkeypatch):
    # Every test gets its own empty database, so tests never touch real data.
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "data" / "test.db")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "uploads")
    return TestClient(main.app)


@pytest.fixture
def add_invoice(client, monkeypatch):
    """Returns a function that uploads and extracts a fake invoice, giving its ID."""

    def add(invoice):
        # Fake the AI call so tests are free and don't need an API key.
        monkeypatch.setattr(main, "extract_invoice", lambda content, mime: invoice)
        invoice_id = client.post("/invoices", files={"file": ("a.pdf", b"%PDF-1.4")}).json()["id"]
        client.post(f"/invoices/{invoice_id}/extract")
        return invoice_id

    return add
