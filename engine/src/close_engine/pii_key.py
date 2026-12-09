"""The install's personal-data key, for the jobs that tokenize (Stage 11d, ADR-0027).

The key tokenizes personal values where they land, so only the jobs hold it.

- **Locally** it is in the jobs' environment (``CLOSE_PII_KEY``, from ``.local/secrets/jobs-pii.env``).
- **On Databricks** it is in a secret scope that only the install's jobs principal can read. The job is told the
  scope's name (``--pii-scope``, a name and not a secret) and reads the key as its run-as identity. The key is never a
  job parameter, and never in a log or a result.

A job that needs the key and finds none stops before writing anything: landing data is never written in clear.
"""

from __future__ import annotations

import argparse
import base64
import os
import re
from collections.abc import Mapping
from typing import Any, Final

from close_contracts.personal import KEY_ENV, PersonalDataError, key_from_text

KEY_NAME: Final = "pii-key"  # the key's name in its scope
SCOPE_RE: Final = re.compile(r"^[A-Za-z0-9_.\-]{1,128}$")


def add_key_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--pii-scope", default="", help="on Databricks: the secret scope that holds the key")


def load(scope: str, environ: Mapping[str, str] | None = None, workspace: Any = None) -> bytes:
    """The key: from the scope when one is named (``workspace`` is a ``WorkspaceClient``, made here when None),
    otherwise from the environment."""
    if scope:
        if not SCOPE_RE.fullmatch(scope):
            raise PersonalDataError("--pii-scope is not a secret scope's name")
        if workspace is None:
            from databricks.sdk import WorkspaceClient  # Databricks' runtimes ship the SDK; local runs never get here

            workspace = WorkspaceClient()
        secret = workspace.secrets.get_secret(scope=scope, key=KEY_NAME)
        if not secret.value:
            raise PersonalDataError(f"the scope {scope} holds no {KEY_NAME}")
        return key_from_text(base64.b64decode(secret.value).decode("ascii"))  # the API returns the value in base64
    text = (os.environ if environ is None else environ).get(KEY_ENV, "")
    if not text:
        raise PersonalDataError(f"no personal-data key: set {KEY_ENV} for the jobs, or name a scope with --pii-scope")
    return key_from_text(text)
