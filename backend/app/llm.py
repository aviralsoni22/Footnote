"""The one place that talks to a language model, through OpenRouter's OpenAI-style API."""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import openai

from app.config import get_settings

MAX_REPLY_TOKENS = 2000  # includes any hidden reasoning


class LLMError(Exception):
    """A model call failed. The message is safe to show to the user."""


class NoReply(LLMError):
    """The model answered with nothing, or was cut off. Asking again may work."""


@dataclass
class Reply:
    text: str
    model: str
    provider: str | None  # the company that ran the model for OpenRouter
    input_tokens: int
    output_tokens: int
    cost: float | None  # US dollars, as reported by OpenRouter
    seconds: float


def ask_model(
    instructions: str,
    message: str,
    client: openai.OpenAI | None = None,
    model: str | None = None,
    max_tokens: int = MAX_REPLY_TOKENS,
) -> Reply:
    model = model or get_settings().llm_model
    client = client or make_client()
    started = time.perf_counter()
    with clear_errors(model, "LLM_MODEL"):
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": instructions},
                {"role": "user", "content": message},
            ],
            max_tokens=max_tokens,
        )

    usage = response.usage
    used = f" It used {usage.completion_tokens} tokens." if usage else ""
    # Checked first: hidden reasoning can use up the limit and leave an empty reply.
    if response.choices and response.choices[0].finish_reason == "length":
        raise NoReply(f"The model's reply was cut off before it finished.{used}")
    if not response.choices or not response.choices[0].message.content:
        raise NoReply(f"The model returned an empty reply. Try again or change LLM_MODEL.{used}")
    return Reply(
        text=response.choices[0].message.content.strip(),
        model=response.model,
        provider=getattr(response, "provider", None),
        input_tokens=usage.prompt_tokens if usage else 0,
        output_tokens=usage.completion_tokens if usage else 0,
        cost=getattr(usage, "cost", None),
        seconds=time.perf_counter() - started,
    )


def make_client() -> openai.OpenAI:
    settings = get_settings()
    key = settings.openrouter_api_key.get_secret_value()
    if not key:
        raise LLMError("OPENROUTER_API_KEY is missing. Add it to backend/.env.")
    return openai.OpenAI(
        api_key=key, base_url=settings.llm_base_url, timeout=settings.llm_timeout_seconds
    )


@contextmanager
def clear_errors(model: str, setting: str) -> Iterator[None]:
    """Turn the client's errors into messages that say what to fix."""
    try:
        yield
    except openai.APITimeoutError as error:
        raise LLMError("OpenRouter took too long to reply. Try again.") from error
    except openai.APIConnectionError as error:
        raise LLMError("Could not connect. Check your internet and LLM_BASE_URL.") from error
    except openai.APIStatusError as error:
        raise LLMError(explain(error, model, setting)) from error


def explain(error: openai.APIStatusError, model: str, setting: str) -> str:
    known = {
        401: "OpenRouter rejected the API key. Check OPENROUTER_API_KEY in backend/.env.",
        402: "Your OpenRouter account is out of credits.",
        404: f"OpenRouter has no available model called '{model}'. Check {setting}.",
        429: "Too many requests. Wait a moment and try again.",
    }
    if error.status_code == 400 and "model" in str(error).lower():
        return known[404]
    return known.get(error.status_code, f"The model call failed (HTTP {error.status_code}).")
