"""The seccomp profile promised by docs/sandbox-isolation.md ships and is wired in."""

from __future__ import annotations

import json
from pathlib import Path

from smadp.sandbox import runner
from smadp.sandbox.isolation import ContainerSpec, RuntimeBackend, build_run_command
from smadp.sandbox.policy import APPROVED_IMAGES

REPO = Path(__file__).resolve().parents[2]


def test_seccomp_profile_exists_and_is_valid_json() -> None:
    path = runner.SECCOMP_PROFILE_PATH
    assert path.is_file()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["defaultAction"] != "SCMP_ACT_ALLOW"
    assert data["syscalls"]


def test_doc_paths_exist() -> None:
    doc = (REPO / "docs" / "sandbox-isolation.md").read_text(encoding="utf-8")
    for rel in ("smadp/sandbox/profiles/seccomp.json", "smadp/sandbox/approved_images.json"):
        assert rel in doc
        assert (REPO / rel).is_file()


def test_argv_includes_seccomp_option() -> None:
    spec = ContainerSpec(
        name="t",
        image_digest=APPROVED_IMAGES["synthetic-adapter"],
        args=["true"],
        seccomp_profile=str(runner.SECCOMP_PROFILE_PATH),
    )
    argv = build_run_command(spec, RuntimeBackend.DOCKER_RUNSC)
    assert f"seccomp={runner.SECCOMP_PROFILE_PATH}" in argv
