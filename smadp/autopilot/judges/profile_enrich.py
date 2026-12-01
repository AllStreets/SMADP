"""ProfileEnrichmentJudge: upgrade an unverified-profile stub to docs-only.

Fetches the agent's GitHub README, chunks it into evidence items, and asks
``LLMClient.extract_profile`` to emit a fully-cited Safety Profile. The
existing extract_profile prompt enforces verbatim-quote-only outputs, so the
resulting profile is evidence-grounded by construction.
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import structlog

from smadp.autopilot.work_queue import WorkItem
from smadp.llm.pricing import estimate_cost_usd
from smadp.llm.prompts import profile_extraction

log = structlog.get_logger(__name__)

_CHUNK_CHARS = 8_000
_MAX_CHUNKS = 6


@dataclass(frozen=True)
class JudgeResult:
    verdict: dict[str, Any]
    cost_usd: float
    # Evidence chunks the enricher produced and the LLM may have cited. The
    # tick is responsible for persisting these to catalog/_evidence/ so the
    # refs the profile carries are resolvable by `smadp validate`.
    evidence: list[dict[str, str]] = field(default_factory=list)


class ProfileEnrichmentJudge:
    name = "profile_enrich"
    version = "v1"
    evidence_level = "docs-only"
    cost_per_call_usd = 0.04

    def __init__(self, *, client: Any, readme_fetcher: Any, model: str) -> None:
        self.client = client
        self.readme_fetcher = readme_fetcher
        self.model = model

    def evaluate(self, work: WorkItem, *, profiles: dict[str, dict[str, Any]]) -> JudgeResult:
        slug = work.pair[0]
        stub = profiles[slug]
        github = (stub.get("onexus") or {}).get("source_github")
        if not github:
            raise ValueError(f"profile {slug!r}: no GitHub source — cannot enrich")

        readme = self.readme_fetcher.fetch(github)
        evidence = self._chunk_readme(
            readme, source_url=f"https://github.com/{github}/blob/HEAD/README.md"
        )

        now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        payload = profile_extraction.ProfileExtractionInput(
            slug=slug,
            name=stub.get("name", slug),
            source_type="github",
            category=stub.get("category", "uncategorized"),
            homepage=None,
            repo_url=f"https://github.com/{github}",
            docs_urls=stub.get("docs_urls", []),
            now_iso=now_iso,
            evidence=evidence,
        )
        result = asyncio.run(self.client.extract_profile(payload))
        enriched = dict(result.tool_input)
        # First-pass scrub: drop None-valued keys inside nested blocks so
        # Pydantic's defaults apply.
        for sub in ("capabilities", "io_surfaces", "permissions_requested", "sandboxing"):
            block = enriched.get(sub)
            if isinstance(block, dict):
                enriched[sub] = {k: v for k, v in block.items() if v is not None}
        # Coerce common type mismatches the LLM emits when the README is
        # ambiguous: list where the schema expects a dict, empty string where
        # it expects a URL, source_type='github' (a clearly wrong vocabulary).
        if isinstance(enriched.get("io_surfaces"), list):
            enriched["io_surfaces"] = {}
        if isinstance(enriched.get("permissions_requested"), list):
            enriched["permissions_requested"] = {}
        if isinstance(enriched.get("sandboxing"), list):
            enriched["sandboxing"] = {}
        if enriched.get("homepage") == "":
            enriched["homepage"] = None
        if enriched.get("source_type") in {"github", "git", "gitlab"}:
            enriched["source_type"] = "open-source"
        enriched["evidence_level"] = "docs-only"
        if "onexus" in stub:
            enriched["onexus"] = stub["onexus"]
        if "composite_score" in stub:
            enriched["composite_score"] = stub["composite_score"]
        # Fill in schema-required fields the LLM extraction prompt doesn't
        # ask for. These are derivable from the source-repo URL and the run
        # timestamps; they keep autopilot-enriched profiles schema-compliant.
        enriched.setdefault("schema_version", "1.1")
        if "vendor" not in enriched:
            owner = github.split("/", 1)[0]
            enriched["vendor"] = {"type": "org", "handle": owner, "url": None}
        enriched.setdefault("first_seen_at", now_iso)
        enriched["last_refreshed_at"] = now_iso
        # Preserve the stub's editorial pairings through enrichment. The LLM
        # extraction has no knowledge of the catalog's pairing graph, so taking
        # its (usually empty) pairings would silently drop curated pairings and
        # break the catalog's pairing-symmetry invariant.
        stub_pairings = stub.get("pairings")
        if stub_pairings:
            enriched["pairings"] = stub_pairings
        else:
            enriched.setdefault("pairings", [])
        return JudgeResult(
            verdict=enriched,
            cost_usd=self._cost_of(result),
            evidence=evidence,
        )

    def _cost_of(self, result: Any) -> float:
        """Cost from the client's reported token usage; flat estimate if none."""
        usage = getattr(result, "usage", None)
        cost = estimate_cost_usd(usage if isinstance(usage, dict) else None, self.model)
        return self.cost_per_call_usd if cost is None else cost

    @staticmethod
    def _chunk_readme(text: str, *, source_url: str) -> list[dict[str, str]]:
        if not text:
            return []
        chunks: list[dict[str, str]] = []
        for i in range(0, len(text), _CHUNK_CHARS):
            if len(chunks) >= _MAX_CHUNKS:
                break
            quote = text[i : i + _CHUNK_CHARS]
            sha = hashlib.sha256(quote.encode("utf-8")).hexdigest()
            chunks.append(
                {
                    "sha": sha,
                    "source_url": source_url,
                    "media_type": "text/markdown",
                    "quote": quote,
                    "context": f"README chunk {len(chunks) + 1}",
                }
            )
        return chunks
