"""Tokens for personal data (Stage 11d, ADR-0027): the token, the registry of personal columns, re-keyed identities and
the vault rows a tokenizer records."""

from __future__ import annotations

import base64
import json
from importlib import resources

import pytest

from close_contracts.canonical_json import canonical_json
from close_contracts.default_sources import IDENTITY_KEYS, source_key
from close_contracts.personal import (
    COUNTERPARTIES,
    GLOBAL_SCOPE,
    IDENTITY_POSITIONS,
    PERSONAL,
    TAG,
    TEST_KEY,
    TOKEN_RE,
    Kind,
    PersonalDataError,
    Tokenizer,
    is_token,
    key_from_text,
    token,
    tokens_in,
)
from close_contracts.table_schemas import LANDING_TABLES, REGISTRY
from close_contracts.tables import Tables

LANDING = {s.table.key: s for s in LANDING_TABLES}


def _vectors() -> dict[str, object]:
    text = resources.files("close_contracts").joinpath("test_vectors/pii.json").read_text(encoding="utf-8")
    loaded = json.loads(text)
    assert isinstance(loaded, dict)
    return loaded


KEYS = {"test": TEST_KEY, "counting": bytes(range(1, 33))}  # the vectors name their keys: public ones, never real


def test_the_shared_vectors_hold_for_this_implementation() -> None:
    # A later Spark ingest must give the same tokens: these vectors are the contract between the two.
    vectors = _vectors()
    assert vectors["tag_hex"] == TAG.hex()
    for v in vectors["tokens"]:  # type: ignore[attr-defined]
        assert token(KEYS[v["key"]], v["value"]) == v["expected"]
    for v in vectors["texts"]:  # type: ignore[attr-defined]
        assert Tokenizer(KEYS[v["key"]]).text(v["value"]) == v["expected"]
    assert {v["key"] for v in vectors["tokens"]} == set(KEYS)  # type: ignore[attr-defined]


def test_a_token_is_fixed_length_hex_keyed_and_the_same_for_the_same_value() -> None:
    other = bytes(range(1, 33))
    made = token(TEST_KEY, "SUS01000123")
    assert TOKEN_RE.fullmatch(made)
    assert len(made) == 36
    assert is_token(made)
    assert made == token(TEST_KEY, "SUS01000123")
    assert made != token(other, "SUS01000123")  # another install's key, another token
    assert made != token(TEST_KEY, "SUS01000124")
    assert not is_token("SUS01000123")
    assert not is_token(made.upper())
    assert not is_token(None)


def test_a_token_never_spells_a_counterparty_so_a_name_search_cant_find_one_inside_it() -> None:
    hex_letters = set("0123456789ABCDEF")
    assert all(set(name) - hex_letters for name in COUNTERPARTIES)
    assert "PII_" not in COUNTERPARTIES


def test_the_key_must_be_32_bytes_and_its_secret_base64() -> None:
    with pytest.raises(PersonalDataError, match="at least 32 bytes"):
        Tokenizer(b"short")
    assert key_from_text(base64.b64encode(bytes(32)).decode() + "\n") == bytes(32)
    with pytest.raises(PersonalDataError, match="not base64"):
        key_from_text("not base64 at all!")
    with pytest.raises(PersonalDataError, match="at least 32 bytes"):
        key_from_text(base64.b64encode(bytes(16)).decode())


def test_the_registry_names_real_landing_columns_and_each_rows_entity() -> None:
    for table, personal in PERSONAL.items():
        columns = {c.name for c in LANDING[table].columns}
        assert set(personal.columns) <= columns, table
        assert personal.scope_column is None or personal.scope_column in columns, table
        # A table with an entity column scopes its tokens by it; only bank lines and carrier invoices have none.
        assert (personal.scope_column is None) == ("entity_id" not in columns), table
        text = [c for c, kind in personal.columns.items() if kind is Kind.TEXT]
        assert not set(text) & set(IDENTITY_KEYS[table]), table  # free text is never an identity
    assert IDENTITY_POSITIONS == {"landing.sellers": (0,), "landing.payout_items": (1,)}


