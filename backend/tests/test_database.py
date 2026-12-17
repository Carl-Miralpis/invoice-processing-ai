import pytest
from fastapi.testclient import TestClient

from app import db, main
from app.extraction import Invoice
from app.validation import Issue

client = TestClient(main.app)


def make_invoice(supplier="ABC Office Supplies", number="INV-001", total=100.0) -> Invoice:
    return Invoice(
        supplier=supplier,
        invoice_number=number,
        date="2026-12-10",
        currency="PHP",
        items=[],
        subtotal=None,
        tax=None,
        total=total,
    )


@pytest.fixture(autouse=True)
def temp_upload_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "uploads")


def upload_and_extract(monkeypatch, invoice: Invoice) -> str:
    # Fake the AI call so tests are free and don't need an API key.
    monkeypatch.setattr(main, "extract_invoice", lambda content, mime: invoice)
    invoice_id = client.post("/invoices", files={"file": ("a.pdf", b"%PDF-1.4")}).json()["id"]
    client.post(f"/invoices/{invoice_id}/extract")
    return invoice_id


def test_upload_is_saved_with_uploaded_status():
    invoice_id = client.post("/invoices", files={"file": ("a.pdf", b"%PDF-1.4")}).json()["id"]

    record = client.get(f"/invoices/{invoice_id}").json()

    assert record["status"] == db.STATUS_UPLOADED
    assert record["invoice"] is None


def test_extraction_result_is_saved(monkeypatch):
    invoice_id = upload_and_extract(monkeypatch, make_invoice(total=250.0))

    record = client.get(f"/invoices/{invoice_id}").json()

    assert record["status"] == db.STATUS_READY
    assert record["invoice"]["total"] == 250.0


def test_invoice_with_problems_needs_review(monkeypatch):
    invoice_id = upload_and_extract(monkeypatch, make_invoice(supplier=None))

    record = client.get(f"/invoices/{invoice_id}").json()

    assert record["status"] == db.STATUS_NEEDS_REVIEW
    assert record["issues"][0]["field"] == "supplier"


def test_same_invoice_number_is_flagged_as_duplicate(monkeypatch):
    first_id = upload_and_extract(monkeypatch, make_invoice())
    second_id = upload_and_extract(monkeypatch, make_invoice(supplier="  abc office supplies "))

    second = client.get(f"/invoices/{second_id}").json()

    assert second["status"] == db.STATUS_NEEDS_REVIEW
    assert first_id in second["issues"][0]["message"]


def test_different_invoice_number_is_not_a_duplicate(monkeypatch):
    upload_and_extract(monkeypatch, make_invoice(number="INV-001"))
    second_id = upload_and_extract(monkeypatch, make_invoice(number="INV-002"))

    assert client.get(f"/invoices/{second_id}").json()["status"] == db.STATUS_READY


def test_extracting_twice_does_not_flag_itself(monkeypatch):
    invoice_id = upload_and_extract(monkeypatch, make_invoice())
    client.post(f"/invoices/{invoice_id}/extract")

    assert client.get(f"/invoices/{invoice_id}").json()["status"] == db.STATUS_READY


def test_rejected_invoice_does_not_count_as_duplicate(monkeypatch):
    first_id = upload_and_extract(monkeypatch, make_invoice())
    with db.connect() as conn:
        conn.execute("UPDATE invoices SET status = ? WHERE id = ?", (db.STATUS_REJECTED, first_id))

    second_id = upload_and_extract(monkeypatch, make_invoice())

    assert client.get(f"/invoices/{second_id}").json()["status"] == db.STATUS_READY


def test_list_shows_newest_first(monkeypatch):
    first_id = upload_and_extract(monkeypatch, make_invoice(number="A"))
    second_id = upload_and_extract(monkeypatch, make_invoice(number="B"))

    ids = [record["id"] for record in client.get("/invoices").json()]

    assert ids == [second_id, first_id]


def test_unknown_invoice_returns_404():
    assert client.get(f"/invoices/{'d' * 32}").status_code == 404
