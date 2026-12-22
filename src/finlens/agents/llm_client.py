"""OpenAI-compatible two-tier LLM client (DeepSeek V4.1 default) with LLMOps telemetry & Replay mode."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, TypeVar

from openai import AsyncOpenAI
from pydantic import BaseModel

from finlens.config import Settings
from finlens.domain.schemas import LLMCallRecord
from finlens.storage.llmops_repo import LLMOpsRepository

T = TypeVar("T", bound=BaseModel)
ModelTier = Literal["fast", "strong"]

# USD per 1M tokens: (input, output)
_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    # Off-peak, from https://api-docs.deepseek.com/quick_start/pricing on 2026-12-22
    "deepseek-flash": (0.15, 0.60),
    "deepseek-v4-pro": (0.66, 1.98),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "qwen-flash": (0.05, 0.20),
    "qwen-plus": (0.40, 1.20),
}
_CACHED_INPUT_PER_1M = {"deepseek-flash": 0.003, "deepseek-v4-pro": 0.022}
_PEAK_HOURS_UTC = (range(1, 4), range(6, 10))


def deepseek_price_factor(at: datetime) -> int:
    """2 in DeepSeek's peak hours, else 1.

    Chinese public holidays are off-peak all day, which is not known here: on those days the
    estimate is too high.
    """
    at = at.astimezone(UTC)
    return 2 if at.weekday() < 5 and any(at.hour in hours for hours in _PEAK_HOURS_UTC) else 1


def estimate_llm_cost_usd(
    model: str, prompt_tokens: int, completion_tokens: int, *, at: datetime, cached_tokens: int = 0
) -> float:
    """What a call made at `at` costs by the published prices. `cached_tokens` are in the prompt."""
    known = next((name for name in _MODEL_PRICING_PER_1M if name in model.lower()), "")
    in_rate, out_rate = _MODEL_PRICING_PER_1M.get(known, (0.30, 1.00))
    cost = (
        (prompt_tokens - cached_tokens) * in_rate
        + cached_tokens * _CACHED_INPUT_PER_1M.get(known, in_rate)
        + completion_tokens * out_rate
    )
    factor = deepseek_price_factor(at) if known in _CACHED_INPUT_PER_1M else 1
    return round(cost * factor / 1_000_000.0, 6)


def extract_json_object(raw_text: str) -> str:
    """Extract a clean JSON object string from raw LLM output (handles markdown code fences)."""
    text = raw_text.strip()
    # A bare object is taken as is: backticks inside it are string content, not a fence
    if not text.startswith("{"):
        if "```json" in text:
            text = text.split("```json", 1)[1].split("```", 1)[0].strip()
        elif "```" in text:
            text = text.split("```", 1)[1].split("```", 1)[0].strip()

    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        return text[first_brace : last_brace + 1]
    return text


# One output cap with or without thinking: the JSON retry disables thinking because a long answer
# exhausted the budget, so a smaller cap there truncates the very memo it is meant to recover.
MAX_OUTPUT_TOKENS = 16384


class LLMClient(Protocol):
    """Protocol for structured and free-text LLM calls with telemetry capture."""

    @property
    def call_records(self) -> list[LLMCallRecord]: ...

    async def complete_json(
        self,
        *,
        run_id: str,
        node_name: str,
        tier: ModelTier,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
    ) -> T: ...


class OpenAICompatLLMClient:
    """Async OpenAI-compatible client supporting DeepSeek V4.1 thinking controls and LLMOps logging."""

    def __init__(
        self,
        *,
        settings: Settings,
        llmops_repo: LLMOpsRepository | None = None,
    ) -> None:
        self._settings = settings
        self._repo = llmops_repo
        self._client: AsyncOpenAI | None = None
        self._records: deque[LLMCallRecord] = deque(maxlen=500)

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            if not self._settings.llm_api_key.strip():
                raise ValueError("LLM_API_KEY is required for live LLM calls.")
            self._client = AsyncOpenAI(
                api_key=self._settings.llm_api_key.strip(),
                base_url=self._settings.llm_base_url.strip(),
                timeout=90.0,
            )
        return self._client

    @property
    def call_records(self) -> list[LLMCallRecord]:
        return list(self._records)

    def _resolve_model_and_effort(self, tier: ModelTier) -> tuple[str, str]:
        if tier == "fast":
            return self._settings.llm_fast_model, self._settings.llm_fast_reasoning_effort
        return self._settings.llm_strong_model, self._settings.llm_strong_reasoning_effort

    async def _record_call(self, record: LLMCallRecord) -> None:
        self._records.append(record)
        if self._repo is not None:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(self._repo.log_call, record)

    async def _invoke(
        self,
        *,
        run_id: str,
        node_name: str,
        tier: ModelTier,
        system_prompt: str,
        user_prompt: str,
        force_disable_thinking: bool = False,
    ) -> str:
        model, effort = self._resolve_model_and_effort(tier)
        is_deepseek = (
            "deepseek" in self._settings.llm_base_url.lower() or "deepseek" in model.lower()
        )
        thinking_enabled = (not force_disable_thinking) and (effort != "none")

        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        if is_deepseek:
            # DeepSeek V4/V4.1 API: thinking mode ignores temperature; configure explicitly
            kwargs["extra_body"] = {
                "thinking": {"type": "enabled" if thinking_enabled else "disabled"}
            }
            if thinking_enabled:
                kwargs["reasoning_effort"] = effort
            else:
                kwargs["temperature"] = 0.1
                kwargs["response_format"] = {"type": "json_object"}
        else:
            kwargs["temperature"] = 0.1
            kwargs["response_format"] = {"type": "json_object"}

        t0, called_at = time.perf_counter(), datetime.now(UTC)
        try:
            resp = await self._get_client().chat.completions.create(**kwargs)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            content = resp.choices[0].message.content or ""
            usage = resp.usage
            p_tok = int(usage.prompt_tokens) if usage and usage.prompt_tokens else 0
            c_tok = int(usage.completion_tokens) if usage and usage.completion_tokens else 0
            # DeepSeek's own field: the part of the prompt it had in its cache
            cached = int(getattr(usage, "prompt_cache_hit_tokens", None) or 0)
            await self._record_call(
                LLMCallRecord(
                    run_id=run_id,
                    node_name=node_name,
                    provider="deepseek" if is_deepseek else "openai_compat",
                    model=model,
                    tier=tier,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    latency_ms=latency_ms,
                    estimated_cost_usd=estimate_llm_cost_usd(
                        model, p_tok, c_tok, at=called_at, cached_tokens=min(cached, p_tok)
                    ),
                    status="ok",
                    created_at=datetime.now(UTC),
                )
            )
            return content
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            await self._record_call(
                LLMCallRecord(
                    run_id=run_id,
                    node_name=node_name,
                    provider="deepseek" if is_deepseek else "openai_compat",
                    model=model,
                    tier=tier,
                    prompt_tokens=0,
                    completion_tokens=0,
                    latency_ms=latency_ms,
                    estimated_cost_usd=0.0,
                    status="error",
                    error_message=str(exc)[:300],
                    created_at=datetime.now(UTC),
                )
            )
            raise

    async def complete_json(
        self,
        *,
        run_id: str,
        node_name: str,
        tier: ModelTier,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
    ) -> T:
        schema_json = json.dumps(response_model.model_json_schema(), ensure_ascii=False)
        augmented_system = (
            f"{system_prompt}\n\n"
            "Return ONLY a valid JSON object strictly matching this JSON Schema "
            "(no extra keys, no surrounding prose):\n"
            f"{schema_json}"
        )
        raw = await self._invoke(
            run_id=run_id,
            node_name=node_name,
            tier=tier,
            system_prompt=augmented_system,
            user_prompt=user_prompt,
        )
        cleaned = extract_json_object(raw)
        try:
            return response_model.model_validate_json(cleaned)
        except Exception:
            # Fallback retry with thinking disabled + strict json_object mode if CoT exhausted tokens
            retry_raw = await self._invoke(
                run_id=run_id,
                node_name=f"{node_name}_json_retry",
                tier="fast",
                system_prompt=augmented_system,
                user_prompt=user_prompt,
                force_disable_thinking=True,
            )
            return response_model.model_validate_json(extract_json_object(retry_raw))


class ReplayLLMClient:
    """Deterministic $0 offline LLM client for unit testing and fault-injection replay."""

    def __init__(
        self,
        responder: Callable[[str, ModelTier, str], str],
        *,
        model_name: str = "replay-deepseek-flash",
    ) -> None:
        self._responder = responder
        self._model_name = model_name
        self._records: list[LLMCallRecord] = []

    @property
    def call_records(self) -> list[LLMCallRecord]:
        return list(self._records)

    def _log(self, run_id: str, node_name: str, tier: ModelTier) -> None:
        self._records.append(
            LLMCallRecord(
                run_id=run_id,
                node_name=node_name,
                provider="replay",
                model=self._model_name,
                tier=tier,
                prompt_tokens=100,
                completion_tokens=80,
                latency_ms=1.0,
                estimated_cost_usd=0.0,
                status="replayed",
                created_at=datetime.now(UTC),
            )
        )

    async def complete_json(
        self,
        *,
        run_id: str,
        node_name: str,
        tier: ModelTier,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
    ) -> T:
        self._log(run_id, node_name, tier)
        raw = self._responder(node_name, tier, user_prompt)
        cleaned = extract_json_object(raw)
        return response_model.model_validate_json(cleaned)
