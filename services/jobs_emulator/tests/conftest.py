"""Shared fixtures for the emulator's tests."""

from __future__ import annotations

import pytest
from databricks.sdk.config import Config

# Every variable the SDK reads, as the SDK itself names them (DATABRICKS_*, and ARM_* and GOOGLE_* for cloud logins).
SDK_ENVIRONMENT = frozenset(attribute.env for attribute in Config.attributes() if attribute.env)


@pytest.fixture(autouse=True)
def _no_workspace_from_the_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests name the emulator and their credentials, but the SDK fills whatever a client leaves out from the
    environment. A developer's DATABRICKS_TOKEN beside a test's client id and secret makes the SDK refuse "more than
    one authorization method", and DATABRICKS_CONFIG_PROFILE would load ~/.databrickscfg. With every such variable
    cleared, the tests answer the same in any shell and can never reach a real workspace. (The 10a gate runs with
    DATABRICKS_HOST set for its last step, so each gate run checks this.)"""
    for name in SDK_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)
