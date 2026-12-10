"""People's commands on a match set's results (Stage 15b-2, ADR-0034): recorded here, applied by the match set's next
run for the entity (:mod:`close_engine.reference.match_run`).

- **Making one** (:func:`check`, then :func:`create`) needs ``matching.command`` in the entity (a match preparer or a
  controller). A command names the items as the person saw them, each with its version, and a command on a group
  names the group. The app checks it against the results as the read path shows them now: each item is the match
  set's, at that version, in a state the command takes, and a command on a group names every item of a group in a
  state it takes. A match by hand is held to the match set's ``manual_match`` limits, and its currency and difference
  are recorded. A command naming an item that an open command names is refused (409), under an advisory lock per
  match set and entity.
- **A second person** (``matching.approve``: match approvers and controllers, never the person who asked) approves
  a match by hand that leaves a difference or spans currencies, every match by hand when the match set says
  ``always``, and unmatching a confirmed group (a group matched by hand is confirmed). They approve or decline it.
  The person who asked may cancel it until a run takes it.
- **Runs.** A command ready to apply starts a run of its match set and entity when none is in progress; otherwise
  the next run takes it. A run takes the queued commands, oldest first and at most ``PER_RUN``, into its snapshot
  (:func:`queued`, :func:`taken`). Settling the run records each one's outcome from the job's result line
  (:func:`settle`); a run that didn't succeed gives its commands back to the queue, and commands that arrived while it
  ran start the next one.
- **Audit:** ``matching.command`` when a command is made; ``matching.command.approve``, ``.decline`` and ``.cancel``;
  and ``matching.command.applied`` or ``.refused`` by ``system:matching`` when its run settles.
"""

from __future__ import annotations

import json
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from sqlalchemy import Connection, RowMapping, text

from close_app import audit, paging
from close_app.authz import Action
from close_app.errors import Denied, Problem
from close_app.guard import not_found
from close_app.identity import Principal
from close_contracts.config.match_set import MatchSet
from close_contracts.matching_commands import (
    GROUP_TAKES,
    ITEM_TAKES,
    NO_CURRENCY,
    CommandKind,
    MatchingCommand,
    manual_difference,
)
from close_contracts.query import Eq, In, QuerySpec, Sort
from close_contracts.queryable import MATCH_GROUPS

if TYPE_CHECKING:  # the context starts the runs, which take the commands: imported where used
    from close_app.context import AppContext

