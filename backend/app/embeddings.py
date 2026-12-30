"""Turn text into vectors through OpenRouter, so passages can be compared by meaning."""

import logging
import time
from dataclasses import dataclass
from functools import partial

import numpy as np
import openai

from app.config import Settings, get_settings
from app.llm import LLMError, NotCharged, clear_errors, in_time, make_client, provider_rule

BATCH = 32
log = logging.getLogger("footnote")


@dataclass
class Embedded:
    vectors: np.ndarray  # one row of length 1 per text, so a dot product measures similarity
    tokens: int
    cost: float  # US dollars, as reported by OpenRouter


def embed(
    texts: list[str],
    question: bool = False,
    client: openai.OpenAI | None = None,
    settings: Settings | None = None,
) -> Embedded:
    """Set `question` for a search question: the model expects an instruction before those."""
    settings = settings or get_settings()
    client = client or make_client()
    if question:
        texts = [settings.embedding_question_prefix + text for text in texts]
    vectors, tokens, cost = [], 0, 0.0
    for start in range(0, len(texts), BATCH):
        batch, started = texts[start : start + BATCH], time.perf_counter()
        try:
            with clear_errors(settings.embedding_model, "EMBEDDING_MODEL"):
                response = in_time(
                    partial(
                        client.embeddings.create,
                        model=settings.embedding_model,
                        input=batch,
                        encoding_format="float",
                        extra_body=provider_rule(),
                    )
                )
        except NotCharged as error:
            error.cost = cost  # the batches before this one were paid for
            raise
        log.info(
            "Texts turned into vectors: %s, in %.1f s", len(batch), time.perf_counter() - started
        )
        items = sorted(response.data or [], key=lambda item: item.index)
        if len(items) != len(batch):
            raise LLMError("OpenRouter returned the wrong number of embeddings. Try again.")
        vectors += [item.embedding for item in items]
        tokens += response.usage.prompt_tokens if response.usage else 0
        cost += getattr(response.usage, "cost", None) or 0
    vectors = np.array(vectors, dtype=np.float32)
    return Embedded(vectors / np.linalg.norm(vectors, axis=1, keepdims=True), tokens, cost)
