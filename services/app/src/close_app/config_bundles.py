"""Configuration moved between installs as a bundle (Stage 16a, ADR-0040).

- **Export** gives the active versions of the kinds asked for that the caller may read: each with its kind, id,
  version, effective date, content hash and specification, and the bundle's own hash over them. A bundle holds 500
  items at most.
- **Import** checks the bundle's format and hash, and each item's hash over its specification as it was sent. Then,
  in one transaction, it makes the next draft version of each configuration whose specification differs from the
  latest version here; unchanged ones are skipped. The items are made in an order that puts what is referenced
  before what references it (the chart before the templates, the match sets before the profiles naming them), and
  each is checked by its kind's rules as a person's save is: one refused item refuses the bundle. A draft takes
  effect from the bundle's date, or the day after the version active here if that is later, so it can be activated.
  Nothing is ever activated by an import: the drafts go through maker-checker here.
- **A dry run** does all of it in a savepoint that is rolled back, and answers what an import would make.

The router (``routers/configs.py``) checks who may read and author each item, as its own routes do.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import Any, Final

from sqlalchemy import Connection, RowMapping, text

from close_app import audit, configs
from close_app.errors import Denied, Problem
from close_app.identity import Principal
from close_contracts.canonical_json import content_sha256
from close_contracts.config.envelope import ConfigKind, spec_hash

FORMAT: Final = "closewise.configuration"
FORMAT_VERSION: Final = 1
MAX_ITEMS: Final = 500
MAX_BYTES: Final = 5 * 1024 * 1024
# What is referenced comes before what references it: an import makes the items in this order.
ORDER: Final[tuple[ConfigKind, ...]] = (
    ConfigKind.CHART_OF_ACCOUNTS,
    ConfigKind.DIMENSION_SET,
    ConfigKind.ACCOUNTING_POLICY,
    ConfigKind.ACCOUNT_MAPPING,
    ConfigKind.EVENT_TYPE,
    ConfigKind.AUTO_JOURNAL_DEFINITION,
    ConfigKind.ENTITY_SET,
    ConfigKind.JOURNAL_TEMPLATE,
    ConfigKind.APPROVAL_MATRIX,
    ConfigKind.RECURRING_JOURNAL,
    ConfigKind.CLOSE_CHECKLIST,
    ConfigKind.FLUX_RULES,
    ConfigKind.DATA_SOURCE,
    ConfigKind.MATCH_SET,
    ConfigKind.RECONCILIATION_PROFILES,
    ConfigKind.JOURNAL_RULE,  # reads templates, match sets and reconciliation profiles
)
_ACTIVE_OF: Final = text(
    "SELECT * FROM config_versions WHERE status = 'active' AND kind = ANY (:kinds) ORDER BY kind, config_id"
)
_LATEST_LIVE: Final = text(
    "SELECT * FROM config_versions WHERE kind = :k AND config_id = :c "
    "AND status IN ('draft', 'submitted', 'approved', 'active') ORDER BY version DESC LIMIT 1"
)
_ACTIVE: Final = text("SELECT * FROM config_versions WHERE kind = :k AND config_id = :c AND status = 'active'")


def bundle_hash(items: Sequence[Mapping[str, Any]]) -> str:
    """SHA-256 of the items' canonical JSON (RFC 8785), as exported."""
    return content_sha256([dict(item) for item in items])


def _rank(kind: str) -> int:
    return ORDER.index(ConfigKind(kind))


def item_of(row: RowMapping) -> dict[str, Any]:
    return {
        "kind": row["kind"],
        "config_id": row["config_id"],
        "version": int(row["version"]),
        "effective_from": row["effective_from"].isoformat(),
        "content_hash": row["content_hash"],
        "spec": row["spec"],
    }


def export(
    tx: Connection, p: Principal, kinds: Sequence[ConfigKind], *, readable: Callable[[RowMapping], bool],
    request_id: str | None,
) -> dict[str, Any]:  # fmt: skip
    """The active versions of ``kinds`` the caller may read (``readable``), in the order an import makes them."""
    rows = [r for r in tx.execute(_ACTIVE_OF, {"kinds": [k.value for k in kinds]}).mappings() if readable(r)]
    if len(rows) > MAX_ITEMS:
        raise Problem(422, "The export is too large", f"{len(rows)} versions; export fewer kinds at a time "
                      f"({MAX_ITEMS} at most)", kind="validation-failed")  # fmt: skip
    items = [item_of(r) for r in sorted(rows, key=lambda r: (_rank(r["kind"]), r["config_id"]))]
    digest = bundle_hash(items)
    event = audit.Event(
        p.user_id,
        "configuration.export",
        entity_ids=(),
        target="configuration",
        payload={"kinds": sorted(k.value for k in kinds), "items": len(items), "bundle_hash": digest},
    )
    audit.append(tx, event, request_id)
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "exported_by": p.user_id,
        "items": items,
        "bundle_hash": digest,
    }


