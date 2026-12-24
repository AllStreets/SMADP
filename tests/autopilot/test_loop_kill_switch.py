"""Shell-level tests for the AUTOPILOT_PAUSED kill switch in autopilot-loop.sh.

The script resolves the repo root from its own location, so each test runs a
copy of it inside a temporary directory. Every command that could do real work
is replaced by a stub on PATH that only records how it was called.
"""

import shutil
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "autopilot-loop.sh"
STUBBED = ("smadp", "git", "python3")


def _run_loop(root: Path, *, paused: bool) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    (root / "scripts").mkdir()
    shutil.copy(SCRIPT, root / "scripts" / SCRIPT.name)

    calls = root / "calls.log"
    stubs = root / "stubs"
    stubs.mkdir()
    for name in STUBBED:
        stub = stubs / name
        stub.write_text(f'#!/bin/sh\necho "{name} $*" >>"{calls}"\n')
        stub.chmod(0o755)

    # Records whether the script got as far as loading secrets.
    (root / ".env").write_text(f'echo "load .env" >>"{calls}"\n')

    if paused:
        (root / "AUTOPILOT_PAUSED").touch()

    result = subprocess.run(
        ["bash", str(root / "scripts" / SCRIPT.name)],
        # A fresh environment, so an installed smadp or real secrets are not visible.
        env={"PATH": f"{stubs}:/usr/bin:/bin", "HOME": str(root)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    recorded = calls.read_text().splitlines() if calls.exists() else []
    return result, recorded


def test_loop_exits_early_when_autopilot_paused(tmp_path: Path) -> None:
    result, calls = _run_loop(tmp_path, paused=True)

    assert result.returncode == 0, result.stderr
    assert calls == []
    log = (tmp_path / "state" / "autopilot.loop.stdout.log").read_text()
    assert "AUTOPILOT_PAUSED present; skipping tick" in log


def test_loop_runs_every_step_without_the_sentinel(tmp_path: Path) -> None:
    """Control: the stubs do record calls, so the empty list above means something."""
    result, calls = _run_loop(tmp_path, paused=False)

    assert result.returncode == 0, result.stderr
    assert calls[0] == "load .env"
    assert [c for c in calls if c.startswith("smadp ")] == [
        "smadp autopilot tick",
        "smadp sandbox work --once --max 3",
        "smadp autopilot pair-gate-plan",
        "smadp autopilot docs-only-tick --batch-size 3",
        "smadp autopilot scaffold-tick --batch-size 10",
        "smadp autopilot daily-report",
    ]
    assert any(c.startswith("python3 ") and c.endswith("update-stats.py") for c in calls)
    assert any(c.startswith("git status ") for c in calls)
