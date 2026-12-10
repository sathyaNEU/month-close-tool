"""Configuration moved between installs as a bundle (Gate 16a).

- **Export** gives the active versions of the kinds asked for that the caller reads, with their hashes and the
  bundle's, in the order an import makes them, and is audited.
- **Import** makes the next draft of each item whose specification differs from the latest version here, all or
  nothing and in dependency order; unchanged items are skipped; a draft takes effect after the version active here;
  nothing is activated. A dry run makes nothing. A bundle changed on the way is refused, and so is an item its kind's
  rules refuse, naming it. Authoring needs ``config.author``; reading ``config.read``.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from journalkit import h
from sqlalchemy import Engine, text
from test_journaling_configs_api import APPROVER, AUTHOR, activate, samples

from close_app.config_bundles import MAX_BYTES, bundle_hash
from close_contracts.canonical_json import content_sha256

pytestmark = pytest.mark.pg
EXPORT = "/api/v1/configuration/export"
IMPORT = "/api/v1/configuration/import"
AUDITOR = "6003"


@pytest.fixture
def ready(client: TestClient, engine: Engine) -> None:
    for scope in ("GLOBAL", "US01", "EU01"):
        assign(engine, AUTHOR, "config_author", scope)
        assign(engine, APPROVER, "config_approver", scope)
    assign(engine, AUDITOR, "auditor", "GLOBAL")
    for resource in ("accounts", "dimensions", "entities", "approval-matrices"):
        activate(client, resource, samples(resource)[0])
    for template in samples("journal-templates")[:2]:
        activate(client, "journal-templates", template)


def exported(client: TestClient, *kinds: str, user: str = AUTHOR) -> dict[str, Any]:
    r = client.get(EXPORT, params=[("kind", k) for k in kinds], headers=h(user))
    assert r.status_code == 200, r.text
    bundle: dict[str, Any] = r.json()
    return bundle


def imported(client: TestClient, bundle: dict[str, Any], *, dry_run: bool = False, user: str = AUTHOR) -> Any:
    return client.post(IMPORT, json={"bundle": bundle, "dry_run": dry_run}, headers=h(user))


def changed(bundle: dict[str, Any], index: int, **spec: Any) -> dict[str, Any]:
    """The bundle as another install would export it with item ``index`` changed: its hashes worked out again."""
    out = copy.deepcopy(bundle)
    item = out["items"][index]
    item["spec"] |= spec
    item["content_hash"] = content_sha256(item["spec"])
    out["bundle_hash"] = bundle_hash(out["items"])
    return out


def versions(engine: Engine, kind: str) -> list[tuple[str, int, str]]:
    query = text("SELECT config_id, version, status FROM config_versions WHERE kind = :k ORDER BY config_id, version")
    with engine.connect() as conn:
        return [(r[0], int(r[1]), r[2]) for r in conn.execute(query, {"k": kind})]


def test_an_export_is_the_active_versions_with_their_hashes_in_the_order_an_import_makes_them(
    client: TestClient, engine: Engine, ready: None
) -> None:
    bundle = exported(client, "journal_template", "chart_of_accounts")
    kinds = [(i["kind"], i["config_id"]) for i in bundle["items"]]
    assert kinds[0] == ("chart_of_accounts", "sample_chart")  # what the templates reference comes first
    assert [k for k, _ in kinds[1:]] == ["journal_template", "journal_template"]
    assert all(content_sha256(i["spec"]) == i["content_hash"] for i in bundle["items"])
    assert bundle["bundle_hash"] == bundle_hash(bundle["items"])
    assert (bundle["format"], bundle["format_version"], bundle["exported_by"]) == ("closewise.configuration", 1, AUTHOR)
    assert len(exported(client, user=AUDITOR)["items"]) == 6  # every kind: chart, dimensions, entities, matrix, two
    with engine.connect() as conn:
        audited = conn.execute(text("SELECT payload FROM audit_events WHERE action = 'configuration.export'")).all()
    assert [a[0]["items"] for a in audited] == [3, 6]
    assert client.get(EXPORT, headers=h("9999")).status_code == 403  # no configuration to read


def test_an_export_holds_only_the_entity_scoped_versions_its_caller_reads(
    client: TestClient, engine: Engine, ready: None
) -> None:
    assign(engine, "1001", "journal_preparer", "US01")  # the sample recurring journal's preparer
    activate(client, "recurring-journals", samples("recurring-journals")[0])  # a US01 recurring journal
    assign(engine, "8001", "config_author", "EU01")  # reads and authors configuration in EU01 only
    assert [i["config_id"] for i in exported(client, "recurring_journal")["items"]] == ["sample_reserve_top_up"]
    assert exported(client, "recurring_journal", user="8001")["items"] == []
    assert [i["kind"] for i in exported(client, "chart_of_accounts", user="8001")["items"]] == ["chart_of_accounts"]


def test_an_import_makes_drafts_of_what_changed_and_a_dry_run_makes_nothing(
    client: TestClient, engine: Engine, ready: None
) -> None:
    bundle = exported(client, "journal_template", "chart_of_accounts")
    same = imported(client, bundle)
    assert same.status_code == 201, same.text
    assert [i["outcome"] for i in same.json()["items"]] == ["unchanged"] * 3
    before = versions(engine, "journal_template")

    other = changed(bundle, 1, name="Standard journal, as the other install has it")
    dry = imported(client, other, dry_run=True)
    assert dry.status_code == 200, dry.text
    [made] = [i for i in dry.json()["items"] if i["outcome"] == "created"]
    assert (made["config_id"], made["version"], made["status"]) == (bundle["items"][1]["config_id"], 2, "draft")
    assert made["effective_from"] == "2026-06-02"  # the day after the version active here
    assert versions(engine, "journal_template") == before  # a dry run makes nothing

    done = imported(client, other)
    assert done.status_code == 201, done.text
    assert [i["outcome"] for i in done.json()["items"]] == ["unchanged", "created", "unchanged"]
    assert versions(engine, "journal_template") == sorted([*before, (made["config_id"], 2, "draft")])
    again = imported(client, other)  # a new request: the draft is the latest version here, and it is the same
    assert [i["outcome"] for i in again.json()["items"]] == ["unchanged"] * 3
    audited = text("SELECT payload FROM audit_events WHERE action = 'configuration.import' ORDER BY seq")
    with engine.connect() as conn:
        created = [row[0]["created"] for row in conn.execute(audited)]
    assert created == [[], [f"journal_template:{made['config_id']}:v2"], []]  # each import, the dry run not


def test_a_changed_bundle_or_an_item_its_kind_refuses_refuses_the_whole_import(
    client: TestClient, engine: Engine, ready: None
) -> None:
    bundle = exported(client, "journal_template", "chart_of_accounts")
    tampered = copy.deepcopy(bundle)
    tampered["items"][1]["spec"]["name"] = "Changed on the way"
    tampered["bundle_hash"] = bundle_hash(tampered["items"])
    r = imported(client, tampered)
    assert (r.status_code, r.json()["title"]) == (422, "An item's hash doesn't match its specification")
    assert r.json()["item"]["index"] == 1
    whole = copy.deepcopy(bundle)
    whole["bundle_hash"] = "0" * 64
    assert imported(client, whole).json()["title"] == "The bundle's hash doesn't match its items"

    good_then_bad = changed(changed(bundle, 1, name="A good change"), 2, max_lines=1)  # a template of 1 line
    before = versions(engine, "journal_template")
    refused = imported(client, good_then_bad)
    assert refused.status_code == 422, refused.text
    assert refused.json()["title"].startswith("Item 3 can't be imported: ")
    assert refused.json()["item"] == {"index": 2, "kind": "journal_template",
                                      "config_id": bundle["items"][2]["config_id"]}  # fmt: skip
    assert versions(engine, "journal_template") == before  # nothing made, the good change included

    renamed = changed(bundle, 1, template_id="another_id")  # the item's id isn't its specification's
    assert imported(client, renamed).json()["title"].endswith("The item's id isn't its specification's")
    assert imported(client, bundle, user=AUDITOR).status_code == 403  # reads configuration, doesn't author it
    too_many = bundle | {"items": bundle["items"] * 200}
    assert imported(client, too_many).status_code == 422
    too_large = changed(bundle, 1, description="x" * MAX_BYTES)  # a valid bundle, but more than 5 MiB of it
    refused = imported(client, too_large)
    assert (refused.status_code, refused.json()["title"]) == (413, "The bundle is too large")
