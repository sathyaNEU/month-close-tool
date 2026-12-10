"""The route inventory (Gate 4): nothing is reachable by accident.

It reads the published OpenAPI document, which lists every operation the app serves:

- Every operation declares its access (``x-close-access``): ``public``, ``authenticated`` or an action.
- Every POST requires ``Idempotency-Key``.
- Every ``authenticated`` operation is reviewed here for how it limits what it returns to the caller's
  entities. This replaces the roadmap's query-template registry (ADR-0009: reads are typed query specs,
  and the query engine always adds the caller's entity filter).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from close_app.authz import ACCESS_KEY, Action
from close_app.main import create_app

# Each authenticated read, and why it cannot leak another entity's data.
AUTHENTICATED_READS = {
    ("GET", "/api/v1/whoami"): "the caller's own identity and assignments",
    ("GET", "/api/v1/roles"): "the role catalog; no entity data",
    ("GET", "/api/v1/smoke/runs/{run_id}"): "the result is cut to the caller's entities",
    ("GET", "/api/v1/smoke/runs/{run_id}/rows"): "a QuerySpec; the query engine adds the entity filter",
    ("GET", "/api/v1/smoke/runs/{run_id}/totals"): "a QuerySpec; the query engine adds the entity filter",
    ("GET", "/api/v1/delegations"): "only the caller's own delegations, given or received",
    ("GET", "/api/v1/notifications"): "only the caller's own notifications",
    ("POST", "/api/v1/notifications/{notification_id}:read"): "only the caller's own notification; another's is a 404",
    ("GET", "/api/v1/people"): "names of the caller and of people with a role in the caller's entities or at GLOBAL",
}


def operations() -> Iterator[tuple[str, str, dict[str, Any]]]:
    for path, item in create_app().openapi()["paths"].items():
        for method, operation in item.items():
            yield method.upper(), path, operation


def test_the_inventory_sees_every_router() -> None:
    paths = {path for _, path, _ in operations()}
    for expected in ("/healthz", "/api/v1/whoami", "/api/v1/match-sets", "/api/v1/role-assignments"):
        assert expected in paths


def test_every_operation_declares_its_access() -> None:
    known = {"public", "authenticated"} | {a.value for a in Action}
    undeclared = [(m, p) for m, p, op in operations() if op.get(ACCESS_KEY) not in known]
    assert undeclared == []


READS_BY_POST = frozenset(
    {
        # Stage 11d: POSTs because what they take is personal or long, never in a URL. They change nothing, and
        # replaying one's answer would keep personal values in the database, so each is a new read, audited again.
        "/api/v1/personal-data/reveal",
        "/api/v1/personal-data/search",
    }
)


def test_every_post_requires_an_idempotency_key() -> None:
    def has_key(op: dict[str, Any]) -> bool:
        return any(q["in"] == "header" and q["name"].lower() == "idempotency-key" for q in op.get("parameters", []))

    posts = [(p, has_key(op)) for m, p, op in operations() if m == "POST"]
    assert [p for p, keyed in posts if not keyed and p not in READS_BY_POST] == []
    assert [p for p, keyed in posts if keyed and p in READS_BY_POST] == []  # the list names only reads


def test_every_authenticated_operation_is_reviewed_for_entity_scoping() -> None:
    authenticated = {(m, p) for m, p, op in operations() if op.get(ACCESS_KEY) == "authenticated"}
    assert authenticated == set(AUTHENTICATED_READS)


def test_public_operations_are_only_health_and_readiness() -> None:
    assert {p for _, p, op in operations() if op.get(ACCESS_KEY) == "public"} == {"/healthz", "/readyz"}


def _models(schema: dict[str, Any]) -> list[str | None]:
    """The component models a body schema names (an optional body is ``anyOf`` the model and null); None for an
    inline schema, which names no model and so forbids nothing."""
    if "$ref" in schema:
        return [str(schema["$ref"]).rsplit("/", 1)[1]]
    branches = [s for key in ("anyOf", "oneOf", "allOf") for s in schema.get(key, []) if s.get("type") != "null"]
    return [name for branch in branches for name in _models(branch)] if branches else [None]


def test_every_request_body_refuses_fields_it_does_not_know() -> None:
    """Stage 11b: a body with an unknown field is a 422, never quietly ignored (a misspelled control field must not
    pass as if it were absent). Every JSON body an operation takes is a model that forbids extra fields, which the
    published document says as ``additionalProperties: false``; a raw body (a CSV, a workbook) has no fields."""
    components = create_app().openapi()["components"]["schemas"]
    lax, checked = [], 0
    for method, path, op in operations():
        body = op.get("requestBody", {}).get("content", {}).get("application/json")
        for name in _models(body["schema"]) if body else []:
            checked += 1
            if name is None or components[name].get("additionalProperties") is not False:
                lax.append((method, path, name))
    assert checked >= 100  # the scan finds the bodies
    assert lax == []


# Stage 12a: each list that is not paged, and why it stays small: bounded by its parent or by what an admin keeps.
BOUNDED_LISTS = {
    "/api/v1/roles": "the role catalog",
    "/api/v1/configuration/export": "the active configuration versions, 500 at most (Stage 16a)",
    "/api/v1/access-reviews": "the newest 100 reviews; one opens a quarter or so",
    "/api/v1/erp/trial-balances": "one entity's uploads for one period",
    "/api/v1/journals/{journal_id}/attachments": "one journal's",
    "/api/v1/journals/{journal_id}/history": "one journal's",
    "/api/v1/journals/{journal_id}/erp-answers": "one journal's: the newest 200",  # Stage 16c-1
    "/api/v1/journals/{journal_id}/comments": "one journal's: the first 500, with how many there are",  # 16d-1
    "/api/v1/journals/{journal_id}/links": "one journal's: 20 live at most, and the first 200 with removed ones",
    "/api/v1/people": "the ids asked for, or the first matches of a search",
    "/api/v1/recurring-schedule": "one entity's recurring journals, as an administrator configured them",
    "/api/v1/journal-rule-summary": "one entity's active journal rules, as an administrator configured them",  # 16b-3
    "/api/v1/posting/tie-out": "one entity's posting totals, by period",
    "/api/v1/gl/erp-tie-out": "one entity's accounts in one period",
    "/api/v1/supporting/runs/{run_id}": "one run's balances",
    "/api/v1/reconciliations/{entity_id}/{period}/{profile_id}": "one reconciliation's items",
    "/api/v1/matching/sets": "the match sets an install keeps, as its administrators configure them",  # Stage 15c
    "/api/v1/matching/commands/{command_id}": "one command's items: 200 at most",  # Stage 15b-2
    "/api/v1/matching/sets/{match_set_id}/comments": "one item's or group's comments: the first 500",  # Stage 15b-3
    "/api/v1/matching/sets/{match_set_id}/views": "one's own 50 views and the shared ones: the first 250",  # 15d
    "/api/v1/matching/sets/{match_set_id}/members": "the items of the groups asked for: 100 groups at most",
    "/api/v1/matching/tables": "the tables administrators register from the workspace: 200 at most",  # Stage 15e-2
    "/api/v1/matching/sets/{match_set_id}/items/{item_id}/links": "one item's hand-offs: 100 at most",  # 15e-3
}
CONFIG_LISTS = "an administrator's configurations, or one configuration's versions"


def _lists(schema: dict[str, Any], components: dict[str, Any]) -> bool:
    """Whether a response schema is a list: an object whose ``items`` is an array."""
    if "$ref" in schema:
        schema = components[str(schema["$ref"]).rsplit("/", 1)[1]]
    return schema.get("properties", {}).get("items", {}).get("type") == "array"


def test_every_list_is_paged_or_bounded_by_its_parent() -> None:
    """Stage 12a: a list that grows with people or time takes a ``cursor`` and gives a ``next_cursor``; any other
    list says here why it stays small."""
    components = create_app().openapi()["components"]["schemas"]
    unpaged = []
    for method, path, op in operations():
        schema = op.get("responses", {}).get("200", {}).get("content", {}).get("application/json", {}).get("schema")
        if method != "GET" or schema is None or not _lists(schema, components):
            continue
        params = {p["name"] for p in op.get("parameters", []) if p.get("in") == "query"}
        model = components[str(schema["$ref"]).rsplit("/", 1)[1]] if "$ref" in schema else schema
        fields = model.get("properties", {})
        paged = ("cursor" in params and "next_cursor" in fields) or ("after" in params and "next_after" in fields)
        if not paged and path not in BOUNDED_LISTS and model.get("title") != "ConfigVersionList":
            unpaged.append(path)
    assert unpaged == []
    assert CONFIG_LISTS  # the configuration lists: bounded by what an administrator keeps
