"""The local stack's containers (Stage 11b, ADR-0025): every one runs with no way to gain privileges, those that never
need a capability drop them all, and every third-party image is pinned by its digest, so a tag moved upstream changes
nothing here."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
COMPOSE = ("compose.yaml", "compose.test.yaml", "compose.uc.yaml")
KEEP_CAPABILITIES = {"postgres", "seaweedfs"}  # their entrypoints change file ownership as root, then step down
# devproxy's caddy binary carries cap_net_bind_service as a file capability: a kernel that keeps file capabilities
# refuses to run it unless the bounding set holds that one (found on GitHub's runners; this machine's Docker drops
# them).
ADDED_CAPABILITIES = {"devproxy": ["NET_BIND_SERVICE"]}
DIGEST = re.compile(r"^[a-z0-9./_-]+:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}$")


def services(name: str) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = yaml.safe_load((REPO / name).read_text(encoding="utf-8"))["services"]
    return found


def test_no_container_of_the_stack_can_gain_privileges_and_most_have_no_capabilities() -> None:
    stack = services("compose.yaml")
    assert len(stack) >= 10
    for name, service in stack.items():
        assert "no-new-privileges:true" in service.get("security_opt", []), name
        if name not in KEEP_CAPABILITIES:
            assert service.get("cap_drop") == ["ALL"], name
        assert not service.get("privileged"), name
        assert service.get("cap_add", []) == ADDED_CAPABILITIES.get(name, []), name


@pytest.mark.parametrize("name", COMPOSE)
def test_every_third_party_image_is_pinned_by_its_digest(name: str) -> None:
    images = {service["image"] for service in services(name).values() if "image" in service}
    assert images
    loose = [i for i in images if not i.endswith(":local") and not DIGEST.fullmatch(i)]
    assert loose == []


def test_only_the_jobs_get_the_personal_data_key() -> None:
    """Stage 11d: the key that tokenizes personal data is the jobs' alone. The app reveals a token through the vault
    and never holds the key, so it can't make the token of a value it guesses."""
    stack = services("compose.yaml")
    holders = {
        name
        for name, service in stack.items()
        for env_file in (
            [service["env_file"]] if isinstance(service.get("env_file"), str) else service.get("env_file", [])
        )
        if str(env_file).endswith("jobs-pii.env")
    }
    assert holders == {"jobs"}
    assert not [name for name, service in stack.items() if "CLOSE_PII_KEY" in str(service.get("environment", ""))]
