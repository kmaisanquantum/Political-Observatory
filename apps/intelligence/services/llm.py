"""Provider-independent LLM access.

Providers are selected by environment variables only:
    LLM_PROVIDER = none | openai | anthropic | ollama
    LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_TIMEOUT, LLM_MAX_TOKENS, LLM_TEMPERATURE

When no provider is configured, callers must fall back to database search. No
provider is ever required for the platform to work, and no key is bundled.
"""
import json

import requests
from django.conf import settings

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "ollama": "http://127.0.0.1:11434",
}
DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-3-5-sonnet-latest",
    "ollama": "llama3.1",
}


class LLMUnavailable(Exception):
    """Raised when no provider is configured or the call fails."""


def provider_name():
    return (settings.LLM_PROVIDER or "none").lower()


def is_configured():
    provider = provider_name()
    if provider == "none":
        return False
    if provider == "ollama":
        return bool(settings.LLM_BASE_URL or True)  # local server needs no key
    return bool(settings.LLM_API_KEY)


def _model():
    return settings.LLM_MODEL or DEFAULT_MODELS.get(provider_name(), "")


def _base_url():
    return (settings.LLM_BASE_URL or DEFAULT_BASE_URLS.get(provider_name(), "")).rstrip("/")


def _post(url, *, headers, payload):
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=settings.LLM_TIMEOUT)
    except requests.RequestException as exc:
        raise LLMUnavailable(f"Provider request failed: {exc}") from exc
    if response.status_code >= 400:
        raise LLMUnavailable(f"Provider returned HTTP {response.status_code}.")
    try:
        return response.json()
    except (ValueError, json.JSONDecodeError) as exc:
        raise LLMUnavailable("Provider returned a non-JSON response.") from exc


def chat(messages, *, max_tokens=None, temperature=None):
    """Send chat messages and return the assistant text. Raises LLMUnavailable."""
    provider = provider_name()
    if provider == "none":
        raise LLMUnavailable("No LLM provider is configured.")
    max_tokens = max_tokens or settings.LLM_MAX_TOKENS
    temperature = settings.LLM_TEMPERATURE if temperature is None else temperature

    if provider == "openai":
        if not settings.LLM_API_KEY:
            raise LLMUnavailable("LLM_API_KEY is not set.")
        data = _post(
            f"{_base_url()}/chat/completions",
            headers={"Authorization": f"Bearer {settings.LLM_API_KEY}", "Content-Type": "application/json"},
            payload={"model": _model(), "messages": messages, "max_tokens": max_tokens,
                     "temperature": temperature},
        )
        try:
            return data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMUnavailable("Unexpected response shape from the provider.") from exc

    if provider == "anthropic":
        if not settings.LLM_API_KEY:
            raise LLMUnavailable("LLM_API_KEY is not set.")
        system = "\n\n".join(message["content"] for message in messages if message["role"] == "system")
        conversation = [message for message in messages if message["role"] != "system"]
        data = _post(
            f"{_base_url()}/messages",
            headers={"x-api-key": settings.LLM_API_KEY, "anthropic-version": "2023-06-01",
                     "Content-Type": "application/json"},
            payload={"model": _model(), "system": system, "messages": conversation,
                     "max_tokens": max_tokens, "temperature": temperature},
        )
        try:
            return "".join(block.get("text", "") for block in data["content"]).strip()
        except (KeyError, TypeError) as exc:
            raise LLMUnavailable("Unexpected response shape from the provider.") from exc

    if provider == "ollama":
        data = _post(
            f"{_base_url()}/api/chat",
            headers={"Content-Type": "application/json"},
            payload={"model": _model(), "messages": messages, "stream": False,
                     "options": {"temperature": temperature, "num_predict": max_tokens}},
        )
        try:
            return data["message"]["content"].strip()
        except (KeyError, TypeError) as exc:
            raise LLMUnavailable("Unexpected response shape from the provider.") from exc

    raise LLMUnavailable(f"Unsupported provider: {provider}")
