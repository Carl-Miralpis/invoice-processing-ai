"""API for uploading supplier invoices."""

import logging
from pathlib import Path as FilePath
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Path, Query, UploadFile
from pydantic import BaseModel, Field

from app import db
from app.extraction import Invoice, extract_invoice
from app.validation import Issue, check_invoice

UPLOAD_DIR = FilePath(__file__).resolve().parent.parent / "uploads"
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB

# The first bytes of a file show its real type. The filename and the
# Content-Type header come from the client, so we don't trust them.
FILE_SIGNATURES = {
    b"%PDF-": ".pdf",
    b"\x89PNG\r\n\x1a\n": ".png",
    b"\xff\xd8\xff": ".jpg",
}

MIME_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg"}

# Show our own log messages (such as which model was used) in the terminal.
logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)

app = FastAPI(title="Invoice Processing AI")


class ExtractionResult(BaseModel):
    invoice: Invoice
    issues: list[Issue]
    needs_review: bool  # True when a person should check this invoice.


def detect_extension(content: bytes) -> str | None:
    """Return the extension for a supported file, or None."""
    for signature, extension in FILE_SIGNATURES.items():
        if content.startswith(signature):
            return extension
    return None


class DecisionRequest(BaseModel):
    note: str | None = Field(default=None, max_length=500)


InvoiceId = Annotated[str, Path(pattern="^[0-9a-f]{32}$")]


def find_issues(invoice_id: str, invoice: Invoice) -> list[Issue]:
    """All problems with an invoice: rule checks plus duplicate detection."""
    issues = check_invoice(invoice)

    duplicate_id = db.find_duplicate(invoice_id, invoice)
    if duplicate_id:
        issues.append(
            Issue(
                field="invoice_number",
                message=f"Possible duplicate of invoice {duplicate_id}.",
            )
        )
    return issues


def get_reviewable(invoice_id: str) -> db.InvoiceRecord:
    """Find an invoice that a person can still correct or decide on."""
    record = db.get_record(invoice_id)
    if record is None:
        raise HTTPException(404, "Invoice not found.")
    if record.status == db.STATUS_UPLOADED:
        raise HTTPException(409, "Invoice has not been extracted yet.")
    if record.status in (db.STATUS_APPROVED, db.STATUS_REJECTED):
        raise HTTPException(409, f"Invoice was already {record.status}.")
    return record


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/invoices", status_code=201)
def upload_invoice(file: UploadFile) -> dict[str, str | int]:
    # Read one byte past the limit so we can tell the file is too big
    # without loading all of it into memory.
    content = file.file.read(MAX_FILE_SIZE + 1)

    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(413, "File is larger than 5 MB.")

    extension = detect_extension(content)
    if extension is None:
        raise HTTPException(415, "Only PDF, PNG and JPEG files are supported.")

    # A random name prevents overwrites and unsafe paths from user input.
    invoice_id = uuid4().hex
    UPLOAD_DIR.mkdir(exist_ok=True)
    (UPLOAD_DIR / f"{invoice_id}{extension}").write_bytes(content)
    db.insert_uploaded(invoice_id)

    return {"id": invoice_id, "size_bytes": len(content)}


@app.post("/invoices/{invoice_id}/extract")
def extract(
    # Only accept IDs we generate, so a request can't reach other files.
    invoice_id: Annotated[str, Path(pattern="^[0-9a-f]{32}$")],
) -> ExtractionResult:
    matches = list(UPLOAD_DIR.glob(f"{invoice_id}.*"))
    if not matches:
        raise HTTPException(404, "Invoice not found.")

    file = matches[0]
    try:
        invoice = extract_invoice(file.read_bytes(), MIME_TYPES[file.suffix])
    except Exception:
        # Log the details for us, but don't expose them to the caller.
        logger.exception("Extraction failed for invoice %s", invoice_id)
        raise HTTPException(502, "Could not extract the invoice. Check the server log.")

    # Validation runs outside the try block so our own bugs aren't hidden as 502s.
    issues = find_issues(invoice_id, invoice)
    db.save_result(invoice_id, invoice, issues)
    return ExtractionResult(invoice=invoice, issues=issues, needs_review=bool(issues))


@app.get("/invoices")
def list_invoices(limit: Annotated[int, Query(ge=1, le=100)] = 50) -> list[db.InvoiceRecord]:
    return db.list_records(limit)


@app.get("/invoices/{invoice_id}")
def get_invoice(
    invoice_id: Annotated[str, Path(pattern="^[0-9a-f]{32}$")],
) -> db.InvoiceRecord:
    record = db.get_record(invoice_id)
    if record is None:
        raise HTTPException(404, "Invoice not found.")
    return record


@app.put("/invoices/{invoice_id}/corrections")
def correct_invoice(invoice_id: InvoiceId, corrected: Invoice) -> db.InvoiceRecord:
    """Replace the extracted data with a person's corrections, then re-check it."""
    get_reviewable(invoice_id)
    db.save_result(invoice_id, corrected, find_issues(invoice_id, corrected))
    return db.get_record(invoice_id)


@app.post("/invoices/{invoice_id}/approve")
def approve_invoice(invoice_id: InvoiceId, request: DecisionRequest) -> db.InvoiceRecord:
    record = get_reviewable(invoice_id)
    note = (request.note or "").strip() or None

    # Approving an invoice that still has problems must be explained.
    if record.status == db.STATUS_NEEDS_REVIEW and note is None:
        raise HTTPException(422, "A note is required to approve an invoice with issues.")

    db.set_decision(invoice_id, db.STATUS_APPROVED, note)
    return db.get_record(invoice_id)


@app.post("/invoices/{invoice_id}/reject")
def reject_invoice(invoice_id: InvoiceId, request: DecisionRequest) -> db.InvoiceRecord:
    get_reviewable(invoice_id)
    note = (request.note or "").strip() or None
    if note is None:
        raise HTTPException(422, "A note is required to reject an invoice.")

    db.set_decision(invoice_id, db.STATUS_REJECTED, note)
    return db.get_record(invoice_id)
