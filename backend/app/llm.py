"""The one place that talks to a language model, through OpenRouter's OpenAI-style API."""

import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache

import httpx
import openai

from app.config import get_settings


class LLMError(Exception):
    """A model call failed. The message is safe to show to the user."""

    cost: float | None = None  # US dollars. None: the call may have cost something


class NotCharged(LLMError):
    """The model never ran, so the money set aside for the call can go back."""

    cost = 0.0


class KeyRefused(NotCharged):
    """OpenRouter does not accept our key, or its credit is used up. Asking again cannot help."""


class NoProvider(NotCharged):
    """No company that may see the text is free. We wait, and never use one that keeps it."""


class NoReply(LLMError):
    """The model answered with nothing, or was cut off. Asking again may work."""

    def __init__(self, message: str, reply: "Reply | None" = None):
        super().__init__(message)
        self.reply = reply  # what did arrive, because it is paid for all the same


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
    max_tokens: int | None = None,
    picture: str = "",
) -> Reply:
    """`picture` is a PNG in base64, for a model that accepts pictures."""
    model = model or get_settings().llm_model
    max_tokens = max_tokens or get_settings().llm_reply_tokens
    client = client or make_client()
    content = [{"type": "text", "text": message}]
    if picture:
        address = {"url": f"data:image/png;base64,{picture}"}
        content.append({"type": "image_url", "image_url": address})
    started = time.perf_counter()
    with clear_errors(model, "LLM_MODEL"):
        response = in_time(
            lambda: client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": content if picture else message},
                ],
                max_tokens=max_tokens,
                extra_body=provider_rule(),
            )
        )

    usage = response.usage
    choice = response.choices[0] if response.choices else None
    reply = Reply(
        text=((choice and choice.message.content) or "").strip(),
        model=response.model,
        provider=getattr(response, "provider", None),
        input_tokens=usage.prompt_tokens if usage else 0,
        output_tokens=usage.completion_tokens if usage else 0,
        cost=getattr(usage, "cost", None),
        seconds=time.perf_counter() - started,
    )
    # Checked first: hidden reasoning can use up the limit and leave an empty reply.
    if choice and choice.finish_reason == "length":
        raise NoReply("The model ran out of room before it finished. Please ask again.", reply)
    if not reply.text:
        raise NoReply("The model sent back an empty reply. Please ask again.", reply)
    return reply


def make_client() -> openai.OpenAI:
    settings = get_settings()
    key = settings.openrouter_api_key.get_secret_value()
    if not key:
        raise KeyRefused("OPENROUTER_API_KEY is missing from the settings.")
    return shared_client(key, settings.llm_base_url, settings.llm_timeout_seconds)


@cache
def shared_client(key: str, address: str, seconds: float) -> openai.OpenAI:
    """One for all calls. The second call of a question then uses the same open connection."""
    return openai.OpenAI(api_key=key, base_url=address, timeout=seconds)


def provider_rule() -> dict:
    """OpenRouter's own options. Without them, any company that runs the model may get the text.

    zdr is "zero data retention". See openrouter.ai/docs/guides/routing/provider-selection
    """
    if not get_settings().private_providers_only:
        return {}
    return {"provider": {"zdr": True, "data_collection": "deny"}}


def in_time[T](call: Callable[[], T]) -> T:
    """Give up on a call after the time limit, whatever it is doing.

    The client's own limit starts again with every retry, so one call could take three minutes.
    """
    runner = ThreadPoolExecutor(1)
    try:
        return runner.submit(call).result(get_settings().llm_timeout_seconds)
    except TimeoutError as error:
        raise LLMError("The model took too long to reply. Please ask again.") from error
    finally:
        runner.shutdown(wait=False)


@contextmanager
def clear_errors(model: str, setting: str) -> Iterator[None]:
    """Turn the client's errors into messages that say what to fix."""
    try:
        yield
    except openai.APITimeoutError as error:
        raise LLMError("OpenRouter took too long to reply. Try again.") from error
    except openai.APIConnectionError as error:
        # A connection that was lost later may have cost something.
        kind = NotCharged if isinstance(error.__cause__, httpx.ConnectError) else LLMError
        raise kind("Could not connect. Check your internet and LLM_BASE_URL.") from error
    except openai.APIStatusError as error:
        no_match = error.status_code == 404 and "policy" in str(error).lower()
        if provider_rule() and (error.status_code in (429, 503) or no_match):
            raise NoProvider(
                f"No company that keeps nothing is free to run '{model}'. Wait a moment and try again."
            ) from error
        kind = NotCharged if error.status_code in (404, 429) else LLMError
        over_its_limit = error.status_code == 403 and "key_limit" in str(error.body)
        if error.status_code in (401, 402) or over_its_limit:
            kind = KeyRefused
        raise kind(explain(error, model, setting)) from error


def explain(error: openai.APIStatusError, model: str, setting: str) -> str:
    known = {
        401: "OpenRouter rejected the API key. Check OPENROUTER_API_KEY in the settings.",
        402: "Your OpenRouter account is out of credits.",
        403: "OpenRouter refused the call. The key may have reached its own credit limit.",
        404: f"OpenRouter has no available model called '{model}'. Check {setting}.",
        429: "Too many requests. Wait a moment and try again.",
    }
    if error.status_code == 400 and "model" in str(error).lower():
        return known[404]
    return known.get(error.status_code, f"The model call failed (HTTP {error.status_code}).")
