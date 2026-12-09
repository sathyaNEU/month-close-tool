"""The threat model's table (Stage 11b, ADR-0025): its shape, and that every test it names exists, so a typo or a
renamed test is caught here and not first by the gate, which then requires each one to pass."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from tools.threat_model import STRIDE, ModelError, load, parse

REPO = Path(__file__).resolve().parents[2]
HEADER = "| ID | Boundary | STRIDE | Threat | Controls | Tests | Status |\n|---|---|---|---|---|---|---|\n"


def model(*rows: str) -> str:
    return "# Threat model\n\n## Threats\n\n" + HEADER + "".join(r + "\n" for r in rows) + "\n## After\n\n| x |\n"


def test_a_row_names_its_kind_its_controls_and_the_tests_that_hold_it() -> None:
    row = "| T01 | browser to app | Spoofing, Tampering | forged identity | the proxy | `app::test_a`, "
    (threat,) = parse(model(row + "`browser::a title, with a comma` | held |"))
    assert threat.id == "T01"
    assert threat.stride == ("Spoofing", "Tampering")
    assert threat.tests == (("app", "test_a"), ("browser", "a title, with a comma"))
    accepted = parse(model("| T02 | app to Postgres | Tampering | the owner rewrites | accepted: why | | accepted |"))
    assert accepted[0].tests == ()  # only after the threats section's own table


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("| X1 | b | Spoofing | t | c | `app::x` | held |", "an id is T"),
        ("| T01 | b | Spoofing | t | c | `app::x` | held |\n| T01 | b | Spoofing | t | c | `app::x` | held |", "once"),
        ("| T01 | b | Phishing | t | c | `app::x` | held |", "STRIDE is one or more"),
        ("| T01 | b | Spoofing | t | c | `nope::x` | held |", "suite is one of"),
        ("| T01 | b | Spoofing | t | c | `app::x` | done |", "status is one of"),
        ("| T01 | b | Spoofing | t | c |  | held |", "names the tests"),
        ("| T01 | b | Spoofing | t |  | `app::x` | held |", "no controls"),
        ("| T01 | b | Spoofing | t | c | held |", "cells"),
    ],
)
def test_a_malformed_row_is_refused(row: str, message: str) -> None:
    with pytest.raises(ModelError, match=message):
        parse(model(row))


def test_a_model_without_its_table_is_refused() -> None:
    with pytest.raises(ModelError, match="no"):
        parse("# Threat model\n")
    with pytest.raises(ModelError, match="columns"):
        parse("## Threats\n\n| ID | Threat |\n|---|---|\n| T01 | t |\n")


def _python_tests() -> set[str]:
    """Every test function's name in the repository's Python test suites."""
    names: set[str] = set()
    for path in REPO.glob("**/test_*.py"):
        if any(part in {".venv", "node_modules", "dist", ".local"} for part in path.parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names |= {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}
    return names


def _browser_titles() -> set[str]:
    found: set[str] = set()
    for spec in (REPO / "frontend" / "e2e").glob("*.spec.ts"):
        found |= set(re.findall(r'test\(\s*"([^"]+)"', spec.read_text(encoding="utf-8")))
    return found


def test_the_models_threats_are_well_formed_and_every_test_they_name_exists() -> None:
    threats = load()
    assert len(threats) >= 30
    assert {kind for t in threats for kind in t.stride} == set(STRIDE)  # every kind of threat considered
    python, browser = _python_tests(), _browser_titles()
    missing = [
        (t.id, suite, name)
        for t in threats
        for suite, name in t.tests
        if (name not in browser if suite == "browser" else name not in python)
    ]
    assert missing == []  # a Python test by its function's name, a browser test by its exact title
