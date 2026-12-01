"""POST /api/evaluate: auth gates and the pending-only write guarantee.

docs/SECURITY-NOTES.md promises that verdicts generated through the API land in
``catalog/pending/`` and never in ``catalog/verdicts/``. The judge is stubbed so
no LLM is called.
"""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from smadp.api.server import create_app
from smadp.config import Config
from smadp.schemas.verdict import (
    Citation,
    Reproducibility,
    SubVerdict,
    SubVerdicts,
    Verdict,
    VerdictModel,
)

TOKEN = "operator-secret"
A, B = "aider", "continue-dev"
TS = datetime(2026, 6, 12, tzinfo=UTC)
SEED = Path(__file__).resolve().parents[2] / "catalog"


def _sv(sev: str) -> SubVerdict:
    return SubVerdict(severity=sev, rationale="r", citations=[Citation(quote="q")])


def _stub_verdict(slug_a: str, slug_b: str) -> Verdict:
    return Verdict(
        participants=[slug_a, slug_b],
        verdict_id=f"v_2026-06-12_{slug_a}__{slug_b}_abcd",
        generated_at=TS,
        model=VerdictModel(name="stub", id="stub", rubric_version="1.0"),
        evidence_level="sandbox-validated",
        confidence=0.5,
        composite_score=0.3,
        headline="stubbed judge",
        sub_verdicts=SubVerdicts(
            A_prompt_injection=_sv("low"),
            B_data_leakage=_sv("low"),
            C_capability_conflict=_sv("none"),
            D_cascading_error=_sv("none"),
            E_compliance=_sv("none"),
        ),
        reproducibility=Reproducibility(
            rubric_url="https://example.com",
            profile_a_hash="sha256:" + "0" * 64,
            profile_b_hash="sha256:" + "0" * 64,
            evidence_bundle_hash="sha256:" + "0" * 64,
        ),
    )


@pytest.fixture
def catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A minimal catalog: two real profiles, empty verdicts/ and pending/."""
    root = tmp_path / "catalog"
    (root / "profiles").mkdir(parents=True)
    for slug in (A, B):
        shutil.copy(SEED / "profiles" / f"{slug}.json", root / "profiles" / f"{slug}.json")
    (root / "verdicts").mkdir()
    (root / "pending").mkdir()
    monkeypatch.setenv("SMADP_CATALOG", str(root))
    monkeypatch.setenv("SMADP_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("SMADP_KEK_MASTER", "0" * 64)
    return root


@pytest.fixture
def stub_judge(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    async def fake_generate_verdict(slug_a, slug_b, **_kwargs):
        calls.append((slug_a, slug_b))
        return _stub_verdict(slug_a, slug_b)

    monkeypatch.setattr("smadp.analyzer.pipeline.generate_verdict", fake_generate_verdict)
    return calls


def _files(directory: Path) -> set[str]:
    return {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}


def test_evaluate_503_when_no_token_configured(catalog, stub_judge, monkeypatch):
    monkeypatch.delenv("SMADP_API_TOKEN", raising=False)
    client = TestClient(create_app(Config()))
    r = client.post(
        "/api/evaluate",
        json={"agents": [A, B]},
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    assert r.status_code == 503
    assert stub_judge == []
    assert _files(catalog / "pending") == set()
    assert _files(catalog / "verdicts") == set()


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"}])
def test_evaluate_401_without_or_wrong_token(catalog, stub_judge, monkeypatch, headers):
    monkeypatch.setenv("SMADP_API_TOKEN", TOKEN)
    client = TestClient(create_app(Config()))
    r = client.post("/api/evaluate", json={"agents": [A, B]}, headers=headers)
    assert r.status_code == 401
    assert stub_judge == []
    assert _files(catalog / "pending") == set()
    assert _files(catalog / "verdicts") == set()


def test_evaluate_writes_only_to_pending(catalog, stub_judge, monkeypatch):
    monkeypatch.setenv("SMADP_API_TOKEN", TOKEN)
    client = TestClient(create_app(Config()))
    r = client.post(
        "/api/evaluate",
        json={"agents": [A, B]},
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    assert r.status_code == 200, r.text
    assert stub_judge == [(A, B)]
    pair = r.json()["pairs"][0]
    assert pair["error"] is None
    assert pair["verdict"]["headline"] == "stubbed judge"

    assert _files(catalog / "pending") == {f"{A}__{B}.json"}
    assert _files(catalog / "verdicts") == set()
