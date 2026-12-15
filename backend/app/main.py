"""API for uploading supplier invoices."""

import logging
from pathlib import Path as FilePath
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Path, UploadFile

from app.extraction import Invoice, extract_invoice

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


def detect_extension(content: bytes) -> str | None:
    """Return the extension for a supported file, or None."""
    for signature, extension in FILE_SIGNATURES.items():
        if content.startswith(signature):
            return extension
    return None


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

    return {"id": invoice_id, "size_bytes": len(content)}


@app.post("/invoices/{invoice_id}/extract")
def extract(
    # Only accept IDs we generate, so a request can't reach other files.
    invoice_id: Annotated[str, Path(pattern="^[0-9a-f]{32}$")],
) -> Invoice:
    matches = list(UPLOAD_DIR.glob(f"{invoice_id}.*"))
    if not matches:
        raise HTTPException(404, "Invoice not found.")

    file = matches[0]
    try:
        return extract_invoice(file.read_bytes(), MIME_TYPES[file.suffix])
    except Exception:
        # Log the details for us, but don't expose them to the caller.
        logger.exception("Extraction failed for invoice %s", invoice_id)
        raise HTTPException(502, "Could not extract the invoice. Check the server log.")
