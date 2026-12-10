"""Every problem kind the app's code names is a registered problem type (``errors.PROBLEM_TYPES``).

``Problem`` raises on a kind it doesn't know, so a refusal named with one becomes a 500 when it is raised. Stage 16a's
bundle-size refusal was one; the scan found two older ones, on paths no test had reached.
"""

from __future__ import annotations

import ast
from pathlib import Path

import close_app
from close_app.errors import PROBLEM_TYPES

SOURCE = Path(close_app.__file__).resolve().parent


def _named_kinds() -> dict[str, list[str]]:
    """Each string given as ``kind=`` to a call of ``Problem`` (or a class or helper named like it), with where."""
    found: dict[str, list[str]] = {}
    for path in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            callee = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            if not (callee.endswith(("Problem", "Denied")) or callee in {"_refused", "problem_type"}):
                continue
            for keyword in node.keywords:
                value = keyword.value
                if keyword.arg == "kind" and isinstance(value, ast.Constant) and isinstance(value.value, str):
                    found.setdefault(value.value, []).append(f"{path.relative_to(SOURCE)}:{node.lineno}")
    return found


def test_every_problem_kind_the_code_names_is_registered() -> None:
    named = _named_kinds()
    assert {"validation-failed", "conflict", "not-found"} <= set(named)  # the scan sees the calls
    unknown = {kind: where for kind, where in named.items() if kind not in PROBLEM_TYPES}
    assert unknown == {}
