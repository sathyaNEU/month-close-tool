"""The period close's configuration in the maker-checker API (Stage 8b, ADR-0020).

- **Kinds.** The close checklist, the flux rules and (Stage 8c) the reconciliation profiles are global
  configurations, one of each active at a time.
- **On save.** A checklist's entities must be in the latest entity set, and the flux rules' overrides must name
  accounts in the latest chart.
- **On activation:**
  - both need an active entity set, holding every entity a task is limited to;
  - every preparer must hold ``close.prepare``, and every reviewer ``close.review``, in each entity their task
    applies to;
  - the flux rules need an amount for every entity's functional currency in every threshold, and overrides on
    accounts of the active chart.
- **On retirement.** Nothing blocks it: a period's checklist is a frozen copy, and flux needs rules only while a
  close is in progress.
"""

from __future__ import annotations

from typing import Final

from pydantic import BaseModel, ValidationError
from sqlalchemy import Connection, RowMapping, text

from close_app.authz import POLICY, Action, Role
from close_app.errors import Problem
from close_contracts.config.close import CloseChecklist, FluxRules
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.journal_workflow import Entity, EntitySet
from close_contracts.config.journaling import ChartOfAccounts
from close_contracts.config.reconciliation import ReconProfiles
from close_contracts.dsl import Issue

KINDS: Final[dict[ConfigKind, tuple[type[BaseModel], str]]] = {
    ConfigKind.CLOSE_CHECKLIST: (CloseChecklist, "checklist_id"),
    ConfigKind.FLUX_RULES: (FluxRules, "rules_id"),
    ConfigKind.RECONCILIATION_PROFILES: (ReconProfiles, "profiles_id"),  # Stage 8c
}
SINGLETONS: Final = frozenset(KINDS)
LIVE: Final = ("draft", "submitted", "approved", "active")
_LATEST: Final = text(
    "SELECT spec FROM config_versions WHERE kind = :k AND status = ANY (:statuses) ORDER BY version DESC LIMIT 1"
)
_OTHERS_ACTIVE: Final = text(
    "SELECT config_id FROM config_versions WHERE kind = :k AND status = 'active' AND config_id <> :c"
)
_ROLES: Final = text("SELECT role FROM effective_roles WHERE user_id = :u AND scope = :e")  # Stage 13a: groups too
_MATCH_SETS: Final = text(  # Stage 15e-3: the match sets a supporting balance may read, and the entities they match in
    "SELECT config_id, entity_ids FROM config_versions WHERE kind = 'match_set' AND status = ANY (:statuses)"
)


def _invalid(issues: list[dict[str, str]]) -> Problem:
    return Problem(422, "The configuration is invalid", kind="validation-failed", issues=issues)


def _listed(issues: list[Issue]) -> list[dict[str, str]]:
    return [{"code": i.code, "path": i.path, "message": i.message} for i in issues]


