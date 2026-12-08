"""The memory watcher reads a container's cgroup files under cgroup v2 and v1 alike (gate memory criterion)."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from tools import measure_memory
from tools.measure_memory import V1, V2, host_layout, parse, verdict

# `cat` of V2.files in a container with a 1 GiB limit that was OOM-killed once.
V2_TEXT = """734003200
1073741824
low 0
high 0
max 12
oom 1
oom_kill 1
oom_group_kill 0
anon 524288000
file 104857600
kernel 1048576
"""

# `cat` of V1.files, as this repository's gate saw them on a cgroup v1 host (a 256 MiB limit, never OOM-killed).
V1_TEXT = """4894720
268435456
oom_kill_disable 0
under_oom 0
oom_kill 0
cache 204800
rss 278528
rss_huge 0
hierarchical_memory_limit 268435456
total_cache 204800
total_rss 278528
"""


def test_cgroup_v2_files_give_the_peak_the_limit_the_oom_kills_and_the_anonymous_memory() -> None:
    assert parse(V2_TEXT, V2) == (734003200, 1073741824, 1, 524288000)


def test_cgroup_v1_files_give_the_same_facts() -> None:
    assert parse(V1_TEXT, V1) == (4894720, 268435456, 0, 278528)  # oom_kill, not oom_kill_disable; rss as anon


def test_no_limit_reads_as_zero_in_both_versions() -> None:
    assert parse(V2_TEXT.replace("1073741824", "max", 1), V2)[1] == 0
    assert parse(V1_TEXT.replace("268435456", "9223372036854771712", 1), V1)[1] == 0


def test_a_watch_that_read_nothing_fails_the_verdict() -> None:
    ok, detail = verdict({}, {}, 710)  # what a cgroup v2 reader saw on a v1 host before v1 was supported
    assert not ok
    assert "over 710 samples" in detail


@pytest.mark.parametrize(("docker_says", "layout"), [("1\n", V1), ("2\n", V2), ("", V2)])
def test_the_layout_follows_the_cgroup_version_docker_reports(
    monkeypatch: pytest.MonkeyPatch, docker_says: str, layout: measure_memory.Layout
) -> None:
    def fake_run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        assert argv == ["docker", "info", "--format", "{{.CgroupVersion}}"]
        return subprocess.CompletedProcess(argv, 0, stdout=docker_says, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert host_layout() == layout
