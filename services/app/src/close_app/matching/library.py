"""The match set library (Stage 15c): every match set the caller may see, as a card, with its latest runs.

A card describes the version that runs (the active one) or, before any is active, the latest: its name, kind,
entities, sources and rule counts. Beside them, the latest version's number and status, so a draft or an approval in
progress shows, and the latest run in each entity where the caller reads matching. From Stage 15d, what waits for
people there too: the open exceptions and the commands waiting for a second person. One query reads the versions, one
the runs, and two the counts; none reads the lake.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Final

from sqlalchemy import Connection, text

from close_app.authz import Action, allowed_any, holds
from close_app.identity import Principal
from close_app.matching.runs import run_json

_VERSIONS: Final = text(
    "SELECT config_id, version, status, entity_ids, spec FROM config_versions WHERE kind = 'match_set' "
    "ORDER BY config_id, version"
)
_LAST_RUNS: Final = text(
    "SELECT DISTINCT ON (match_set_id, entity_id) * FROM matching_runs WHERE entity_id = ANY (:e) "
    "ORDER BY match_set_id, entity_id, requested_at DESC, run_id"
)
_EXCEPTIONS: Final = text(
    "SELECT match_set_id, entity_id, count(*) AS n FROM matching_exceptions WHERE entity_id = ANY (:e) "
    "AND status <> 'resolved' GROUP BY match_set_id, entity_id"
)
_COUNTED: Final = ("open_exceptions", "awaiting_approval")
_AWAITING: Final = text(
    "SELECT match_set_id, entity_id, count(*) AS n FROM matching_commands WHERE entity_id = ANY (:e) "
    "AND status = 'awaiting_approval' GROUP BY match_set_id, entity_id"
)


def _card(versions: list[dict[str, Any]]) -> dict[str, Any]:
    latest = versions[-1]
    active = next((v for v in versions if v["status"] == "active"), None)
    shown = active or latest
    spec = shown["spec"]
    rules = spec.get("pass_rules", [])
    return {
        "match_set_id": latest["config_id"],
        "name": spec.get("name", latest["config_id"]),
        "kind": spec.get("kind", "matching"),
        "entity_ids": list(spec.get("entity_ids", [])),
        "sources": [f"{b['role']}: {b['source_id']}" for b in spec.get("sources", [])],
        "pass_rules": len(rules),
        "automatic_rules": sum(1 for r in rules if r.get("outcome") == "auto"),
        "timing_rules": len(spec.get("timing_rules", [])),
        "active_version": None if active is None else active["version"],
        "latest_version": latest["version"],
        "latest_status": latest["status"],
        "last_runs": [],
        "waiting": [],
    }


def library(conn: Connection, p: Principal) -> list[dict[str, Any]]:
    """The cards of the match sets the caller may read, by id."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in conn.execute(_VERSIONS).mappings():
        grouped.setdefault(str(row["config_id"]), []).append(dict(row))
    cards = {
        config_id: _card(versions)
        for config_id, versions in grouped.items()
        if allowed_any(p.assignments, Action.CONFIG_READ, versions[-1]["entity_ids"])
    }
    readable = sorted(e for e in p.entities if holds(p.assignments, Action.MATCHING_READ, e))
    for run in _runs(conn, readable):
        card = cards.get(str(run["match_set_id"]))
        if card is not None:
            card["last_runs"].append(run_json(run))
    for (match_set_id, entity_id), counts in sorted(_waiting(conn, readable).items()):
        if (card := cards.get(match_set_id)) is not None:
            card["waiting"].append({"entity_id": entity_id, **counts})
    return [cards[k] for k in sorted(cards)]


def _runs(conn: Connection, entities: list[str]) -> Iterable[Any]:
    if not entities:
        return []
    return conn.execute(_LAST_RUNS, {"e": entities}).mappings().all()


def _waiting(conn: Connection, entities: list[str]) -> dict[tuple[str, str], dict[str, int]]:
    """What waits for people, by match set and entity: open exceptions, and commands waiting for a second person."""
    out: dict[tuple[str, str], dict[str, int]] = {}
    if not entities:
        return out
    for query, key in ((_EXCEPTIONS, "open_exceptions"), (_AWAITING, "awaiting_approval")):
        for row in conn.execute(query, {"e": entities}).mappings():
            counts = out.setdefault((str(row["match_set_id"]), str(row["entity_id"])), dict.fromkeys(_COUNTED, 0))
            counts[key] = int(row["n"])
    return out
