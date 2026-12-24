# Autopilot loop

The autopilot is a single shell script, [`scripts/autopilot-loop.sh`](../scripts/autopilot-loop.sh), that launchd runs every 300 seconds. Each run is one bounded "tick". Nothing the autopilot produces is published without the operator gate: verdicts land in `catalog/pending/` and cross to `catalog/verdicts/` only through `smadp pending approve`. The one exception is the high-confidence lane described under [Caps](#caps-and-budget).

## Current status: paused

The loop has been paused since 2026-10-14. [`AUTOPILOT_PAUSED`](../AUTOPILOT_PAUSED) is committed at the repo root, so every tick on an up-to-date checkout exits without doing anything. The file records why: the loop was pushing a "catalog sync" commit about every five minutes while CI was red on `main`, and each push sent a failure email.

To resume, check that CI is green on `main`, then delete the file and push. A machine picks up the change once it pulls. A paused tick exits before git sync, so the loop will not pull it by itself: run `git pull` on each machine.

## Install the launchd job

A template is in [`scripts/launchd/com.smadp.autopilot.loop.plist`](../scripts/launchd/com.smadp.autopilot.loop.plist). It sets `StartInterval` to 300, `RunAtLoad` to false, and sends stdout and stderr to `state/autopilot.loop.stdout.log` and `state/autopilot.loop.stderr.log`. Replace every `/PATH/TO/SMADP` with your checkout path, then:

```sh
cp scripts/launchd/com.smadp.autopilot.loop.plist ~/Library/LaunchAgents/
launchctl load -w ~/Library/LaunchAgents/com.smadp.autopilot.loop.plist
launchctl kickstart -k gui/$(id -u)/com.smadp.autopilot.loop   # run one tick now
```

More operator commands are in [OPERATOR.md](OPERATOR.md).

## What one tick does

In order, from the repo root:

1. Create `state/` if needed and check the [kill switch](#kill-switches). If `AUTOPILOT_PAUSED` exists, log a skip line and exit 0.
2. Put `.venv/bin` on `PATH` if the venv exists, and load `.env` (for `OPENAI_API_KEY` and `GITHUB_TOKEN`). Without `.env`, enrichment records errors but the sandbox path keeps working.
3. `smadp autopilot tick`: plan sandbox runs from `catalog/priority.yaml` and coverage gaps, and enqueue them.
4. `smadp sandbox work --once --max 3`: run up to three queued sandbox runs and promote completed ones.
5. `smadp autopilot pair-gate-plan`: re-scan profiles and enqueue new pair-judge work. Pairs that already have a verdict, published or pending, are excluded, and the queue is de-duplicated.
6. `smadp autopilot docs-only-tick --batch-size 3`: drain the docs-only queue (profile enrichment and pair judging) at three items per tick.
7. `smadp autopilot scaffold-tick --batch-size 10`: scaffold up to ten adapters from enriched docs-only profiles. Every attempt is logged to `state/scaffold_tick.jsonl`, and slugs already attempted are skipped. Delete a row to force a retry.
8. `smadp autopilot daily-report`: rewrite `report/YYYY-MM-DD.md`.
9. `scripts/update-stats.py`: sync the counts in `README.md` and the banner SVG. A failure here is tolerated.
10. `git_sync`, described below.

The script uses `set -euo pipefail`, so a failing `smadp` step stops that tick. The next tick starts fresh.

### Git sync

`git_sync` only pushes when something substantive changed under `catalog/pending`, `catalog/verdicts`, `catalog/_rejected`, `catalog/profiles`, `catalog/_evidence` or `adapters`.

- **Nothing substantive changed:** it discards the cosmetic regeneration of `report/`, `README.md` and the banner, and does not push.
- **Lint gate:** it runs `smadp lint --catalog catalog` and looks for the line `all checks passed`. If that line is missing, it reverts this tick's writes and skips the push.
- **Commit and push:** otherwise it stages the sync paths (those catalog directories plus `report/`, `README.md` and the banner), commits as `smadp-autopilot` with the subject `autopilot: catalog sync <UTC time>`, runs `git pull --rebase --autostash origin main`, then `git push origin main`.
- **Failures:** a failed add, commit, rebase or push is logged and retried next tick.
- **Credentials:** `GITHUB_TOKEN` is unset inside this function, so git uses the keychain credentials.

`site/` and `smadp/` are never bot-committed.

## Caps and budget

Caps live in [`config/autopilot.yaml`](../config/autopilot.yaml):

| Key | Current value | Effect |
|---|---|---|
| `runs_per_day` | 200 | `autopilot tick` and `docs-only-tick` report `budget_exhausted` and do nothing once today's runs reach it. |
| `dollars_per_day` | 20.00 | Same check against today's estimated spend. The docs-only tick also shrinks its batch so that `batch_size`, the remaining runs and the remaining dollars are all respected. |
| `tripwires` | `enabled` | Kill switch for the sandbox tripwire engine. Any value that is not recognised falls back to `enabled`. |
| `auto_publish.docs_only_min_confidence` | 0.70 | Docs-only verdicts at or above this confidence are published through the normal approve path. Everything below stays in `catalog/pending/`. Set to 0 to disable and keep a pure human gate. |
| `chain_composition.enabled` | true | Set false to stop composing authored chains into `pending/chains/`. |
| `triage.enabled` | true | Set false to fall back to plain composite-product ordering in the pair planner. |

Budget counters are kept in `state/budget.json`. If `autopilot.yaml` is missing a key, the code defaults are 10 runs and $5 per day.

## Kill switches

| Switch | Where | Scope |
|---|---|---|
| `AUTOPILOT_PAUSED` | Repo root, **tracked in git**. | The whole loop. The script exits at the top of the tick, before any other step, including git sync. Committing it to `main` stops every machine running the loop once it next pulls. Delete the file and push to resume. |
| `state/PAUSED` | Local only (gitignored). | `autopilot tick` and `autopilot docs-only-tick` return `reason=paused`. The rest of the script still runs, including scaffold-tick, daily-report and git sync. |
| `state/AGENTS_SYNC_DISABLED` | Local only. | `smadp autopilot sync-onexus` does nothing. |
| `tripwires`, `chain_composition.enabled`, `triage.enabled`, `auto_publish.docs_only_min_confidence` | `config/autopilot.yaml` | See the table above. |

To pause a single machine, run `touch state/PAUSED` and then `rm state/PAUSED` to resume. To stop every machine, commit an `AUTOPILOT_PAUSED` file to `main`. To stop only the launchd job, run `launchctl unload ~/Library/LaunchAgents/com.smadp.autopilot.loop.plist`.

A skipped tick appends `[autopilot] AUTOPILOT_PAUSED present; skipping tick <UTC time>` to `state/autopilot.loop.stdout.log`.

## Reading a tick

Each `smadp autopilot` subcommand prints one summary line to the log:

- `autopilot tick`: `enqueued N (reason: ...)` where reason is `ok`, `paused`, `budget_exhausted` or `no_work`.
- `pair-gate-plan`: `enqueued=N excluded_existing=M`.
- `docs-only-tick`: `published=N failed=M reason=...`.
- `scaffold-tick`: `attempted=N succeeded=M queue_remaining=K`.

Manual runs of any of these are safe at any time: `smadp autopilot tick --dry-run` shows what would be enqueued without writing.

## Reviewing the output

Approve from the CLI, for example `smadp pending list`, `smadp pending show <key>` and `smadp pending approve`. See [OPERATOR.md](OPERATOR.md) and the [README](../README.md#how-it-runs).