def parse(kind: ConfigKind, spec: object) -> tuple[BaseModel, str]:
    model_type, id_field = KINDS[kind]
    try:
        model = model_type.model_validate(spec)
    except ValidationError as exc:
        issues = [
            {"code": e["type"], "path": "/" + "/".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()
        ]
        raise _invalid(issues) from None
    return model, str(getattr(model, id_field))


def _latest(tx: Connection, kind: ConfigKind, statuses: tuple[str, ...]) -> dict[str, object] | None:
    found = tx.execute(_LATEST, {"k": kind.value, "statuses": list(statuses)}).scalar()
    return dict(found) if found is not None else None


def _entities(tx: Connection, statuses: tuple[str, ...]) -> EntitySet | None:
    spec = _latest(tx, ConfigKind.ENTITY_SET, statuses)
    return EntitySet.model_validate(spec) if spec is not None else None


def _chart(tx: Connection, statuses: tuple[str, ...]) -> ChartOfAccounts | None:
    spec = _latest(tx, ConfigKind.CHART_OF_ACCOUNTS, statuses)
    return ChartOfAccounts.model_validate(spec) if spec is not None else None


def match_sets(tx: Connection, statuses: tuple[str, ...]) -> dict[str, set[str]]:
    """Each match set in a version of ``statuses``, and the entities those versions match in."""
    found: dict[str, set[str]] = {}
    for config_id, entity_ids in tx.execute(_MATCH_SETS, {"statuses": list(statuses)}):
        found.setdefault(str(config_id), set()).update(entity_ids or ())
    return found


def holds(tx: Connection, user_id: str, action: Action, entity_id: str) -> bool:
    """Whether ``user_id`` holds ``action`` in ``entity_id`` through a role assigned there."""
    roles = tx.execute(_ROLES, {"u": user_id, "e": entity_id}).scalars()
    return any(action in POLICY[Role(r)] for r in roles)


def _checklist_issues(tx: Connection, model: CloseChecklist, entities: EntitySet | None, *, roles: bool) -> list[Issue]:
    if entities is None:
        return [Issue("no_entities", "/", "no entity set exists")]
    known = {e.entity_id for e in entities.entities}
    issues: list[Issue] = []
    for n, task in enumerate(model.tasks):
        where = f"/tasks/{n}"
        unknown = sorted(set(task.entities) - known)
        if unknown:
            issues.append(Issue("unknown_entity", f"{where}/entities", f"not in the entity set: {', '.join(unknown)}"))
        if not roles:
            continue
        for entity_id in sorted(set(task.entities) & known if task.entities else known):
            if task.preparer is not None and not holds(tx, task.preparer, Action.CLOSE_PREPARE, entity_id):
                message = f"{task.preparer} can't prepare close tasks in {entity_id}"
                issues.append(Issue("preparer_lacks_role", f"{where}/preparer", message))
            if task.reviewer is not None and not holds(tx, task.reviewer, Action.CLOSE_REVIEW, entity_id):
                message = f"{task.reviewer} can't review close tasks in {entity_id}"
                issues.append(Issue("reviewer_lacks_role", f"{where}/reviewer", message))
    return issues


def _flux_issues(model: FluxRules, entities: EntitySet | None, chart: ChartOfAccounts | None) -> list[Issue]:
    issues: list[Issue] = []
    if entities is None:
        issues.append(Issue("no_entities", "/", "no entity set exists"))
    else:
        currencies = sorted({e.functional_currency for e in entities.entities})
        thresholds = [(f"/by_type/{t}", v) for t, v in model.by_type.items()]
        thresholds += [(f"/accounts/{a}", v) for a, v in model.accounts.items()]
        for path, threshold in thresholds:
            missing = [c for c in currencies if c not in threshold.amounts]
            if missing:
                issues.append(Issue("missing_amounts", f"{path}/amounts", f"no amount for {', '.join(missing)}"))
    if chart is not None:
        issues += [
            Issue("unknown_account", f"/accounts/{a}", f"account {a} is not in the chart")
            for a in sorted(model.accounts)
            if chart.account(a) is None
        ]
    return issues


def _recon_issues(
    tx: Connection, model: ReconProfiles, entities: EntitySet | None, chart: ChartOfAccounts | None, *, roles: bool
) -> list[Issue]:
    """Stage 8c: each profile's entities in the entity set, its account in the chart, and, at activation, its people
    holding the close's roles in each entity it applies to (the approver reviews, so needs ``close.review``).
    Stage 15e-3: a supporting balance from a match set names one saved (active, at activation) that matches in each
    entity the profile applies to."""
    if entities is None:
        return [Issue("no_entities", "/", "no entity set exists")]
    known = {e.entity_id for e in entities.entities}
    matching = match_sets(tx, ("active",) if roles else LIVE)
    issues: list[Issue] = []
    for n, profile in enumerate(model.profiles):
        where = f"/profiles/{n}"
        unknown = sorted(set(profile.entities) - known)
        if unknown:
            issues.append(Issue("unknown_entity", f"{where}/entities", f"not in the entity set: {', '.join(unknown)}"))
        if chart is not None and chart.account(profile.account) is None:
            issues.append(
                Issue("unknown_account", f"{where}/account", f"account {profile.account} is not in the chart")
            )
        for i, account in enumerate(profile.group):  # Stage 17d-1: a group's accounts too
            if chart is not None and chart.account(account) is None:
                issues.append(Issue("unknown_account", f"{where}/group/{i}", f"account {account} is not in the chart"))
        if profile.matching is not None:
            match_set_id, at = profile.matching.match_set_id, f"{where}/matching/match_set_id"
            outside = sorted(
                (set(profile.entities) & known if profile.entities else known) - matching.get(match_set_id, set())
            )
            if match_set_id not in matching:
                state = "active" if roles else "saved"
                issues.append(Issue("unknown_match_set", at, f"no match set {match_set_id} is {state}"))
            elif outside:
                message = f"match set {match_set_id} doesn't match in {', '.join(outside)}"
                issues.append(Issue("match_set_entity", at, message))
        if not roles:
            continue
        people = [
            ("preparer", profile.preparer, Action.CLOSE_PREPARE),
            ("reviewer", profile.reviewer, Action.CLOSE_REVIEW),
        ]
        if profile.approver is not None:
            people.append(("approver", profile.approver, Action.CLOSE_REVIEW))
        for entity_id in sorted(set(profile.entities) & known if profile.entities else known):
            for field, user, action in people:
                if not holds(tx, user, action, entity_id):
                    message = f"{user} can't {'prepare' if field == 'preparer' else 'review'} the close in {entity_id}"
                    issues.append(Issue(f"{field}_lacks_role", f"{where}/{field}", message))
    return issues


def save_checks(tx: Connection, model: BaseModel) -> None:
    """A new version's references must exist in some live version."""
    if isinstance(model, CloseChecklist):
        problems = _checklist_issues(tx, model, _entities(tx, LIVE), roles=False)
    elif isinstance(model, FluxRules):
        problems = [i for i in _flux_issues(model, None, _chart(tx, LIVE)) if i.code != "no_entities"]
    elif isinstance(model, ReconProfiles):
        problems = _recon_issues(tx, model, _entities(tx, LIVE), _chart(tx, LIVE), roles=False)
    else:
        return
    if problems:
        raise _invalid(_listed(problems))


def activation_checks(tx: Connection, row: RowMapping) -> None:
    kind = ConfigKind(row["kind"])
    if kind not in KINDS:
        return
    others = list(tx.execute(_OTHERS_ACTIVE, {"k": kind.value, "c": row["config_id"]}).scalars())
    if others:
        raise Problem(
            409, "Another one is active", f"{others[0]} is active: add a version to it instead", kind="conflict"
        )
    model, _ = parse(kind, row["spec"])
    entities = _entities(tx, ("active",))
    if isinstance(model, CloseChecklist):
        problems = _checklist_issues(tx, model, entities, roles=True)
    elif isinstance(model, FluxRules):
        problems = _flux_issues(model, entities, _chart(tx, ("active",)))
    elif isinstance(model, ReconProfiles):
        problems = _recon_issues(tx, model, entities, _chart(tx, ("active",)), roles=True)
    else:
        raise TypeError(f"not a close configuration: {type(model).__name__}")
    if problems:
        raise Problem(409, "The configuration's references are not ready", kind="conflict", issues=_listed(problems))


def active_checklist(tx: Connection) -> tuple[CloseChecklist, str, int] | None:
    """The active close checklist, its id and version."""
    row = tx.execute(
        text(
            "SELECT config_id, version, spec FROM config_versions WHERE kind = 'close_checklist' AND status = 'active'"
        )
    ).first()
    if row is None:
        return None
    return CloseChecklist.model_validate(row.spec), str(row.config_id), int(row.version)


def active_flux_rules(tx: Connection) -> tuple[FluxRules, str, int] | None:
    """The active flux rules, their id and version."""
    row = tx.execute(
        text("SELECT config_id, version, spec FROM config_versions WHERE kind = 'flux_rules' AND status = 'active'")
    ).first()
    if row is None:
        return None
    return FluxRules.model_validate(row.spec), str(row.config_id), int(row.version)


def active_entity(tx: Connection, entity_id: str) -> Entity | None:
    """The entity in the active entity set, with its functional currency (Stage 8c)."""
    entities = _entities(tx, ("active",))
    return entities.entity(entity_id) if entities is not None else None


def active_recon_profiles(tx: Connection) -> tuple[ReconProfiles, str, int] | None:
    """The active reconciliation profiles, their id and version (Stage 8c)."""
    row = tx.execute(
        text(
            "SELECT config_id, version, spec FROM config_versions "
            "WHERE kind = 'reconciliation_profiles' AND status = 'active'"
        )
    ).first()
    if row is None:
        return None
    return ReconProfiles.model_validate(row.spec), str(row.config_id), int(row.version)
