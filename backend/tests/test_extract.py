import pytest
from fastapi.testclient import TestClient

from app import main
from app.extraction import Invoice

client = TestClient(main.app)

SAMPLE = Invoice(
    supplier="ABC Office Supplies",
    invoice_number="INV-001",
    date="2026-12-10",
    currency="PHP",
    items=[],
    subtotal=1370.00,
    tax=164.40,
    total=1534.40,
)


@pytest.fixture(autouse=True)
def temp_upload_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path)


def test_returns_extracted_invoice(tmp_path, monkeypatch):
    # Fake the AI call so tests are free and don't need an API key.
    monkeypatch.setattr(main, "extract_invoice", lambda content, mime: SAMPLE)
    invoice_id = "a" * 32
    (tmp_path / f"{invoice_id}.pdf").write_bytes(b"%PDF-1.4")

    response = client.post(f"/invoices/{invoice_id}/extract")

    assert response.status_code == 200
    assert response.json()["invoice"]["total"] == 1534.40
    assert response.json()["needs_review"] is False


def test_unknown_invoice():
    assert client.post(f"/invoices/{'b' * 32}/extract").status_code == 404


def test_flags_invoice_with_wrong_total(tmp_path, monkeypatch):
    wrong = SAMPLE.model_copy(update={"total": 9999.00})
    monkeypatch.setattr(main, "extract_invoice", lambda content, mime: wrong)
    invoice_id = "c" * 32
    (tmp_path / f"{invoice_id}.pdf").write_bytes(b"%PDF-1.4")

    body = client.post(f"/invoices/{invoice_id}/extract").json()

    assert body["needs_review"] is True
    assert body["issues"][0]["field"] == "total"