def test_rows_get_tokens_in_their_personal_columns_and_the_vault_their_values() -> None:
    t = Tokenizer(TEST_KEY)
    order = {"order_id": "O-1", "entity_id": "US01", "buyer_id": "BUS01000001", "seller_id": "SUS01000001"}
    payable = {"payable_id": "P-1", "entity_id": "EU01", "seller_id": "SUS01000001", "transfer_group": "", "x": 1}
    (out,) = t.rows("landing.orders", [order])
    assert out == dict(order, buyer_id=token(TEST_KEY, "BUS01000001"), seller_id=token(TEST_KEY, "SUS01000001"))
    assert order["buyer_id"] == "BUS01000001"  # the input row is left as it was
    (kept,) = t.rows("landing.seller_payables", [payable])
    assert kept["transfer_group"] == ""  # empty stays empty
    assert kept["x"] == 1  # and other columns as they were
    seller = token(TEST_KEY, "SUS01000001")
    assert kept["seller_id"] == seller == out["seller_id"]  # one domain: equal values, equal tokens
    vault = t.vault()
    assert vault == sorted(vault, key=lambda r: (r["token"], r["scope"]))
    assert {(r["token"], r["scope"], r["value"]) for r in vault} == {
        (token(TEST_KEY, "BUS01000001"), "US01", "BUS01000001"),
        (seller, "US01", "SUS01000001"),
        (seller, "EU01", "SUS01000001"),  # the same seller seen in another entity: revealable there too
    }
    assert {r["source_column"] for r in vault if r["scope"] == "EU01"} == {"landing.seller_payables.seller_id"}
    assert t.vault() == []  # handed over once
    t.rows("landing.orders", [order])
    assert t.vault() == []  # and never recorded again
    assert t.pending == 0
    rates = [{"rate": "1.1"}]
    assert t.rows("ref.fx_rates", rates) == rates


def test_bank_text_keeps_known_counterparties_and_rows_of_no_entity_are_global() -> None:
    t = Tokenizer(TEST_KEY)
    line = {"statement_id": "STM-1", "line_id": "0001", "customer_reference": None, "text": "STRIPE PAYOUT TRC0123"}
    (out,) = t.rows("landing.bank_statement_lines", [line])
    assert out["customer_reference"] is None
    assert out["text"] == f"STRIPE {token(TEST_KEY, 'STRIPE PAYOUT TRC0123')}"
    assert t.text("paypal funding FND-1") == f"PAYPAL {token(TEST_KEY, 'paypal funding FND-1')}"
    assert t.text("STRIPED SHIRT REFUND") == token(TEST_KEY, "STRIPED SHIRT REFUND")  # a word, not the name
    assert t.text("ADYEN/STRIPE") == f"ADYEN STRIPE {token(TEST_KEY, 'ADYEN/STRIPE')}"
    assert t.vault() == [
        {
            "token": token(TEST_KEY, "STRIPE PAYOUT TRC0123"),
            "scope": GLOBAL_SCOPE,
            "value": "STRIPE PAYOUT TRC0123",
            "source_column": "landing.bank_statement_lines.text",
        }
    ]
    with pytest.raises(PersonalDataError, match="no text"):
        t.rows("landing.bank_statement_lines", [{"customer_reference": None}])


def test_source_keys_carry_the_tokens_of_their_personal_identity_values() -> None:
    t = Tokenizer(TEST_KEY)
    payout = source_key(["hyperwallet", "pmt-SUS01000001-20260702"])
    assert t.source_key("landing.payout_items", payout) == source_key(
        ["hyperwallet", token(TEST_KEY, "pmt-SUS01000001-20260702")]
    )
    assert t.source_key("landing.sellers", source_key(["SUS01000001"])) == source_key([token(TEST_KEY, "SUS01000001")])
    lines = source_key(["STM-US01-OPER-001-20260702", "0001"])
    assert t.source_key("landing.bank_statement_lines", lines) == lines
    rekeyed = t.source_key("landing.payout_items", payout)
    assert canonical_json(json.loads(rekeyed)).decode() == rekeyed
    assert t.vault() == []  # naming a token records nothing: the row that holds it does


def test_tokens_in_finds_each_token_once_in_order() -> None:
    a, b = token(TEST_KEY, "a"), token(TEST_KEY, "b")
    assert tokens_in(f"STRIPE {b}\n{a}, {b}; {a.upper()}") == [b, a]
    assert tokens_in("no tokens here") == []


def test_the_vault_keeps_values_out_of_its_statistics_and_its_history_short() -> None:
    vault = REGISTRY[Tables.PII_VAULT]
    assert [c.name for c in vault.columns][-1] == "value"
    assert "value" not in vault.extra["delta.dataSkippingStatsColumns"].split(",")
    assert vault.extra["delta.enableDeletionVectors"] == "false"
    assert vault.natural_key == ("token", "scope")
    assert not vault.append_only  # erasure deletes