SETTLER: Final = "system:matching"
STATUSES: Final = ("awaiting_approval", "queued", "in_run", "applied", "refused", "declined", "cancelled")
OPEN: Final = ("awaiting_approval", "queued", "in_run")
PER_RUN: Final = 200  # the commands one run takes at most; the rest wait for the next
BATCH: Final = 100  # Stage 15d: the commands one batch makes at most...
BATCH_ITEMS: Final = 1000  # ...and the items they name in all
STALE: Final = "The command is out of date"
_ACTIVE: Final = text(
    "SELECT spec FROM config_versions WHERE kind = 'match_set' AND config_id = :c AND status = 'active'"
)
_LOCK: Final = text("SELECT pg_advisory_xact_lock(hashtextextended('matching.commands:' || :ms || ':' || :e, 0))")
_OVERLAP: Final = text(
    "SELECT command_id, item_ids FROM matching_commands WHERE match_set_id = :ms AND entity_id = :e "
    "AND status IN ('awaiting_approval', 'queued', 'in_run') AND item_ids && CAST(:ids AS text[]) "
    "ORDER BY requested_at, command_id LIMIT 1"
)
_INSERT: Final = text(
    "INSERT INTO matching_commands (command_id, match_set_id, entity_id, kind, group_id, items, item_ids, reason_code, "
    "comment, currency, difference_minor, needs_approval, status, requested_by) VALUES (:id, :ms, :e, :kind, :g, "
    "CAST(:items AS jsonb), CAST(:ids AS text[]), :reason, :comment, :currency, :difference, :needs, :status, :by)"
)
_ONE: Final = text("SELECT * FROM matching_commands WHERE command_id = :id")
_ONE_LOCKED: Final = text("SELECT * FROM matching_commands WHERE command_id = :id FOR UPDATE")
_DECIDE: Final = text(
    "UPDATE matching_commands SET status = :st, decided_by = :by, decided_at = clock_timestamp(), "
    "decision_comment = :comment, row_version = row_version + 1 WHERE command_id = :id"
)
_CANCEL: Final = text(
    "UPDATE matching_commands SET status = 'cancelled', row_version = row_version + 1 WHERE command_id = :id"
)
_QUEUED: Final = text(
    "SELECT * FROM matching_commands WHERE match_set_id = :ms AND entity_id = :e AND status = 'queued' "
    "ORDER BY requested_at, command_id LIMIT :n FOR UPDATE"
)
_TAKE: Final = text(
    "UPDATE matching_commands SET status = 'in_run', run_id = :run, row_version = row_version + 1 "
    "WHERE command_id = ANY (:ids)"
)
_IN_RUN: Final = text(
    "SELECT * FROM matching_commands WHERE run_id = :run AND status = 'in_run' ORDER BY requested_at, command_id "
    "FOR UPDATE"
)
_OUTCOME: Final = text(
    "UPDATE matching_commands SET status = :st, outcome_reason = :why, outcome_group_id = :g, "
    "settled_at = clock_timestamp(), row_version = row_version + 1 WHERE command_id = :id"
)
_REQUEUE: Final = text(
    "UPDATE matching_commands SET status = 'queued', row_version = row_version + 1 WHERE command_id = ANY (:ids)"
)
_WAITING: Final = text(
    "SELECT EXISTS (SELECT 1 FROM matching_commands WHERE match_set_id = :ms AND entity_id = :e "
    "AND status = 'queued' AND run_id IS NULL)"
)
_LIST: Final = (
    "SELECT * FROM matching_commands WHERE entity_id = ANY (:e) AND (CAST(:ms AS text) IS NULL OR match_set_id = :ms) "
    "AND (CAST(:st AS text[]) IS NULL OR status = ANY (CAST(:st AS text[]))) "
    "AND (CAST(:by AS text) IS NULL OR requested_by = :by)"
)
_AFTER: Final = (
    " AND (requested_at < CAST(:ct AS timestamptz) "
    "OR (requested_at = CAST(:ct AS timestamptz) AND command_id > CAST(:ci AS uuid)))"
)


@dataclass(frozen=True)
class Seen:
    """What the app found when it checked a command against the results: a match by hand's currency and difference,
    and whether a second person approves the command first."""

    currency: str | None
    difference: int | None
    needs_approval: bool


def target(command_id: UUID | str) -> str:
    return f"matching_command:{command_id}"


def plain(row: RowMapping) -> dict[str, Any]:
    """A command as the API shows it."""
    return {
        k: v.isoformat() if isinstance(v, datetime) else str(v) if isinstance(v, UUID) else v
        for k, v in row.items()
        if k != "item_ids"
    }


def active_match_set(conn: Connection, match_set_id: str, entity_id: str) -> MatchSet:
    """The match set's active version, which must cover the entity: a 409 otherwise."""
    found = conn.execute(_ACTIVE, {"c": match_set_id}).mappings().first()
    if found is None:
        raise Problem(409, "The match set has no active version", match_set_id, kind="conflict")
    match_set = MatchSet.model_validate(found["spec"])
    if entity_id not in match_set.entity_ids:
        raise Problem(409, "The match set doesn't cover the entity", f"{match_set_id}: {entity_id}", kind="conflict")
    return match_set


def _stale(detail: str) -> Problem:
    return Problem(409, STALE, detail, kind="conflict")


def _groups_by_id(
    ctx: AppContext, p: Principal, entity_id: str, match_set_id: str, group_ids: Sequence[str]
) -> dict[str, Mapping[str, Any]]:
    """The groups' current rows, by id, read a few hundred at a time (the read path's limit on ``In``)."""
    from close_app.matching.results import GROUP_COLUMNS
    from close_app.readpath import run_query

    out: dict[str, Mapping[str, Any]] = {}
    ids = sorted(set(group_ids))
    for start in range(0, len(ids), 200):
        chunk = tuple(ids[start : start + 200])
        key = (Eq("match_set_id", match_set_id), In("group_id", chunk))
        spec = QuerySpec(
            MATCH_GROUPS.key, GROUP_COLUMNS, key, (Sort("match_set_id"), Sort("group_id")), limit=len(chunk)
        )
        out.update({str(r["group_id"]): r for r in run_query(ctx, spec, p, [entity_id]).rows})
    return out


