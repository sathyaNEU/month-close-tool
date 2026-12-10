"""The stand-in ERP (Stage 16c-1, ADR-0042): the local stack's ERP, which the app's ``standin`` adapter calls.

It keeps what it is sent (in memory, for as long as it runs), refuses what its rules refuse, and answers as an ERP
would: document ids and links to them, codes and messages, and the same answer to the same journal and revision. Its
rules come from its environment:

- ``ERP_STANDIN_UNKNOWN_ACCOUNTS``: accounts its chart lacks, comma-separated. A journal using one is refused by a check
  and rejected by a post.
- ``ERP_STANDIN_CLOSED_PERIODS``: periods closed in it, as ``ENTITY:PERIOD``, comma-separated: likewise.
- ``ERP_STANDIN_REJECT_ABOVE_MINOR``: as ``ENTITY:AMOUNT``, comma-separated. A post above the amount, in minor units of
  the journal's currency, is rejected after a check has passed it, as an ERP's own approval limit would.

``python -m close_app.erp.standin`` serves it on port 8090. It refuses to run outside local: no install has a stand-in.

    POST /v1/journals:check              {"journals": [...]} -> each accepted or refused
    POST /v1/journals                    {"journals": [...]} -> each accepted with a document, or rejected
    POST /v1/documents/{document}:reverse  {"journal_id", "revision"} -> a reversal document, or rejected
    GET  /v1/documents/{document}        a document as kept
    GET  /health
"""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

LINK: Final = "https://erp-standin.invalid/documents/"  # an answer's link; .invalid never resolves


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account: str = Field(min_length=1, max_length=20)
    side: Literal["DR", "CR"]
    amount_minor: int = Field(ge=0)
    dimensions: dict[str, str] = Field(default_factory=dict)


class Journal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    journal_id: str = Field(min_length=1, max_length=64)
    revision: int = Field(ge=1)
    entity_id: str = Field(min_length=1, max_length=16)
    number: int
    period: str = Field(pattern=r"^\d{4}-\d{2}$")
    accounting_date: str
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    description: str = Field(max_length=500)
    lines: list[Line] = Field(min_length=1, max_length=5000)

    @property
    def total_minor(self) -> int:
        return sum(line.amount_minor for line in self.lines if line.side == "DR")


class Journals(BaseModel):
    model_config = ConfigDict(extra="forbid")
    journals: list[Journal] = Field(min_length=0, max_length=200)


class Reversal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    journal_id: str = Field(min_length=1, max_length=64)
    revision: int = Field(ge=1)


@dataclass(frozen=True)
class Rules:
    unknown_accounts: frozenset[str] = frozenset()
    closed_periods: frozenset[tuple[str, str]] = frozenset()
    reject_above: Mapping[str, int] = field(default_factory=dict)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Rules:
        def pairs(name: str) -> list[tuple[str, str]]:
            items = [i.strip() for i in env.get(name, "").split(",") if i.strip()]
            return [(i.split(":", 1)[0], i.split(":", 1)[1]) for i in items if ":" in i]

        return cls(
            unknown_accounts=frozenset(a.strip() for a in env.get("ERP_STANDIN_UNKNOWN_ACCOUNTS", "").split(",") if a),
            closed_periods=frozenset(pairs("ERP_STANDIN_CLOSED_PERIODS")),
            reject_above={e: int(v) for e, v in pairs("ERP_STANDIN_REJECT_ABOVE_MINOR")},
        )

    def refusal(self, j: Journal) -> tuple[str, str] | None:
        """Why the ERP's check refuses the journal (None: it accepts it)."""
        unknown = sorted({line.account for line in j.lines} & self.unknown_accounts)
        if unknown:
            return "unknown_account", f"account {', '.join(unknown)} isn't in the ERP's chart of accounts"
        if (j.entity_id, j.period) in self.closed_periods:
            return "period_closed", f"period {j.period} is closed in the ERP for {j.entity_id}"
        return None

    def rejection(self, j: Journal) -> tuple[str, str] | None:
        """Why the ERP rejects the journal when it is posted: what the check refuses, and its approval limit."""
        refused = self.refusal(j)
        if refused is not None:
            return refused
        limit = self.reject_above.get(j.entity_id)
        if limit is not None and j.total_minor > limit:
            return "over_limit", f"{j.total_minor} {j.currency} (minor units) is above the ERP's limit of {limit}"
        return None


