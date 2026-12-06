"""Configuration loaded from environment variables with hard cost/usage caps."""

from dataclasses import dataclass
import os
import re
from dotenv import load_dotenv


_KEY_PATTERN_RE = re.compile(r"(AIza[0-9A-Za-z_-]{20,}|tvly-[0-9A-Za-z_-]{10,}|Bearer\s+[0-9A-Za-z._-]+)")


def redact_secrets(text: str, settings: "Settings | None" = None) -> str:
    """Scrub API keys and bearer tokens from logs, errors, and manifests."""
    if not text:
        return text
    cleaned = _KEY_PATTERN_RE.sub("[REDACTED_SECRET]", text)
    if settings is not None:
        for secret in (settings.gemini_api_key, settings.tavily_api_key, settings.youtube_api_key):
            if secret and len(secret) >= 6:
                cleaned = cleaned.replace(secret, "[REDACTED_SECRET]")
    return cleaned


def _as_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _as_int(raw: str | None, default: int) -> int:
    if raw is None or not raw.strip():
        return default
    return max(1, int(raw))


@dataclass(frozen=True)
class Settings:
    search_provider: str = "manual"
    tavily_api_key: str = ""
    youtube_api_key: str = ""
    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-lite-latest"
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    llm_timeout_seconds: int = 120
    max_search_calls: int = 10
    max_pages: int = 20
    max_page_chars: int = 10000
    max_llm_calls: int = 12
    paid_services_enabled: bool = False
    http_timeout_seconds: float = 15.0
    max_response_bytes: int = 2 * 1024 * 1024

    @property
    def active_llm_model(self) -> str:
        return self.gemini_model if self.llm_provider == "gemini" else self.ollama_model

    @classmethod
    def from_env(cls, env_file: str | None = None) -> "Settings":
        load_dotenv(dotenv_path=env_file, override=False)
        return cls(
            search_provider=os.getenv("SEARCH_PROVIDER", "manual").strip().lower(),
            tavily_api_key=os.getenv("TAVILY_API_KEY", "").strip(),
            youtube_api_key=os.getenv("YOUTUBE_API_KEY", "").strip(),
            llm_provider=os.getenv("LLM_PROVIDER", "gemini").strip().lower(),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest").strip(),
            ollama_host=os.getenv("OLLAMA_HOST", "http://localhost:11434").strip(),
            ollama_model=os.getenv("OLLAMA_MODEL", "qwen2.5:7b").strip(),
            llm_timeout_seconds=_as_int(os.getenv("LLM_TIMEOUT_SECONDS") or os.getenv("OLLAMA_TIMEOUT_SECONDS"), 120),
            max_search_calls=_as_int(os.getenv("MAX_SEARCH_CALLS"), 10),
            max_pages=_as_int(os.getenv("MAX_PAGES"), 20),
            max_page_chars=_as_int(os.getenv("MAX_PAGE_CHARS"), 10000),
            max_llm_calls=_as_int(os.getenv("MAX_LLM_CALLS"), 12),
            paid_services_enabled=_as_bool(os.getenv("PAID_SERVICES_ENABLED"), False),
        )
