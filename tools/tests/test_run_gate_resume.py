"""A gate run cut short by a machine restart resumes from what it finished, on the same clean commit only."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tools import run_gate
from tools.run_gate import Gate, resumable, resume_point, reused_step, save_record

NAMES = [name for name, _, _ in run_gate.GATES["10a"].steps]


def _at(name: str) -> int:
    return NAMES.index(name) + 1


def _through(name: str) -> set[int]:
    return set(range(1, _at(name) + 1))


def test_a_resume_starts_at_the_first_unfinished_step() -> None:
    assert resume_point(["a", "b", "c", "d"], {1, 2}) == 3
    assert resume_point(NAMES, set()) == 1
    assert resume_point(NAMES, _through("jar lock matches the engine's resolution")) == _at("test databases up")
    assert resume_point(NAMES, _through("test databases down")) == _at("bring-up: cold, warm, 3 cycles")


def test_inside_a_phase_a_resume_goes_back_to_the_step_that_started_it() -> None:
    # The restart stopped the test databases, so the app and emulator suites need step 21 again.
    assert resume_point(NAMES, _through("app (FastAPI) against Postgres")) == _at("test databases up")
    # It stopped the stack and the memory watcher, so the end-to-end suite starts again from a cold bring-up.
    stack = _at("bring-up: cold, warm, 3 cycles")
    assert resume_point(NAMES, _through("Unity Catalog spike (S1)")) == stack
    assert resume_point(NAMES, _through("end-to-end suite")) == stack  # the verdict needs the watcher's samples
    assert resume_point(NAMES, _through("memory verdict (sum of container peaks)")) == _at(
        "security (bandit, pip-audit, gitleaks)"
    )
    assert resume_point(NAMES, set(range(1, len(NAMES) + 1))) == len(NAMES) + 1  # nothing left to run


def _gate() -> Gate:
    return Gate("t", "test", [("one", ["true"], 0), ("two", ["false"], 1)])


def _record(**changes: object) -> dict[str, object]:
    step = {"index": 1, "name": "one", "command": "true", "returncode": 0, "seconds": 0.1, "log": "x", "attempt": "a"}
    return {"gate": "t", "started": "s", "commit": "c0ffee", "clean": True, "steps": [step], **changes}


def test_a_resume_needs_the_same_gate_and_the_same_clean_commit() -> None:
    gate = _gate()
    assert resumable(_record(), gate, "c0ffee", clean=True) is None
    assert resumable(None, gate, "c0ffee", clean=True) == "no earlier run of gate t is recorded"
    assert "gate 8b" in str(resumable(_record(gate="8b"), gate, "c0ffee", clean=True))
    assert "clean working tree" in str(resumable(_record(clean=False), gate, "c0ffee", clean=True))
    assert "clean working tree" in str(resumable(_record(), gate, "c0ffee", clean=False))
    assert "HEAD is now beef" in str(resumable(_record(), gate, "beef", clean=True))
    changed = _record(steps=[{"index": 1, "name": "one", "command": "echo changed"}])
    assert resumable(changed, gate, "c0ffee", clean=True) == "step 1 differs from the gate's steps"


def test_a_reused_step_reads_back_exactly_what_its_attempt_saw(tmp_path: Path) -> None:
    argv = [sys.executable, "-c", "print('first line'); print('[exit 7] inside the output')"]
    ran = run_gate._run_step("prints", argv, 0, tmp_path, 3)
    entry = {"name": ran.name, "command": ran.command, "returncode": ran.returncode, "seconds": ran.seconds,
             "log": str(ran.log), "attempt": "2026-12-08T00:30:00+00:00"}  # fmt: skip
    back = reused_step(entry)
    assert (back.output, back.returncode, back.log) == (ran.output, ran.returncode, ran.log)
    assert back.reused_from == "2026-12-08T00:30:00+00:00"


def test_the_record_is_replaced_whole(tmp_path: Path) -> None:
    path = tmp_path / "run.json"
    save_record(path, {"steps": [1]})
    save_record(path, {"steps": [1, 2]})
    assert json.loads(path.read_text()) == {"steps": [1, 2]}
    assert [p.name for p in tmp_path.iterdir()] == ["run.json"]


@pytest.fixture
def scratch_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A two-step gate in a scratch repository, its commit fixed and its tree clean."""
    (tmp_path / "docs" / "stages").mkdir(parents=True)
    monkeypatch.setattr(run_gate, "REPO", tmp_path)
    monkeypatch.setattr(run_gate, "tree_state", lambda: ("c0ffee", True))
    monkeypatch.setitem(run_gate.CURRENT, "stage", "1a")
    steps = [
        ("first", [sys.executable, "-c", "print('one')"], 0),
        ("second", [sys.executable, "-c", "import sys; print('two'); sys.exit(3)"], 3),
    ]
    monkeypatch.setitem(run_gate.GATES, "t", Gate("t", "a scratch gate", steps))
    return tmp_path


def test_an_interrupted_run_resumes_and_its_report_says_so(
    scratch_gate: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_gate.main(["t"]) == 0
    record_path = scratch_gate / ".local" / "gate" / "stage-t" / "run.json"
    record = json.loads(record_path.read_text())
    assert [s["name"] for s in record["steps"]] == ["first", "second"]

    record["steps"] = record["steps"][:1]  # as if the machine restarted during the second step
    record_path.write_text(json.dumps(record))
    capsys.readouterr()
    assert run_gate.main(["t", "--resume"]) == 0
    out = capsys.readouterr().out
    assert "resuming at step 02" in out
    assert "01 first" not in out  # reused, not run again
    report = (scratch_gate / "docs" / "stages" / "stage-t-report.md").read_text()
    assert "**Resumed** at " in report
    assert "| 1 | first | ok (_reused_) |" in report
    assert "| 2 | second | ok |" in report

    monkeypatch.setattr(run_gate, "tree_state", lambda: ("beef", True))  # a new commit since
    assert run_gate.main(["t", "--resume"]) == 2
    assert "can't resume: the earlier attempt tested c0ffee, and HEAD is now beef" in capsys.readouterr().out


def test_gates_that_share_a_run_each_get_a_report_on_their_own_steps(
    scratch_gate: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    said_one = ("the first step said one", lambda r: ("one" in r["first"].output, "it said one"))
    smaller = Gate("s", "a smaller gate", [("first", [sys.executable, "-c", "print('one')"], 0)], criteria=[said_one])
    monkeypatch.setitem(run_gate.GATES, "s", smaller)
    assert run_gate.main(["s", "t"]) == 0  # one run of t's steps
    report = (scratch_gate / "docs" / "stages" / "stage-s-report.md").read_text()
    assert "**A shared run.** One run of gate t's steps on this commit wrote the reports of gates s, t." in report
    assert 'generated by `make gates GATES="s t"`' in report
    steps = report.split("## Steps")[1].split("## Environment")[0]
    assert "| 1 | first | ok |" in steps
    assert "second" not in steps  # its own steps only
    assert "| the first step said one | PASS | it said one |" in report
    assert "| 2 | second | ok |" in (scratch_gate / "docs" / "stages" / "stage-t-report.md").read_text()
    capsys.readouterr()
    assert run_gate.main(["t", "s"]) == 2  # s doesn't run t's second step
    assert "can't share a run: gate t has steps gate s doesn't run: ['second']" in capsys.readouterr().out


def test_the_parts_built_ahead_of_their_gates_can_share_gate_10cs_run() -> None:
    assert run_gate.shared_run_refusal([run_gate.GATES[n] for n in ("8c1", "8c2", "10b", "10c")]) is None
