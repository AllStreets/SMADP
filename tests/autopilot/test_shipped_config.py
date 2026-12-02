"""Pin the shipped config/autopilot.yaml to the documented auto-publish policy.

README, docs/SECURITY-NOTES.md and docs/OPERATOR.md document a docs-only
auto-publish lane at 0.70. Changing the shipped value means updating those
docs and this test together.
"""

from pathlib import Path

from smadp.autopilot.config import load_autopilot_config

REPO = Path(__file__).resolve().parents[2]
DOCUMENTED_DOCS_ONLY_MIN_CONFIDENCE = 0.70


def test_shipped_auto_publish_matches_documented_policy() -> None:
    cfg = load_autopilot_config(REPO / "config" / "autopilot.yaml")
    assert cfg.auto_publish_docs_only_min_confidence == DOCUMENTED_DOCS_ONLY_MIN_CONFIDENCE


def test_docs_mention_auto_publish_lane() -> None:
    for rel in ("README.md", "docs/SECURITY-NOTES.md", "docs/OPERATOR.md"):
        text = (REPO / rel).read_text()
        assert "docs_only_min_confidence" in text or "auto-publish" in text, rel
