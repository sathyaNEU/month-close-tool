"""Gate criteria read what a step printed, whatever the tools around it add on stderr."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.run_gate import _schema_at_head, json_document

FINGERPRINT = {"brew": ["not used"], "uv_lock_sha256": "5b34", "secrets": {"app.env": "d43d"}}


def test_a_warning_after_the_document_is_left_out() -> None:
    # A step's output is stdout + stderr: here uv's deprecation warning for UV_NATIVE_TLS, which the cloud
    # container sets, followed the fingerprint and failed the first Linux run of Gate 10a.
    warning = "warning: The `UV_NATIVE_TLS` environment variable is deprecated. Use `UV_SYSTEM_CERTS` instead.\n"
    assert json_document(json.dumps(FINGERPRINT, indent=2) + "\n" + warning) == FINGERPRINT
    assert json_document(json.dumps(FINGERPRINT)) == FINGERPRINT


@pytest.mark.parametrize("output", ["", "warning: something\n", "noise before " + json.dumps(FINGERPRINT), "{"])
def test_no_document_first_is_not_valid_json(output: str) -> None:
    with pytest.raises(json.JSONDecodeError):
        json_document(output)


def test_no_criterion_names_its_tests_by_a_file_path() -> None:
    """A JUnit report names a test ``package.module::name``, so a pattern written as a file path (``test_x.py::``)
    matches nothing. Gate 9b failed one criterion that way, with every one of its tests passing."""
    source = (Path(__file__).parents[1] / "run_gate.py").read_text(encoding="utf-8")
    patterns = [
        arg.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_tests"
        for arg in node.args[1:]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
    ]
    assert len(patterns) > 100  # the scan finds the criteria's patterns
    assert [p for p in patterns if ".py" in p or "/" in p] == []


def test_every_gates_steps_write_their_junit_reports_where_its_criteria_read_them() -> None:
    """A criterion reads ``.local/gate/stage-<the running gate>/junit-*.xml``. Gate 10d first reused 10c's steps, which
    write under ``stage-10c``, so none of its criteria would have found a report; the shared run caught it."""
    import re

    from tools.run_gate import GATES

    for number, gate in GATES.items():
        stages = {m for _, argv, _ in gate.steps for a in argv for m in re.findall(r"/stage-([0-9a-z]+)/junit-", a)}
        assert stages <= {number}, (number, sorted(stages))


def test_its_imports_of_the_tools_package_work_when_it_runs_as_a_script(tmp_path: Path) -> None:
    """``make gate-N`` runs ``tools/run_gate.py`` as a script, where ``tools`` is a package only if the script puts the
    repository on the path: the shared run of gates 9c to 13c crashed judging 11b's threat-model criterion so, its
    reports for 11b and later unwritten."""
    script = Path(__file__).parents[1] / "run_gate.py"
    tree = ast.parse(script.read_text(encoding="utf-8"))
    imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    modules = sorted(name for name in imported if name.startswith("tools."))
    assert "tools.threat_model" in modules
    code = (
        "import importlib, runpy\n"
        f"runpy.run_path({str(script)!r}, run_name='run_as_a_script')\n"
        f"for name in {modules!r}:\n"
        "    importlib.import_module(name)\n"
        "print('imported')\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}  # only what the script itself puts on the path
    done = subprocess.run(  # nosec B603 (this interpreter, a fixed program)
        [sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300, check=False
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip().endswith("imported")


def test_the_dev_workspaces_schema_is_at_the_head_of_what_was_deployed_there() -> None:
    """Gate 13a's check of close-dev: the deployed migration job names its check after its own head, which a gate
    doesn't redeploy; 13a's migration (0019) or a later head passes."""
    assert _schema_at_head({"schema at 0019": True, "other": True}, "0019")
    assert _schema_at_head({"schema at 0021": True}, "0019")
    assert not _schema_at_head({"schema at 0021": False}, "0019")  # not at the head of what was deployed
    assert not _schema_at_head({"schema at 0018": True}, "0019")  # deployed before 13a
    assert not _schema_at_head({"other": True}, "0019")
