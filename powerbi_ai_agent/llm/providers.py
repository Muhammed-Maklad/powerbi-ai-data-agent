"""LLM provider abstraction.

Three providers:
- ``RuleBasedLLM`` — deterministic, offline. Used in local/test mode and
  as a documented fallback. It composes answers ONLY from executed
  results (never invents numbers). It is labelled clearly wherever it
  is used; it is not a hosted LLM.
- ``OpenAICompatibleLLM`` — any OpenAI-compatible chat-completions API
  (OpenAI, Azure OpenAI, etc.) via httpx.
- ``OllamaLLM`` — local Ollama server (http://localhost:11434).
- ``GeminiLLM`` — Google Gemini through the Gemini API.

The orchestrator uses the LLM for (a) natural-language answer
composition and (b) optional intent refinement. Tool selection, DAX
generation and all numbers are deterministic and do not depend on it.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class LLMResponse:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""
    provider: str = ""


class BaseLLM(ABC):
    provider_name: str = "base"

    @abstractmethod
    def chat(self, messages: list[dict], **kwargs) -> LLMResponse:
        """messages: [{"role": "system"|"user"|"assistant", "content": str}]"""

    def is_available(self) -> bool:
        return True


class RuleBasedLLM(BaseLLM):
    """Deterministic offline composer. It does NOT generate numbers and
    does NOT pretend to be a hosted model — the orchestrator hands it the
    executed result and it formats the answer in EN/AR."""

    provider_name = "rule_based"

    def chat(self, messages: list[dict], **kwargs) -> LLMResponse:
        # The orchestrator passes a pre-composed answer in the last user
        # message when using this provider; echo it back unchanged so the
        # answer is exactly the executed-result text.
        text = messages[-1]["content"] if messages else ""
        return LLMResponse(text=text, model="rule-based-v1",
                           provider=self.provider_name)


class OpenAICompatibleLLM(BaseLLM):
    provider_name = "openai"

    def __init__(self, api_key: str, base_url: str = "https://api.openai.com/v1",
                 model: str = "gpt-4o-mini", timeout: int = 60):
        if not api_key:
            raise ValueError("OpenAICompatibleLLM needs LLM_API_KEY.")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def chat(self, messages: list[dict], **kwargs) -> LLMResponse:
        import httpx
        resp = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
            json={"model": self.model, "messages": messages,
                  "temperature": kwargs.get("temperature", 0.0)},
            timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        choice = data["choices"][0]["message"]
        usage = data.get("usage", {})
        return LLMResponse(text=choice.get("content", ""),
                           prompt_tokens=usage.get("prompt_tokens", 0),
                           completion_tokens=usage.get("completion_tokens", 0),
                           model=self.model, provider=self.provider_name)


class OllamaLLM(BaseLLM):
    provider_name = "ollama"

    def __init__(self, base_url: str = "http://localhost:11434",
                 model: str = "llama3.1", timeout: int = 120):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def chat(self, messages: list[dict], **kwargs) -> LLMResponse:
        import httpx
        resp = httpx.post(
            f"{self.base_url}/api/chat",
            json={"model": self.model, "messages": messages, "stream": False,
                  "options": {"temperature": kwargs.get("temperature", 0.0)}},
            timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        return LLMResponse(text=data["message"]["content"], model=self.model,
                           provider=self.provider_name)


class GeminiLLM(BaseLLM):
    provider_name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash",
                 timeout: int = 60):
        if not api_key:
            raise ValueError("GeminiLLM needs GOOGLE_API_KEY.")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def chat(self, messages: list[dict], **kwargs) -> LLMResponse:
        import httpx

        system_parts = [
            message["content"] for message in messages
            if message.get("role") == "system"
        ]
        contents = [
            {
                "role": "user" if message.get("role") == "user" else "model",
                "parts": [{"text": message["content"]}],
            }
            for message in messages
            if message.get("role") in {"user", "assistant"}
        ]
        body = {"contents": contents}
        if system_parts:
            body["system_instruction"] = {
                "parts": [{"text": "\n\n".join(system_parts)}]
            }

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        resp = httpx.post(
            url,
            headers={
                "x-goog-api-key": self.api_key,
                "Content-Type": "application/json",
            },
            json=body,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()

        text = ""
        candidates = data.get("candidates") or []
        if candidates:
            parts = candidates[0].get("content", {}).get("parts", [])
            text = "".join(part.get("text", "") for part in parts)
        usage = data.get("usageMetadata", {})
        return LLMResponse(
            text=text,
            prompt_tokens=usage.get("promptTokenCount", 0),
            completion_tokens=usage.get("candidatesTokenCount", 0),
            model=self.model,
            provider=self.provider_name,
        )


def build_llm(settings) -> BaseLLM:
    provider = (settings.llm_provider or "rule_based").lower()
    if provider == "gemini":
        return GeminiLLM(
            api_key=settings.google_api_key or settings.llm_api_key,
            model=settings.llm_model,
            timeout=settings.llm_timeout_seconds)
    if provider == "openai":
        return OpenAICompatibleLLM(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url or "https://api.openai.com/v1",
            model=settings.llm_model, timeout=settings.llm_timeout_seconds)
    if provider == "ollama":
        return OllamaLLM(base_url=settings.llm_base_url or "http://localhost:11434",
                         model=settings.llm_model,
                         timeout=settings.llm_timeout_seconds)
    return RuleBasedLLM()
