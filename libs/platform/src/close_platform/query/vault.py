"""The narrow vault lookup (Stage 11d, ADR-0027): tokens in, their clear values out, from ``pii.vault`` only.

Like the rate lookup, it is deliberately not a query spec, so no caller can reach the vault through one. It serves
``pii.read`` alone, and the app audits every call.

- **Typed input.** :meth:`VaultLookup.reveal` takes up to :data:`MAX_TOKENS` tokens (``close_contracts.personal``'s
  format, checked here) and one scope: an entity, or ``GLOBAL`` for rows of no entity. :meth:`VaultLookup.search`
  takes a value of at least :data:`MIN_SEARCH` characters and finds the tokens whose values contain it, in that scope,
  at most :data:`MAX_FOUND`.
- **The current version, always.** Rates are read at a pinned version so a run can be repeated. The vault is never
  pinned: an erased value must be gone from the next read, so no read here travels in time.
- **Values stay out of statement text.** Tokens, scope and the searched value are parameters (``F.lit`` on Spark
  Connect, named parameters on a SQL warehouse), so a statement's text, which a warehouse logs, never holds them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Protocol

from close_contracts.personal import GLOBAL_SCOPE, TOKEN_RE
from close_contracts.resolver import PathTableResolver, TableResolver
from close_contracts.tables import Tables
from close_platform.query.history import MissingTableError, is_missing

MAX_TOKENS: Final = 100
MIN_SEARCH: Final = 4
MAX_SEARCH: Final = 200
MAX_FOUND: Final = 50
COLUMNS: Final = ("token", "source_column", "value")
_SCOPE_CHARS: Final = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
SessionRunner = Callable[[Callable[[Any], Any]], Any]


class VaultRequestError(ValueError):
    """A request the lookup refuses before reading anything: malformed tokens, too many, or a bad scope."""


@dataclass(frozen=True)
class Revealed:
    token: str
    source_column: str  # the landing column it was first seen in, in this scope
    value: str


def check_scope(scope: str) -> str:
    if scope != GLOBAL_SCOPE and not (2 <= len(scope) <= 16 and set(scope) <= _SCOPE_CHARS):
        raise VaultRequestError("the scope is an entity code or GLOBAL")
    return scope


def check_tokens(tokens: Iterable[str]) -> list[str]:
    wanted = list(dict.fromkeys(tokens))
    if len(wanted) > MAX_TOKENS:
        raise VaultRequestError(f"at most {MAX_TOKENS} tokens in one request")
    if any(not TOKEN_RE.fullmatch(t) for t in wanted):
        raise VaultRequestError("a token is pii_ and 32 lowercase hex characters")
    return wanted


def check_search(value: str) -> str:
    if not MIN_SEARCH <= len(value) <= MAX_SEARCH:
        raise VaultRequestError(f"search for {MIN_SEARCH} to {MAX_SEARCH} characters")
    return value


def found_rows(rows: Iterable[Mapping[str, Any]]) -> list[Revealed]:
    return sorted(
        (Revealed(str(r["token"]), str(r["source_column"]), str(r["value"])) for r in rows), key=lambda r: r.token
    )


class VaultLookup(Protocol):
    def reveal(self, scope: str, tokens: Sequence[str]) -> list[Revealed]:
        """The values of those tokens seen in the scope, in token order; tokens without one are absent."""
        ...

    def search(self, scope: str, value: str) -> list[Revealed]:
        """The tokens in the scope whose values contain ``value`` (case as given), at most MAX_FOUND."""
        ...


class DataFrameVault:
    """The vault over Spark Connect (the app) or a local session (tests), through the read path's session pool."""

    def __init__(self, run: SessionRunner, resolver: TableResolver) -> None:
        self._run = run
        self._resolver = resolver

    def _read(self, condition: Callable[[Any], Any], limit: int) -> list[Revealed]:
        """``condition`` makes the filter from ``pyspark.sql.functions``, inside the session's work."""

        def work(session: Any) -> list[dict[str, Any]]:
            from pyspark.sql import functions

            try:
                if isinstance(self._resolver, PathTableResolver):
                    df = session.read.format("delta").load(self._resolver.location(Tables.PII_VAULT))
                else:
                    df = session.read.table(self._resolver.table(Tables.PII_VAULT))
                found: list[dict[str, Any]] = (
                    df.where(condition(functions)).select(*COLUMNS).orderBy("token").limit(limit).toArrow().to_pylist()
                )
            except Exception as exc:  # a vault not written yet reads as empty, as a missing rate table does
                if is_missing(exc):
                    raise MissingTableError(Tables.PII_VAULT.key) from None
                raise
            return found

        try:
            return found_rows(self._run(work))
        except MissingTableError:
            return []

    def reveal(self, scope: str, tokens: Sequence[str]) -> list[Revealed]:
        wanted, where = check_tokens(tokens), check_scope(scope)
        if not wanted:
            return []
        return self._read(lambda fn: (fn.col("scope") == fn.lit(where)) & fn.col("token").isin(wanted), len(wanted))

    def search(self, scope: str, value: str) -> list[Revealed]:
        where, needle = check_scope(scope), check_search(value)
        return self._read(
            lambda fn: (fn.col("scope") == fn.lit(where)) & fn.col("value").contains(fn.lit(needle)), MAX_FOUND
        )


class ReferenceVault:
    """An in-memory vault for the app's tests: rows of token, scope, source_column and value."""

    def __init__(self, rows: Iterable[Mapping[str, Any]] = ()) -> None:
        self.rows: list[Mapping[str, Any]] = list(rows)
        self.calls: list[tuple[str, str, int]] = []  # (kind, scope, how many asked): never a value

    def erase(self, tokens: Iterable[str]) -> None:
        gone = set(tokens)
        self.rows = [r for r in self.rows if r["token"] not in gone]

    def reveal(self, scope: str, tokens: Sequence[str]) -> list[Revealed]:
        wanted, where = set(check_tokens(tokens)), check_scope(scope)
        self.calls.append(("reveal", where, len(wanted)))
        return found_rows(r for r in self.rows if r["scope"] == where and r["token"] in wanted)

    def search(self, scope: str, value: str) -> list[Revealed]:
        where, needle = check_scope(scope), check_search(value)
        self.calls.append(("search", where, 1))
        return found_rows(r for r in self.rows if r["scope"] == where and needle in str(r["value"]))[:MAX_FOUND]
