"""The narrow vault lookup on a real local Delta table (Stage 11d): values of tokens in one scope only, searched by a
part of a value, always at the current version, and nothing for a lake without the vault. The same rows through the
reference lookup give the same answers."""

from __future__ import annotations

from pathlib import Path

import pytest
from pyspark.sql import SparkSession

from close_contracts.personal import TEST_KEY, Tokenizer
from close_contracts.resolver import PathTableResolver
from close_contracts.table_schemas import REGISTRY
from close_contracts.tables import Tables
from close_engine.io.rows import frame
from close_platform.query.vault import MAX_FOUND, DataFrameVault, ReferenceVault, Revealed

pytestmark = pytest.mark.spark


@pytest.fixture(scope="module")
def spark() -> SparkSession:
    from close_engine.session import LocalSparkOptions, build_local_session

    active = SparkSession.getActiveSession()
    return active or build_local_session(
        LocalSparkOptions(app_name="close-vault-tests", master="local[2]", driver_memory="1g", shuffle_partitions=2)
    )


def _rows() -> list[dict[str, object]]:
    t = Tokenizer(TEST_KEY)
    t.rows("landing.orders", [{"entity_id": "US01", "buyer_id": "BUS01000001", "seller_id": "SUS01000001"}])
    t.rows("landing.orders", [{"entity_id": "EU01", "buyer_id": "BEU01000001", "seller_id": "SUS01000001"}])
    t.rows("landing.bank_statement_lines", [{"customer_reference": None, "text": "REFUND J SMITH 0012"}])
    return t.vault()


def test_a_reveal_names_only_the_scopes_tokens_and_a_search_finds_by_part(spark: SparkSession, tmp_path: Path) -> None:
    resolver = PathTableResolver(lake_root=tmp_path.as_uri())
    rows = _rows()
    frame(spark, REGISTRY[Tables.PII_VAULT], rows).write.format("delta").save(resolver.location(Tables.PII_VAULT))
    lookup, reference = DataFrameVault(lambda work: work(spark), resolver), ReferenceVault(rows)
    seller = next(r for r in rows if r["value"] == "SUS01000001")["token"]
    eu_buyer = next(r for r in rows if r["value"] == "BEU01000001")["token"]
    found = lookup.reveal("US01", [str(seller), str(eu_buyer)])
    assert found == [Revealed(str(seller), "landing.orders.seller_id", "SUS01000001")]  # the EU buyer isn't in US01
    assert found == reference.reveal("US01", [str(seller), str(eu_buyer)])
    assert [r.value for r in lookup.reveal("EU01", [str(eu_buyer)])] == ["BEU01000001"]
    assert [r.value for r in lookup.search("GLOBAL", "SMITH")] == ["REFUND J SMITH 0012"]
    assert lookup.search("US01", "SMITH") == []
    assert {r.value for r in lookup.search("US01", "01000001")} == {"BUS01000001", "SUS01000001"}
    assert lookup.search("US01", "01000001") == reference.search("US01", "01000001")
    assert MAX_FOUND == 50


def test_an_erased_token_is_gone_from_the_next_read(spark: SparkSession, tmp_path: Path) -> None:
    from delta.tables import DeltaTable
    from pyspark.sql import functions as F

    resolver = PathTableResolver(lake_root=tmp_path.as_uri())
    rows = _rows()
    path = resolver.location(Tables.PII_VAULT)
    frame(spark, REGISTRY[Tables.PII_VAULT], rows).write.format("delta").save(path)
    lookup = DataFrameVault(lambda work: work(spark), resolver)
    seller = str(next(r for r in rows if r["value"] == "SUS01000001")["token"])
    assert lookup.reveal("US01", [seller])
    DeltaTable.forPath(spark, path).delete(F.col("token") == F.lit(seller))
    assert lookup.reveal("US01", [seller]) == []  # the current version: no read travels in time
    assert lookup.reveal("EU01", [seller]) == []  # every scope's row went


def test_no_vault_reveals_nothing(spark: SparkSession, tmp_path: Path) -> None:
    lookup = DataFrameVault(lambda work: work(spark), PathTableResolver(lake_root=tmp_path.as_uri()))
    assert lookup.reveal("US01", ["pii_" + "0" * 32]) == []
    assert lookup.search("US01", "SUS01") == []
