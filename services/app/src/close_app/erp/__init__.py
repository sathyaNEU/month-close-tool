"""The ERP adapter (Stage 16c-1, ADR-0042): the install's ERP behind three calls.

- ``check``: each journal is acceptable as it stands, or refused with the ERP's code and message. A posting run asks
  before it freezes its journals: one the ERP would refuse stays approved, with the reason on it.
- ``post``: each journal is accepted with a document id and a link, or rejected with a code and message. A scheduler
  task sends the journals the GL took.
- ``reverse``: a document is reversed, answered the same way.

Each call is idempotent by journal and revision: the same journal sent again gets the same answer. Calls go out with
a timeout and never inside a database transaction; an ERP that can't be reached answers every journal ``failed``, and
nothing changes but the record of the attempt.

The install chooses its adapter (``CLOSE_ERP_ADAPTER``): ``none`` (an outside feed writes documents back through
``POST /posting/status``, as since Stage 7b), or ``standin``, the local stack's stand-in (:mod:`close_app.erp.standin`).
Workday's comes in Stage 22. ``CLOSE_ERP_ENTITIES`` names the entities whose journals go through it (none: every
entity's); the others keep the outside feed.
"""

from __future__ import annotations

import http.client
import json
import re
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Final, Literal, Protocol

from close_app.settings import Settings

Outcome = Literal["accepted", "refused", "rejected", "failed"]
MAX_CALL: Final = 200  # journals in one call


@dataclass(frozen=True)
class ErpLine:
    account: str
    side: Literal["DR", "CR"]
    amount_minor: int
    dimensions: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ErpJournal:
    """A journal as the ERP is sent it: its id and revision (the ERP's idempotency key), where and when it books, and
    its lines in the journal's currency."""

    journal_id: str
    revision: int
    entity_id: str
    number: int
    period: str
    accounting_date: str
    currency: str
    description: str
    lines: tuple[ErpLine, ...]

    @property
    def total_minor(self) -> int:
        return sum(line.amount_minor for line in self.lines if line.side == "DR")


@dataclass(frozen=True)
class ErpAnswer:
    """The ERP's answer for one journal: ``accepted`` (with a document for a post or a reversal), ``refused`` by a
    check, ``rejected`` by a post or a reversal, or ``failed`` when the ERP couldn't be asked."""

    journal_id: str
    outcome: Outcome
    code: str | None = None
    message: str | None = None
    document_id: str | None = None
    url: str | None = None


class ErpAdapter(Protocol):
    name: str

    def check(self, journals: Sequence[ErpJournal]) -> list[ErpAnswer]: ...

    def post(self, journals: Sequence[ErpJournal]) -> list[ErpAnswer]: ...

    def reverse(self, journal_id: str, revision: int, document_id: str) -> ErpAnswer: ...


class ErpUnavailableError(Exception):
    """The ERP couldn't be asked: it didn't answer in time, or answered with a server error."""


def failed(journals: Sequence[ErpJournal], why: str) -> list[ErpAnswer]:
    return [ErpAnswer(j.journal_id, "failed", "unavailable", why[:2000]) for j in journals]


def _answers(body: Any, journals: Sequence[ErpJournal], allowed: set[str]) -> list[ErpAnswer]:
    """The ERP's answers in the order of ``journals``; a journal it didn't answer for, or answered oddly, failed."""
    given = body.get("answers") if isinstance(body, dict) else None
    by_id = {a.get("journal_id"): a for a in given if isinstance(a, dict)} if isinstance(given, list) else {}
    out = []
    for j in journals:
        a = by_id.get(j.journal_id)
        outcome = a.get("outcome") if a is not None else None
        if a is None or outcome not in allowed:
            out.append(ErpAnswer(j.journal_id, "failed", "no_answer", "the ERP didn't answer for this journal"))
            continue
        out.append(
            ErpAnswer(
                j.journal_id,
                outcome,
                _text(a.get("code"), 100),
                _text(a.get("message"), 2000),
                _text(a.get("document_id"), 50),
                _link(a.get("url")),
            )
        )
    return out


def _text(value: Any, limit: int) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def _link(value: Any) -> str | None:
    """The ERP's link to a document, kept only when it is http or https: it is shown as a link."""
    found = _text(value, 2000)
    return found if found is not None and re.fullmatch(r"https?://\S+", found) else None


class StandInErp:
    """The local stack's stand-in ERP, over HTTP (:mod:`close_app.erp.standin`)."""

    name = "standin"

    def __init__(self, url: str, timeout_s: float = 10.0) -> None:
        self._url = url.rstrip("/")
        self._timeout_s = timeout_s

    def _call(self, path: str, body: Mapping[str, Any]) -> Any:
        request = urllib.request.Request(  # noqa: S310 (the stack's own service, from the app's environment)
            self._url + path,
            data=json.dumps(body).encode(),
            method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s) as answer:  # noqa: S310  # nosec B310
                return json.loads(answer.read(10_000_000))
        except urllib.error.HTTPError as exc:
            raise ErpUnavailableError(f"the ERP answered HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, http.client.HTTPException) as exc:
            raise ErpUnavailableError(f"the ERP couldn't be reached: {type(exc).__name__}") from None

    def check(self, journals: Sequence[ErpJournal]) -> list[ErpAnswer]:
        return self._batched("/v1/journals:check", journals, {"accepted", "refused"})

    def post(self, journals: Sequence[ErpJournal]) -> list[ErpAnswer]:
        return self._batched("/v1/journals", journals, {"accepted", "rejected"})

    def _batched(self, path: str, journals: Sequence[ErpJournal], allowed: set[str]) -> list[ErpAnswer]:
        out: list[ErpAnswer] = []
        for start in range(0, len(journals), MAX_CALL):
            chunk = journals[start : start + MAX_CALL]
            try:
                body = self._call(path, {"journals": [asdict(j) for j in chunk]})
            except ErpUnavailableError as exc:
                out += failed(chunk, str(exc))
                continue
            out += _answers(body, chunk, allowed)
        return out

    def reverse(self, journal_id: str, revision: int, document_id: str) -> ErpAnswer:
        try:
            body = self._call(f"/v1/documents/{document_id}:reverse", {"journal_id": journal_id, "revision": revision})
        except ErpUnavailableError as exc:
            return ErpAnswer(journal_id, "failed", "unavailable", str(exc))
        stub = ErpJournal(journal_id, revision, "", 0, "", "", "", "", ())
        return _answers({"answers": [body]}, [stub], {"accepted", "rejected"})[0]


def adapter_for(settings: Settings) -> ErpAdapter | None:
    """The install's adapter; None when an outside feed writes documents back."""
    if settings.erp_adapter == "standin" and settings.erp_url:
        return StandInErp(settings.erp_url, settings.erp_timeout_s)
    return None


def covers(settings: Settings, adapter: ErpAdapter | None, entity_id: str) -> bool:
    """Whether the entity's journals go through the adapter."""
    return adapter is not None and (not settings.erp_entity_ids or entity_id in settings.erp_entity_ids)
