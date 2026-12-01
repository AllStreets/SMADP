# Submitting an agent

There are three ways an agent gets into the catalog. All of them start at the `unverified-profile` tier.

## 1. The autopilot finds it

The autopilot reads [`ONEXUS-Agents`](https://github.com/AllStreets/ONEXUS-Agents). If your agent is in that catalog and has a parseable README, it is staged as a stub profile. `smadp autopilot sync-onexus` promotes staged seeds from `catalog/profiles/_unverified/` into `catalog/profiles/` and queues them for enrichment (25 per run by default, `--max-promote` to change). Enrichment then reads the GitHub README and upgrades the profile to `docs-only`. See [autopilot.md](autopilot.md).

## 2. Submit from the CLI

```sh
smadp submit https://github.com/you/your-agent --name "Your Agent"
```

- The argument must start with `http://` or `https://`. Anything else exits with code 2 and `not a URL`.
- `--name` is optional.
- `smadp submit` runs `smadp profile <url> --unverified`, which builds the profile and saves it under `catalog/profiles/_unverified/`.
- This needs the profiler subsystem (`smadp.profiler`). If it is not installed the command exits 1 with `profiler unavailable`.
- A `profile.created` or `profile.refreshed` event is recorded in the chronicle.

## 3. Submit a profile by pull request

The [`/submit`](https://allstreets.github.io/SMADP/submit) page or a PR can add `catalog/profiles/<slug>.json`.

### The contract

The file must be valid against the profile schema in [`smadp/schemas/profile.py`](../smadp/schemas/profile.py). The required fields are:

| Field | Rule |
|---|---|
| `slug` | Matches the file name. |
| `name` | 1 to 100 characters. |
| `vendor` | Object with `type` (`company`, `org` or `individual`) and a non-empty `handle`. `url` is optional. |
| `source_type` | `open-source`, `closed-source` or `source-available`. |
| `category` | Non-empty. |
| `verification` | `status` (`unverified`, `draft`, `verified`, `stale` or `invalid`), `verified_at`, and `method` (`manual-review-of-llm-extraction`, `manual-authoring` or `auto-only`). A submission that nobody has verified uses status `unverified`. |
| `first_seen_at`, `last_refreshed_at` | Timestamps. |

Everything else has a default: `tagline` (200 characters at most), `homepage`, `docs_urls`, `repo_url`, `capabilities`, `io_surfaces`, `permissions_requested`, `data_classes_touched`, `sandboxing`, `concurrency_model`, `evidence_refs`, `pairings` (20 at most) and `capability_history`. Give `docs_urls` and `repo_url` where you can, because enrichment reads them.

Before opening the PR, run:

```sh
smadp lint --catalog catalog
```

The catalog lint (`smadp validate` is the same command) checks the schema and cross-references. It prints errors but still exits 0, so look for the line `all checks passed.`. The autopilot's own sync uses that line as its gate, and a catalog that does not show it is not pushed.

### What happens next

- A submission is shown at the **`unverified-profile`** tier. The pair judge refuses to act on a profile at this tier.
- Enrichment upgrades a stub to `docs-only` when it can read your README. After that the profile is eligible for pair judging and adapter scaffolding.
- Higher tiers (`behavior-observed`, `profile-verified`, `sandbox-validated`) need evidence-cited work. Nothing in a submission can claim them.
- Everything the autopilot produces about your agent goes to `catalog/pending/`. A verdict goes public only after `smadp pending approve`, or through the high-confidence docs-only lane described in [autopilot.md](autopilot.md#caps-and-budget).

See [evidence-policy.md](evidence-policy.md) for what counts as evidence and [contributing.md](contributing.md) for general PR conventions.
