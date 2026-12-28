"""LLM access behind one small interface, so agents don't care which provider is used.

- GeminiLLM: the real thing (google-genai SDK, JSON-schema structured output, retries).
- No API key -> agents fall back to deterministic heuristics and label every result
  model="simulated-heuristics" so nobody mistakes it for AI output.
- Tests pass a FakeLLM implementing the same protocol.
"""

import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ValidationError

from app.core.config import Settings

logger = logging.getLogger(__name__)


class LLMError(Exception):
    pass


@dataclass
class LLMResponse[T: BaseModel]:
    parsed: T
    model: str
    input_tokens: int
    output_tokens: int
    attempts: int


class LLM(Protocol):
    model: str

    def generate[T: BaseModel](
        self, *, system: str, prompt: str, schema: type[T], agent: str
    ) -> LLMResponse[T]: ...


class GeminiLLM:
    RETRYABLE_CODES = {408, 429, 500, 502, 503, 504}

    def __init__(
        self,
        api_key: str,
        model: str,
        temperature: float = 0.1,
        max_output_tokens: int = 8192,
        max_attempts: int = 8,  # Gemini is often briefly unavailable (5xx); waits up to ~90s
        sleep: Callable[[float], None] = time.sleep,
        client=None,
    ) -> None:
        from google import genai

        self._client = client or genai.Client(api_key=api_key)
        self.model = model
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens
        self._max_attempts = max_attempts
        self._sleep = sleep

    def generate[T: BaseModel](
        self, *, system: str, prompt: str, schema: type[T], agent: str
    ) -> LLMResponse[T]:
        from google.genai import errors, types

        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=self._temperature,
            max_output_tokens=self._max_output_tokens,
            response_mime_type="application/json",
            response_schema=schema,
        )
        last_error: Exception | None = None
        for attempt in range(1, self._max_attempts + 1):
            try:
                resp = self._client.models.generate_content(
                    model=self.model, contents=prompt, config=config
                )
                parsed = resp.parsed if isinstance(resp.parsed, schema) else None
                if parsed is None:
                    parsed = schema.model_validate_json(resp.text or "")
                usage = resp.usage_metadata
                return LLMResponse(
                    parsed=parsed,
                    model=self.model,
                    input_tokens=(usage.prompt_token_count or 0) if usage else 0,
                    output_tokens=(usage.candidates_token_count or 0) if usage else 0,
                    attempts=attempt,
                )
            except errors.APIError as exc:
                last_error = exc
                if getattr(exc, "code", None) not in self.RETRYABLE_CODES:
                    raise LLMError(f"Gemini API error {exc.code}") from exc
            except (ValidationError, ValueError) as exc:  # malformed JSON: retry once more
                last_error = exc
            if attempt < self._max_attempts:
                delay = min(2**attempt, 20) + random.uniform(0, 1)  # noqa: S311
                logger.info(
                    "%s: Gemini retry %d in %.1fs (%s)",
                    agent,
                    attempt,
                    delay,
                    type(last_error).__name__,
                )
                self._sleep(delay)
        raise LLMError(
            f"Gemini failed after {self._max_attempts} attempts: {type(last_error).__name__}"
        )


def build_llm(settings: Settings) -> LLM | None:
    """The configured LLM, or None to use heuristics (no key = simulated mode)."""
    if settings.gemini_api_key is None:
        return None
    return GeminiLLM(
        api_key=settings.gemini_api_key.get_secret_value(),
        model=settings.gemini_model,
        temperature=settings.llm_temperature,
    )
