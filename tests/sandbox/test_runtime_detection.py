"""Unit tests for ``detect_runtime`` ordering and the no-gVisor fallback."""

from __future__ import annotations

import pytest
from structlog.testing import capture_logs

from smadp.sandbox import isolation
from smadp.sandbox.isolation import (
    RuntimeBackend,
    RuntimeUnavailableError,
    detect_runtime,
)


def _patch(
    monkeypatch: pytest.MonkeyPatch,
    *,
    binaries: set[str],
    runsc: set[str],
) -> None:
    monkeypatch.setattr(isolation, "_has_binary", lambda name: name in binaries)
    monkeypatch.setattr(
        isolation, "_runsc_available_for", lambda engine: engine in runsc
    )


def _events(logs: list[dict], name: str) -> list[dict]:
    return [e for e in logs if e["event"] == name]


@pytest.mark.parametrize(
    ("binaries", "runsc", "expected"),
    [
        ({"podman", "docker"}, {"podman", "docker"}, RuntimeBackend.PODMAN_RUNSC),
        ({"podman"}, {"podman"}, RuntimeBackend.PODMAN_RUNSC),
        ({"docker"}, {"docker"}, RuntimeBackend.DOCKER_RUNSC),
        # Docker+gVisor beats native podman.
        ({"podman", "docker"}, {"docker"}, RuntimeBackend.DOCKER_RUNSC),
    ],
)
def test_gvisor_backends_preferred_without_warning(
    monkeypatch: pytest.MonkeyPatch,
    binaries: set[str],
    runsc: set[str],
    expected: RuntimeBackend,
) -> None:
    _patch(monkeypatch, binaries=binaries, runsc=runsc)
    with capture_logs() as logs:
        assert detect_runtime() is expected
    assert not _events(logs, "sandbox.runtime.no_gvisor")
    detected = _events(logs, "sandbox.runtime.detected")
    assert detected and detected[0]["backend"] == expected.value


@pytest.mark.parametrize(
    ("binaries", "expected"),
    [
        ({"podman"}, RuntimeBackend.PODMAN),
        ({"docker"}, RuntimeBackend.DOCKER),
        ({"podman", "docker"}, RuntimeBackend.PODMAN),
    ],
)
def test_native_fallback_warns_no_gvisor(
    monkeypatch: pytest.MonkeyPatch,
    binaries: set[str],
    expected: RuntimeBackend,
) -> None:
    _patch(monkeypatch, binaries=binaries, runsc=set())
    with capture_logs() as logs:
        assert detect_runtime() is expected
    warnings = _events(logs, "sandbox.runtime.no_gvisor")
    assert len(warnings) == 1
    assert warnings[0]["log_level"] == "warning"
    assert warnings[0]["backend"] == expected.value


def test_no_runtime_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, binaries=set(), runsc=set())
    with pytest.raises(RuntimeUnavailableError):
        detect_runtime()


def test_runsc_without_binary_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stale runsc report for a missing engine must not select that engine."""
    _patch(monkeypatch, binaries=set(), runsc={"podman", "docker"})
    with pytest.raises(RuntimeUnavailableError):
        detect_runtime()
