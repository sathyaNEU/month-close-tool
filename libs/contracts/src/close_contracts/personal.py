"""Personal data in the landing tables, tokenized where it lands (Stage 11d, ADR-0027).

:data:`PERSONAL` lists the personal columns: the buyer and seller ids, tracking numbers, the payout references that
carry a seller's id, a buyer's stored-value account, and a bank line's customer reference and remittance text.
Whatever writes a landing table (the generator here, an install's own ingestion in production) replaces each of them
with a token before the row is written, and records each token's value in the vault (``pii.vault``).

**A token** is ``pii_`` and 32 lowercase hex characters: the first 128 bits of HMAC-SHA256 under the install's key,
over a version tag and the value's UTF-8 bytes. Every column shares one key and one domain, so equal values give
equal tokens wherever they appear (a payout's ``client_payment_id`` still equals its payables' ``transfer_group``),
and matching and joins compare tokens exactly as they compared values. A null or an empty value stays as it is:
neither ever matches. Hex keeps a token from spelling a word, so a rule that looks for a name in text never finds it
inside a token.

**Free text** (:attr:`Kind.TEXT`) becomes one token for the whole text, after the names of the known company
counterparties it mentions (:data:`COUNTERPARTIES`), which stay in clear: "STRIPE PAYOUT TRC0123" becomes
"STRIPE pii_...", so a match set can still scope bank lines by provider, and the vault keeps the whole text.

**Comparisons.** On a tokenized column a key compares exact values. Normalized and fuzzy comparisons see tokens, so a
rule that needs them reads a column that is not personal.

**Identity keys.** Where a personal column is part of a table's identity key (a seller's id, a payout's
``payment_id``), the row's source key carries the token: :meth:`Tokenizer.source_key` re-keys a source key written
from clear values.

**The vault** keeps one row per token and scope: the entity whose landing rows carried the token, or ``GLOBAL`` for
rows that belong to no entity (bank lines and carrier invoice lines). Revealing a token needs ``pii.read`` in that
scope; erasing a person deletes their rows, and their tokens stay in the books with no way back.

The key never leaves the jobs. The app reveals a token by looking it up in the vault and holds no key, so it cannot
make the token of a value it guesses.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Final

from close_contracts.default_sources import IDENTITY_KEYS, source_key

PREFIX: Final = "pii_"
TOKEN_RE: Final = re.compile(r"pii_[0-9a-f]{32}")
TAG: Final = b"close-pii-1\x00"  # the scheme's version, bound into every token
KEY_MIN_BYTES: Final = 32
GLOBAL_SCOPE: Final = "GLOBAL"  # close_app.authz.GLOBAL: rows that belong to no entity
# Tests, the goldens and the reference tools generate sample data in memory with this key. It is public, so it must
# never be an install's key: an install's key is random, kept in a secret, and read only by the jobs.
TEST_KEY: Final = b"close-test-key: sample data in memory only, never an install's key"
KEY_ENV: Final = "CLOSE_PII_KEY"  # locally, the jobs' environment holds the key (base64)


class PersonalDataError(ValueError):
    """Raised for a missing or malformed key, or a personal column a table doesn't have."""


class Kind(StrEnum):
    ID = "id"  # the whole value becomes a token
    TEXT = "text"  # free text: the known counterparties' names, then one token for the whole text


@dataclass(frozen=True)
class PersonalTable:
    """A landing table's personal columns, and the column that names each row's entity (None: no entity)."""

    columns: Mapping[str, Kind]
    scope_column: str | None = "entity_id"


PERSONAL: Final[Mapping[str, PersonalTable]] = MappingProxyType(
    {
        "landing.sellers": PersonalTable(MappingProxyType({"seller_id": Kind.ID})),
        "landing.orders": PersonalTable(MappingProxyType({"buyer_id": Kind.ID, "seller_id": Kind.ID})),
        "landing.order_events": PersonalTable(MappingProxyType({"tracking_number": Kind.ID})),
        "landing.shipping_labels": PersonalTable(MappingProxyType({"tracking_number": Kind.ID})),
        "landing.carrier_invoice_lines": PersonalTable(MappingProxyType({"tracking_number": Kind.ID}), None),
        "landing.seller_payables": PersonalTable(MappingProxyType({"seller_id": Kind.ID, "transfer_group": Kind.ID})),
        "landing.payout_items": PersonalTable(
            MappingProxyType({"payment_id": Kind.ID, "client_payment_id": Kind.ID, "seller_id": Kind.ID})
        ),
        "landing.stored_value_ledger": PersonalTable(MappingProxyType({"account_id": Kind.ID})),
        "landing.bank_statement_lines": PersonalTable(
            MappingProxyType({"customer_reference": Kind.ID, "text": Kind.TEXT}), None
        ),
    }
)
# The names of company counterparties that stay in clear in free text: the payment and payout providers whose bank
# lines a match set scopes by name (template 3). A person's name never is one.
COUNTERPARTIES: Final = ("ADYEN", "HYPERWALLET", "PAYPAL", "STRIPE")
# Positions of personal columns in each table's identity key, for re-keying source keys.
IDENTITY_POSITIONS: Final[Mapping[str, tuple[int, ...]]] = MappingProxyType(
    {
        table: positions
        for table, personal in PERSONAL.items()
        if (positions := tuple(i for i, c in enumerate(IDENTITY_KEYS[table]) if c in personal.columns))
    }
)

