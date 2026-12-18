"""Save invoices in a local SQLite database."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from pydantic import BaseModel

from app.extraction import Invoice
from app.validation import Issue

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "invoices.db"

# Where an invoice is in the process.
STATUS_UPLOADED = "uploaded"
STATUS_NEEDS_REVIEW = "needs_review"  # Extracted, and problems were found.
STATUS_READY = "ready"  # Extracted, and no problems were found.
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"

SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
    id             TEXT PRIMARY KEY,
    uploaded_at    TEXT NOT NULL,
    status         TEXT NOT NULL,
    supplier       TEXT,
    invoice_number TEXT,
    total          REAL,
    invoice_json   TEXT,
    issues_json    TEXT,
    review_note    TEXT,
    reviewed_at    TEXT
)
"""

# Columns added after the first version. Databases created earlier get them
# added automatically, so nobody has to delete their data.
LATER_COLUMNS = ("review_note", "reviewed_at")


class InvoiceRecord(BaseModel):
    id: str
    uploaded_at: str
    status: str
    invoice: Invoice | None  # None until the invoice has been extracted.
    issues: list[Issue]
    review_note: str | None
    reviewed_at: str | None


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open the database, save changes if all went well, and always close it."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(SCHEMA)
        add_missing_columns(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def add_missing_columns(conn: sqlite3.Connection) -> None:
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(invoices)")}
    for column in LATER_COLUMNS:
        if column not in existing:
            # The names come from the constant above, never from user input.
            conn.execute(f"ALTER TABLE invoices ADD COLUMN {column} TEXT")


def to_record(row: sqlite3.Row) -> InvoiceRecord:
    invoice_json, issues_json = row["invoice_json"], row["issues_json"]
    return InvoiceRecord(
        id=row["id"],
        uploaded_at=row["uploaded_at"],
        status=row["status"],
        invoice=Invoice.model_validate_json(invoice_json) if invoice_json else None,
        issues=[Issue(**i) for i in json.loads(issues_json or "[]")],
        review_note=row["review_note"],
        reviewed_at=row["reviewed_at"],
    )


def insert_uploaded(invoice_id: str) -> None:
    uploaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with connect() as conn:
        conn.execute(
            "INSERT INTO invoices (id, uploaded_at, status) VALUES (?, ?, ?)",
            (invoice_id, uploaded_at, STATUS_UPLOADED),
        )


def save_result(invoice_id: str, invoice: Invoice, issues: list[Issue]) -> str:
    """Store the extracted data and issues. Returns the new status."""
    status = STATUS_NEEDS_REVIEW if issues else STATUS_READY
    issues_json = "[" + ",".join(i.model_dump_json() for i in issues) + "]"
    uploaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # Upsert: update the row if the upload was saved, otherwise create it.
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO invoices
                (id, uploaded_at, status, supplier, invoice_number, total,
                 invoice_json, issues_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                status = excluded.status,
                supplier = excluded.supplier,
                invoice_number = excluded.invoice_number,
                total = excluded.total,
                invoice_json = excluded.invoice_json,
                issues_json = excluded.issues_json
            """,
            (
                invoice_id, uploaded_at, status, invoice.supplier,
                invoice.invoice_number, invoice.total,
                invoice.model_dump_json(), issues_json,
            ),
        )
    return status


def set_decision(invoice_id: str, status: str, note: str | None) -> None:
    reviewed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with connect() as conn:
        conn.execute(
            "UPDATE invoices SET status = ?, review_note = ?, reviewed_at = ? WHERE id = ?",
            (status, note, reviewed_at, invoice_id),
        )


def get_record(invoice_id: str) -> InvoiceRecord | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    return to_record(row) if row else None


def list_records(limit: int = 50) -> list[InvoiceRecord]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM invoices ORDER BY uploaded_at DESC, rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [to_record(row) for row in rows]


def find_duplicate(invoice_id: str, invoice: Invoice) -> str | None:
    """Return the ID of an earlier invoice with the same supplier and number."""
    if not invoice.supplier or not invoice.invoice_number:
        return None

    # Compare ignoring case and extra spaces. Rejected invoices don't count,
    # because a corrected invoice may reuse the same number.
    with connect() as conn:
        row = conn.execute(
            """
            SELECT id FROM invoices
            WHERE id != ?
              AND status != ?
              AND lower(trim(supplier)) = lower(trim(?))
              AND lower(trim(invoice_number)) = lower(trim(?))
            ORDER BY uploaded_at, rowid
            LIMIT 1
            """,
            (invoice_id, STATUS_REJECTED, invoice.supplier, invoice.invoice_number),
        ).fetchone()
    return row["id"] if row else None
