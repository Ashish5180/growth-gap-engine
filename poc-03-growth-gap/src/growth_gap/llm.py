"""Bounded LLM structured-output client supporting Gemini API and local Ollama."""

import time
from typing import Any, Callable, TypeVar
import httpx
from pydantic import BaseModel, ValidationError

from .config import Settings, redact_secrets


T = TypeVar("T", bound=BaseModel)
_TRANSIENT_GEMINI_STATUSES = {500, 502, 503, 504}


class LLMBudgetExceeded(RuntimeError):
    """Raised when MAX_LLM_CALLS for a run is reached."""


class BoundedLLMClient:
    """Enforces MAX_LLM_CALLS, temperature=0, JSON schema, and 1 bounded repair retry."""

    def __init__(
        self,
        settings: Settings,
        chat_fn: Callable[..., Any] | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings
        self.calls_used = 0
        self.errors: list[str] = []
        self._chat_fn = chat_fn
        self._http_client = http_client
        self._ollama_client = None

    def _call_gemini(self, messages: list[dict[str, str]], json_schema: dict[str, Any]) -> str:
        if not self.settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is missing; set it in your environment or .env file.")

        system_parts = [{"text": m["content"]} for m in messages if m["role"] == "system"]
        contents = [
            {
                "role": "model" if m["role"] == "assistant" else "user",
                "parts": [{"text": m["content"]}],
            }
            for m in messages
            if m["role"] != "system"
        ]
        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseJsonSchema": json_schema,
            },
        }
        if system_parts:
            payload["system_instruction"] = {"parts": system_parts}

        model_id = self.settings.gemini_model.removeprefix("models/").strip()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent"
        own_client = self._http_client is None
        client = self._http_client or httpx.Client(timeout=self.settings.llm_timeout_seconds)
        try:
            for attempt in range(3):
                resp = client.post(
                    url,
                    headers={"x-goog-api-key": self.settings.gemini_api_key},
                    json=payload,
                )
                if resp.status_code in _TRANSIENT_GEMINI_STATUSES and attempt < 2:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                if resp.is_error:
                    raise ValueError(f"Gemini HTTP {resp.status_code} for {model_id}: {resp.text[:500]}")
                data = resp.json()
                break
        finally:
            if own_client:
                client.close()

        candidates = data.get("candidates") or []
        if not candidates:
            raise ValueError(f"Gemini returned no candidates: {data.get('promptFeedback', 'unknown')}")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts).strip()
        if not text:
            raise ValueError("Gemini returned empty response text")
        return text

    def _call_ollama(self, messages: list[dict[str, str]], json_schema: dict[str, Any]) -> str:
        if self._ollama_client is None:
            from ollama import Client

            self._ollama_client = Client(
                host=self.settings.ollama_host,
                timeout=self.settings.llm_timeout_seconds,
            )
        resp = self._ollama_client.chat(
            model=self.settings.ollama_model,
            messages=messages,
            format=json_schema,
            options={"temperature": 0},
            stream=False,
        )
        return resp.message.content

    def _raw_chat(self, messages: list[dict[str, str]], json_schema: dict[str, Any]) -> str:
        if self.calls_used >= self.settings.max_llm_calls:
            raise LLMBudgetExceeded(f"Reached MAX_LLM_CALLS={self.settings.max_llm_calls}")
        self.calls_used += 1

        if self._chat_fn is not None:
            return self._chat_fn(
                model=self.settings.active_llm_model,
                messages=messages,
                format=json_schema,
            )
        if self.settings.llm_provider == "gemini":
            return self._call_gemini(messages, json_schema)
        if self.settings.llm_provider == "ollama":
            return self._call_ollama(messages, json_schema)
        raise ValueError(f"Unsupported LLM_PROVIDER: {self.settings.llm_provider}")

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_model: type[T],
    ) -> T | None:
        schema = schema_model.model_json_schema()
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        try:
            raw = self._raw_chat(messages, schema)
        except Exception as exc:
            self.errors.append(redact_secrets(f"LLM call failed ({schema_model.__name__}): {exc}", self.settings))
            return None

        try:
            return schema_model.model_validate_json(raw)
        except (ValidationError, ValueError) as first_err:
            if self.calls_used >= self.settings.max_llm_calls:
                self.errors.append(
                    redact_secrets(
                        f"LLM JSON invalid and budget exhausted ({schema_model.__name__}): {first_err}",
                        self.settings,
                    )
                )
                return None
            repair_messages = messages + [
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": (
                        f"Your JSON failed schema validation: {first_err}. "
                        "Return ONLY valid JSON matching the schema. Do not invent facts or IDs."
                    ),
                },
            ]
            try:
                repaired = self._raw_chat(repair_messages, schema)
                return schema_model.model_validate_json(repaired)
            except Exception as second_err:
                self.errors.append(
                    redact_secrets(f"LLM repair failed ({schema_model.__name__}): {second_err}", self.settings)
                )
                return None
