"""Data sources (BlackLine's Import Definition + Data Source): how one landing table becomes items.

A data source names a landing table, the columns that identify a source row (so a corrected row becomes
a new version of the same item, and a duplicate row stays visible as a duplicate), a mapping from each
canonical item field to a DSL expression over the landing columns, an optional filter for the rows in
scope, the sign convention, and how new rows are found (Delta change data feed, or a declared column
with a lookback). Your real landing tables plug in by writing their own data source; the expressions
are typechecked against the landing and canonical schemas when the source is bound (Stage 2b/3).

Stage 15e-2: a data source of kind ``table`` may read a table already in Databricks instead, named by its three
parts once an administrator registers it; its expressions are typechecked against the columns registered with it.

Stage 15e-1: a data source of kind ``upload`` reads files people upload instead of a landing table. It declares the
file's layout (each column's name, its header in the file, its type, and whether every row gives it); its identity
key, mapping and filter name those columns, and ``entity_id``, the entity an upload is for. Its rows land in
``landing.matching_uploads``, one table for every upload source.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from close_contracts.config.envelope import SLUG
from close_contracts.dsl.ast import COLUMN_PATTERN, Expr

LANDING_TABLE: Final = r"^landing\.[a-z][a-z0-9_]{0,62}$"
REGISTERED_TABLE: Final = r"^[a-z][a-z0-9_]{0,62}\.[a-z][a-z0-9_]{0,62}\.[a-z][a-z0-9_]{0,62}$"  # Stage 15e-2
SOURCE_TABLE: Final = rf"^(?:{LANDING_TABLE[1:-1]}|{REGISTERED_TABLE[1:-1]})$"
FIELD: Final = r"^[a-z][a-z0-9_]{0,62}$"
UPLOADS: Final = "landing.matching_uploads"  # Stage 15e-1: where every upload source's rows land
UPLOAD_ENTITY: Final = "entity_id"  # the column an upload source reads its rows' entity from: the upload's


def is_registered(table: str) -> bool:
    """Whether a data source's table is one an administrator registered from the workspace (Stage 15e-2): a table
    already in Databricks, named by its three parts, rather than one of the platform's landing tables."""
    return table.count(".") == 2


class SignConvention(StrEnum):
    AS_IS = "as_is"  # amounts already carry the platform's sign
    NEGATE = "negate"  # the source reports the opposite sign


class Incremental(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["cdf", "column"]
    column: str | None = Field(default=None, pattern=COLUMN_PATTERN)
    lookback_days: int = Field(default=3, ge=0, le=90)

    @model_validator(mode="after")
    def _column(self) -> Self:
        if (self.mode == "column") != (self.column is not None):
            raise ValueError("a column is required for mode 'column', and only there")
        return self


class FileColumn(BaseModel):
    """A column of an upload source's file (Stage 15e-1): the name expressions use, its header in the file, its type,
    and whether every row must give it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=FIELD)
    header: str = Field(min_length=1, max_length=120)
    type: Literal["text", "amount", "date", "integer"]
    required: bool = False


class DataSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: str = Field(pattern=SLUG)
    description: str = Field(default="", max_length=500)
    kind: Literal["table", "upload"] = "table"  # Stage 15e-1: a landing table, or files people upload
    landing_table: str = Field(pattern=SOURCE_TABLE)  # Stage 15e-2: or a table registered from the workspace
    file_columns: tuple[FileColumn, ...] = Field(default=(), max_length=60)  # an upload source's file layout
    identity_key: tuple[str, ...] = Field(min_length=1, max_length=8)
    mapping: dict[str, Expr] = Field(min_length=1, max_length=64)
    filter: Expr | None = None
    sign: SignConvention = SignConvention.AS_IS
    incremental: Incremental = Incremental(mode="cdf")

    @model_validator(mode="after")
    def _names(self) -> Self:
        bad = [c for c in self.identity_key if not re.match(COLUMN_PATTERN, c) or "." in c]
        if bad:
            raise ValueError(f"identity key columns must be plain landing column names: {bad}")
        if len(set(self.identity_key)) != len(self.identity_key):
            raise ValueError("identity key columns must be distinct")
        fields = [f for f in self.mapping if not re.match(FIELD, f)]
        if fields:
            raise ValueError(f"mapping keys must be canonical field names: {fields}")
        if self.kind == "table" and (self.file_columns or self.landing_table == UPLOADS):
            raise ValueError(f"only an upload source has a file layout and reads {UPLOADS}")
        if self.kind == "upload":
            self._layout()
        return self

    def _layout(self) -> None:
        if self.landing_table != UPLOADS:
            raise ValueError(f"an upload source's rows land in {UPLOADS}")
        if not self.file_columns:
            raise ValueError("an upload source declares its file's columns")
        names = [c.name for c in self.file_columns]
        headers = [c.header.strip().casefold() for c in self.file_columns]
        if len(set(names)) != len(names) or UPLOAD_ENTITY in names:
            raise ValueError(f"the file's column names are distinct, and none is {UPLOAD_ENTITY}")
        if "" in headers or len(set(headers)) != len(headers):
            raise ValueError("the file's column headers are distinct, and none is blank")
        unknown = [c for c in self.identity_key if c not in names]
        if unknown:
            raise ValueError(f"the identity key names the file's columns: {unknown}")
