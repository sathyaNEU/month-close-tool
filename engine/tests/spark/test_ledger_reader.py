"""How jobs read Postgres, and the pinned Spark settings on serverless (Gate 10b). Plain Python with fakes: they run
with the host Spark tests because they belong to the jobs.

- **The Lakebase target** is all three job parameters or none (the jobs service's libpq environment), each checked.
- **The login** is the job's run-as identity with a freshly minted token, TLS required.
- **A refused setting** passes only when it already holds the pinned value.
"""

from __future__ import annotations

import argparse
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, cast

import pytest

if TYPE_CHECKING:
    from pyspark.sql import SparkSession

from close_engine.io.rows import COMMIT_METADATA_CONF, record_commit_metadata
from close_engine.ledger_reader import (
    Lakebase,
    add_lakebase_args,
    child_environment,
    decode,
    encode,
    lakebase_from_args,
    login_parameters,
)
from close_engine.session import PINNED_CONF, SERVERLESS_MARK, PinnedConfError, apply_pinned_conf

pytestmark = pytest.mark.spark
ENDPOINT = "projects/close-dev/branches/br-main/endpoints/primary"


def parse(*argv: str) -> Lakebase | None:
    parser = argparse.ArgumentParser()
    add_lakebase_args(parser)
    return lakebase_from_args(parser, parser.parse_args(list(argv)))


def test_the_lakebase_target_is_all_three_parameters_or_none() -> None:
    assert parse() is None
    assert parse("--lakebase-endpoint", "", "--lakebase-host", "", "--lakebase-database", "") is None
    given = parse("--lakebase-endpoint", ENDPOINT, "--lakebase-host", "ep.db.example", "--lakebase-database", "close")
    assert given == Lakebase(ENDPOINT, "ep.db.example", "close")
    for bad in (
        ("--lakebase-endpoint", ENDPOINT),  # a partial target
        ("--lakebase-endpoint", "close-dev", "--lakebase-host", "h", "--lakebase-database", "d"),
        ("--lakebase-endpoint", ENDPOINT, "--lakebase-host", "h;rm", "--lakebase-database", "d"),
        ("--lakebase-endpoint", ENDPOINT, "--lakebase-host", "h", "--lakebase-database", "Close Db"),
    ):
        with pytest.raises(SystemExit):
            parse(*bad)


@dataclass
class _Me:
    user_name: str | None
    id: str


@dataclass
class _Credential:
    token: str


class _Workspace:
    def __init__(self, me: _Me) -> None:
        self.minted: list[str] = []
        self.current_user = type("CurrentUser", (), {"me": staticmethod(lambda: me)})()
        self.postgres = self

    def generate_database_credential(self, *, endpoint: str) -> _Credential:
        self.minted.append(endpoint)
        return _Credential("token-1")


def test_a_job_logs_in_as_its_identity_with_a_fresh_token_over_tls() -> None:
    target = Lakebase(ENDPOINT, "ep.db.example", "close")
    workspace = _Workspace(_Me("deployer@example.com", "42"))
    login = login_parameters(target, workspace)
    assert workspace.minted == [ENDPOINT]
    assert login == {
        "host": "ep.db.example",
        "port": 5432,
        "dbname": "close",
        "user": "deployer@example.com",
        "password": "token-1",
        "sslmode": "require",
        "application_name": "close-job",
    }
    service_principal = login_parameters(target, _Workspace(_Me(None, "0f6e")))
    assert service_principal["user"] == "0f6e"


class _Conf:
    def __init__(self, values: dict[str, str], refuse: set[str]) -> None:
        self.values, self.refuse = values, refuse

    def set(self, key: str, value: str) -> None:
        if key in self.refuse:
            raise RuntimeError(f"[CONFIG_NOT_AVAILABLE] Configuration {key} is not available.")
        self.values[key] = value

    def get(self, key: str) -> Any:
        return self.values[key]


class _FakeSpark:
    def __init__(self, conf: _Conf) -> None:
        self.conf = conf


def _Spark(conf: _Conf) -> SparkSession:  # noqa: N802 (reads as the fake it builds)
    """A session whose only part is its configuration, typed as the session the code under test takes."""
    return cast("SparkSession", _FakeSpark(conf))


class _Unreadable(_Conf):
    def get(self, key: str) -> Any:
        if key in self.refuse:
            raise RuntimeError(f"[CONFIG_NOT_AVAILABLE.WITHOUT_SUGGESTION] Configuration {key} is not available.")
        return self.values[key]


