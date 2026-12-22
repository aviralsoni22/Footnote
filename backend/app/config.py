"""Settings, read from environment variables or backend/.env. Nothing else names a model."""

from functools import cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND = Path(__file__).resolve().parent.parent
DATA = BACKEND.parent / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND / ".env", env_file_encoding="utf-8-sig", extra="ignore"
    )

    openrouter_api_key: SecretStr = SecretStr("")  # SecretStr prints as ***, so logs stay safe
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "mistralai/mistral-5-flash"
    llm_timeout_seconds: float = 60

    # Changing the embedding model means rebuilding the index. The question prefix is the wording
    # this model expects, and a model with a short input limit needs a smaller piece size.
    embedding_model: str = "qwen/qwen3-embedding-8b"
    embedding_piece_tokens: int = 8000  # longer tables are embedded in groups of rows
    embedding_question_prefix: str = (
        "Instruct: Given a question about a company's annual report, "
        "retrieve passages that answer it\nQuery: "
    )


@cache
def get_settings() -> Settings:
    return Settings()
