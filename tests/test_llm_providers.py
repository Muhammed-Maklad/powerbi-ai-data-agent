from types import SimpleNamespace

from powerbi_ai_agent.llm.providers import build_llm, GeminiLLM


def test_build_gemini_provider(monkeypatch):
    settings = SimpleNamespace(
        llm_provider="gemini",
        llm_model="gemini-2.5-flash",
        llm_api_key="",
        llm_timeout_seconds=60,
        google_api_key="test-google-key",
    )

    llm = build_llm(settings)

    assert isinstance(llm, GeminiLLM)
    assert llm.model == "gemini-2.5-flash"


def test_gemini_chat_uses_google_api(monkeypatch):
    captured = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "candidates": [{
                    "content": {
                        "parts": [{"text": "Gemini answer"}]
                    }
                }],
                "usageMetadata": {
                    "promptTokenCount": 12,
                    "candidatesTokenCount": 3,
                },
            }

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return Response()

    import httpx
    monkeypatch.setattr(httpx, "post", fake_post)

    llm = GeminiLLM(api_key="test-google-key")
    response = llm.chat([
        {"role": "system", "content": "Answer concisely."},
        {"role": "user", "content": "Hello"},
    ])

    assert response.text == "Gemini answer"
    assert response.prompt_tokens == 12
    assert response.completion_tokens == 3
    assert "generativelanguage.googleapis.com" in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == "test-google-key"
    assert captured["json"]["system_instruction"]["parts"][0]["text"] == "Answer concisely."
