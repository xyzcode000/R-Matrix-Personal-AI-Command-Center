from __future__ import annotations

from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # Application
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    secret_key: str
    # NoDecode: keep the raw env string so the validator below can split it,
    # instead of pydantic-settings trying (and failing) to JSON-decode it.
    allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]
    # Local frontend development only: POST /api/v1/dev/session signs the owner
    # in without a password. Refused unless APP_ENV=development and APP_HOST is
    # loopback. DELETE when the login screen ships
    # (docs/frontend/LOGIN_LATER.md).
    dev_auto_session: bool = False

    # Database
    database_url: str
    file_storage_root: str = "./data/file_storage"

    # Owner
    owner_timezone: str = "Asia/Kolkata"

    # Ollama
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3"
    # How long one model-listing call may take before Ollama is reported as
    # busy instead of missing. Loading a cold model can take many seconds.
    ollama_check_timeout_seconds: float = 20.0
    # Load both models into memory at startup, in the background. A test run
    # turns this off so no test ever waits for a real model.
    ollama_warm_up_on_startup: bool = True

    # Document search (M9.5). Embeddings give meaning-based retrieval; the
    # score floor keeps unrelated chunks out of the prompt.
    embedding_model: str = "nomic-embed-text"
    semantic_min_score: float = 0.35
    retrieval_top_k: int = 8

    # Telegram (optional)
    telegram_bot_token: str = ""
    telegram_owner_chat_id: str = ""
    # Remote commands (M8). The owner's Telegram user id is preferred over the
    # chat id when both are set; see app/services/remote/telegram_handler.py.
    telegram_owner_user_id: str = ""
    # Shared secret Telegram sends back in X-Telegram-Bot-Api-Secret-Token.
    # Empty means the webhook refuses every request instead of trusting them.
    telegram_webhook_secret: str = ""

    # Tavily (optional; web research is BLOCKED without a key)
    tavily_api_key: str = ""
    tavily_base_url: str = "https://api.tavily.com"
    research_timeout_seconds: float = 20.0

    # SMTP (optional)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    smtp_sender: str = ""

    # Durable background jobs (M7). The queue lives in the jobs table; these
    # only control how often the worker looks at it.
    job_poll_interval_seconds: int = 30
    job_batch_size: int = 50

    # Where task reminders are emailed; empty keeps them as DEV ONLY logs.
    reminder_email: str = ""

    # Limits
    max_file_size_mb: int = 50
    max_upload_pages: int = 500

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def split_allowed_origins(cls, v: object) -> object:
        # Accept a plain comma-separated string from .env (not only JSON).
        if isinstance(v, str) and not v.strip().startswith("["):
            return [item.strip() for item in v.split(",") if item.strip()]
        return v

    @field_validator("secret_key")
    @classmethod
    def secret_key_must_not_be_empty(cls, v: str) -> str:
        if not v or v.strip() == "":
            raise ValueError(
                "SECRET_KEY is required and must not be empty. "
                "Set it in your .env file."
            )
        if len(v) < 32:
            raise ValueError(
                "SECRET_KEY must be at least 32 characters long."
            )
        return v

    @field_validator("database_url")
    @classmethod
    def database_url_must_not_be_empty(cls, v: str) -> str:
        if not v or v.strip() == "":
            raise ValueError(
                "DATABASE_URL is required. "
                "Set it in your .env file."
            )
        return v


def get_settings() -> Settings:
    return Settings()
