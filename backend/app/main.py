"""API for uploading supplier invoices."""

from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, UploadFile

UPLOAD_DIR = Path(__file__).resolve().parent.parent / "uploads"
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB

# The first bytes of a file show its real type. The filename and the
# Content-Type header come from the client, so we don't trust them.
FILE_SIGNATURES = {
    b"%PDF-": ".pdf",
    b"\x89PNG\r\n\x1a\n": ".png",
    b"\xff\xd8\xff": ".jpg",
}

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
