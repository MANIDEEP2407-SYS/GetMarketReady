"""Prices per million tokens, used to enforce each audit's model budget.

From Anthropic's published rates (Claude API skill, cached 2026-11-03). An unknown model is
charged at the highest listed rate, so budgets err towards stopping early.
"""

from decimal import Decimal

PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "claude-opus-5-5": (Decimal("4"), Decimal("20")),
    "claude-opus-5": (Decimal("5"), Decimal("25")),
    "claude-opus-4-8": (Decimal("5"), Decimal("25")),
    "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
    "claude-sonnet-5": (Decimal("2"), Decimal("10")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
}
_HIGHEST = (Decimal("10"), Decimal("50"))
_MILLION = Decimal(1_000_000)


def cost(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    input_price, output_price = PRICES.get(model, _HIGHEST)
    return (input_tokens * input_price + output_tokens * output_price) / _MILLION


def worst_case(model: str, input_tokens: int, max_output_tokens: int) -> Decimal:
    # A fallback model may serve the request; charge whichever listed rate is higher.
    rates = [PRICES.get(model, _HIGHEST), PRICES["claude-opus-4-8"]]
    return max(cost_with(r, input_tokens, max_output_tokens) for r in rates)


def cost_with(rate: tuple[Decimal, Decimal], input_tokens: int, output_tokens: int) -> Decimal:
    return (input_tokens * rate[0] + output_tokens * rate[1]) / _MILLION