@dataclass
class Ledger:
    """What the stand-in keeps: each answer by journal, revision and call, and each document it made."""

    rules: Rules
    answers: dict[tuple[str, int, str], dict[str, Any]] = field(default_factory=dict)
    documents: dict[str, dict[str, Any]] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def _document(self, kind: str, **fields: Any) -> dict[str, Any]:
        document_id = f"SI-{len(self.documents) + 1:08d}"
        doc = {"document_id": document_id, "kind": kind, "url": LINK + document_id, **fields}
        self.documents[document_id] = doc
        return doc

    def check(self, j: Journal) -> dict[str, Any]:
        refused = self.rules.refusal(j)
        if refused is None:
            return {"journal_id": j.journal_id, "outcome": "accepted"}
        return {"journal_id": j.journal_id, "outcome": "refused", "code": refused[0], "message": refused[1]}

    def post(self, j: Journal) -> dict[str, Any]:
        key = (j.journal_id, j.revision, "post")
        with self.lock:
            if key in self.answers:
                return self.answers[key]
            rejected = self.rules.rejection(j)
            if rejected is not None:
                answer = {
                    "journal_id": j.journal_id,
                    "outcome": "rejected",
                    "code": rejected[0],
                    "message": rejected[1],
                }
            else:
                doc = self._document("journal", journal=j.model_dump(mode="json"), reversed_by=None)
                answer = {"journal_id": j.journal_id, "outcome": "accepted", "document_id": doc["document_id"],
                          "url": doc["url"]}  # fmt: skip
            self.answers[key] = answer
            return answer

    def reverse(self, document_id: str, r: Reversal) -> dict[str, Any]:
        key = (r.journal_id, r.revision, f"reverse:{document_id}")
        with self.lock:
            if key in self.answers:
                return self.answers[key]
            original = self.documents.get(document_id)
            if original is None or original["kind"] != "journal":
                answer = {"journal_id": r.journal_id, "outcome": "rejected", "code": "unknown_document",
                          "message": f"document {document_id} isn't a journal the ERP has"}  # fmt: skip
            elif original["reversed_by"] is not None:
                answer = {"journal_id": r.journal_id, "outcome": "rejected", "code": "already_reversed",
                          "message": f"document {document_id} is reversed by {original['reversed_by']}"}  # fmt: skip
            else:
                doc = self._document("reversal", reverses=document_id)
                original["reversed_by"] = doc["document_id"]
                answer = {"journal_id": r.journal_id, "outcome": "accepted", "document_id": doc["document_id"],
                          "url": doc["url"]}  # fmt: skip
            self.answers[key] = answer
            return answer


def make_app(rules: Rules) -> FastAPI:
    ledger = Ledger(rules)
    app = FastAPI(title="Stand-in ERP", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/journals:check")
    def check(body: Journals) -> dict[str, Any]:
        return {"answers": [ledger.check(j) for j in body.journals]}

    @app.post("/v1/journals")
    def post(body: Journals) -> dict[str, Any]:
        return {"answers": [ledger.post(j) for j in body.journals]}

    @app.post("/v1/documents/{document_id}:reverse")
    def reverse(document_id: str, body: Reversal) -> dict[str, Any]:
        return ledger.reverse(document_id, body)

    @app.get("/v1/documents/{document_id}")
    def document(document_id: str) -> dict[str, Any]:
        found = ledger.documents.get(document_id)
        if found is None:
            raise HTTPException(404, f"document {document_id} isn't the ERP's")
        return found

    return app


def main() -> int:
    if os.environ.get("CLOSE_ENV") != "local":
        sys.stderr.write("the stand-in ERP only runs with CLOSE_ENV=local\n")
        return 2
    import uvicorn

    uvicorn.run(make_app(Rules.from_env(os.environ)), host="0.0.0.0", port=8090, log_level="warning")  # noqa: S104  # nosec B104
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
