"""Token + rough USD cost tracker. Surfaced in the dashboard footer.

Prices are an approximation — the dashboard label says "estimated". v4 (outcome
learning) will tighten this with real billing data if needed.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

# Approximate USD per 1K tokens. Updated when Google publishes new pricing.
# Default to a conservative upper bound so we don't under-report cost.
_PRICE_PER_1K_INPUT = {
    "gemini-2.5-pro": 0.00125,
    "gemini-2.5-flash": 0.000075,
}
_PRICE_PER_1K_OUTPUT = {
    "gemini-2.5-pro": 0.005,
    "gemini-2.5-flash": 0.0003,
}


class CostBudgetExceeded(RuntimeError):
    """Raised when the per-session LLM call cap is reached — a runaway-loop backstop."""


@dataclass
class CostTracker:
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    calls: int = 0
    max_calls: int | None = None
    by_model: dict[str, dict[str, int]] = field(
        default_factory=lambda: defaultdict(lambda: {"in": 0, "out": 0, "calls": 0})
    )

    def check_budget(self) -> None:
        """Raise if the session already made `max_calls` calls (None = unlimited)."""
        if self.max_calls is not None and self.calls >= self.max_calls:
            raise CostBudgetExceeded(
                f"per-session LLM call cap reached ({self.max_calls} calls)"
            )

    def record(self, model: str, input_tokens: int, output_tokens: int) -> None:
        self.total_input_tokens += input_tokens
        self.total_output_tokens += output_tokens
        self.calls += 1
        self.by_model[model]["in"] += input_tokens
        self.by_model[model]["out"] += output_tokens
        self.by_model[model]["calls"] += 1

    @property
    def estimated_usd(self) -> float:
        usd = 0.0
        for model, counts in self.by_model.items():
            in_price = _PRICE_PER_1K_INPUT.get(model, 0.001)
            out_price = _PRICE_PER_1K_OUTPUT.get(model, 0.003)
            usd += (counts["in"] / 1000.0) * in_price
            usd += (counts["out"] / 1000.0) * out_price
        return round(usd, 4)

    def reset(self) -> None:
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.calls = 0
        self.by_model = defaultdict(lambda: {"in": 0, "out": 0, "calls": 0})