def _reads(
    ctx: AppContext, p: Principal, commands: Sequence[MatchingCommand]
) -> tuple[Mapping[str, dict[str, Any]], Mapping[str, Mapping[str, Any]]]:
    """What the commands name, as the read path shows it now: their items and their groups, by id."""
    from close_app.matching.results import items_by_id

    ms, entity = commands[0].match_set_id, commands[0].entity_id
    ids = [ref.item_id for c in commands for ref in c.items]
    groups = [str(c.group_id) for c in commands if c.kind in GROUP_TAKES]
    return items_by_id(ctx, p, entity, ms, ids), (_groups_by_id(ctx, p, entity, ms, groups) if groups else {})


def reason_problem(command: MatchingCommand, match_set: MatchSet) -> str | None:
    """Stage 15b-3: a command that must give a reason gives one of the match set's codes for its kind; any code given
    is one of them, when the match set has codes (without, any slug is taken)."""
    kind, code = command.kind.value, command.reason_code
    if code is None:
        required = kind in match_set.reason_required
        return f"{kind} gives one of {match_set.match_set_id}'s reason codes" if required else None
    codes = {r.code: r for r in match_set.reason_codes}
    if codes and (code not in codes or kind not in codes[code].kinds):
        return f"{code} is not one of {match_set.match_set_id}'s reason codes for {kind}"
    return None


def check(ctx: AppContext, p: Principal, command: MatchingCommand, match_set: MatchSet) -> Seen:
    """The command against the match set's results as the read path shows them now: a 409 for what changed since the
    person saw it, a 422 for a reason that isn't the match set's or a match by hand beyond its limits. The run checks
    it again when it applies it, against the results it continues from."""
    _reason(command, match_set)
    now, groups = _reads(ctx, p, [command])
    return _judge(command, match_set, now, groups)


def check_batch(ctx: AppContext, p: Principal, batch: Sequence[MatchingCommand], match_set: MatchSet) -> list[Seen]:
    """Every command of a batch (Stage 15d), as :func:`check` checks one, against one read of what they name: none is
    made unless each holds. Two commands naming one item, or more than ``BATCH_ITEMS`` items, are a 422; otherwise the
    answer names each command that doesn't hold and why (``refusals``), a 422 when one is invalid and a 409 when they
    all no longer hold."""
    named = Counter(ref.item_id for c in batch for ref in c.items)
    twice = sorted(i for i, n in named.items() if n > 1)
    if twice:
        raise Problem(
            422, "An item is named twice", f"item {twice[0]} is named by two commands of the batch",
            kind="validation-failed",
        )  # fmt: skip
    if sum(named.values()) > BATCH_ITEMS:
        raise Problem(
            422, "Too many items", f"a batch names {BATCH_ITEMS} items at most, not {sum(named.values())}",
            kind="validation-failed",
        )  # fmt: skip
    now, groups = _reads(ctx, p, batch)
    seen: list[Seen] = []
    refusals: list[dict[str, Any]] = []
    for index, command in enumerate(batch):
        try:
            _reason(command, match_set)
            seen.append(_judge(command, match_set, now, groups))
        except Problem as exc:
            refusals.append({"index": index, "status": exc.status, "title": exc.title, "detail": exc.detail})
    if refusals:
        invalid = any(r["status"] == 422 for r in refusals)
        raise Problem(
            422 if invalid else 409,
            "Some commands can't be made",
            f"{len(refusals)} of the {len(batch)} commands don't hold, so none was made",
            kind="validation-failed" if invalid else "conflict",
            refusals=refusals,
        )
    return seen


def _reason(command: MatchingCommand, match_set: MatchSet) -> None:
    reason = reason_problem(command, match_set)
    if reason is not None:
        raise Problem(422, "Not one of the match set's reasons", reason, kind="validation-failed")


