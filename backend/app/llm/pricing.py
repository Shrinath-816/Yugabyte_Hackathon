"""LLM token pricing calculation for Google Gemini (P2.4)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.llm.provider import LLMCall


def cost_usd(call: LLMCall, prices: dict[str, tuple[float, float]]) -> float:
    """Compute call cost in USD including Gemini context-cache read multiplier.

    Note: call.input_tokens must be non-cached input tokens (prompt - cached),
    and call.output_tokens includes thinking/reasoning tokens billed at output rate.
    prices maps model_id -> (input_usd_per_mtok, output_usd_per_mtok).
    """
    p_in, p_out = prices[call.model]
    billable_in = (
        call.input_tokens
        + call.cache_write_tokens
        + call.cache_read_tokens * 0.1
    )
    return (billable_in * p_in + call.output_tokens * p_out) / 1_000_000
