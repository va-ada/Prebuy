"""Wrapper around google-genai with structured outputs, retries, and cost tracking.

Every LLM call in prebuy goes through `Gemini.generate(...)`. Prompt content is
never logged (privacy) — only model name, token counts, and elapsed ms.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Literal, TypeVar

import httpx
from pydantic import BaseModel
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from app.llm.cost import CostTracker
from app.logging_setup import get_logger

logger = get_logger(__name__)

T = TypeVar("T", bound=BaseModel)

_DEFAULT_SYSTEM_INSTRUCTION = (
    "You are prebuy, a personal pre-purchase advisor. "
    "Never invent facts. If the user profile is missing information you need, "
    "say so via the `next_question` field or set `recommendation` to `more_info`. "
    "Return JSON only — no prose, no markdown fences. "
    "All money values are in INR (Indian Rupees). "
    "All numeric scores are integers between 0 and 100 inclusive."
)


class LLMError(RuntimeError):
    """Anything that went wrong inside the LLM wrapper after retries were exhausted."""


def _is_retryable(exc: BaseException) -> bool:
    """Retry only transient failures: network errors, 5xx, and 429 rate limits.
    Other 4xx (bad request, auth, model-not-found) won't fix themselves — fail fast."""
    if isinstance(exc, httpx.HTTPError):
        return True
    try:
        from google.genai import errors as gerrs
    except Exception:
        return False
    if isinstance(exc, gerrs.ServerError):
        return True
    unknown = getattr(gerrs, "UnknownApiResponseError", None)
    if unknown is not None and isinstance(exc, unknown):
        return True
    # Rate limiting surfaces as a 4xx ClientError with code 429.
    return isinstance(exc, gerrs.ClientError) and getattr(exc, "code", None) == 429


def _is_model_unavailable(exc: BaseException) -> bool:
    """True when a model is forbidden/missing/quota-less for this API tier — the
    signal to fall back from the reasoning model to the fast model (free tier)."""
    try:
        from google.genai import errors as gerrs
    except Exception:
        return False
    return isinstance(exc, gerrs.ClientError) and getattr(exc, "code", None) in (403, 404, 429)


class Gemini:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        model_reasoning: str = "gemini-2.5-pro",
        model_fast: str = "gemini-2.5-flash",
        client: Any = None,
        cost_tracker: CostTracker | None = None,
    ):
        self._model_reasoning = model_reasoning
        self._model_fast = model_fast
        self.cost = cost_tracker or CostTracker()
        if client is None:
            from google import genai  # imported lazily so unit tests don't need network
            client = genai.Client(api_key=api_key)
        self._client = client

    # ------------------------------------------------------------------ public --
    def generate(
        self,
        prompt: str,
        *,
        model: Literal["fast", "reasoning"] = "fast",
        response_schema: type[T] | None = None,
        system_instruction: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> T | str:
        """Run a single Gemini call.

        - If `response_schema` is set, returns an instance of that Pydantic class.
        - Otherwise returns the raw text response.
        """
        model_name = self._model_reasoning if model == "reasoning" else self._model_fast
        sysi = system_instruction or _DEFAULT_SYSTEM_INSTRUCTION
        try:
            return self._generate_with_retry(
                model_name=model_name,
                prompt=prompt,
                response_schema=response_schema,
                system_instruction=sysi,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except Exception as e:
            # Free-tier keys often can't reach gemini-2.5-pro (403/404) or have zero
            # quota for it (429). Fall back once to the fast model so the app still works.
            if (
                model == "reasoning"
                and model_name != self._model_fast
                and _is_model_unavailable(e)
            ):
                logger.warning(
                    "gemini_reasoning_unavailable_fallback",
                    extra={
                        "from_model": model_name,
                        "to_model": self._model_fast,
                        "error": type(e).__name__,
                    },
                )
                return self._generate_with_retry(
                    model_name=self._model_fast,
                    prompt=prompt,
                    response_schema=response_schema,
                    system_instruction=sysi,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            raise

    def render_prompt(self, template_name: str, **kwargs: Any) -> str:
        """Load and format a prompt template from app/llm/prompts/<name>.md.
        Uses str.format — keep templates safe by using `{{` / `}}` for literal braces.
        """
        tpl_path = Path(__file__).parent / "prompts" / f"{template_name}.md"
        tpl = tpl_path.read_text()
        return tpl.format(**kwargs)

    # ------------------------------------------------------------------ retry --
    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        retry=retry_if_exception(_is_retryable),
    )
    def _generate_with_retry(
        self,
        *,
        model_name: str,
        prompt: str,
        response_schema: type[T] | None,
        system_instruction: str,
        temperature: float,
        max_tokens: int,
    ) -> T | str:
        return self._do_generate(
            model_name=model_name,
            prompt=prompt,
            response_schema=response_schema,
            system_instruction=system_instruction,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    # ------------------------------------------------------------------ inner --
    def _do_generate(
        self,
        *,
        model_name: str,
        prompt: str,
        response_schema: type[T] | None,
        system_instruction: str,
        temperature: float,
        max_tokens: int,
    ) -> T | str:
        from google.genai import types as gtypes  # lazy import

        self.cost.check_budget()  # backstop: refuse once the per-session call cap is hit

        config_kwargs: dict[str, Any] = {
            "system_instruction": system_instruction,
            "temperature": temperature,
            "max_output_tokens": max_tokens,
        }
        if response_schema is not None:
            config_kwargs["response_mime_type"] = "application/json"
            config_kwargs["response_schema"] = response_schema

        config = gtypes.GenerateContentConfig(**config_kwargs)
        start = time.monotonic()
        try:
            response = self._client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=config,
            )
        except Exception as e:
            elapsed_ms = int((time.monotonic() - start) * 1000)
            logger.warning(
                "gemini_call_error",
                extra={"model": model_name, "elapsed_ms": elapsed_ms, "error": type(e).__name__},
            )
            raise

        elapsed_ms = int((time.monotonic() - start) * 1000)
        usage = getattr(response, "usage_metadata", None)
        in_tokens = getattr(usage, "prompt_token_count", 0) or 0
        out_tokens = getattr(usage, "candidates_token_count", 0) or 0
        self.cost.record(model_name, in_tokens, out_tokens)
        logger.info(
            "gemini_call_ok",
            extra={
                "model": model_name,
                "elapsed_ms": elapsed_ms,
                "in_tokens": in_tokens,
                "out_tokens": out_tokens,
                "schema": response_schema.__name__ if response_schema else None,
            },
        )

        if response_schema is None:
            return getattr(response, "text", "") or ""

        parsed = getattr(response, "parsed", None)
        if parsed is None:
            # Fallback: parse JSON text into the schema ourselves.
            text = getattr(response, "text", "") or ""
            if not text:
                raise LLMError("gemini returned no text and no parsed object")
            try:
                return response_schema.model_validate_json(text)
            except Exception as e:
                raise LLMError(f"could not parse gemini response into {response_schema.__name__}: {e}") from e
        return parsed
