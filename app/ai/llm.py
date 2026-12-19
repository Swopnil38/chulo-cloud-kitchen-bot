"""LLM clients (Ollama, OpenAI-compatible) that return one JSON object per call."""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Protocol

import httpx

from app.config import Settings

log = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


class LLMError(RuntimeError):
    """Any failure talking to the model or reading its answer."""


class LLMClient(Protocol):
    async def complete_json(self, system: str, user: str) -> dict[str, Any]: ...


def parse_json_object(text: str) -> dict[str, Any]:
    """Strictly read one JSON object from model output.

    Accepts plain JSON, JSON inside ``` fences, or one object surrounded by chatter.
    Raises LLMError for anything else (arrays, scalars, broken JSON).
    """
    if not isinstance(text, str) or not text.strip():
        raise LLMError("empty model output")
    cleaned = _FENCE_RE.sub("", text.strip()).strip()
    try:
        value = json.loads(cleaned)
    except ValueError:
        value = _first_object(cleaned)
    if not isinstance(value, dict):
        raise LLMError("model output is not a JSON object")
    return value


def _first_object(text: str) -> Any:
    start = text.find("{")
    while start != -1:
        depth = 0
        in_str = False
        escape = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except ValueError:
                        break
        start = text.find("{", start + 1)
    raise LLMError("no JSON object in model output")


async def _post_json(http: httpx.AsyncClient, url: str, body: dict[str, Any],
                     headers: dict[str, str], timeout: float) -> dict[str, Any]:
    try:
        resp = await http.post(url, json=body, headers=headers, timeout=timeout)
    except httpx.TimeoutException as exc:
        raise LLMError(f"timeout after {timeout}s") from exc
    except httpx.HTTPError as exc:
        raise LLMError(f"connection failed: {type(exc).__name__}") from exc
    if resp.status_code != 200:
        raise LLMError(f"HTTP {resp.status_code}: {resp.text[:200]}")
    try:
        data = resp.json()
    except ValueError as exc:
        raise LLMError("response is not JSON") from exc
    if not isinstance(data, dict):
        raise LLMError("unexpected response shape")
    return data


class OllamaClient:
    """Local Ollama server: POST {base}/api/chat with format=json."""

    def __init__(self, http: httpx.AsyncClient, base_url: str, model: str,
                 timeout: float) -> None:
        self.http = http
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    async def complete_json(self, system: str, user: str) -> dict[str, Any]:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.1},
            "keep_alive": "30m",
        }
        data = await _post_json(self.http, f"{self.base_url}/api/chat", body, {}, self.timeout)
        content = (data.get("message") or {}).get("content")
        return parse_json_object(content or "")

    async def health(self) -> bool:
        """True when Ollama answers and the configured model has been pulled."""
        try:
            resp = await self.http.get(f"{self.base_url}/api/tags", timeout=min(self.timeout, 5))
            if resp.status_code != 200:
                return False
            names = {str(m.get("name", "")) for m in resp.json().get("models", [])
                     if isinstance(m, dict)}
        except Exception:
            return False
        wanted = self.model if ":" in self.model else f"{self.model}:latest"
        return wanted in names or self.model in names


class OpenAICompatClient:
    """Any OpenAI-compatible /chat/completions server (Groq, OpenRouter, LM Studio, vLLM...)."""

    def __init__(self, http: httpx.AsyncClient, base_url: str, api_key: str, model: str,
                 timeout: float) -> None:
        self.http = http
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def complete_json(self, system: str, user: str) -> dict[str, Any]:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
        }
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        data = await _post_json(self.http, f"{self.base_url}/chat/completions", body, headers,
                                self.timeout)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("unexpected completion shape") from exc
        return parse_json_object(content or "")


def build_llm(settings: Settings, http: httpx.AsyncClient) -> LLMClient | None:
    """None when LLM_PROVIDER=none (or openai_compat without a base URL)."""
    timeout = float(settings.llm_timeout_seconds)
    if settings.llm_provider == "ollama":
        return OllamaClient(http, settings.ollama_base_url, settings.llm_model, timeout)
    if settings.llm_provider == "openai_compat":
        if not settings.llm_base_url:
            log.warning("LLM_PROVIDER=openai_compat but LLM_BASE_URL is empty; using keywords")
            return None
        return OpenAICompatClient(http, settings.llm_base_url, settings.llm_api_key,
                                  settings.llm_model, timeout)
    return None