def _judge(
    command: MatchingCommand,
    match_set: MatchSet,
    now: Mapping[str, Mapping[str, Any]],
    groups: Mapping[str, Mapping[str, Any]],
) -> Seen:
    """One command against what the read path showed: its items and its group."""
    ms, entity = command.match_set_id, command.entity_id
    ids = [ref.item_id for ref in command.items]
    for ref in command.items:
        row = now.get(ref.item_id)
        if row is None:
            raise _stale(f"item {ref.item_id} isn't an item of {ms} in {entity}")
        if int(row["item_version"]) != ref.item_version:
            raise _stale(f"item {ref.item_id} is at version {row['item_version']} now, not {ref.item_version}")
    kind = command.kind
    if kind in GROUP_TAKES:
        group = groups.get(str(command.group_id))
        if group is None:
            raise _stale(f"{command.group_id} isn't a group of {ms} in {entity}")
        status = str(group["status"])
        if status not in GROUP_TAKES[kind]:
            wanted = " or ".join(sorted(GROUP_TAKES[kind]))
            raise _stale(f"group {command.group_id} is {status}: {kind.value} takes a group that is {wanted}")
        held_as, pointer = ("suggested", "suggestion_group_id") if status == "pending" else ("matched", "group_id")
        for item_id in ids:
            row = now[item_id]
            if row["status"] != held_as or row[pointer] != command.group_id:
                raise _stale(f"item {item_id} is {row['status']}, not {held_as} in group {command.group_id}")
        if group["item_count"] is not None and int(group["item_count"]) != len(ids):
            raise _stale(
                f"group {command.group_id} has {group['item_count']} items and the command names {len(ids)}: name "
                "each of its items"
            )
        return Seen(None, None, kind == CommandKind.UNMATCH and status == "confirmed")
    for item_id in ids:
        status = str(now[item_id]["status"])
        if status not in ITEM_TAKES[kind]:
            wanted = " or ".join(sorted(ITEM_TAKES[kind]))
            raise _stale(f"item {item_id} is {status}: {kind.value} takes items that are {wanted}")
    if kind != CommandKind.MANUAL_MATCH:
        return Seen(None, None, False)
    limits = match_set.manual_match
    currencies = sorted({str(now[i]["currency"]) for i in ids})
    if len(currencies) > 1 and limits.one_currency:
        raise Problem(
            422, "Beyond the match set's limits", f"the items are in {', '.join(currencies)}: {ms} matches by hand in "
            "one currency", kind="validation-failed",
        )  # fmt: skip
    if len(currencies) == 1:
        currency = currencies[0]
        difference = manual_difference([(str(now[i]["role"]), int(now[i]["amount_minor"])) for i in ids])
    else:
        currency, difference = NO_CURRENCY, 0
    if abs(difference) > limits.max_difference_minor:
        raise Problem(
            422, "Beyond the match set's limits", f"the difference is {difference} in minor units of {currency}: {ms} "
            f"matches by hand up to {limits.max_difference_minor}", kind="validation-failed",
        )  # fmt: skip
    second = difference != 0 or currency == NO_CURRENCY or limits.second_person == "always"
    return Seen(currency, difference, second)


def create(
    tx: Connection,
    coordinator: Any,
    command: MatchingCommand,
    seen: Seen,
    *,
    p: Principal,
    request_id: str | None,
) -> RowMapping:
    """Record the command, refused when an open command names one of its items; and start a run when it is ready to
    apply and none is in progress."""
    return create_batch(tx, coordinator, [command], [seen], p=p, request_id=request_id)[0]


def create_batch(
    tx: Connection,
    coordinator: Any,
    batch: Sequence[MatchingCommand],
    seen: Sequence[Seen],
    *,
    p: Principal,
    request_id: str | None,
) -> list[RowMapping]:
    """Record commands of one match set and entity together, in order: refused whole (409) when an open command names
    one of their items. Then one run starts when a command is ready to apply and none is in progress."""
    ms, entity = batch[0].match_set_id, batch[0].entity_id
    ids = [ref.item_id for command in batch for ref in command.items]
    tx.execute(_LOCK, {"ms": ms, "e": entity})
    clash = tx.execute(_OVERLAP, {"ms": ms, "e": entity, "ids": ids}).mappings().first()
    if clash is not None:
        named = sorted(set(clash["item_ids"]) & set(ids))[0]
        raise Problem(
            409,
            "An item has a command waiting",
            f"item {named} is named by command {clash['command_id']}, which no run has applied yet",
            kind="conflict",
        )
    made = [_record(tx, command, s, p=p, request_id=request_id) for command, s in zip(batch, seen, strict=True)]
    if any(status == "queued" for _, status in made):
        start_if_idle(tx, coordinator, ms, entity, requested_by=p.user_id, request_id=request_id)
    return [one(tx, command_id) for command_id, _ in made]


