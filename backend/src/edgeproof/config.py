"""Environment-backed application settings."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Settings loaded from environment variables and an optional local `.env` file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="EDGE_",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "EdgeProof"
    environment: str = "development"
    log_level: str = "INFO"
    database_url: str = "sqlite:///./data/edgeproof.db"
    log_json: bool = True
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3.5:4b"
    ollama_context_window: int = 4096
    ollama_timeout_seconds: float = 300.0
    agent_approval_token: SecretStr | None = None
    audit_journal_path: Path = Path("./data/audit-journal.jsonl")
    audit_journal_max_bytes: int = 64 * 1024 * 1024

    @property
    def normalized_log_level(self) -> int:
        """Return the configured standard-library logging level."""
        import logging

        level = logging.getLevelName(self.log_level.upper())
        if not isinstance(level, int):
            raise ValueError(f"Unsupported log level: {self.log_level}")
        return level


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()
