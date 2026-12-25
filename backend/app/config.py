"""Settings, read from environment variables or backend/.env. Nothing else names a model."""

from functools import cache
from pathlib import Path
from typing import Literal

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

    # Limits for one question asked of the agent. It stops at the first one it reaches.
    agent_max_steps: int = 8  # model calls
    agent_max_tool_calls: int = 20
    agent_reply_tokens: int = 4000  # for one step, including any hidden reasoning
    agent_max_tokens: int = 80_000  # in and out, over all steps
    agent_max_cost: float = 0.01  # US dollars
    agent_max_seconds: float = 120

    # "qdrant" searches the vector database. "files" is the original in-memory search, kept to
    # compare against.
    search_backend: Literal["qdrant", "files"] = "qdrant"
    qdrant_url: str = "http://127.0.0.1:6333"
    qdrant_api_key: SecretStr = SecretStr("")  # only a hosted database needs one


@cache
def get_settings() -> Settings:
    return Settings()
