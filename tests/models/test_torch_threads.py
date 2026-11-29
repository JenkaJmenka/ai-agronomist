"""Torch thread default: the effective CPU quota, not the host's core count."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.config import (
    TORCH_MAX_THREADS_DEFAULT,
    cgroup_cpu_quota,
    default_torch_num_threads,
    effective_cpu_count,
)


def test_default_threads_follow_cgroup_quota_affinity_and_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Production shape: the host reports 48 CPUs.
    monkeypatch.setattr(os, "cpu_count", lambda: 48)
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(48)), raising=False)

    v2 = tmp_path / "v2"
    v2.mkdir()
    (v2 / "cpu.max").write_text("800000 100000\n")
    assert cgroup_cpu_quota(str(v2)) == 8.0
    assert effective_cpu_count(str(v2)) == 8
    assert default_torch_num_threads(str(v2)) == min(8, TORCH_MAX_THREADS_DEFAULT)

    (v2 / "cpu.max").write_text("150000 100000\n")  # 1.5 CPUs floors to 1
    assert effective_cpu_count(str(v2)) == 1
    (v2 / "cpu.max").write_text("50000 100000\n")  # below one CPU: still >= 1
    assert default_torch_num_threads(str(v2)) == 1

    (v2 / "cpu.max").write_text("max 100000\n")  # no quota: affinity / cpu_count
    assert cgroup_cpu_quota(str(v2)) is None
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: {0, 1, 2}, raising=False)
    assert effective_cpu_count(str(v2)) == 3

    v1 = tmp_path / "v1"
    (v1 / "cpu").mkdir(parents=True)
    (v1 / "cpu" / "cpu.cfs_quota_us").write_text("200000\n")
    (v1 / "cpu" / "cpu.cfs_period_us").write_text("100000\n")
    assert cgroup_cpu_quota(str(v1)) == 2.0
    (v1 / "cpu" / "cpu.cfs_quota_us").write_text("-1\n")  # v1 "no quota"
    assert cgroup_cpu_quota(str(v1)) is None
    assert cgroup_cpu_quota(str(tmp_path / "missing")) is None