def _record(
    tx: Connection, command: MatchingCommand, seen: Seen, *, p: Principal, request_id: str | None
) -> tuple[UUID, str]:
    ids = [ref.item_id for ref in command.items]
    command_id = uuid.uuid4()
    status = "awaiting_approval" if seen.needs_approval else "queued"
    tx.execute(
        _INSERT,
        {
            "id": command_id,
            "ms": command.match_set_id,
            "e": command.entity_id,
            "kind": command.kind.value,
            "g": command.group_id,
            "items": json.dumps([ref.model_dump(mode="json") for ref in command.items]),
            "ids": ids,
            "reason": command.reason_code,
            "comment": command.comment,
            "currency": seen.currency,
            "difference": seen.difference,
            "needs": seen.needs_approval,
            "status": status,
            "by": p.user_id,
        },
    )
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            "matching.command",
            entity_ids=(command.entity_id,),
            target=target(command_id),
            payload={
                "match_set_id": command.match_set_id,
                "kind": command.kind.value,
                "group_id": command.group_id,
                "items": len(ids),
                "reason_code": command.reason_code,
                "difference_minor": seen.difference,
                "needs_approval": seen.needs_approval,
            },
        ),
        request_id,
    )
    return command_id, status


def one(conn: Connection, command_id: UUID, *, lock: bool = False) -> RowMapping:
    row = conn.execute(_ONE_LOCKED if lock else _ONE, {"id": command_id}).mappings().first()
    if row is None:
        raise not_found(target(command_id))
    return row


def _need(row: RowMapping, *statuses: str, verb: str) -> None:
    if row["status"] not in statuses:
        raise Problem(409, f"The command can't be {verb}", f"it is {row['status'].replace('_', ' ')}", kind="conflict")


def decide(
    tx: Connection,
    coordinator: Any,
    row: RowMapping,
    verb: str,
    *,
    p: Principal,
    comment: str,
    request_id: str | None,
) -> RowMapping:
    """A second person approves or declines a command waiting for them: never the person who asked."""
    _need(row, "awaiting_approval", verb=f"{verb}d")
    if verb == "decline" and not comment.strip():
        raise Problem(422, "Say why", "a command is declined with a comment saying why", kind="validation-failed")
    if row["requested_by"] == p.user_id:
        raise Denied(
            p.user_id,
            Action.MATCHING_APPROVE.value,
            target=target(row["command_id"]),
            entity_ids=(row["entity_id"],),
            sod=f"the person who asked can't {verb} their own command",
        )
    status = "queued" if verb == "approve" else "declined"
    tx.execute(_DECIDE, {"id": row["command_id"], "st": status, "by": p.user_id, "comment": comment or None})
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            f"matching.command.{verb}",
            entity_ids=(row["entity_id"],),
            target=target(row["command_id"]),
            payload={"match_set_id": row["match_set_id"], "kind": row["kind"], "comment": comment},
        ),
        request_id,
    )
    if status == "queued":
        start_if_idle(
            tx, coordinator, row["match_set_id"], row["entity_id"], requested_by=p.user_id, request_id=request_id
        )
    return one(tx, row["command_id"])


def cancel(tx: Connection, row: RowMapping, *, p: Principal, request_id: str | None) -> RowMapping:
    """The person who asked withdraws a command no run has taken."""
    _need(row, "awaiting_approval", "queued", verb="cancelled")
    if row["requested_by"] != p.user_id:
        raise Denied(
            p.user_id,
            Action.MATCHING_COMMAND.value,
            target=target(row["command_id"]),
            entity_ids=(row["entity_id"],),
            sod="only the person who asked can cancel a command",
        )
    tx.execute(_CANCEL, {"id": row["command_id"]})
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            "matching.command.cancel",
            entity_ids=(row["entity_id"],),
            target=target(row["command_id"]),
            payload={"match_set_id": row["match_set_id"], "kind": row["kind"]},
        ),
        request_id,
    )
    return one(tx, row["command_id"])


def as_command(row: RowMapping) -> MatchingCommand:
    return MatchingCommand.model_validate(
        {
            "kind": row["kind"],
            "match_set_id": row["match_set_id"],
            "entity_id": row["entity_id"],
            "group_id": row["group_id"],
            "items": row["items"],
            "reason_code": row["reason_code"],
            "comment": row["comment"],
        }
    )


def queued(tx: Connection, match_set_id: str, entity_id: str) -> list[RowMapping]:
    """The commands a run of the match set and entity takes: the queued ones, oldest first, locked until it commits."""
    return list(tx.execute(_QUEUED, {"ms": match_set_id, "e": entity_id, "n": PER_RUN}).mappings())