def test_a_refused_setting_passes_only_when_it_holds_the_pinned_value_or_serverless_fixes_it() -> None:
    key = "spark.databricks.delta.schema.autoMerge.enabled"
    local: dict[str, str] = {}  # no DATABRICKS_RUNTIME_VERSION
    fixed = dict.fromkeys(PINNED_CONF, "unset") | {key: "false"}
    assert apply_pinned_conf(_Spark(_Conf(fixed, {key})), local)[key] == "false"  # already the pinned value
    wrong = dict.fromkeys(PINNED_CONF, "unset") | {key: "true"}
    with pytest.raises(PinnedConfError, match="CONFIG_NOT_AVAILABLE"):
        apply_pinned_conf(_Spark(_Conf(wrong, {key})), local)
    # On Databricks, the two settings serverless makes unavailable are recorded as fixed there, and nothing else is.
    databricks = {"DATABRICKS_RUNTIME_VERSION": "client.6"}
    precision = "spark.sql.decimalOperations.allowPrecisionLoss"
    unavailable = dict.fromkeys(PINNED_CONF, "unset")
    effective = apply_pinned_conf(_Spark(_Unreadable(unavailable, {key, precision})), databricks)
    assert (effective[key], effective[precision]) == (SERVERLESS_MARK, SERVERLESS_MARK)
    assert effective["spark.sql.session.timeZone"] == "UTC"
    with pytest.raises(PinnedConfError):  # off Databricks, an unavailable setting is never accepted
        apply_pinned_conf(_Spark(_Unreadable(dict.fromkeys(PINNED_CONF, "unset"), {key, precision})), local)
    with pytest.raises(PinnedConfError, match=r"spark\.sql\.ansi\.enabled"):  # nor one serverless shouldn't fix
        apply_pinned_conf(_Spark(_Unreadable(dict.fromkeys(PINNED_CONF, "unset"), {"spark.sql.ansi.enabled"})),
                          databricks)  # fmt: skip


def test_rows_read_in_a_fresh_process_come_back_with_their_types() -> None:
    """On Databricks the read runs in a process of its own and returns typed JSON (close_engine.ledger_reader)."""
    row = {
        "journal_id": uuid.UUID(int=7),
        "accounting_date": date(2026, 9, 15),
        "posted_at": datetime(2026, 9, 30, 12, 0, tzinfo=UTC),
        "fx_rate": Decimal("1.084213000000"),
        "dimensions": {"channel": "web", "$": "not a tag"},  # JSON values are wrapped, so nothing in them is read
        "amount_minor": 10**17,
        "line_description": None,
    }
    sent = json.loads(json.dumps({k: encode(v) for k, v in row.items()}))
    assert {k: decode(v) for k, v in sent.items()} == row


def test_commit_metadata_is_skipped_only_where_serverless_refuses_it() -> None:
    """A MERGE records the run's userMetadata as a session setting, which serverless refuses (close_engine.io.rows)."""

    class Refusing(_Conf):
        def __init__(self, why: str) -> None:
            super().__init__({}, set())
            self.why = why

        def set(self, key: str, value: str) -> None:
            raise RuntimeError(self.why)

    metadata = '{"run_id": "r", "fencing_token": 7}'
    refused = "[CONFIG_NOT_AVAILABLE.WITHOUT_SUGGESTION] Configuration ... is not available. SQLSTATE: 42K0I"
    databricks = {"DATABRICKS_RUNTIME_VERSION": "client.6"}
    accepted = _Conf({}, set())
    assert record_commit_metadata(_Spark(accepted), metadata, databricks) is True
    assert accepted.values == {COMMIT_METADATA_CONF: metadata}
    assert record_commit_metadata(_Spark(Refusing(refused)), metadata, databricks) is False
    with pytest.raises(RuntimeError, match="CONFIG_NOT_AVAILABLE"):  # off Databricks, a refusal fails the run
        record_commit_metadata(_Spark(Refusing(refused)), metadata, {})
    with pytest.raises(RuntimeError, match="denied"):  # on Databricks, any other refusal still does
        record_commit_metadata(_Spark(Refusing("permission denied")), metadata, databricks)


def test_the_reading_process_runs_without_a_fips_switch_that_says_off() -> None:
    """Serverless sets OPENSSL_FORCE_FIPS_MODE=0; the OpenSSL 1.1.1 psycopg's aarch64 wheel bundles turns FIPS on when
    the variable merely exists, then aborts. The child process doesn't get it when it says off, and nothing else."""
    job = {"PATH": "/usr/bin", "OPENSSL_FORCE_FIPS_MODE": "0", "DATABRICKS_RUNTIME_VERSION": "client.6"}
    assert child_environment(job) == {"PATH": "/usr/bin", "DATABRICKS_RUNTIME_VERSION": "client.6"}
    assert child_environment(job | {"OPENSSL_FORCE_FIPS_MODE": "1"})["OPENSSL_FORCE_FIPS_MODE"] == "1"  # really on
    assert child_environment({"PATH": "/usr/bin"}) == {"PATH": "/usr/bin"}
