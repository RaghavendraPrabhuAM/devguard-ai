"""Text embeddings for RAG.

- GeminiEmbedder: `gemini-embedding-001` truncated to 768 dimensions (matches vector(768)).
- HashingEmbedder: a deterministic, offline bag-of-words embedding used when no Gemini key is
  configured (and in tests). It only matches shared words, not meaning, so retrieval is
  weaker; every chunk records which embedder made it and we never compare vectors from
  different embedders.
"""

import hashlib
import logging
import math
import re
import time
from typing import Literal, Protocol

from app.core.config import Settings
from app.models.audit import EMBEDDING_DIM

logger = logging.getLogger(__name__)

Task = Literal["document", "query"]


class Embedder(Protocol):
    name: str
    dim: int
    min_score: float  # cosine similarity below this is "not relevant"

    def embed(self, texts: list[str], task: Task) -> list[list[float]]: ...


def _normalise(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


_WORD = re.compile(r"[a-z][a-z0-9_]{1,}")
_STOP = frozenset(
    "the and for with that this from are was were you your use used using not can into "
    "when then than but all any its it's has have had will should must may".split()
)


class HashingEmbedder:
    name = "hashing-v1"
    dim = EMBEDDING_DIM
    min_score = 0.08

    def embed(self, texts: list[str], task: Task) -> list[list[float]]:
        return [self._one(t) for t in texts]

    def _one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        words = [w for w in _WORD.findall(text.lower()) if w not in _STOP]
        terms = words + [f"{a} {b}" for a, b in zip(words, words[1:], strict=False)]
        counts: dict[str, int] = {}
        for term in terms:
            counts[term] = counts.get(term, 0) + 1
        for term, n in counts.items():
            h = int.from_bytes(hashlib.blake2b(term.encode(), digest_size=8).digest(), "big")
            vec[h % self.dim] += (1 if (h >> 32) & 1 else -1) * (1 + math.log(n))
        return _normalise(vec)


class GeminiEmbedder:
    dim = EMBEDDING_DIM
    min_score = 0.6
    batch = 100

    def __init__(self, api_key: str, model: str, max_attempts: int = 4, sleep=time.sleep):
        from google import genai

        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.name = f"gemini:{model}:{self.dim}"
        self.max_attempts = max_attempts
        self.sleep = sleep

    def embed(self, texts: list[str], task: Task) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch):
            out.extend(self._call(texts[i : i + self.batch], task))
        return out

    def _call(self, texts: list[str], task: Task) -> list[list[float]]:
        from google.genai import errors, types

        config = types.EmbedContentConfig(
            output_dimensionality=self.dim,
            task_type="RETRIEVAL_DOCUMENT" if task == "document" else "RETRIEVAL_QUERY",
        )
        for attempt in range(1, self.max_attempts + 1):
            try:
                resp = self.client.models.embed_content(
                    model=self.model, contents=texts, config=config
                )
                # Truncated (768-d) Gemini vectors are not unit length: normalise them.
                return [_normalise(list(e.values)) for e in resp.embeddings]
            except errors.APIError as exc:
                if exc.code not in (408, 429, 500, 502, 503, 504) or attempt == self.max_attempts:
                    raise
                delay = min(2**attempt, 20)
                logger.info("Embedding retry %s in %ss (%s)", attempt, delay, exc.code)
                self.sleep(delay)
        raise AssertionError("unreachable")


def build_embedder(settings: Settings) -> Embedder:
    if settings.gemini_api_key:
        return GeminiEmbedder(settings.gemini_api_key.get_secret_value(), settings.embedding_model)
    return HashingEmbedder()
