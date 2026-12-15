from types import SimpleNamespace

import pytest
from google.genai import errors

from app import extraction

REPLY = '{"supplier": "ABC", "invoice_number": null, "date": null, "currency": null, "items": [], "subtotal": null, "tax": null, "total": 10.0}'
tried = []


class FakeClient:
    """Pretends to be Gemini: busy-model fails, other models work."""

    def __init__(self, *args, **kwargs):
        self.models = self

    def list(self):
        return [
            SimpleNamespace(name="models/gemini-found", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/gemini-voice-tts", supported_actions=["generateContent"]),
        ]

    def generate_content(self, model, **kwargs):
        tried.append(model)
        if model == "busy-model":
            raise errors.ServerError(503, {"error": {"message": "busy"}}, None)
        return SimpleNamespace(text=REPLY)


@pytest.fixture(autouse=True)
def fake_gemini(monkeypatch):
    tried.clear()
    monkeypatch.setattr(extraction, "_last_working_model", None)
    monkeypatch.setattr(extraction, "_discovered", (0.0, []))
    monkeypatch.setattr(extraction.genai, "Client", FakeClient)
    monkeypatch.setenv("AI_API_KEY", "test-key")


def run():
    return extraction.extract_invoice(b"%PDF-1.4", "application/pdf")


def test_uses_next_model_when_first_is_busy(monkeypatch):
    monkeypatch.setenv("AI_MODELS", "busy-model,working-model")

    assert run().total == 10.0
    assert tried == ["busy-model", "working-model"]


def test_remembers_the_model_that_worked(monkeypatch):
    monkeypatch.setenv("AI_MODELS", "busy-model,working-model")

    run()
    tried.clear()
    run()

    # The second request goes straight to the working model.
    assert tried == ["working-model"]


def test_falls_back_to_discovered_models(monkeypatch):
    monkeypatch.setenv("AI_MODELS", "busy-model")

    run()

    # "gemini-voice-tts" is skipped because it can't read invoices.
    assert tried == ["busy-model", "gemini-found"]


def test_fails_when_every_model_is_busy(monkeypatch):
    monkeypatch.setenv("AI_MODELS", "busy-model")
    monkeypatch.setattr(FakeClient, "list", lambda self: [])

    with pytest.raises(RuntimeError):
        run()
