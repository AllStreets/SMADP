"""CLI tests for ``smadp pending list/approve/reject`` against a tmp catalog."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from smadp.autopilot import pending as pending_mod
from smadp.autopilot.pending import PendingError, reject_one
from smadp.cli import cli
from tests.autopilot._verdict_factory import valid_verdict_json


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SMADP_REPO_ROOT", str(tmp_path))
    monkeypatch.setenv("SMADP_CATALOG", str(tmp_path / "catalog"))
    monkeypatch.setenv("SMADP_CACHE_DIR", str(tmp_path / "cache"))
    # Signing is best-effort and reads the operator's key store; keep tests hermetic.
    monkeypatch.setattr(pending_mod, "_sign_published_verdict", lambda **_: None)
    (tmp_path / "catalog" / "pending").mkdir(parents=True)
    return tmp_path


def _add(
    repo: Path,
    a: str,
    b: str,
    *,
    tier: str = "docs-only",
    confidence: float = 0.5,
    composite: float = 0.3,
    generated_at: str = "2026-06-01T00:00:00Z",
) -> str:
    data = json.loads(valid_verdict_json(a, b))
    key = data["verdict_id"]
    data.update(
        evidence_level=tier,
        confidence=confidence,
        composite_score=composite,
        generated_at=generated_at,
    )
    (repo / "catalog" / "pending" / f"{key}.json").write_text(json.dumps(data), encoding="utf-8")
    return key


def _seed(repo: Path) -> dict[str, str]:
    return {
        "aider": _add(
            repo,
            "aider",
            "autogen",
            tier="docs-only",
            confidence=0.4,
            composite=0.2,
            generated_at="2026-06-01T00:00:00Z",
        ),
        "cursor": _add(
            repo,
            "cursor",
            "devin",
            tier="sandbox-validated",
            confidence=0.9,
            composite=0.8,
            generated_at="2026-06-02T00:00:00Z",
        ),
        "goose": _add(
            repo,
            "goose",
            "zed",
            tier="docs-only",
            confidence=0.7,
            composite=0.5,
            generated_at="2026-06-03T00:00:00Z",
        ),
    }


def _invoke(*args: str):
    return CliRunner().invoke(cli, ["pending", *args])


def _listed_keys(output: str, keys: dict[str, str]) -> set[str]:
    # Table cells may wrap, so match on the unique pair slugs instead.
    return {name for name in keys if f"{name} x" in output}


def test_list_empty_queue(repo: Path) -> None:
    r = _invoke("list")
    assert r.exit_code == 0, r.output
    assert "no pending verdicts match the filter" in r.output


def test_list_shows_all_rows(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("list")
    assert r.exit_code == 0, r.output
    assert _listed_keys(r.output, keys) == {"aider", "cursor", "goose"}
    assert "3 shown" in r.output


def test_list_filter_tier(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("list", "--tier", "sandbox-validated")
    assert r.exit_code == 0, r.output
    assert _listed_keys(r.output, keys) == {"cursor"}
    assert "1 shown" in r.output


def test_list_filter_min_confidence(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("list", "--min-confidence", "0.7")
    assert r.exit_code == 0, r.output
    assert _listed_keys(r.output, keys) == {"cursor", "goose"}


def test_list_filter_max_composite(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("list", "--max-composite", "0.5")
    assert r.exit_code == 0, r.output
    assert _listed_keys(r.output, keys) == {"aider", "goose"}


def test_list_filter_pair_contains(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("list", "--pair-contains", "devin")
    assert r.exit_code == 0, r.output
    assert _listed_keys(r.output, keys) == {"cursor"}


def test_list_limit_returns_newest_first(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("list", "--limit", "2")
    assert r.exit_code == 0, r.output
    assert _listed_keys(r.output, keys) == {"goose", "cursor"}
    assert "2 shown" in r.output


def test_list_no_match_message(repo: Path) -> None:
    _seed(repo)
    r = _invoke("list", "--tier", "nonexistent-tier")
    assert r.exit_code == 0, r.output
    assert "no pending verdicts match the filter" in r.output


def test_approve_explicit_key_moves_file(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("approve", keys["aider"])
    assert r.exit_code == 0, r.output
    assert "approved 1 explicit key(s)" in r.output
    assert (repo / "catalog" / "verdicts" / f"{keys['aider']}.json").exists()
    assert not (repo / "catalog" / "pending" / f"{keys['aider']}.json").exists()
    assert (repo / "report" / ".rebuild-requested").exists()


def test_approve_without_keys_or_limit_errors(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("approve")
    assert r.exit_code != 0
    assert "--limit" in r.output
    assert (repo / "catalog" / "pending" / f"{keys['aider']}.json").exists()


def test_approve_batch_by_filter_with_yes(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("approve", "--tier", "docs-only", "--all", "--yes")
    assert r.exit_code == 0, r.output
    assert "approved 2 verdict(s)" in r.output
    verdicts = repo / "catalog" / "verdicts"
    pend = repo / "catalog" / "pending"
    assert (verdicts / f"{keys['aider']}.json").exists()
    assert (verdicts / f"{keys['goose']}.json").exists()
    # The non-matching tier stays in the queue.
    assert (pend / f"{keys['cursor']}.json").exists()
    assert not (pend / f"{keys['aider']}.json").exists()


def test_approve_batch_respects_limit(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("approve", "--limit", "1", "--yes")
    assert r.exit_code == 0, r.output
    assert "approved 1 verdict(s)" in r.output
    # Newest first: goose is the one that graduates.
    assert (repo / "catalog" / "verdicts" / f"{keys['goose']}.json").exists()
    assert (repo / "catalog" / "pending" / f"{keys['aider']}.json").exists()


def test_approve_large_batch_requires_yes(repo: Path) -> None:
    for i in range(6):
        _add(
            repo,
            f"tool-{chr(97 + i)}",
            f"other-{chr(97 + i)}",
            generated_at=f"2026-06-0{i + 1}T00:00:00Z",
        )
    r = _invoke("approve", "--all")
    assert r.exit_code == 0, r.output
    assert "Re-run with --yes" in r.output
    assert len(list((repo / "catalog" / "pending").glob("*.json"))) == 6
    assert not (repo / "catalog" / "verdicts").exists()

    r2 = _invoke("approve", "--all", "--yes")
    assert r2.exit_code == 0, r2.output
    assert "approved 6 verdict(s)" in r2.output
    assert list((repo / "catalog" / "pending").glob("*.json")) == []
    assert len(list((repo / "catalog" / "verdicts").glob("*.json"))) == 6


def test_approve_small_batch_needs_no_confirmation(repo: Path) -> None:
    _seed(repo)
    r = _invoke("approve", "--all")
    assert r.exit_code == 0, r.output
    assert "approved 3 verdict(s)" in r.output


def test_approve_batch_no_match(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("approve", "--tier", "nope", "--all", "--yes")
    assert r.exit_code == 0, r.output
    assert "nothing approved" in r.output
    assert (repo / "catalog" / "pending" / f"{keys['aider']}.json").exists()


def test_reject_writes_reason_sidecar(repo: Path) -> None:
    keys = _seed(repo)
    key = keys["cursor"]
    original = (repo / "catalog" / "pending" / f"{key}.json").read_text("utf-8")

    r = _invoke("reject", key, "--reason", "claims not supported by evidence")
    assert r.exit_code == 0, r.output
    assert "rejected" in r.output

    rejected = repo / "catalog" / "_rejected"
    assert not (repo / "catalog" / "pending" / f"{key}.json").exists()
    assert not (repo / "catalog" / "verdicts" / f"{key}.json").exists()
    # The original verdict is preserved verbatim for audit.
    assert (rejected / f"{key}.json").read_text("utf-8") == original

    sidecar = json.loads((rejected / f"{key}.reason.json").read_text("utf-8"))
    assert sidecar["key"] == key
    assert sidecar["reason"] == "claims not supported by evidence"
    assert sidecar["rejected_at"].endswith("Z")
    assert set(sidecar) == {"key", "reason", "rejected_at"}


def test_reject_requires_reason(repo: Path) -> None:
    keys = _seed(repo)
    r = _invoke("reject", keys["aider"])
    assert r.exit_code != 0
    assert "--reason" in r.output
    assert (repo / "catalog" / "pending" / f"{keys['aider']}.json").exists()


def test_reject_unknown_key_fails_without_side_effects(repo: Path) -> None:
    _seed(repo)
    with pytest.raises(PendingError, match="no pending verdict"):
        reject_one(key="missing", repo_root=repo, reason="x")
    assert not (repo / "catalog" / "_rejected").exists()
