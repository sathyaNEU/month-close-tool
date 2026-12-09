"""The threat model's table, read for gate 11b (docs/security/threat-model.md, ADR-0025).

Each threat is a row of the table under "## Threats":

    | ID | Boundary | STRIDE | Threat | Controls | Tests | Status |

- **ID** is ``T`` and two or more digits, unique.
- **STRIDE** is one or more of Spoofing, Tampering, Repudiation, Information disclosure, Denial of service,
  Elevation of privilege, separated by commas.
- **Tests** lists the tests that hold the controls, each in backticks as ``suite::name``. ``suite`` is a gate's JUnit
  report (``unit``, ``platform``, ``app``, ``spark``, ``e2e``, ``emulator``, ``reference``, ``properties``,
  ``workspace``), and ``name`` is a test function's name (a parametrized test's every case). ``browser::`` names a
  Playwright test by its exact title.
- **Status** is ``held`` (its tests pass), ``fixed`` (a fix the model found, with its tests), or ``accepted`` (a risk
  accepted for the reason the Controls cell gives, with no test required).

The gate reads the table and requires every test it names to have passed in the gate's own run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

MODEL: Final = Path(__file__).resolve().parents[1] / "docs" / "security" / "threat-model.md"
STRIDE: Final = (
    "Spoofing",
    "Tampering",
    "Repudiation",
    "Information disclosure",
    "Denial of service",
    "Elevation of privilege",
)
SUITES: Final = frozenset(
    {"unit", "platform", "app", "spark", "e2e", "emulator", "reference", "properties", "workspace", "browser"}
)
STATUSES: Final = frozenset({"held", "fixed", "accepted"})
COLUMNS: Final = ("ID", "Boundary", "STRIDE", "Threat", "Controls", "Tests", "Status")
_ID: Final = re.compile(r"^T\d{2,}$")
_REF: Final = re.compile(r"`([a-z]+)::([^`]+)`")


class ModelError(ValueError):
    """The threat model's table is malformed."""


@dataclass(frozen=True)
class Threat:
    id: str
    boundary: str
    stride: tuple[str, ...]
    threat: str
    controls: str
    tests: tuple[tuple[str, str], ...]  # (suite, name)
    status: str


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse(text: str) -> list[Threat]:
    """The threats in the model's "## Threats" table, checked for shape (not for whether the tests pass)."""
    lines = text.splitlines()
    try:
        start = lines.index("## Threats")
    except ValueError:
        raise ModelError('no "## Threats" section') from None
    body = lines[start + 1 :]
    end = next((i for i, ln in enumerate(body) if ln.startswith("## ")), len(body))
    rows = [ln for ln in body[:end] if ln.startswith("|")]
    if len(rows) < 3 or tuple(_cells(rows[0])) != COLUMNS:
        raise ModelError(f"the threats table needs the columns {' | '.join(COLUMNS)} and at least one row")
    threats, seen = [], set()
    for row in rows[2:]:
        cells = _cells(row)
        if len(cells) != len(COLUMNS):
            raise ModelError(f"a row with {len(cells)} cells, not {len(COLUMNS)}: {row[:60]}")
        tid, boundary, stride, threat, controls, tests, status = cells
        if not _ID.fullmatch(tid) or tid in seen:
            raise ModelError(f"{tid!r}: an id is T and two or more digits, once each")
        seen.add(tid)
        kinds = tuple(s.strip() for s in stride.split(","))
        if not kinds or any(k not in STRIDE for k in kinds):
            raise ModelError(f"{tid}: STRIDE is one or more of {', '.join(STRIDE)}")
        refs = tuple((suite, name.strip()) for suite, name in _REF.findall(tests))
        if any(suite not in SUITES for suite, _ in refs):
            raise ModelError(f"{tid}: a test's suite is one of {', '.join(sorted(SUITES))}")
        if status not in STATUSES:
            raise ModelError(f"{tid}: the status is one of {', '.join(sorted(STATUSES))}")
        if status != "accepted" and not refs:
            raise ModelError(f"{tid}: a {status} threat names the tests that hold it")
        if not controls:
            raise ModelError(f"{tid}: no controls, or no reason the risk is accepted")
        threats.append(Threat(tid, boundary, kinds, threat, controls, refs, status))
    return threats


def load(path: Path = MODEL) -> list[Threat]:
    return parse(path.read_text(encoding="utf-8"))
