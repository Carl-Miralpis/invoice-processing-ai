import sqlite3

from app import db
from app.extraction import Invoice, LineItem

GOOD = Invoice(
    supplier="ABC Office Supplies",
    invoice_number="INV-001",
    date="2026-12-10",
    currency="PHP",
    items=[LineItem(description="Bond paper", quantity=5, unit_price=250.00, amount=1250.00)],
    subtotal=1250.00,
    tax=150.00,
    total=1400.00,
)
WRONG_TOTAL = GOOD.model_copy(update={"total": 9999.00})


def status_of(client, invoice_id):
    return client.get(f"/invoices/{invoice_id}").json()["status"]


def test_approve_clean_invoice(client, add_invoice):
    invoice_id = add_invoice(GOOD)

    response = client.post(f"/invoices/{invoice_id}/approve", json={})

    assert response.status_code == 200
    assert response.json()["status"] == db.STATUS_APPROVED
    assert response.json()["reviewed_at"] is not None


def test_approving_invoice_with_issues_needs_a_note(client, add_invoice):
    invoice_id = add_invoice(WRONG_TOTAL)

    assert client.post(f"/invoices/{invoice_id}/approve", json={}).status_code == 422
    assert status_of(client, invoice_id) == db.STATUS_NEEDS_REVIEW


def test_approve_invoice_with_issues_and_note(client, add_invoice):
    invoice_id = add_invoice(WRONG_TOTAL)

    response = client.post(
        f"/invoices/{invoice_id}/approve", json={"note": "Supplier confirmed the total."}
    )

    assert response.json()["status"] == db.STATUS_APPROVED
    assert response.json()["review_note"] == "Supplier confirmed the total."


def test_reject_needs_a_note(client, add_invoice):
    invoice_id = add_invoice(GOOD)

    assert client.post(f"/invoices/{invoice_id}/reject", json={"note": "  "}).status_code == 422


def test_reject_invoice(client, add_invoice):
    invoice_id = add_invoice(GOOD)

    response = client.post(f"/invoices/{invoice_id}/reject", json={"note": "Wrong supplier."})

    assert response.json()["status"] == db.STATUS_REJECTED


def test_cannot_decide_before_extraction(client):
    invoice_id = client.post("/invoices", files={"file": ("a.pdf", b"%PDF-1.4")}).json()["id"]

    assert client.post(f"/invoices/{invoice_id}/approve", json={}).status_code == 409


def test_cannot_decide_twice(client, add_invoice):
    invoice_id = add_invoice(GOOD)
    client.post(f"/invoices/{invoice_id}/approve", json={})

    assert client.post(f"/invoices/{invoice_id}/reject", json={"note": "x"}).status_code == 409


def test_correction_clears_issues(client, add_invoice):
    invoice_id = add_invoice(WRONG_TOTAL)

    response = client.put(f"/invoices/{invoice_id}/corrections", json=GOOD.model_dump())

    assert response.status_code == 200
    assert response.json()["status"] == db.STATUS_READY
    assert response.json()["issues"] == []


def test_correction_that_is_still_wrong_stays_in_review(client, add_invoice):
    invoice_id = add_invoice(WRONG_TOTAL)
    still_wrong = GOOD.model_copy(update={"total": 1.00})

    response = client.put(f"/invoices/{invoice_id}/corrections", json=still_wrong.model_dump())

    assert response.json()["status"] == db.STATUS_NEEDS_REVIEW


def test_cannot_correct_after_a_decision(client, add_invoice):
    invoice_id = add_invoice(GOOD)
    client.post(f"/invoices/{invoice_id}/approve", json={})

    response = client.put(f"/invoices/{invoice_id}/corrections", json=GOOD.model_dump())

    assert response.status_code == 409


def test_unknown_invoice_returns_404(client):
    unknown = "e" * 32

    assert client.post(f"/invoices/{unknown}/approve", json={}).status_code == 404
    assert client.post(f"/invoices/{unknown}/reject", json={"note": "x"}).status_code == 404
    assert client.put(f"/invoices/{unknown}/corrections", json=GOOD.model_dump()).status_code == 404


def test_old_database_gets_the_new_columns():
    # Build a database the way the previous version did, without review columns.
    db.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    old = sqlite3.connect(db.DB_PATH)
    old.execute(
        "CREATE TABLE invoices (id TEXT PRIMARY KEY, uploaded_at TEXT NOT NULL, "
        "status TEXT NOT NULL, supplier TEXT, invoice_number TEXT, total REAL, "
        "invoice_json TEXT, issues_json TEXT)"
    )
    old.execute("INSERT INTO invoices VALUES ('a', '2026-12-01', 'uploaded', NULL, NULL, NULL, NULL, NULL)")
    old.commit()
    old.close()

    record = db.get_record("a")

    assert record is not None
    assert record.review_note is None
