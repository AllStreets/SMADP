from datetime import UTC, datetime
from pathlib import Path

import pytest

from smadp.autopilot.budget import (
    BudgetState,
    can_enqueue,
    load_budget,
    record_run_actual,
    save_budget,
)
from smadp.autopilot.config import AutopilotConfig
from smadp.llm.pricing import estimate_cost_usd


def test_loads_default_when_missing(tmp_path: Path) -> None:
    state = load_budget(tmp_path / "budget.json")
    assert state.runs_today == 0
    assert state.dollars_today == 0.0


def test_round_trips(tmp_path: Path) -> None:
    p = tmp_path / "budget.json"
    # Use today's date so the lazy daily-reset in load_budget doesn't fire.
    state = BudgetState(date=_today(), runs_today=3, dollars_today=1.25)
    save_budget(p, state)
    loaded = load_budget(p)
    assert loaded == state


def test_daily_reset(tmp_path: Path) -> None:
    """A loaded state with yesterday's date resets to zero on access."""
    p = tmp_path / "budget.json"
    save_budget(p, BudgetState(date="2025-01-01", runs_today=99, dollars_today=99.0))
    state = load_budget(p)
    assert state.runs_today == 0
    assert state.dollars_today == 0.0


def test_can_enqueue_blocks_at_run_cap(tmp_path: Path) -> None:
    state = BudgetState(date=_today(), runs_today=10, dollars_today=0.5)
    cfg = AutopilotConfig(runs_per_day=10, dollars_per_day=5.0)
    assert can_enqueue(state, cfg, expected_cost=0.10) is False


def test_can_enqueue_blocks_at_dollar_cap(tmp_path: Path) -> None:
    state = BudgetState(date=_today(), runs_today=2, dollars_today=4.95)
    cfg = AutopilotConfig(runs_per_day=10, dollars_per_day=5.00)
    assert can_enqueue(state, cfg, expected_cost=0.10) is False


def test_can_enqueue_allows_within_caps(tmp_path: Path) -> None:
    state = BudgetState(date=_today(), runs_today=1, dollars_today=1.0)
    cfg = AutopilotConfig(runs_per_day=10, dollars_per_day=5.0)
    assert can_enqueue(state, cfg, expected_cost=0.10) is True


def test_cap_triggers_on_estimated_token_cost(tmp_path: Path) -> None:
    """Spend recorded from token usage accumulates until the dollar cap blocks."""
    p = tmp_path / "budget.json"
    cfg = AutopilotConfig(runs_per_day=200, dollars_per_day=1.0)
    # 100k in + 50k out on the default (unlisted-model) price = $0.75 per call.
    cost = estimate_cost_usd({"input_tokens": 100_000, "output_tokens": 50_000})
    assert cost == pytest.approx(0.75)

    assert can_enqueue(load_budget(p), cfg, expected_cost=cost) is True
    record_run_actual(p, dollars=cost)
    assert can_enqueue(load_budget(p), cfg, expected_cost=cost) is False


def test_estimate_cost_none_without_usage() -> None:
    assert estimate_cost_usd(None) is None
    assert estimate_cost_usd({"input_tokens": 0, "output_tokens": 0}) is None


def test_record_run_actual_increments(tmp_path: Path) -> None:
    p = tmp_path / "budget.json"
    save_budget(p, BudgetState(date=_today(), runs_today=2, dollars_today=1.0))
    record_run_actual(p, dollars=0.50)
    state = load_budget(p)
    assert state.runs_today == 3
    assert state.dollars_today == 1.50


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")
