"""CI's workflows (Stage 11b, ADR-0025): no standing token permissions, each job only what it reads, no credentials left
in a checkout, and every action pinned to a commit, so a tag moved upstream changes nothing. actionlint and zizmor read
the same files in the gate."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

WORKFLOWS = sorted((Path(__file__).resolve().parents[2] / ".github" / "workflows").glob("*.yml"))
PINNED = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}$")


def test_every_workflow_has_no_standing_permissions_and_pins_every_action() -> None:
    assert WORKFLOWS
    for path in WORKFLOWS:
        flow: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert flow["permissions"] == {}, path.name  # nothing unless a job asks
        for name, job in flow["jobs"].items():
            granted = job.get("permissions", {})
            assert set(granted.values()) <= {"read"}, (path.name, name, granted)  # read only, where it reads
            for step in job.get("steps", []):
                if "uses" not in step:
                    continue
                assert PINNED.fullmatch(step["uses"]), (path.name, name, step["uses"])
                if step["uses"].startswith("actions/checkout@"):
                    assert step.get("with", {}).get("persist-credentials") is False, (path.name, name)
