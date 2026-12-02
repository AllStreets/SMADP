"""Tests for the shared triage_urgency helper."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from smadp.autopilot.planners.triage_order import triage_urgency


class _StubModel:
    def __init__(self, band: str, uncertainty: float) -> None:
        self._pred = SimpleNamespace(band=band, uncertainty=uncertainty)
        self.calls: list[tuple[Any, Any]] = []

    def predict(self, pa: Any, pb: Any) -> Any:
        self.calls.append((pa, pb))
        return self._pred


def _profile(slug: str) -> dict[str, Any]:
    return {
        "slug": slug,
        "name": slug.title(),
        "vendor": {"type": "company", "handle": slug},
        "source_type": "open-source",
        "category": "coding-agent",
        "verification": {
            "status": "unverified",
            "verified_at": "2026-01-01T00:00:00Z",
            "method": "auto-only",
        },
        "first_seen_at": "2026-01-01T00:00:00Z",
        "last_refreshed_at": "2026-01-01T00:00:00Z",
    }


@pytest.mark.parametrize(
    ("band", "weight"),
    [("safe", 0.0), ("low", 0.3), ("medium", 0.7), ("high", 1.0)],
)
def test_band_weight_plus_uncertainty(band: str, weight: float) -> None:
    model = _StubModel(band, 0.25)
    result = triage_urgency(model, _profile("alpha"), _profile("beta"))  # type: ignore[arg-type]
    assert result == pytest.approx(weight + 0.25)


def test_unknown_band_counts_as_zero_weight() -> None:
    model = _StubModel("mystery", 0.4)
    result = triage_urgency(model, _profile("alpha"), _profile("beta"))  # type: ignore[arg-type]
    assert result == pytest.approx(0.4)


def test_invalid_p1_returns_neutral_without_predict() -> None:
    model = _StubModel("high", 0.5)
    assert triage_urgency(model, {}, _profile("beta")) == 1.0  # type: ignore[arg-type]
    assert model.calls == []


def test_invalid_p2_returns_neutral_without_predict() -> None:
    model = _StubModel("high", 0.5)
    assert triage_urgency(model, _profile("alpha"), {}) == 1.0  # type: ignore[arg-type]
    assert model.calls == []


def test_valid_pair_calls_predict_once() -> None:
    model = _StubModel("low", 0.1)
    triage_urgency(model, _profile("alpha"), _profile("beta"))  # type: ignore[arg-type]
    assert len(model.calls) == 1
    pa, pb = model.calls[0]
    assert (pa.slug, pb.slug) == ("alpha", "beta")
