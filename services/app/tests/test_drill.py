"""The restore drill's checks on a database (Stage 11c, ADR-0026): the head and the key counts read before branching,
and a copy that holds the whole chain up to and past that head; a copy missing the head's event, or one whose chain
breaks, fails."""

from __future__ import annotations

import argparse

import pytest
from fastapi.testclient import TestClient
from journalkit import create, open_period, set_up
from sqlalchemy import Engine, text

from close_app import drill

pytestmark = pytest.mark.pg


def test_a_copy_holding_the_head_read_before_it_was_made_passes_and_one_without_it_fails(
    client: TestClient, engine: Engine
) -> None:
    set_up(engine)
    open_period(engine)
    create(client)  # an audited change, so the chain has a head to read
    with engine.connect() as conn:
        before = drill.head(conn)
        counted = drill.counts(conn)
    assert before["seq"] > 0
    assert set(counted) == set(drill.COUNTED)
    create(client)  # the source moves on after the head is read, as a running install would
    with engine.connect() as conn:
        copy = drill.check_copy(conn, before["seq"], before["hash"])
        assert copy["ok"] is True
        assert (copy["chain_ok"], copy["head_found"]) == (True, True)
        assert copy["head_seq"] > before["seq"]
        assert copy["counts"]["journals"] == counted["journals"] + 1
        assert drill.check_copy(conn, before["seq"], "0" * 64)["ok"] is False  # not the event that was read
        missing = drill.check_copy(conn, copy["head_seq"] + 10, before["hash"])
        assert (missing["ok"], missing["head_found"]) == (False, False)  # a copy older than the head read


def test_a_copy_whose_chain_breaks_fails(client: TestClient, engine: Engine, admin_engine: Engine) -> None:
    set_up(engine)
    open_period(engine)
    create(client)
    with engine.connect() as conn:
        before = drill.head(conn)
    with admin_engine.begin() as tx:  # as the migrator could: a record changed without its hash
        tx.execute(text("SET LOCAL ROLE close_migrator"))
        tx.execute(text("UPDATE audit_events SET actor = 'someone-else' WHERE seq = 1"))
    with engine.connect() as conn:
        copy = drill.check_copy(conn, before["seq"], before["hash"])
    assert (copy["ok"], copy["chain_ok"], copy["head_found"]) == (False, False, True)
    assert copy["reason"] == "the record does not match its hash"


def test_a_position_is_a_sequence_and_a_hash() -> None:
    assert drill.position("12:" + "a" * 64) == (12, "a" * 64)
    for bad in ("12", "x:" + "a" * 64, "12:" + "A" * 64, "12:abc"):
        with pytest.raises(argparse.ArgumentTypeError):
            drill.position(bad)