Row = dict[str, Any]


def check_key(key: bytes) -> bytes:
    if not isinstance(key, bytes) or len(key) < KEY_MIN_BYTES:
        raise PersonalDataError(f"the personal-data key must be at least {KEY_MIN_BYTES} bytes")
    return key


def key_from_text(text: str) -> bytes:
    """An install's key as its secret holds it: the base64 of at least 32 random bytes."""
    try:
        key = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise PersonalDataError("the personal-data key is not base64") from None
    return check_key(key)


def token(key: bytes, value: str) -> str:
    """The token of one value (never empty: callers keep nulls and empty values as they are)."""
    digest = hmac.new(key, TAG + value.encode("utf-8"), hashlib.sha256).digest()
    return PREFIX + digest[:16].hex()


def is_token(value: object) -> bool:
    return isinstance(value, str) and TOKEN_RE.fullmatch(value) is not None


def tokens_in(text: str) -> list[str]:
    """The tokens in a text, in order and each once (a pasted list, or free text with names kept)."""
    return list(dict.fromkeys(TOKEN_RE.findall(text)))


def _named(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Z0-9]){re.escape(name)}(?![A-Z0-9])")


@dataclass
class Tokenizer:
    """Tokenizes landing rows under one install's key, and keeps each token's value until the vault takes it.

    :meth:`rows` records a vault row per token and scope, once in the tokenizer's life; :meth:`vault` hands the rows
    recorded since its last call over and forgets their values (it keeps a compact key of each, so no row is recorded
    twice). :meth:`token` and :meth:`source_key` record nothing: they name values that some row records."""

    key: bytes
    counterparties: tuple[str, ...] = COUNTERPARTIES
    _pending: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict, repr=False)
    _handed: set[bytes] = field(default_factory=set, repr=False)  # the token's 16 bytes and its scope, per row given
    _names: tuple[tuple[str, re.Pattern[str]], ...] = field(default=(), repr=False)

    def __post_init__(self) -> None:
        check_key(self.key)
        self._names = tuple((n.upper(), _named(n.upper())) for n in self.counterparties)

    def token(self, value: str | None) -> str | None:
        return value if value is None or value == "" else token(self.key, value)

    def text(self, value: str | None) -> str | None:
        if value is None or value == "":
            return value
        upper = value.upper()
        kept = [name for name, pattern in self._names if pattern.search(upper)]
        return " ".join([*kept, token(self.key, value)])

    def rows(self, table: str, rows: Iterable[Row]) -> list[Row]:
        """New rows with the table's personal columns tokenized (other tables' rows are returned as they are)."""
        personal = PERSONAL.get(table)
        if personal is None:
            return list(rows)
        named = {column: f"{table}.{column}" for column in personal.columns}  # one string per column, not per row
        out = []
        for row in rows:
            missing = [c for c in personal.columns if c not in row]
            if missing:
                raise PersonalDataError(f"{table}: a row has no {', '.join(missing)}")
            scope = str(row[personal.scope_column]) if personal.scope_column else GLOBAL_SCOPE
            new = dict(row)
            for column, kind in personal.columns.items():
                value = row[column]
                if value is None or value == "":
                    continue
                made = token(self.key, value)
                new[column] = self.text(value) if kind is Kind.TEXT else made
                if (made, scope) not in self._pending and _handed_key(made, scope) not in self._handed:
                    self._pending[(made, scope)] = (value, named[column])
            out.append(new)
        return out

    def source_key(self, table: str, key: str) -> str:
        """A source key written from clear values, with its personal identity values replaced by their tokens."""
        positions = IDENTITY_POSITIONS.get(table)
        if not positions:
            return key
        values = json.loads(key)
        for p in positions:
            values[p] = self.token(values[p])
        return source_key(values)

    @property
    def pending(self) -> int:
        """How many vault rows are recorded and not yet handed over."""
        return len(self._pending)

    def vault(self) -> list[Row]:
        """The vault rows recorded since the last call, in token order. Each row is handed over once."""
        rows = [
            {"token": t, "scope": scope, "value": value, "source_column": column}
            for (t, scope), (value, column) in sorted(self._pending.items())
        ]
        self._handed.update(_handed_key(t, scope) for t, scope in self._pending)
        self._pending.clear()
        return rows


def _handed_key(made: str, scope: str) -> bytes:
    return bytes.fromhex(made[len(PREFIX) :]) + scope.encode("ascii")