def for_snapshot(rows: Sequence[RowMapping]) -> list[dict[str, Any]]:
    """The commands as the run's snapshot holds them, in the order the run applies them."""
    return [{"command_id": str(r["command_id"]), "command": as_command(r).model_dump(mode="json")} for r in rows]


def taken(tx: Connection, rows: Sequence[RowMapping], run_id: UUID) -> None:
    if rows:
        tx.execute(_TAKE, {"run": run_id, "ids": [r["command_id"] for r in rows]})


def settle(tx: Connection, run: RowMapping, status: str, result: Mapping[str, Any] | None) -> dict[str, int]:
    """Record the outcome of each command the run took: applied or refused, as the job reported it, when the run
    succeeded; otherwise they go back to the queue for the next run. Returns how many went each way."""
    rows = list(tx.execute(_IN_RUN, {"run": run["run_id"]}).mappings())
    reported = {}
    if status == "succeeded" and result is not None:
        reported = {str(o.get("command_id")): o for o in result.get("command_outcomes") or () if isinstance(o, dict)}
    counts = {"applied": 0, "refused": 0, "returned": 0}
    back = []
    for row in rows:
        outcome = reported.get(str(row["command_id"]))
        if outcome is None or outcome.get("outcome") not in ("applied", "refused"):
            back.append(row["command_id"])
            continue
        kind = str(outcome["outcome"])
        why = None if kind == "applied" else str(outcome.get("reason") or "refused by the run")[:2000]
        group = outcome.get("group_id")
        tx.execute(_OUTCOME, {"id": row["command_id"], "st": kind, "why": why, "g": group})
        counts[kind] += 1
        audit.append(
            tx,
            audit.Event(
                SETTLER,
                f"matching.command.{kind}",
                entity_ids=(str(row["entity_id"]),),
                target=target(row["command_id"]),
                payload={
                    "match_set_id": row["match_set_id"],
                    "kind": row["kind"],
                    "run_id": str(run["run_id"]),
                    "group_id": group,
                    "reason": why,
                },
            ),
            None,
        )
    if back:
        tx.execute(_REQUEUE, {"ids": back})
        counts["returned"] = len(back)
    return counts


def waiting(conn: Connection, match_set_id: str, entity_id: str) -> bool:
    """Whether commands no run has taken yet are ready for one."""
    return bool(conn.execute(_WAITING, {"ms": match_set_id, "e": entity_id}).scalar())


def start_if_idle(
    tx: Connection,
    coordinator: Any,
    match_set_id: str,
    entity_id: str,
    *,
    requested_by: str,
    request_id: str | None,
) -> RowMapping | None:
    """Start a run of the match set and entity to apply the commands waiting, unless one is in progress (which the
    next run follows) or matching isn't set up to run (the commands wait). Within a savepoint, so a run that can't
    start leaves the command as recorded."""
    from close_app.matching import runs  # runs takes the commands into its snapshot

    if coordinator is None or runs.in_progress(tx, match_set_id, entity_id):
        return None
    try:
        with tx.begin_nested():
            return runs.start(
                tx,
                coordinator,
                match_set_id,
                entity_id,
                requested_by=requested_by,
                request_id=request_id,
                because="commands",
            )
    except (Problem, KeyError):
        return None


def page(
    conn: Connection,
    entities: Sequence[str],
    *,
    match_set_id: str | None,
    statuses: Sequence[str] | None,
    requested_by: str | None,
    fp: str,
    limit: int,
    cursor: str | None,
) -> tuple[list[RowMapping], str | None]:
    """A page of commands, newest first, and the cursor after it when more follow."""
    at = paging.position(cursor, fp, t=str, i=str)
    sql = _LIST
    bound: dict[str, Any] = {
        "e": list(entities),
        "ms": match_set_id,
        "st": list(statuses) if statuses else None,
        "by": requested_by,
        "n": limit + 1,
    }
    if at is not None:
        sql, bound = sql + _AFTER, bound | {"ct": at["t"], "ci": at["i"]}
    rows = conn.execute(text(sql + " ORDER BY requested_at DESC, command_id LIMIT :n"), bound).mappings().all()
    return paging.page(rows, limit, fp, lambda r: {"t": r["requested_at"].isoformat(), "i": str(r["command_id"])})
