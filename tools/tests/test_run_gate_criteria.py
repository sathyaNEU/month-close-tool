"""Gate criteria read what a step printed, whatever the tools around it add on stderr."""

from __future__ import annotations

import json

import pytest

from tools.run_gate import json_document

FINGERPRINT = {"brew": ["not used"], "uv_lock_sha256": "5b34", "secrets": {"app.env": "d43d"}}


def test_a_warning_after_the_document_is_left_out() -> None:
    # A step's output is stdout + stderr: here uv's deprecation warning for UV_NATIVE_TLS, which the cloud
    # container sets, followed the fingerprint and failed the first Linux run of Gate 10a.
    warning = "warning: The `UV_NATIVE_TLS` environment variable is deprecated. Use `UV_SYSTEM_CERTS` instead.\n"
    assert json_document(json.dumps(FINGERPRINT, indent=2) + "\n" + warning) == FINGERPRINT
    assert json_document(json.dumps(FINGERPRINT)) == FINGERPRINT


@pytest.mark.parametrize("output", ["", "warning: something\n", "noise before " + json.dumps(FINGERPRINT), "{"])
def test_no_document_first_is_not_valid_json(output: str) -> None:
    with pytest.raises(json.JSONDecodeError):
        json_document(output)