@dataclass(frozen=True)
class Item:
    """One item of a bundle sent to an import, checked against its hash."""

    kind: ConfigKind
    config_id: str
    version: int
    effective_from: date
    content_hash: str
    spec: dict[str, Any]

    def as_sent(self) -> dict[str, Any]:
        return {
            "kind": self.kind.value,
            "config_id": self.config_id,
            "version": self.version,
            "effective_from": self.effective_from.isoformat(),
            "content_hash": self.content_hash,
            "spec": self.spec,
        }


def _refused(
    n: int, item: Item, title: str, detail: str | None, status: int = 422, *, kind: str | None = "validation-failed",
    **extra: Any,
) -> Problem:  # fmt: skip
    where = {"index": n, "kind": item.kind.value, "config_id": item.config_id}
    return Problem(status, title, detail, kind=kind, item=where, **extra)


def _kind_of(problem: Problem) -> str | None:
    """The problem type's slug, as ``Problem`` takes it: an item's refusal keeps the type of what refused it."""
    prefix = "urn:close:problem:"
    return problem.type.removeprefix(prefix) if problem.type.startswith(prefix) else None


def checked(items: Sequence[Item], sent_hash: str) -> None:
    """The bundle's hash, and each item's hash over its specification as sent: a bundle changed on the way is refused
    whole. Parsing comes later, by this install's rules, which may add defaults the exporting install didn't have."""
    if bundle_hash([i.as_sent() for i in items]) != sent_hash:
        raise Problem(422, "The bundle's hash doesn't match its items", "it was changed after it was exported",
                      kind="validation-failed")  # fmt: skip
    for n, item in enumerate(items):
        if content_sha256(item.spec) != item.content_hash:
            raise _refused(n, item, "An item's hash doesn't match its specification", "it was changed after it "
                           "was exported")  # fmt: skip


def import_items(
    tx: Connection,
    items: Sequence[Item],
    *,
    p: Principal,
    parse: Callable[[ConfigKind, dict[str, Any]], configs.Parsed],
    author_new: Callable[[ConfigKind, configs.Parsed], None],
    author_existing: Callable[[ConfigKind, str, list[RowMapping]], None],
    request_id: str | None,
) -> list[dict[str, Any]]:
    """Make the next draft of each item that differs from the latest version here, in dependency order; what each
    item came to. The caller rolls back for a dry run."""
    out: list[dict[str, Any]] = []
    for n, item in sorted(enumerate(items), key=lambda pair: (_rank(pair[1].kind.value), pair[0])):
        try:
            parsed = parse(item.kind, item.spec)
            if parsed.config_id != item.config_id:
                raise Problem(422, "The item's id isn't its specification's", f"{item.config_id}, not "
                              f"{parsed.config_id}", kind="validation-failed")  # fmt: skip
            author_new(item.kind, parsed)
            latest = tx.execute(_LATEST_LIVE, {"k": item.kind.value, "c": parsed.config_id}).mappings().first()
            if latest is not None and latest["content_hash"] == spec_hash(parsed.model):
                out.append(_outcome(item, "unchanged", latest))
                continue
            active = tx.execute(_ACTIVE, {"k": item.kind.value, "c": parsed.config_id}).mappings().first()
            effective = item.effective_from
            if active is not None and active["effective_from"] >= effective:
                effective = active["effective_from"] + timedelta(days=1)  # so the draft can be activated here
            row = configs.create(
                tx,
                item.kind,
                parsed,
                effective,
                actor=p.user_id,
                request_id=request_id,
                authorize=partial(author_existing, item.kind, parsed.config_id),
            )
        except Denied:
            raise  # a refusal of the caller's authority is audited as such, and stays a refusal
        except Problem as exc:
            raise _refused(n, item, f"Item {n + 1} can't be imported: {exc.title}", exc.detail, exc.status,
                           kind=_kind_of(exc), issues=exc.extra.get("issues", [])) from None  # fmt: skip
        out.append(_outcome(item, "created", row))
    return out


def _outcome(item: Item, outcome: str, row: RowMapping) -> dict[str, Any]:
    return {
        "kind": item.kind.value,
        "config_id": row["config_id"],
        "outcome": outcome,
        "version": int(row["version"]),
        "status": row["status"],
        "effective_from": row["effective_from"].isoformat(),
    }


def audit_import(tx: Connection, p: Principal, sent_hash: str, made: Sequence[Mapping[str, Any]],
                 request_id: str | None) -> None:  # fmt: skip
    created = [f"{m['kind']}:{m['config_id']}:v{m['version']}" for m in made if m["outcome"] == "created"]
    event = audit.Event(
        p.user_id,
        "configuration.import",
        entity_ids=(),
        target="configuration",
        payload={"bundle_hash": sent_hash, "items": len(made), "created": created[:500]},
    )
    audit.append(tx, event, request_id)
