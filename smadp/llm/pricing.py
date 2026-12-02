"""Token-based cost estimation for LLM calls.

Prices are USD per one million tokens. They are estimates used to enforce the
autopilot daily dollar cap, not billing figures.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class ModelPrice:
    input_per_mtok: float
    output_per_mtok: float
    cached_input_per_mtok: float


# Used for any model not listed below. Deliberately on the high side so an
# unknown model over-counts spend rather than under-counts it.
DEFAULT_PRICE = ModelPrice(input_per_mtok=2.50, output_per_mtok=10.00, cached_input_per_mtok=1.25)

PRICES: dict[str, ModelPrice] = {
    "gpt-5.4-mini": ModelPrice(
        input_per_mtok=0.75, output_per_mtok=4.50, cached_input_per_mtok=0.075
    ),
}


def estimate_cost_usd(usage: Mapping[str, int] | None, model: str | None = None) -> float | None:
    """Estimate dollars from a usage mapping (as ``StructuredCallResult.usage``).

    Returns ``None`` when no usage was reported (missing, or zero tokens), so
    callers can fall back to a flat estimate instead of recording $0.
    """
    if not usage:
        return None
    try:
        total_in = int(usage.get("input_tokens", 0) or 0)
        out = int(usage.get("output_tokens", 0) or 0)
        cached = int(usage.get("cache_read_input_tokens", 0) or 0)
    except (TypeError, ValueError):
        return None
    if total_in <= 0 and out <= 0:
        return None
    cached = min(max(cached, 0), total_in)
    fresh = total_in - cached
    price = PRICES.get(model or "", DEFAULT_PRICE)
    dollars = (
        fresh * price.input_per_mtok
        + cached * price.cached_input_per_mtok
        + out * price.output_per_mtok
    ) / 1_000_000
    return round(dollars, 6)
