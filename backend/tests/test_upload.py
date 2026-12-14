import pytest
from fastapi.testclient import TestClient

from app import main

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def temp_upload_dir(tmp_path, monkeypatch):
    # Keep test files out of the real uploads folder.
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path)


def upload(content: bytes):
    return client.post("/invoices", files={"file": ("invoice.pdf", content)})


def test_accepts_pdf(tmp_path):
    response = upload(b"%PDF-1.4 sample")

    assert response.status_code == 201
    assert (tmp_path / f"{response.json()['id']}.pdf").exists()


def test_rejects_unsupported_file():
    # The .pdf name must not be enough to get through.
    assert upload(b"just some text").status_code == 415


def test_rejects_large_file():
    content = b"%PDF-" + b"0" * main.MAX_FILE_SIZE

    assert upload(content).status_code == 413
