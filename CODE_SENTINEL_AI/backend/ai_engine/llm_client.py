"""Configurable LLM client with retries and rate-limit handling.
Providers: "anthropic" (Messages API) and "openai" (any OpenAI-compatible chat/completions endpoint)."""
import time
from typing import Callable, Protocol

import httpx


class LLMError(RuntimeError):
    """Any failure talking to the LLM. Messages never contain the API key."""


class LLMNotConfigured(LLMError):
    pass


class LLMClient(Protocol):
    def complete(self, system: str, user: str) -> str: ...


class _HTTPClient:
    def __init__(self, api_key: str, model: str, base_url: str, max_retries: int = 3,
                 timeout: float = 90.0, sleep: Callable[[float], None] = time.sleep,
                 transport: httpx.BaseTransport | None = None, max_tokens: int = 4096):
        if not api_key:
            raise LLMNotConfigured("LLM_API_KEY is not set.")
        if not model:
            raise LLMNotConfigured("LLM_MODEL is not set.")
        self.api_key, self.model, self.base_url = api_key, model, base_url.rstrip("/")
        self.max_retries, self.sleep, self.max_tokens = max_retries, sleep, max_tokens
        self._http = httpx.Client(timeout=timeout, transport=transport)

    # subclasses implement these
    def _request(self, system: str, user: str) -> tuple[str, dict, dict]: ...
    def _extract(self, data: dict) -> str: ...

    def complete(self, system: str, user: str) -> str:
        url, headers, body = self._request(system, user)
        last = "unknown error"
        for attempt in range(self.max_retries + 1):
            try:
                r = self._http.post(url, headers=headers, json=body)
            except httpx.HTTPError as e:
                last = f"network error: {type(e).__name__}"
            else:
                if r.status_code == 200:
                    try:
                        return self._extract(r.json())
                    except (ValueError, KeyError, IndexError, TypeError):
                        raise LLMError("LLM returned an unexpected response format.")
                if r.status_code in (400, 401, 403, 404):
                    raise LLMError(f"LLM request rejected (HTTP {r.status_code}). Check LLM_API_KEY, LLM_MODEL and LLM_BASE_URL.")
                last = f"HTTP {r.status_code}"
                if r.status_code == 429 or r.status_code >= 500:
                    retry_after = r.headers.get("retry-after")
                    if attempt < self.max_retries:
                        try:
                            wait = min(float(retry_after), 60.0) if retry_after else 2.0 ** attempt
                        except ValueError:
                            wait = 2.0 ** attempt
                        self.sleep(wait)
                        continue
                else:
                    raise LLMError(f"LLM request failed ({last}).")
            if attempt < self.max_retries:
                self.sleep(2.0 ** attempt)
        raise LLMError(f"LLM request failed after {self.max_retries + 1} attempts ({last}).")


class AnthropicClient(_HTTPClient):
    def __init__(self, api_key, model, base_url="", **kw):
        super().__init__(api_key, model, base_url or "https://api.anthropic.com", **kw)

    def _request(self, system, user):
        return (f"{self.base_url}/v1/messages",
                {"x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                {"model": self.model, "max_tokens": self.max_tokens, "system": system,
                 "messages": [{"role": "user", "content": user}]})

    def _extract(self, data):
        return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")


class OpenAICompatibleClient(_HTTPClient):
    def __init__(self, api_key, model, base_url="", **kw):
        super().__init__(api_key, model, base_url or "https://api.openai.com/v1", **kw)

    def _request(self, system, user):
        return (f"{self.base_url}/chat/completions",
                {"Authorization": f"Bearer {self.api_key}", "content-type": "application/json"},
                {"model": self.model, "max_tokens": self.max_tokens,
                 "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})

    def _extract(self, data):
        return data["choices"][0]["message"]["content"]


def create_client(settings) -> LLMClient:
    if settings.llm_provider == "anthropic":
        return AnthropicClient(settings.llm_api_key, settings.llm_model, settings.llm_base_url)
    if settings.llm_provider == "openai":
        return OpenAICompatibleClient(settings.llm_api_key, settings.llm_model, settings.llm_base_url)
    raise LLMNotConfigured(f"Unknown LLM_PROVIDER '{settings.llm_provider}'. Use 'anthropic' or 'openai'.")
