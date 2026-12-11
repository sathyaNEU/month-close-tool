"""Run a stage gate and write docs/stages/stage-N-report.md from the real command output.

Every step runs even if an earlier one fails, so the report always shows the full picture; the gate
passes only if every step and every criterion passes. Logs are kept under .local/gate/stage-N/.
An optional hand-written summary (docs/stages/stage-N-summary.md) is placed at the top of the report.

A run that a machine restart cut short can be resumed: ``make gate-N GATE_RESUME=1`` (or ``--resume``).
It reuses the steps the interrupted attempt finished, as recorded in .local/gate/stage-N/run.json,
and only on the same commit with a clean working tree, then and now. A step inside a phase that
started something (the test databases, the stack, the memory watcher) goes back to the phase's first
step, because a restart loses what it started. The report says the run was resumed and marks each
reused step.

Parts built ahead of their gates can share one run: ``make gates GATES="8c1 8c2 10b 10c"``. The last
gate's steps run once, on one commit, and each gate's report judges its own criteria on its own steps,
all of which must be among them. Each report says it was a shared run.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:  # run as a script (`python tools/run_gate.py`): the `tools` package is importable too
    sys.path.insert(0, str(REPO))
RUN = ["uv", "run", "--frozen"]


@dataclass
class StepResult:
    name: str
    command: str
    returncode: int
    seconds: float
    log: Path
    output: str
    reused_from: str | None = None  # the start of the earlier attempt that ran it, when a resumed run reuses it

    @property
    def ok(self) -> bool:
        return self.returncode == 0


@dataclass
class Gate:
    number: str
    title: str
    steps: list[tuple[str, list[str], int]]  # (name, argv, expected return code)
    criteria: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = field(default_factory=list)


def _run_step(name: str, argv: list[str], expected: int, log_dir: Path, index: int) -> StepResult:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    log = log_dir / f"{index:02d}-{slug}.log"
    print(f"[gate] {index:02d} {name} ...", flush=True)
    start = time.monotonic()
    proc = subprocess.run(argv, cwd=REPO, capture_output=True, text=True, check=False)
    seconds = time.monotonic() - start
    output = proc.stdout + proc.stderr
    log.write_text(f"$ {' '.join(argv)}\n{output}\n[exit {proc.returncode}]\n", encoding="utf-8")
    rc = 0 if proc.returncode == expected else (proc.returncode or 1)
    status = "ok" if rc == 0 else f"FAILED (exit {proc.returncode}, expected {expected})"
    print(f"[gate]    {status} in {seconds:.1f}s", flush=True)
    return StepResult(name, " ".join(argv), rc, seconds, log, output)


RECORD: Final = "run.json"  # the steps an attempt finished, under .local/gate/stage-N/, for a resume
# Steps that start something later steps need, each with (the start of) the step that ends it. A restart loses
# what they started (containers, the memory watcher), so a resume that falls inside one goes back to its opening.
PHASES: Final = (
    ("test databases up", "test databases down"),
    ("bring-up: cold, warm, 3 cycles", "memory verdict"),
    ("memory watcher start", "memory verdict"),
)


def resume_point(names: list[str], finished: set[int]) -> int:
    """The 1-based index of the first step a resumed run runs: the first unfinished step, or the opening step of a
    phase that step falls inside. Every step before it is reused."""
    first = next((i for i in range(1, len(names) + 1) if i not in finished), len(names) + 1)
    start = first
    for opening, closing in PHASES:
        for o in (i for i, name in enumerate(names, 1) if name == opening):
            c = next((i for i, name in enumerate(names, 1) if i > o and name.startswith(closing)), len(names))
            if o < first <= c:  # an unclosed phase runs to the last step
                start = min(start, o)
    return start


def tree_state() -> tuple[str, bool]:
    """(HEAD commit, whether the working tree is clean: nothing modified, staged or untracked and not ignored)."""

    def git(*args: str) -> str | None:
        proc = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=False)
        return proc.stdout if proc.returncode == 0 else None

    head, status = git("rev-parse", "HEAD"), git("status", "--porcelain")
    if head is None or status is None:  # not a repository, or no commit yet: never "clean"
        return "", False
    return head.strip(), not status.strip()


def resumable(record: dict[str, Any] | None, gate: Gate, head: str, clean: bool) -> str | None:
    """Why an earlier attempt's record can't be resumed now, or None if it can: one gate, one clean commit."""
    if record is None:
        return f"no earlier run of gate {gate.number} is recorded"
    if record.get("gate") != gate.number:
        return f"the record is for gate {record.get('gate')}"
    if not record.get("clean") or not clean:
        return "a resumed gate needs a clean working tree, when the earlier attempt started and now: commit first"
    if record.get("commit") != head:
        return f"the earlier attempt tested {str(record.get('commit'))[:12]}, and HEAD is now {head[:12]}"
    planned = [(name, " ".join(argv)) for name, argv, _ in gate.steps]
    for step in record.get("steps", []):
        index = step["index"]
        if index > len(planned) or planned[index - 1] != (step["name"], step["command"]):
            return f"step {index} differs from the gate's steps"
    return None


def save_record(path: Path, record: dict[str, Any]) -> None:
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    partial.replace(path)  # atomic: a restart leaves the old record or the new one, never half of one


def reused_step(step: dict[str, Any]) -> StepResult:
    """An earlier attempt's step, read back from its record entry and log (`$ command`, the output, `[exit N]`)."""
    log = REPO / step["log"]
    _, _, rest = log.read_text(encoding="utf-8").partition("\n")
    output = rest[: rest.rindex("\n[exit ")]
    return StepResult(
        step["name"], step["command"], step["returncode"], step["seconds"], log, output, reused_from=step["attempt"]
    )


_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _tail(text: str, lines: int = 25) -> str:
    kept = [_ANSI.sub("", ln) for ln in text.splitlines() if ln.strip()]
    return "\n".join(kept[-lines:])


# ---------------------------------------------------------------- Gate 0 criteria helpers


def json_document(output: str) -> Any:
    """The JSON document a step printed. A step's output is its stdout followed by its stderr, so what the tools
    around it warn about (uv, for one) comes after the document and is left out; text before it is not."""
    return json.JSONDecoder().raw_decode(output.lstrip())[0]


def _bootstrap_idempotent(r: dict[str, StepResult]) -> tuple[bool, str]:
    a, b = r["fingerprint after 1st bootstrap"].output, r["fingerprint after 2nd bootstrap"].output
    try:
        same = json_document(a) == json_document(b)
    except json.JSONDecodeError:
        return False, "fingerprints were not valid JSON"
    ok = same and r["bootstrap (1st run)"].ok and r["bootstrap (2nd run)"].ok
    return ok, "fingerprints identical" if same else "fingerprints differ"


def _versions(r: dict[str, StepResult]) -> tuple[bool, str]:
    m = re.search(r"check-versions: (\d+)/(\d+) OK", r["check versions"].output)
    return (r["check versions"].ok and bool(m)), (m.group(0) if m else "no summary line")


def _static(r: dict[str, StepResult]) -> tuple[bool, str]:
    ok = r["lint (ruff, format, spark bans, vectors)"].ok and r["typecheck (mypy --strict)"].ok
    mypy = re.search(r"Success: no issues found in \d+ source files", r["typecheck (mypy --strict)"].output)
    return ok, mypy.group(0) if mypy else "mypy reported issues"


def _unit(r: dict[str, StepResult]) -> tuple[bool, str]:
    out = r["unit tests + contracts coverage"].output
    passed = re.search(r"(\d+) passed", out)
    cov = re.search(r"TOTAL\s+.*?(\d+)%", out)
    failed = re.search(r"(\d+) failed", out)
    ok = r["unit tests + contracts coverage"].ok and not failed and cov is not None and int(cov.group(1)) >= 90
    return ok, f"{passed.group(1) if passed else '?'} passed, contracts coverage {cov.group(1) if cov else '?'}%"


def _seeded(r: dict[str, StepResult]) -> tuple[bool, str]:
    out = r["banned-API lint catches seeded violations"].output
    m = re.search(r"(\d+) violation\(s\)", out)
    rules = sorted(set(re.findall(r"SB\d{3}", out)))
    ok = r["banned-API lint catches seeded violations"].ok and bool(m) and len(rules) == 11
    return ok, f"{m.group(1) if m else '?'} violations across {len(rules)} rules ({', '.join(rules)})"


def _spark(r: dict[str, StepResult]) -> tuple[bool, str]:
    out = r["host Spark tests"].output
    passed = re.search(r"(\d+) passed", out)
    xfailed = re.search(r"(\d+) xfailed", out)
    failed = re.search(r"(\d+) (failed|xpassed)", out)
    vectors = len(json.loads((REPO / "libs/contracts/src/close_contracts/test_vectors/ids.json").read_text()))
    ok = r["host Spark tests"].ok and not failed and vectors >= 50
    return ok, (
        f"{passed.group(1) if passed else '?'} passed, {xfailed.group(1) if xfailed else 0} strict-xfail canaries, "
        f"{vectors} hash-ID vectors checked in Spark"
    )


def _wheels(r: dict[str, StepResult]) -> tuple[bool, str]:
    out = r["built wheels in a clean venv"].output
    ok = r["built wheels in a clean venv"].ok and "wheel smoke: OK" in out
    digest = re.search(r"installed wheel : rows=(\d+) digest=([0-9a-f]{12})", out)
    detail = f"rows={digest.group(1)}, digest {digest.group(2)}... equals the dev env" if digest else "no result"
    return ok, detail


def _parity(r: dict[str, StepResult]) -> tuple[bool, str]:
    out = r["S2 parity x3 on SeaweedFS"].output
    runs = re.findall(r"(\d+) passed", out)
    failed = re.search(r"\d+ failed", out)
    ok = r["S2 parity x3 on SeaweedFS"].ok and len(runs) == 3 and len(set(runs)) == 1 and not failed
    feats = runs[0] if runs else "?"
    return ok, f"{len(runs)}/3 runs green, {feats} allowlisted features per run"


def _adrs(_: dict[str, StepResult]) -> tuple[bool, str]:
    needed = [
        "0001-architecture-baseline",
        "0002-spark-delta-parity-allowlist",
        "0003-local-object-store-seaweedfs",
        "0004-job-entrypoints-and-notebooks",
        "0005-read-path-typed-query-specs",
    ]
    present = [n for n in needed if list((REPO / "docs/adr").glob(f"{n}.md"))]
    return len(present) == len(needed), f"{len(present)}/{len(needed)} ADRs present"


# ---------------------------------------------------------------- Gate 1a criteria helpers

CURRENT = {"stage": "1a"}  # set by main(): which gate's JUnit reports the criteria read


def _junit_path(key: str, stage: str = "1a") -> Path:
    return REPO / ".local" / "gate" / f"stage-{stage}" / f"junit-{key}.xml"


def _junit(key: str) -> dict[str, str]:
    """``module::test`` -> passed | failed | error | skipped | xfailed, from a pytest JUnit report."""
    import xml.etree.ElementTree as ET  # nosec B405 (our own pytest output)

    outcomes: dict[str, str] = {}
    for case in ET.parse(_junit_path(key, CURRENT["stage"])).iter("testcase"):  # noqa: S314  # nosec B314
        name = f"{case.get('classname')}::{case.get('name')}"
        tags = {child.tag: child for child in case}
        if "failure" in tags:
            outcomes[name] = "failed"
        elif "error" in tags:
            outcomes[name] = "error"
        elif "skipped" in tags:
            kind = tags["skipped"].get("type", "")
            outcomes[name] = "xfailed" if "xfail" in kind else "skipped"
        else:
            outcomes[name] = "passed"
    return outcomes


def _tests(key: str, *patterns: str, want: str = "passed", at_least: int = 1) -> tuple[bool, str]:
    """Every test matching any of ``patterns`` (substring of module::test) has outcome ``want``."""
    try:
        outcomes = _junit(key)
    except (OSError, SyntaxError) as exc:  # a missing report, or a truncated one (ET.ParseError)
        return False, f"no readable JUnit report for {key}: {exc}"
    matched = {name: o for name, o in outcomes.items() if any(p in name for p in patterns)}
    bad = sorted(name.split("::", 1)[1] for name, o in matched.items() if o != want)
    ok = len(matched) >= at_least and not bad
    detail = f"{len(matched) - len(bad)}/{len(matched)} {want}"
    return ok, detail + (f"; not {want}: {', '.join(bad)}" if bad else "")


def _combine(*checks: tuple[bool, str]) -> tuple[bool, str]:
    return all(ok for ok, _ in checks), "; ".join(detail for _, detail in checks)


def _bringup(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r["bring-up: cold, warm, 3 cycles"]
    start = step.output.find("{")
    if start < 0:
        return False, "no measurement"
    data, _ = json.JSONDecoder().raw_decode(step.output[start:])
    ups = ", ".join(str(c["up_s"]) for c in data["cycles"])
    detail = (
        f"cold {data['cold_s']}s ({data['cold_downloaded_mb']} MB downloaded, no project cache), "
        f"warm {data['warm_s']}s, "
        f"cycles {ups}s, all healthy {data['cycles_healthy']}, data kept {data['data_kept']}, "
        f"smoke after cold {data['smoke_after_cold']}, after cycles {data['smoke_after_cycles']}"
    )
    return step.ok and data["verdict"] == "PASS", detail


def _smoke(r: dict[str, StepResult]) -> tuple[bool, str]:
    ok, detail = _tests("e2e", "test_03_smoke")
    timings = re.search(r"smoke timings \(s\): (\[[^\]]*\]); max ([\d.]+)", r["end-to-end suite"].output)
    if timings:
        detail += f"; per-run seconds {timings.group(1)}, max {timings.group(2)}"
        ok = ok and float(timings.group(2)) <= 120
    return ok, detail


def _memory(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r["memory verdict (sum of container peaks)"]
    line = next((ln for ln in step.output.splitlines() if ln.startswith("memory:")), "no measurement")
    return step.ok, line


def _regression(r: dict[str, StepResult]) -> tuple[bool, str]:
    checks = [
        _versions(r),
        _bootstrap_idempotent(r),
        _static(r),
        _unit(r),
        _seeded(r),
        _spark(r),
        _wheels(r),
        _parity(r),
    ]
    runs = re.findall(r"(\d+) passed", r["S2 parity x3 on SeaweedFS"].output)
    parity_file = (REPO / "engine/tests/parity/test_delta_parity.py").read_text()
    features = len(re.findall(r"^def test_\d+_", parity_file, re.MULTILINE))  # 18 until Stage 7c added ADD COLUMNS
    allowlisted = len(runs) == 3 and set(runs) == {str(features)} and features >= 18
    metadata = "commit_user_metadata" in parity_file
    ok = all(c[0] for c in checks) and allowlisted and metadata
    return ok, (
        f"{checks[0][1]} (incl. every image pin); bootstrap twice: {checks[1][1]}; seeded lint: {checks[4][1]}; "
        "lint, types, unit, Spark, wheels and parity green; "
        f"parity {features} features x 3 incl. commit userMetadata: {allowlisted}"
    )


def _jar_lock(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r["jar lock matches the engine's resolution"]
    m = re.search(r"jars\.lock (matches the resolution \(\d+ jars\)|is stale.*)", step.output)
    if m is None:
        return False, "no verdict line"
    return step.ok and "matches" in m.group(0), m.group(0)


def _security(r: dict[str, StepResult]) -> tuple[bool, str]:
    out = _ANSI.sub("", r["security (bandit, pip-audit, gitleaks)"].output)
    audit = re.search(r"No known vulnerabilities found[^\n]*", out)
    waivers = re.search(r"applying \d+ reviewed waiver\(s\): [^\n]*", out)
    leaks = "no leaks found" in out
    ok = r["security (bandit, pip-audit, gitleaks)"].ok and bool(audit) and leaks
    detail = (
        "bandit: no medium or high findings; "
        f"pip-audit: {audit.group(0) if audit else 'FAILED'}{f' ({waivers.group(0)})' if waivers else ''}; "
        f"gitleaks: {'no leaks found' if leaks else 'LEAKS FOUND'}"
    )
    return ok, detail


def _read_path(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r["read-path benchmark (100k p95, 1M and 4-client baselines)"]
    start = step.output.find("{")
    if start < 0:
        return False, "no measurement"
    data, _ = json.JSONDecoder().raw_decode(step.output[start:])

    def p95s(block: dict[str, dict[str, int]]) -> str:
        return ", ".join(f"{name} {v['p95_ms']} ms" for name, v in sorted(block.items()))

    detail = f"100k-row p95: {p95s(data['100k'])} (budget {data['budget_s']} s)"
    if "1m_baseline" in data:
        detail += f"; 1M-row p95 (baseline): {p95s(data['1m_baseline'])}"
    detail += f"; 4 concurrent clients p95 {data['concurrent_100k']['p95_ms']} ms (baseline)"
    return step.ok and data["verdict"] == "PASS", detail


def _workflows(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r["workflow lint (actionlint, zizmor)"]
    uses = [
        line.split("uses:", 1)[1].strip()
        for wf in sorted((REPO / ".github" / "workflows").glob("*.yml"))
        for line in wf.read_text().splitlines()
        if "uses:" in line
    ]
    unpinned = [u for u in uses if not re.search(r"@[0-9a-f]{40}(\s|$)", u)]
    clean = "No findings to report" in step.output
    ok = step.ok and bool(uses) and not unpinned and clean
    zizmor = "no findings" if clean else "FINDINGS"
    return ok, f"{len(uses)} `uses:` lines, unpinned: {unpinned or 'none'}; actionlint clean; zizmor: {zizmor}"


def _trivy_scan(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r["trivy (images, Dockerfiles, SBOM)"]
    lines = [ln.split("; SBOM")[0] for ln in step.output.splitlines() if ln.startswith("trivy ")]
    sboms = []
    for image in ("close-app", "close-spark"):  # run_trivy.py deletes old SBOMs first, so these are this run's
        path = REPO / "dist" / "sbom" / f"{image}.cdx.json"
        doc = json.loads(path.read_text()) if path.exists() else {}
        if doc.get("bomFormat") == "CycloneDX" and doc.get("components"):
            sboms.append(f"{path.name} ({len(doc['components'])} components)")
    ok = step.ok and "trivy: PASS" in step.output and len(sboms) == 2
    return ok, "; ".join(lines) + f"; CycloneDX SBOMs: {', '.join(sboms) or 'none'}"


def _uc_spike(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r["Unity Catalog spike (S1)"]
    m = re.search(r"uc-spike: (\d+)/(\d+) operations work", step.output)
    return step.ok and bool(m), (m.group(0) if m else "no result") + " (ADR-0010)"


def _docker_vm(_: dict[str, StepResult]) -> tuple[bool, str]:
    out = subprocess.run(["docker", "info", "--format", "{{.MemTotal}}"], capture_output=True, text=True, check=False)
    gib = int(out.stdout.strip() or 0) / 2**30
    return gib >= 9.5, f"Docker VM memory {gib:.2f} GiB (you chose to raise it to 10 GB for Stage 1b)"


def _adrs_1b(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 11)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0010, incl. S3 and S1)"


def _adrs_1a(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 9)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0008)"


GATES: dict[str, Gate] = {
    "0": Gate(
        number="0",
        title="Toolchain, scaffold, host-side parity",
        steps=[
            ("bootstrap (1st run)", ["make", "bootstrap"], 0),
            ("fingerprint after 1st bootstrap", [*RUN, "python", "tools/bootstrap_fingerprint.py"], 0),
            ("bootstrap (2nd run)", ["make", "bootstrap"], 0),
            ("fingerprint after 2nd bootstrap", [*RUN, "python", "tools/bootstrap_fingerprint.py"], 0),
            ("check versions", ["make", "check-versions"], 0),
            ("lint (ruff, format, spark bans, vectors)", ["make", "lint"], 0),
            ("typecheck (mypy --strict)", ["make", "typecheck"], 0),
            ("unit tests + contracts coverage", ["make", "test-unit"], 0),
            (
                "banned-API lint catches seeded violations",
                [*RUN, "python", "tools/lint_spark_bans.py", "tools/tests/fixtures/bad_spark.py"],
                1,
            ),
            ("host Spark tests", ["make", "test-spark"], 0),
            ("built wheels in a clean venv", ["make", "wheel-smoke"], 0),
            ("S2 parity x3 on SeaweedFS", ["make", "test-parity"], 0),
            ("security (bandit, pip-audit, gitleaks)", ["make", "security"], 0),
        ],
        criteria=[
            ("`make bootstrap` twice changes nothing", _bootstrap_idempotent),
            ("Installed versions match tools/versions.lock", _versions),
            ("ruff + mypy --strict report 0 errors", _static),
            ("Unit tests 100% green, contracts coverage >= 90%", _unit),
            ("Banned-API lint catches seeded violations (all 11 rules)", _seeded),
            (">= 50 hash-ID vectors identical in Python and Spark; S4 digests equal; notebooks run as scripts", _spark),
            ("Built wheels install cleanly and reproduce the dev digest (close-job console script)", _wheels),
            ("S2: every allowlisted feature passes 3/3 on the S3-compatible store", _parity),
            ("ADRs written", _adrs),
        ],
    ),
    "1a": Gate(
        number="1a",
        title="Write path and orchestration on the local Databricks-shaped stack",
        steps=[
            # Stage 0 regression first, under Gate 0's own step names (bootstrap also checks uv.lock with --locked).
            ("bootstrap (1st run)", ["make", "bootstrap"], 0),
            ("fingerprint after 1st bootstrap", [*RUN, "python", "tools/bootstrap_fingerprint.py"], 0),
            ("bootstrap (2nd run)", ["make", "bootstrap"], 0),
            ("fingerprint after 2nd bootstrap", [*RUN, "python", "tools/bootstrap_fingerprint.py"], 0),
            ("check versions", ["make", "check-versions"], 0),
            ("lint (ruff, format, spark bans, vectors)", ["make", "lint"], 0),
            ("typecheck (mypy --strict)", ["make", "typecheck"], 0),
            ("unit tests + contracts coverage", ["make", "test-unit"], 0),
            (
                "banned-API lint catches seeded violations",
                [*RUN, "python", "tools/lint_spark_bans.py", "tools/tests/fixtures/bad_spark.py"],
                1,
            ),
            ("host Spark tests", ["make", "test-spark", f"PYTEST_ARGS=--junitxml={_junit_path('spark')}"], 0),
            ("built wheels in a clean venv", ["make", "wheel-smoke"], 0),
            ("S2 parity x3 on SeaweedFS", ["make", "test-parity"], 0),
            ("jar lock matches the engine's resolution", [*RUN, "python", "tools/lock_jars.py", "--check"], 0),
            ("test databases up", ["make", "up-pg"], 0),
            (
                "control-plane library (incl. 100-interval scheduler)",
                [
                    *RUN,
                    "pytest",
                    "libs/platform/tests",
                    "-q",
                    "--timeout",
                    "900",
                    "-p",
                    "no:cacheprovider",
                    f"--junitxml={_junit_path('platform')}",
                ],
                0,
            ),
            ("app (FastAPI) against Postgres", ["make", "test-app", f"PYTEST_ARGS=--junitxml={_junit_path('app')}"], 0),
            (
                "Jobs API emulator via the databricks-sdk",
                ["make", "test-emulator", f"PYTEST_ARGS=--junitxml={_junit_path('emulator')}"],
                0,
            ),
            ("test databases down", ["make", "compose-down"], 0),
            ("bring-up: cold, warm, 3 cycles", [*RUN, "python", "tools/measure_bringup.py"], 0),
            ("memory watcher start", [*RUN, "python", "tools/measure_memory.py", "start"], 0),
            ("end-to-end suite", ["make", "test-e2e", f"PYTEST_ARGS=--junitxml={_junit_path('e2e')}"], 0),
            ("memory verdict (sum of container peaks)", [*RUN, "python", "tools/measure_memory.py", "stop"], 0),
            ("security (bandit, pip-audit, gitleaks)", ["make", "security"], 0),
        ],
        criteria=[
            ("Bring-up: cold <= 10 min, warm <= 2 min, 3 down/up cycles healthy with data kept", _bringup),
            ("Smoke: 10/10 through devproxy, each <= 120 s, results scoped to each user's entities", _smoke),
            (
                "Idempotent submit: 20 deliveries -> 1 run; app killed after accepting and during run-now "
                "with TOKEN_TTL=5s -> 0 duplicates",
                lambda _: _combine(
                    _tests("e2e", "test_05_idempotent_submit", at_least=3),
                    _tests("app", "same_key", "replay", "keys_are_scoped", "failed_request_stores_nothing", at_least=4),
                    _tests("platform", "redeliver", "look", at_least=2),
                    _tests("e2e", "test_no_external_run_was_ever_duplicated"),
                ),
            ),
            (
                "Single writer: 20 parallel starts -> one 202 + nineteen 409, token +1",
                lambda _: _combine(
                    _tests("e2e", "test_04_single_writer"),
                    _tests("app", "twenty_parallel_starts"),
                    _tests("platform", "test_leases", at_least=5),
                ),
            ),
            (
                "Hand-over at 5 kill points: a new grant only after the old attempt is TERMINATED (Postgres "
                "time); a Jobs API outage (503) freezes everything",
                lambda _: _combine(
                    _tests(
                        "e2e", "test_app_killed_right_after_accepting", "test_app_killed_during_run_now", at_least=2
                    ),
                    _tests("e2e", "test_06_handover", at_least=4),
                    _tests("e2e", "test_every_grant_follows_the_previous_attempts_termination"),
                    _tests("platform", "unknown_status", "quarantine", "long_outage", at_least=3),
                ),
            ),
            (
                "Zombie: a stale token is fenced before commit and nothing is committed; residual window is a "
                "strict xfail",
                lambda _: _combine(
                    _tests("e2e", "test_08_zombie"),
                    _tests(
                        "spark", "test_highest_token", "test_stale_token", "test_newer_claim_while_zombie", at_least=3
                    ),
                    _tests("spark", "residual_window", want="xfailed"),
                ),
            ),
            (
                "Cancel <= 30 s, timeout <= timeout_seconds + 10 s, no orphan processes",
                lambda _: _tests("e2e", "test_07_cancel_timeout", at_least=2),
            ),
            (
                "Outbox: 100 events, 3 crash points -> 0 lost, 0 double-applied; submit/cancel never dead-letter",
                lambda _: _combine(
                    _tests("platform", "test_outbox_faults", at_least=4),
                    _tests("platform", "never_dead_letter", "other_topics", at_least=2),
                    _tests("e2e", "test_the_outbox_lost_nothing"),
                ),
            ),
            (
                "Scheduler: 2 instances x 100 intervals, each tick exactly once; survivor within interval + 1 s "
                "after SIGKILL or pause",
                lambda _: _combine(
                    _tests("platform", "test_scheduler_claims", at_least=7),
                    _tests("e2e", "test_09_scheduler_ha", at_least=2),
                ),
            ),
            (
                "Identity: 401 without headers; every spoof variant yields only the proxy identity; only devproxy "
                "is published",
                lambda _: _combine(
                    _tests("e2e", "test_01_identity", at_least=10), _tests("app", "test_identity", at_least=8)
                ),
            ),
            (
                "Least privilege: S3 writer key only in jobs (faults is the named exception); app has no S3 keys; "
                "jobs never see emulator credentials",
                lambda _: _combine(
                    _tests("e2e", "test_02_least_privilege", at_least=4),
                    _tests("emulator", "never_see_the_emulator_credentials"),
                ),
            ),
            (
                "Migrations up/down/up; readiness enforces the schema head; bundle rejects unknown keys and "
                "target overrides",
                lambda _: _combine(
                    _tests("app", "test_migrations", "readiness", "schema", at_least=4),
                    _tests("e2e", "test_91_readiness"),
                    _tests("emulator", "test_bundle", at_least=3),
                ),
            ),
            ("Memory: sum of container peaks <= 6.5 GiB, oom_kill = 0", _memory),
            ("Regression: Stage 0 steps green; parity allowlist includes Delta commit userMetadata", _regression),
            ("Jar lock matches what the engine resolves", _jar_lock),
            ("Security: bandit, pip-audit, gitleaks clean", _security),
            ("ADRs written (0001-0008)", _adrs_1a),
        ],
    ),
}


def _1b_steps(stage: str) -> list[tuple[str, list[str], int]]:
    return [
        ("bootstrap (1st run)", ["make", "bootstrap"], 0),
        ("fingerprint after 1st bootstrap", [*RUN, "python", "tools/bootstrap_fingerprint.py"], 0),
        ("bootstrap (2nd run)", ["make", "bootstrap"], 0),
        ("fingerprint after 2nd bootstrap", [*RUN, "python", "tools/bootstrap_fingerprint.py"], 0),
        ("check versions", ["make", "check-versions"], 0),
        ("lint (ruff, format, spark bans, vectors)", ["make", "lint"], 0),
        ("typecheck (mypy --strict)", ["make", "typecheck"], 0),
        ("workflow lint (actionlint, zizmor)", ["make", "lint-workflows"], 0),
        ("unit tests + contracts coverage", ["make", "test-unit"], 0),
        (
            "banned-API lint catches seeded violations",
            [*RUN, "python", "tools/lint_spark_bans.py", "tools/tests/fixtures/bad_spark.py"],
            1,
        ),
        ("host Spark tests", ["make", "test-spark", f"PYTEST_ARGS=--junitxml={_junit_path('spark', stage)}"], 0),
        ("built wheels in a clean venv", ["make", "wheel-smoke"], 0),
        ("S2 parity x3 on SeaweedFS", ["make", "test-parity"], 0),
        ("jar lock matches the engine's resolution", [*RUN, "python", "tools/lock_jars.py", "--check"], 0),
        ("test databases up", ["make", "up-pg"], 0),
        (
            "control-plane library and read path (incl. slow: 100 intervals, 2,000 and 10,000 specs)",
            [
                *RUN,
                "pytest",
                "libs/platform/tests",
                "-q",
                "--timeout",
                "3600",
                "-p",
                "no:cacheprovider",
                f"--junitxml={_junit_path('platform', stage)}",
            ],
            0,
        ),
        (
            "app (FastAPI) against Postgres",
            ["make", "test-app", f"PYTEST_ARGS=--junitxml={_junit_path('app', stage)}"],
            0,
        ),
        (
            "Jobs API emulator via the databricks-sdk",
            ["make", "test-emulator", f"PYTEST_ARGS=--junitxml={_junit_path('emulator', stage)}"],
            0,
        ),
        ("test databases down", ["make", "compose-down"], 0),
        ("bring-up: cold, warm, 3 cycles", [*RUN, "python", "tools/measure_bringup.py"], 0),
        ("trivy (images, Dockerfiles, SBOM)", ["make", "scan"], 0),
        ("memory watcher start", [*RUN, "python", "tools/measure_memory.py", "start"], 0),
        ("read-path benchmark (100k p95, 1M and 4-client baselines)", ["make", "read-benchmark"], 0),
        ("Unity Catalog spike (S1)", ["make", "uc-spike"], 0),
        ("end-to-end suite", ["make", "test-e2e", f"PYTEST_ARGS=--junitxml={_junit_path('e2e', stage)}"], 0),
        (
            "memory verdict (sum of container peaks)",
            [*RUN, "python", "tools/measure_memory.py", "stop", "--budget-gib", "8.5"],
            0,
        ),
        ("security (bandit, pip-audit, gitleaks)", ["make", "security"], 0),
    ]


_1B_STEPS = _1b_steps("1b")

_1B_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    ("Read path: 100k rows, 3 requests x 100 after 5 warm-ups, p95 <= 1.5 s (1M and 4 clients recorded)", _read_path),
    (
        "Entity filter: 2,000 generated specs return 0 rows outside the caller's entities",
        lambda _: _combine(
            _tests("platform", "test_2000_generated_specs_never_return_rows_outside"),
            _tests("platform", "test_query_engine", at_least=10),
        ),
    ),
    (
        "Renderer: 10,000 sentinel specs bind every value, markers 1:1, parse as Databricks SQL, entity predicate "
        "top-level; 300 specs identical on plain Spark, the DataFrame backend and the reference",
        lambda _: _combine(
            _tests("platform", "test_rendered_sql_binds_every_caller_value_10k"),
            _tests(
                "platform",
                "test_three_executors_agree_on_300_specs",
                "test_dataframe_backend_matches_the_reference",
                at_least=2,
            ),
        ),
    ),
    (
        "Smoke: 10/10 with each user's per-entity digests read back through a QuerySpec; results, totals and "
        "rows agree",
        lambda r: _combine(_smoke(r), _tests("e2e", "test_manifest_totals_and_paged_rows_agree")),
    ),
    (
        "Read path through the API: cursors bound to the user and the query, scoped totals, manifest integrity",
        lambda _: _combine(
            _tests("app", "test_read_path", at_least=10), _tests("e2e", "test_a_tampered_or_borrowed_cursor")
        ),
    ),
    (
        "Least privilege: a write through Spark Connect fails with 403; the reader key only in spark-connect, the "
        "cursor key only in the app",
        lambda _: _combine(
            _tests("e2e", "test_a_write_through_spark_connect_is_refused_with_403"),
            _tests("e2e", "reader_key_is_only_in_spark_connect", "cursor_signing_key_is_only_in_the_app", at_least=2),
        ),
    ),
    ("Catalog: spike S1 run against Unity Catalog OSS 0.6.0, results in ADR-0010", _uc_spike),
    ("CI: every `uses:` pinned to a commit SHA; actionlint and zizmor clean", _workflows),
    ("Security: trivy 0 unwaived fixable critical/high on our images and Dockerfiles; SBOMs written", _trivy_scan),
    ("Memory: sum of container peaks <= 8.5 GiB, oom_kill = 0", _memory),
    ("Docker VM raised to about 10 GB", _docker_vm),
    ("ADRs written (0001-0010)", _adrs_1b),
]


def _gate_1b() -> Gate:
    regression = [
        (f"Regression (1a): {name.removeprefix('Regression: ')}", check)
        for name, check in GATES["1a"].criteria
        if not name.startswith(("Memory:", "ADRs written"))  # replaced by the 1b budget and ADR list above
    ]
    return Gate(
        number="1b",
        title="Read path, catalog and CI on the local Databricks-shaped stack",
        steps=_1B_STEPS,
        criteria=[*_1B_CRITERIA, *regression],
    )


GATES["1b"] = _gate_1b()


def _2a_steps() -> list[tuple[str, list[str], int]]:
    steps = []
    for name, argv, expected in _1b_steps("2a"):
        command = argv
        if name == "unit tests + contracts coverage":
            command = ["make", "test-unit", f"PYTEST_ARGS=--junitxml={_junit_path('unit', '2a')}"]
        steps.append((name, command, expected))
        if name == "typecheck (mypy --strict)":
            steps.append(
                ("JSON Schema snapshots (drift check)", [*RUN, "python", "tools/gen_schemas.py", "--check"], 0)
            )
    return steps


def _schemas(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r["JSON Schema snapshots (drift check)"]
    m = re.search(r"schemas: (\d+) snapshots, 0 drift", step.output)
    return step.ok and bool(m), m.group(0) if m else step.output.strip().splitlines()[-1:][
        0
    ] if step.output.strip() else "no output"


def _headroom(container: str, label: str) -> Callable[[dict[str, StepResult]], tuple[bool, str]]:
    """A container's peak process memory (non-reclaimable) must stay at or below 85% of its limit."""

    def check(r: dict[str, StepResult]) -> tuple[bool, str]:
        step = r["memory verdict (sum of container peaks)"]
        line = next((ln for ln in step.output.splitlines() if ln.startswith("memory:")), "")
        m = re.search(rf"{container}-1 \d+ of (\d+) MiB \(process max (\d+)\)", line)
        if m is None:
            return False, f"no {container} measurement"
        limit, process = int(m.group(1)), int(m.group(2))
        share = process / limit
        return share <= 0.85, f"{label} process peak {process} of {limit} MiB ({share:.1%}; at most 85% allowed)"

    return check


_connect_headroom = _headroom("spark-connect", "Spark Connect")


def _domain_docs(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = ["marketplace-lifecycle-and-money-flows", "glossary", "blackline-concept-map", "accounting-policy-sheet"]
    present = [n for n in names if (REPO / "docs" / "domain" / f"{n}.md").is_file()]
    return len(present) == len(names), f"{len(present)}/{len(names)} present: {', '.join(present)}"


def _adrs_2a(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 12)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0011, incl. the DSL)"


_2A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Configuration models: 1,000 generated examples per model round-trip exactly through canonical JSON",
        lambda _: _tests("unit", "round_trip", at_least=5),
    ),
    ("JSON Schema snapshots show 0 drift", _schemas),
    (
        "DSL typecheck: a fixed corpus types correctly or fails with stable codes and paths; depth and size limits",
        lambda _: _tests("unit", "test_dsl_typecheck", at_least=40),
    ),
    (
        "Regex subset: unsafe and non-portable patterns rejected with codes; every accepted pattern identical in "
        "Java (Spark) and Python",
        lambda _: _combine(
            _tests("unit", "test_dsl_regex", at_least=70),
            _tests("spark", "test_every_accepted_pattern_behaves_the_same_in_java_and_python"),
        ),
    ),
    (
        "Interpreter: Spark (ANSI) semantics, SQL nulls, rejected rows and overflow, confirmed on Spark",
        lambda _: _combine(
            _tests("unit", "test_dsl_interpret", at_least=60),
            _tests("spark", "test_spark_behaviours_the_interpreter_copies", "trim_matches_spark", at_least=2),
        ),
    ),
    (
        "Configuration rules: maker-checker, content hash, M:M exact key, blocking, owners",
        lambda _: _tests(
            "unit",
            "test_match_set_rules",
            "test_condition_rules",
            "test_data_source_rules",
            "test_envelope_rules",
            "tampered",
            at_least=25,
        ),
    ),
    ("Spark Connect memory headroom (Stage 2a first task)", _connect_headroom),
    ("Domain spec: lifecycle and money flows, glossary, BlackLine concept map, policy sheet", _domain_docs),
    ("Memory: sum of container peaks <= 8.5 GiB, oom_kill = 0", _memory),
    ("Docker VM raised to about 10 GB", _docker_vm),
    ("ADRs written (0001-0011)", _adrs_2a),
]


def _gate_2a() -> Gate:
    regression = [
        (f"Regression (1b): {name.removeprefix('Regression (1a): ')}", check)
        if not name.startswith("Regression (1a)")
        else (name, check)
        for name, check in GATES["1b"].criteria
        if not name.startswith(("Memory:", "ADRs written", "Docker VM"))
    ]
    return Gate(
        number="2a",
        title="Domain, configuration contracts and the rule DSL",
        steps=_2a_steps(),
        criteria=[*_2A_CRITERIA, *regression],
    )


GATES["2a"] = _gate_2a()


def _2b_steps(stage: str = "2b") -> list[tuple[str, list[str], int]]:
    steps = []
    for name, argv, expected in _1b_steps(stage):
        command = argv
        if name == "unit tests + contracts coverage":
            command = ["make", "test-unit", f"PYTEST_ARGS=--junitxml={_junit_path('unit', stage)}"]
        steps.append((name, command, expected))
        if name == "typecheck (mypy --strict)":
            steps.append(
                ("JSON Schema snapshots (drift check)", [*RUN, "python", "tools/gen_schemas.py", "--check"], 0)
            )
        if name == "host Spark tests":
            steps.append(
                ("generator determinism (seeds x runs, local[1] vs local[4])", ["make", "datagen-determinism"], 0)
            )
        if name == "memory watcher start":
            steps.append(("migrations and generator through the stack", ["make", "datagen-stack"], 0))
    return steps


def _json_line(step: StepResult) -> dict[str, Any]:
    line = next((ln for ln in reversed(step.output.splitlines()) if ln.startswith("{")), "{}")
    data: dict[str, Any] = json.loads(line)
    return data


def _stack(r: dict[str, StepResult]) -> dict[str, Any]:
    return _json_line(r["migrations and generator through the stack"])


def _ddl(r: dict[str, StepResult]) -> tuple[bool, str]:
    data = _stack(r)
    checks = data.get("checks", {})
    ddl = data.get("ddl_apply", {})
    ok = bool(checks.get("ddl_apply_fresh")) and bool(checks.get("ddl_apply_rerun_applies_nothing"))
    return (
        ok,
        f"empty lake prefix: {ddl.get('seconds')} s, migrations {ddl.get('applied')}; "
        f"rerun applied {ddl.get('rerun_applied')}",
    )


def _timing(r: dict[str, StepResult]) -> tuple[bool, str]:
    data = _stack(r)
    checks = data.get("checks", {})
    small, medium = data.get("small", {}), data.get("medium", {})
    ok = bool(checks.get("small_within_3_min")) and bool(checks.get("medium_within_25_min"))
    return ok, (
        f"small {small.get('seconds')} s ({small.get('landing_rows')} landing rows), "
        f"medium {medium.get('seconds')} s ({medium.get('landing_rows')} landing rows), as jobs through the stack"
    )


def _break_coverage(r: dict[str, StepResult]) -> tuple[bool, str]:
    breaks = _stack(r).get("small", {}).get("breaks", {})
    unit_ok, unit_detail = _combine(
        _tests("unit", "test_small_has_every_break_type_at_least_25_times", at_least=3),
        _tests("unit", "test_order_break_counts_equal_their_quotas", "test_quota_is_exact_and_seeded", at_least=2),
    )
    ok = unit_ok and len(breaks) == 13 and min(breaks.values(), default=0) >= 25
    low = min(breaks.items(), key=lambda kv: kv[1]) if breaks else ("none", 0)
    return (
        ok,
        f"{len(breaks)} break types in the stack small run, lowest {low[0]} {low[1]}; exact quotas: {unit_detail}",
    )


def _determinism(r: dict[str, StepResult]) -> tuple[bool, str]:
    data = _json_line(r["generator determinism (seeds x runs, local[1] vs local[4])"])
    seeds = data.get("seeds", {})
    detail = "; ".join(
        f"seed {s}: {v['runs']} runs identical {v['identical_across_runs']}, "
        f"local[1] = local[4] {v['local1_equals_local4']}"
        for s, v in sorted(seeds.items())
    )
    return data.get("verdict") == "PASS", f"{detail}; seeds differ {data.get('seeds_differ')}"


_POLICY_SECTIONS = (
    "When revenue and the seller payable are booked", "Agent or owned inventory", "Shipping charged to buyers",
    "Buyer incentives", "Presentation", "Failed authentication", "Chargebacks and the reserve", "Carrier charges",
    "Store credit and gift cards", "Sales tax", "Foreign exchange", "Sign-off",
)  # fmt: skip


def _policy_sheet(_: dict[str, StepResult]) -> tuple[bool, str]:
    """The sheet is complete, and the user's confirmation that it went (or will go) to the controller is recorded."""
    sheet = REPO / "docs" / "domain" / "accounting-policy-sheet.md"
    status = REPO / "docs" / "domain" / "policy-sheet-status.md"
    text = sheet.read_text(encoding="utf-8") if sheet.exists() else ""
    present = [name for name in _POLICY_SECTIONS if f"## {name}" in text]
    record = status.read_text(encoding="utf-8").strip().splitlines() if status.exists() else []
    confirmed = next((ln for ln in record if ln.lower().startswith("confirmed")), "")
    detail = f"{len(present)}/{len(_POLICY_SECTIONS)} sections; " + (
        confirmed or "your confirmation is not recorded yet"
    )
    return len(present) == len(_POLICY_SECTIONS) and bool(confirmed), detail


def _stack_totals(r: dict[str, StepResult]) -> tuple[bool, str]:
    checks = _stack(r).get("checks", {})
    stack_ok = bool(checks.get("small_within_3_min")) and bool(checks.get("medium_within_25_min"))
    spark_ok, spark_detail = _tests("spark", "test_the_tiny_profile_writes_every_landing_table_and_the_totals_match")
    return (
        stack_ok and spark_ok,
        f"small and medium through the stack match the manifest: {stack_ok}; tiny on the host: {spark_detail}",
    )


def _adrs_2b(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 13)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0012, incl. the generator)"


_2B_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    ("Migrations: ddl_apply on an empty lake root in 60 s or less, and a rerun applies nothing", _ddl),
    (
        "Table contracts: every registered table matches its contract (names, types, nullability, partitions, "
        "append-only); an edited migration is refused; V001 keeps the Stage 1 tables identical",
        lambda _: _tests(
            "spark",
            "test_every_registered_table_matches_its_contract",
            "test_an_edited_migration_is_refused",
            "test_v001_keeps_the_stage_1_tables_identical",
            "test_ddl_apply_is_fast",
            at_least=4,
        ),
    ),
    (
        "Default data sources: every one binds, and maps every generated row to amounts equal to the control totals",
        lambda _: _tests(
            "unit", "test_every_default_source_binds", "test_every_default_source_maps_every_generated_row", at_least=14
        ),
    ),
    (
        "Determinism: seeds 11, 23 and 47 give identical landing digests across 3 runs and local[1] vs local[4]",
        _determinism,
    ),
    ("Timing: small in 3 minutes or less and medium in 25 minutes or less, as jobs through the stack", _timing),
    (
        "Breaks: every break type at least 25 times in small, by exact quota (so within 10 percent of its rate)",
        _break_coverage,
    ),
    (
        "Answer key: 100% of its self-consistency checks pass for seeds 11, 23 and 47",
        lambda _: _tests("unit", "test_the_answer_key_passes_every_self_consistency_check", at_least=3),
    ),
    ("Control totals: the landing tables read back equal the generator's manifest", _stack_totals),
    ("JSON Schema snapshots show 0 drift (incl. the table registry and the default data sources)", _schemas),
    ("Policy sheet complete, and your confirmation that it went to your controller recorded", _policy_sheet),
    ("Memory: sum of container peaks <= 8.5 GiB, oom_kill = 0 (the medium generator included)", _memory),
    ("Jobs container memory headroom with the medium generator", _headroom("jobs", "Jobs container")),
    ("SeaweedFS memory headroom (Stage 2b first task)", _headroom("seaweedfs", "SeaweedFS")),
    ("Docker VM raised to about 10 GB", _docker_vm),
    ("ADRs written (0001-0012)", _adrs_2b),
]


def _gate_2b() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (2a): {name}", check)
        for name, check in GATES["2a"].criteria
        if not name.startswith(("Memory:", "ADRs written", "Docker VM", "JSON Schema snapshots"))
    ]
    return Gate(
        number="2b",
        title="Schemas, migrations and the seeded marketplace generator",
        steps=_2b_steps(),
        criteria=[*_2B_CRITERIA, *regression],
    )


GATES["2b"] = _gate_2b()


# ---------------------------------------------------------------- Stage 3, reference slice

_REF = "3-ref"
_SCORES = "template scores (small 11, 23, 47; medium 11)"
_PROPERTIES = "reference matcher invariants (10,000 examples)"


def _3ref_steps(stage: str = _REF) -> list[tuple[str, list[str], int]]:
    steps = []
    for step in _2b_steps(stage):
        steps.append(step)
        if step[0] == "unit tests + contracts coverage":
            junit = _junit_path("reference", stage)
            steps.append(
                ("reference matcher tests + coverage", ["make", "test-reference", f"PYTEST_ARGS=--junitxml={junit}"], 0)
            )
            properties = [
                "env",
                "CLOSE_REFERENCE_EXAMPLES=10000",
                *RUN,
                "pytest",
                "engine/tests/reference/test_properties.py",
                "-q",
                "-p",
                "no:cacheprovider",
                "--hypothesis-show-statistics",
                f"--junitxml={_junit_path('properties', stage)}",
            ]
            steps.append((_PROPERTIES, properties, 0))
            steps.append((_SCORES, [*RUN, "python", "tools/reference_scores.py"], 0))
    return steps


def _reference_suite(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r["reference matcher tests + coverage"]
    m = re.search(r"Total coverage: ([0-9.]+)%", step.output)
    ok, detail = _tests("reference", "tests.reference", at_least=60)
    return ok and step.ok and bool(m), f"{detail}; coverage {m.group(1) if m else '?'}% (at least 90% enforced)"


def _invariants(r: dict[str, StepResult]) -> tuple[bool, str]:
    m = re.search(r"(\d+) passing, (\d+) failing", r[_PROPERTIES].output)
    ok, detail = _tests("properties", "test_reference_matcher_invariants", at_least=1)
    passing = int(m.group(1)) if m else 0
    return ok and passing >= 10_000 and m is not None and m.group(2) == "0", f"{detail}; {passing} examples passing"


def _scores(r: dict[str, StepResult]) -> dict[str, Any]:
    return _json_line(r[_SCORES])


def _scores_correct(r: dict[str, StepResult]) -> tuple[bool, str]:
    data = _scores(r)
    parts, ok = [], data.get("verdict") == "PASS" and len(data.get("runs", {})) == 4
    for spec, run in sorted(data.get("runs", {}).items()):
        families = run["families"].values()
        false_auto = sum(f["false_auto"] for f in families)
        recall = min(f["recall"] for f in families)
        ok = ok and false_auto == 0 and recall >= 0.99
        parts.append(
            f"{spec}: {run['items']:,} items in {run['seconds']} s, false automatic {false_auto}, min recall {recall}"
        )
    return ok, "; ".join(parts) + f"; peak {data.get('peak_rss_mib')} MiB"


def _scores_outcomes(r: dict[str, StepResult]) -> tuple[bool, str]:
    data = _scores(r)
    tallies: dict[str, list[int]] = {}
    groups = [0, 0]
    for run in data.get("runs", {}).values():
        for family in run["families"].values():
            for name, t in family["breaks"].items():
                tally = tallies.setdefault(name, [0, 0])
                tally[0] += t["reached"]
                tally[1] += t["total"]
            groups[0] += sum(family["reached"].values())
            groups[1] += sum(family["expected"].values())
    ok = data.get("verdict") == "PASS" and bool(tallies) and all(a == b for a, b in tallies.values())
    breaks = ", ".join(f"{name} {a}/{b}" for name, (a, b) in sorted(tallies.items()))
    return ok, f"breaks across the 4 runs: {breaks}; all expected groups reached {groups[0]:,}/{groups[1]:,}"


def _adrs_3ref(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 14)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(
        names
    ), f"{len(present)}/{len(names)} ADRs present (0001-0013, incl. the matcher semantics)"


_3REF_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Correctness: templates 1, 2, 3, 6, 9 and 10 on small seeds 11, 23 and 47 and medium seed 11 give 0 false "
        "automatic matches and clean recall of at least 99% (keyed rules) in every family",
        _scores_correct,
    ),
    ("Breaks: 100% of injected breaks, and every other expected outcome, reached in every run", _scores_outcomes),
    (
        "Reference matcher: conditions, subset search, waterfall and golden tests pass, coverage at least 90%",
        _reference_suite,
    ),
    (
        "Invariants: 10,000 random match sets keep every matcher invariant (one holding per item, groups re-check "
        "against their rules, no group mixes entities, shuffled input decides the same)",
        _invariants,
    ),
    (
        "Determinism and golden digests: shuffled input decides identically, tiny seed 11 matches its pinned "
        "digests, and a carrier correction equal to its quote is suggested",
        lambda _: _tests(
            "reference",
            "test_input_order_does_not_change_any_decision",
            "test_tiny_decisions_match_the_golden_digests",
            "test_a_carrier_correction_equal_to_the_quote",
            at_least=3,
        ),
    ),
    (
        "Templates: 12 valid match sets over the default data sources, each scored by exactly one family, and "
        "frozen in the JSON Schema snapshots",
        lambda r: _combine(_tests("unit", "test_templates", at_least=3), _schemas(r)),
    ),
    ("ADRs written (0001-0013)", _adrs_3ref),
]


def _gate_3ref() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (2b): {name}", check)
        for name, check in GATES["2b"].criteria
        if not name.startswith(("ADRs written", "Policy sheet"))
    ]
    return Gate(
        number=_REF,
        title="Stage 3 reference slice: the reference matcher, the template match sets and their golden tests",
        steps=_3ref_steps(),
        criteria=[*_3REF_CRITERIA, *regression],
    )


GATES[_REF] = _gate_3ref()


# ---------------------------------------------------------------- Stage 4: the governance kernel


def _adrs_4(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 15)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0014, incl. governance)"


_4_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Authorization matrix: 12 roles x 3 scopes x every operation, 0 unexpected allows and 0 unexpected denies "
        "against a hand-written expectation table, and the matrix covers every operation served",
        lambda _: _tests("app", "test_authorization_matrix", "test_the_matrix_covers_every_operation", at_least=2),
    ),
    (
        "Route inventory: every operation declares its access, every POST requires Idempotency-Key, every "
        "authenticated read is reviewed for entity scoping, only health and readiness are public",
        lambda _: _tests("app", "test_route_inventory", at_least=5),
    ),
    (
        "Separation of duties: approving your own configuration change, activating your own rule, an editor "
        "approving, and granting yourself a role are all blocked and audited",
        lambda _: _combine(
            _tests("app", "test_sod_", at_least=6), _tests("app", "test_nobody_can_grant_themselves_a_role")
        ),
    ),
    (
        "Audit chain: contiguous appends, exact round trips, nothing from a rolled-back change, no forks or gaps "
        "under 8 concurrent writers, every tamper detected; the recomputed chain is a strict xfail",
        lambda _: _combine(
            _tests(
                "app",
                "test_appends_are_contiguous_and_verify",
                "test_payloads_round_trip_exactly",
                "test_payloads_that_would_not_round_trip_are_refused",
                "test_a_rolled_back_change_leaves_no_event_and_no_gap",
                "test_concurrent_appends_never_fork_or_gap",
                "test_tampering_as_the_migrator_is_detected",
                "test_the_cli_verifies_and_reports",
                at_least=16,
            ),
            _tests("app", "test_a_recomputed_chain_is_detected", want="xfailed"),
        ),
    ),
    (
        "Audit completeness: every state change writes its audit events in its own transaction (one per change, two "
        "when an activation retires the active version), and a replay writes none",
        lambda _: _tests(
            "app",
            "test_every_post_replays_byte_identically_without_a_second_effect",
            "test_an_edit_writes_one_audit_event",
            at_least=2,
        ),
    ),
    (
        "Multi-entity objects: reading a match set that spans several entities needs a role in any one of them, "
        "and every change needs the role in all of them",
        lambda _: _tests("app", "test_a_multi_entity_match_set_is_read_with_one_entity_and_changed_with_all"),
    ),
    (
        "Idempotency: every POST replays byte-identically with no second effect, concurrent duplicates have one "
        "effect, and a key is bound to its body and its path",
        lambda _: _tests("app", "test_idempotency_all", at_least=3),
    ),
    (
        "ETags: 428 without If-Match, 412 when stale, a new ETag on every change, and a replay after a later "
        "change returns the stored response",
        lambda _: _tests(
            "app",
            "test_if_match_is_required_and_must_be_current",
            "test_a_replay_after_a_later_change_returns_the_stored_response",
            at_least=2,
        ),
    ),
    (
        "Maker-checker end to end: a data source and a match set from draft to active through the API and through "
        "the stack as the dev users, every step audited; the stack's audit chain verifies after the whole suite",
        lambda _: _combine(
            _tests("app", "test_a_match_set_goes_from_draft_to_active_and_is_superseded"),
            _tests(
                "e2e",
                "test_maker_checker_through_the_stack_and_the_chain_verifies",
                "test_the_audit_chain_verifies_after_the_whole_suite",
                at_least=2,
            ),
        ),
    ),
    (
        "Migration 0002: up, down and up clean with the privilege rules (append-only audit, no deleted assignments "
        "or versions); entity grants survive a downgrade and upgrade",
        lambda _: _tests("app", "test_migrations", at_least=2),
    ),
    (
        "Outbox: exactly once under relay crashes (built in 1a)",
        lambda _: _combine(
            _tests("platform", "test_outbox_faults", at_least=4), _tests("e2e", "test_the_outbox_lost_nothing")
        ),
    ),
    ("ADRs written (0001-0014)", _adrs_4),
]


def _gate_4() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (3-ref): {name}", check)
        for name, check in GATES[_REF].criteria
        if not name.startswith("ADRs written")
    ]
    return Gate(
        number="4",
        title="The governance kernel: roles, entity scopes, separation of duties, the audit chain, maker-checker "
        "configuration versions",
        steps=_3ref_steps("4"),
        criteria=[*_4_CRITERIA, *regression],
    )


GATES["4"] = _gate_4()


# ---------------------------------------------------------------- Stage 6, first slice: journaling on sample inputs

_JOURNAL = "6-ref"
_JOURNALING_SCHEMAS = ("event_type", "auto_journal_definition", "account_mapping", "chart_of_accounts", "dimension_set")
_JOURNAL_SCORES = "journaling results (tiny 11 and small 11, sample configuration)"


def _6ref_steps(stage: str = _JOURNAL) -> list[tuple[str, list[str], int]]:
    steps = []
    for step in _3ref_steps(stage):
        steps.append(step)
        if step[0] == _SCORES:
            steps.append((_JOURNAL_SCORES, [*RUN, "python", "tools/journal_scores.py"], 0))
    return steps


def _journal_runs(r: dict[str, StepResult]) -> tuple[bool, dict[str, Any]]:
    data = _json_line(r[_JOURNAL_SCORES])
    return data.get("verdict") == "PASS" and len(data.get("runs", {})) == 2, data.get("runs", {})


def _journal_books(r: dict[str, StepResult]) -> tuple[bool, str]:
    ok, runs = _journal_runs(r)
    parts = []
    for spec, run in sorted(runs.items()):
        counts, o = run["counts"], run["oracle"]
        ok = ok and o["equal"] and not run["failed_types"]
        parts.append(
            f"{spec}: {run['events']:,} events to {run['lines']:,} lines in {run['book_seconds']} s "
            f"({counts.get('posted', 0):,} posted, {counts.get('no_entry', 0):,} no entry, "
            f"{run['suspense_lines']} suspense lines, {run['rounding_lines']} rounding lines); engine equals oracle "
            f"on {o['net_keys']:,} net keys ({o['differing_transaction']} transaction and "
            f"{o['differing_functional']} functional differ)"
        )
        if "matrix" in run:
            m = run["matrix"]
            ok = ok and m["policies"] == 212 and not m["mismatched"]
            parts.append(f"{m['policies']} policies on {spec} in {m['seconds']} s, {len(m['mismatched'])} mismatched")
    return ok, "; ".join(parts)


def _journal_guards(r: dict[str, StepResult]) -> tuple[bool, str]:
    ok, runs = _journal_runs(r)
    guards = [(spec, run["flip_guard"]) for spec, run in runs.items() if "flip_guard" in run]
    parts = []
    for spec, g in guards:
        ok = ok and g["flips"] == 32 and not g["unchanged"] and not g["mismatched"]
        parts.append(
            f"{spec}: {g['flips'] - len(g['unchanged'])}/{g['flips']} flips change the books, and the engine "
            f"equals the oracle under {g['flips'] - len(g['mismatched'])}/{g['flips']} ({g['seconds']} s)"
        )
    return ok and bool(guards), "; ".join(parts) or "no flip guard in the results"


def _journaling_schemas(r: dict[str, StepResult]) -> tuple[bool, str]:
    folder = REPO / "libs" / "contracts" / "src" / "close_contracts" / "schemas"
    missing = [n for n in _JOURNALING_SCHEMAS if not (folder / f"{n}.schema.json").is_file()]
    ok, detail = _schemas(r)
    found = f"; missing: {', '.join(missing)}" if missing else "; 5 journaling models frozen"
    return ok and not missing, detail + found


def _adrs_6ref(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 16)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0015, incl. journaling)"


_6REF_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Engine equals oracle: every sample event on tiny and small, in transaction and functional amounts, and "
        "under all 212 policy combinations on tiny; the oracle never reads the definitions or mappings",
        lambda r: _combine(
            _tests(
                "reference",
                "test_the_engine_books_what_the_oracle_books",
                "test_the_engine_equals_the_oracle_for_every_policy_combination",
                at_least=2,
            ),
            _journal_books(r),
        ),
    ),
    (
        "Guards: each of the 32 single-switch flips changes the books on small and the engine equals the oracle "
        "under each, and the data has every event type in every program",
        lambda r: _combine(
            _tests(
                "reference",
                "test_flipping_any_switch_changes_the_books_and_the_engine_follows",
                "test_the_data_has_every_event_type_in_every_program",
                at_least=2,
            ),
            _journal_guards(r),
        ),
    ),
    (
        "Invariants: every event version balances in transaction and functional currency, every balance sheet "
        "account ties to its source of truth at 4 cutoffs with the injected breaks as named reconciling items, and "
        "every source row is accounted for (read = events + excluded + rejected)",
        lambda _: _tests(
            "reference",
            "test_every_balance_ties_to_its_source_of_truth_at_each_cutoff",
            "test_every_source_row_is_accounted_for",
            at_least=2,
        ),
    ),
    (
        "Data and configuration problems: a negative amount, a missing mapping row, a missing dimension and a broken "
        "identity go to suspense with the intended account; an imbalance with the identities holding fails its "
        "event type; the circuit breaker trips above 0.5%",
        lambda _: _tests(
            "reference",
            "test_a_negative_amount_keeps_its_effect_in_suspense",
            "test_a_missing_mapping_row_records_the_key_it_looked_for",
            "test_a_missing_required_dimension_goes_to_suspense",
            "test_a_broken_identity_is_a_data_problem_balanced_to_suspense",
            "test_an_imbalance_with_the_identities_holding_fails_the_event_type",
            "test_the_circuit_breaker_trips_above_half_a_percent",
            at_least=6,
        ),
    ),
    (
        "FX, periods and corrections: each line records its rate and the event rounds once (a missing rate fails "
        "the run); a closed period posts to the first open one as a prior-period adjustment; a changed event is "
        "reversed and rebooked, a rerun books nothing, a vanished event is voided; the generator's FX rates cover "
        "every date it emits",
        lambda _: _combine(
            _tests(
                "reference",
                "test_fx_conversion_records_its_rate_and_rounds_per_event",
                "test_a_closed_period_posts_to_the_first_open_one_as_a_prior_period_adjustment",
                "test_corrections_reruns_and_voids",
                at_least=3,
            ),
            _tests("unit", "test_fx_rates_cover_every_date_the_generator_emits"),
        ),
    ),
    (
        "Determinism: shuffled input books identically, rollups sum their lines and every line links to one, and "
        "the sample books on tiny seed 11 match their golden digest",
        lambda _: _tests(
            "reference",
            "test_input_order_does_not_change_the_books",
            "test_rollups_sum_their_lines_and_every_line_links_to_one",
            "test_the_sample_books_match_the_golden_digest",
            at_least=3,
        ),
    ),
    (
        "Configuration: every sample validates, definitions typecheck against their event types and references, "
        "and the published sample request bodies match the code; through the API every sample goes from draft to "
        "active, activation waits for active references, one chart, dimension set and policy are active at a time, "
        "and a chart version cannot retire an account in use",
        lambda _: _combine(
            _tests("unit", "test_journal_config", at_least=6),
            _tests("unit", "test_published_samples_match_the_code"),
            _tests("app", "test_journaling_configs_api", at_least=10),
        ),
    ),
    (
        "Active rules stay consistent: nothing an active configuration uses can be retired (journaling kinds, and "
        "data sources an active match set uses), and a new version of an event type, mapping or dimension set "
        "cannot break an active definition",
        lambda _: _tests(
            "app",
            "test_nothing_an_active_configuration_uses_can_be_retired",
            "test_a_new_version_cannot_break_an_active_definition",
            "test_a_data_source_an_active_match_set_uses_cannot_be_retired",
            at_least=3,
        ),
    ),
    (
        "Governance covers the new kinds: the authorization matrix, the route inventory and idempotency include "
        "every journaling operation; migration 0003 lists every kind, and its downgrade and upgrade are clean",
        lambda _: _combine(
            _tests("app", "test_authorization_matrix", "test_the_matrix_covers_every_operation", at_least=2),
            _tests("app", "test_route_inventory", at_least=5),
            _tests("app", "test_idempotency_all", at_least=3),
            _tests(
                "app",
                "test_the_migrations_list_every_role_and_configuration_kind",
                "test_a_downgrade_removes_the_newer_kinds",
                at_least=2,
            ),
        ),
    ),
    (
        "Through the stack: a journaling configuration goes from draft to active as the dev users, and the stack's "
        "audit chain verifies after the whole suite",
        lambda _: _tests(
            "e2e",
            "test_journaling_configuration_goes_live_through_the_stack",
            "test_the_audit_chain_verifies_after_the_whole_suite",
            at_least=2,
        ),
    ),
    ("JSON Schema snapshots: the 5 journaling models frozen, 0 drift", _journaling_schemas),
    ("ADRs written (0001-0015)", _adrs_6ref),
]


def _gate_6ref() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (4): {name}", check)
        for name, check in GATES["4"].criteria
        if not name.startswith("ADRs written")
    ]
    return Gate(
        number=_JOURNAL,
        title="Stage 6 first slice: journaling rules as configuration, the reference journaling engine and its "
        "oracle, on sample inputs",
        steps=_6ref_steps(),
        criteria=[*_6REF_CRITERIA, *regression],
    )


GATES[_JOURNAL] = _gate_6ref()


# ---------------------------------------------------------------- Stage 7a: journals in the control plane


_WORKFLOW_SCHEMAS = ("entity_set", "journal_template", "approval_matrix", "recurring_journal", "journal_draft")


def _workflow_schemas(r: dict[str, StepResult]) -> tuple[bool, str]:
    folder = REPO / "libs" / "contracts" / "src" / "close_contracts" / "schemas"
    missing = [n for n in _WORKFLOW_SCHEMAS if not (folder / f"{n}.schema.json").is_file()]
    ok, detail = _schemas(r)
    found = f"; missing: {', '.join(missing)}" if missing else "; 5 Stage 7 models frozen"
    return ok and not missing, detail + found


def _adrs_7a(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 17)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(
        names
    ), f"{len(present)}/{len(names)} ADRs present (0001-0016, incl. the journal workflow)"


_7A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "States: every journal state against every move (a 409 for each illegal one), edits of drafts only, the "
        "current ETag on every move; batch and period moves the same way",
        lambda _: _tests(
            "app",
            "test_every_move_from_every_state",
            "test_moves_need_the_current_etag",
            "test_the_moves_and_who_may_make_them",
            "test_every_batch_move_from_every_state",
            "test_reject_recall_and_cancel",
            at_least=5,
        ),
    ),
    (
        "Separation of duties: the preparer can't approve or reject, one person approves one level (in a batch too), "
        "a delegate is checked like the person they stand in for, nobody delegates to themselves; every refusal is "
        "audited",
        lambda _: _tests(
            "app",
            "test_separation_of_duties",
            "test_delegation",
            "test_separation_of_duties_covers_every_member",
            at_least=3,
        ),
    ),
    (
        "Routing: amount thresholds, the AS 2401.61 risk score and routing rules give the expected levels; routing is "
        "frozen at submit, so a new matrix version leaves journals in approval unchanged; approvals are bound to the "
        "journal's content",
        lambda _: _combine(
            _tests("app", "test_routing_is_frozen_at_submit", "test_the_risk_score_raises_the_levels", at_least=2),
            _tests(
                "unit",
                "test_routing_takes_the_most_any_input_asks_for",
                "test_each_risk_factor",
                "test_bypass_needs_the_kind_allowed_and_a_cap",
                at_least=3,
            ),
        ),
    ),
    (
        "Periods: no submission or approval into a closed or locked period, closing is refused while journals wait, "
        "and the two-thread race test holds with the row locks and fails without them (positive control)",
        lambda _: _tests(
            "app",
            "test_closed_and_locked_periods_refuse_journals",
            "test_the_period_lock_keeps_a_journal_out_of_a_closing_period",
            "test_without_the_locks_the_race_leaves_a_journal_waiting_in_a_closed_period",
            at_least=3,
        ),
    ),
    (
        "Batches, recurring journals, reversals and reminders: a batch is approved all or none; recurring journals "
        "are created once per period at any as-of time, bypasses flagged and skips reported; reversals and automatic "
        "reversals land in the next period; reminders and escalation fire at the matrix's intervals",
        lambda _: _tests(
            "app",
            "test_a_batch_is_approved_all_or_none",
            "test_recurring_journals_are_created_once_per_period",
            "test_reversals",
            "test_an_accrual_reverses_itself_in_the_next_period",
            "test_reminders_and_escalation",
            "test_a_waiting_batch_is_reminded_too",
            at_least=6,
        ),
    ),
    (
        "Validation, import and attachments: chart, dimension, template and balance checks with stable codes; a CSV "
        "import is all or nothing with row-numbered issues; attachments keep their cap, allow-list and download "
        "headers, and a template can require one",
        lambda _: _combine(
            _tests(
                "app",
                "test_invalid_journals_are_problems_with_issues",
                "test_a_valid_file_creates_every_journal",
                "test_a_bad_file_creates_nothing_and_says_where",
                "test_attachments",
                at_least=4,
            ),
            _tests(
                "unit",
                "test_journal_validation_codes",
                "test_accounts_must_suit_the_entity_and_its_currency",
                "test_column_rules",
                at_least=3,
            ),
        ),
    ),
    (
        "Completeness: numbers are gapless per entity (a refused journal takes none), the population export and its "
        "summary tie to the journal table and neutralise spreadsheet formulas, the exception report lists what was "
        "rejected, recalled, cancelled or bypassed, and the app role can't delete or rewrite any of it",
        lambda _: _tests(
            "app",
            "test_numbers_are_gapless_and_the_population_ties_out",
            "test_the_export_neutralises_spreadsheet_formulas",
            "test_up_down_up_is_clean_and_keeps_the_privilege_rules",
            at_least=3,
        ),
    ),
    (
        "Configuration: entities, templates, the approval matrix and recurring journals go through maker-checker with "
        "their activation, singleton and retirement rules; every published sample goes from draft to active",
        lambda _: _combine(
            _tests("app", "test_workflow_configs_api", at_least=7),
            _tests("app", "test_every_sample_goes_from_draft_to_active"),
            _tests("unit", "test_journal_workflow", at_least=10),
        ),
    ),
    (
        "Governance covers every new operation: the authorization matrix (entity-scoped journal rows), the route "
        "inventory and idempotency with its audit counts; migration 0004 lists every kind and its downgrade is clean",
        lambda _: _combine(
            _tests("app", "test_authorization_matrix", "test_the_matrix_covers_every_operation", at_least=2),
            _tests("app", "test_route_inventory", at_least=5),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests(
                "app",
                "test_the_migrations_list_every_role_and_configuration_kind",
                "test_a_downgrade_removes_the_newer_kinds",
                at_least=3,
            ),
        ),
    ),
    (
        "Through the stack: alice prepares a journal, dave approves level 1 and erin level 2, SoD refusals hold, "
        "another entity's user can't see it, and the stack's audit chain verifies after the whole suite",
        lambda _: _tests(
            "e2e",
            "test_a_journal_goes_through_two_approval_levels_on_the_stack",
            "test_the_audit_chain_verifies_after_the_whole_suite",
            at_least=2,
        ),
    ),
    ("JSON Schema snapshots: 0 drift, with the 5 Stage 7 models frozen", _workflow_schemas),
    ("ADRs written (0001-0016)", _adrs_7a),
]


def _gate_7a() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (6-ref): {name}", check)
        for name, check in GATES[_JOURNAL].criteria
        if not name.startswith("ADRs written")
    ]
    return Gate(
        number="7a",
        title="Stage 7a: journals in the control plane (templates, approvals, periods, batches, recurring journals, "
        "evidence), on sample inputs",
        steps=_6ref_steps("7a"),
        criteria=[*_7A_CRITERIA, *regression],
    )


GATES["7a"] = _gate_7a()


# ---------------------------------------------------------------- Stage 7b: posting to the Databricks ledger


def _ledger_schemas(r: dict[str, StepResult]) -> tuple[bool, str]:
    registry = REPO / "libs" / "contracts" / "src" / "close_contracts" / "schemas" / "table_registry.schema.json"
    text = registry.read_text(encoding="utf-8") if registry.is_file() else ""
    missing = [t for t in ("journal_lines", "journal_postings") if t not in text]
    ok, detail = _schemas(r)
    found = f"; missing from the table registry: {', '.join(missing)}" if missing else "; the 2 ledger tables frozen"
    return ok and not missing, detail + found


def _adrs_7b(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 18)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0017, incl. posting)"


_7B_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "States: posting and the write-back from every journal state, legal and illegal, as a table; the 7a moves "
        "on posting, posted and confirmed journals are refused except reversing what is in the ledger",
        lambda _: _tests("app", "test_every_posting_move_from_every_state"),
    ),
    (
        "Exactly once: a run posts each journal once; a job killed after its ledger commit leaves the journals "
        "approved, and the retry finds the lines, adds none, completes the ERP feed and ends them posted; a stale "
        "writer is fenced before it writes; batches post whole, even when a run fills up",
        lambda _: _combine(
            _tests(
                "app",
                "test_a_run_posts_the_approved_journals_and_the_ledger_ties_out",
                "test_a_failed_run_returns_its_journals_and_a_retry_finds_what_a_lost_result_hid",
                "test_batches_post_whole",
                at_least=3,
            ),
            _tests(
                "spark",
                "test_each_line_is_written_once_however_often_it_is_posted",
                "test_a_crash_between_the_two_commits_is_finished_by_the_rerun",
                "test_a_stale_writer_is_fenced_before_it_writes",
                at_least=3,
            ),
            _tests("e2e", "test_a_job_killed_after_its_ledger_commit_posts_once_on_the_retry"),
        ),
    ),
    (
        "Separation of duties and periods: the requester's own journals (and batches holding one) are skipped; a "
        "period won't close while journals are approved but unposted, or posting; a close racing a posting start "
        "is refused whichever commits first, with the locks (the close waits) and without them (the state check)",
        lambda _: _tests(
            "app",
            "test_the_requester_never_posts_their_own_journals",
            "test_periods_wait_for_posting_and_posted_journals_reverse",
            "test_closed_and_locked_periods_refuse_journals",
            "test_a_close_racing_a_posting_start_is_refused_either_way",
            at_least=5,
        ),
    ),
    (
        "Posted journals keep the 7a rules: an automatic reversal is still created when the next period opens, and "
        "a posted journal still counts as using its accounts in the risk score",
        lambda _: _tests(
            "app",
            "test_a_posted_accrual_still_reverses_when_the_next_period_opens",
            "test_a_posted_journal_still_counts_as_using_its_accounts",
            at_least=2,
        ),
    ),
    (
        "The ERP round trip: the stub ERP reads the feed, books balanced journals and writes document numbers back; "
        "the journals become erp_confirmed; the same number again is a no-op, a different one a 409, a journal "
        "outside the client's entities a 404",
        lambda _: _combine(
            _tests("app", "test_the_erp_write_back"),
            _tests("unit", "test_the_stub_books_balanced_journals_and_writes_their_numbers_back"),
            _tests("e2e", "test_a_journal_goes_from_draft_through_the_ledger_to_the_erp_on_the_stack"),
        ),
    ),
    (
        "Trial balance and drill-down agree with the posted journals and never cross entities; the ledger tables "
        "hold the columns and unique keys the read path serves",
        lambda _: _combine(
            _tests(
                "app",
                "test_a_run_posts_the_approved_journals_and_the_ledger_ties_out",
                "test_the_ledger_reads_never_cross_entities",
                at_least=2,
            ),
            _tests("spark", "test_each_line_is_written_once_however_often_it_is_posted"),
            _tests("unit", "test_registry_holds_only_the_allowlisted_tables"),
        ),
    ),
    (
        "Completeness: the Postgres-to-Delta tie-out holds after every posting (including on the stack after the "
        "killed job), and a difference is reported, never smoothed over",
        lambda _: _combine(
            _tests(
                "app",
                "test_a_run_posts_the_approved_journals_and_the_ledger_ties_out",
                "test_a_difference_between_postgres_and_the_ledger_is_reported",
                at_least=2,
            ),
            _tests("e2e", "test_14_posting", at_least=2),
        ),
    ),
    (
        "Least privilege: the ledger reader can select only the posting queue (in Postgres and from inside the "
        "jobs container); its password reaches only the jobs service and the deploy step that creates the role",
        lambda _: _combine(
            _tests("app", "test_the_ledger_reader_role_sees_only_the_posting_queue"),
            _tests(
                "e2e",
                "test_the_ledger_reader_can_read_only_",  # its views: the posting queue, and from 8a the snapshots
                "test_each_database_password_reaches_only_its_role_and_postgres",
                at_least=2,
            ),
        ),
    ),
    (
        "XLSX: a workbook imports exactly like its CSV and is recorded under its own hash; zip bombs, files that "
        "aren't workbooks, formulas without calculated values and Excel's float noise are refused; one workbook is "
        "parsed at a time, outside any transaction",
        lambda _: _tests(
            "app",
            "test_a_workbook_imports_like_its_csv",
            "test_what_a_workbook_cannot_do",
            "test_one_workbook_is_read_at_a_time",
            at_least=3,
        ),
    ),
    (
        "Governance covers every new operation: the authorization matrix (posting and ledger rows), the route "
        "inventory and idempotency with its audit counts; migration 0005 runs up, down and up with its privileges",
        lambda _: _combine(
            _tests("app", "test_authorization_matrix", "test_the_matrix_covers_every_operation", at_least=2),
            _tests("app", "test_route_inventory", at_least=5),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "Through the stack: alice prepares, dave and erin approve, dave posts, the job writes the ledger, the trial "
        "balance shows the journal and the stub ERP confirms it; the audit chain verifies after the whole suite",
        lambda _: _tests(
            "e2e",
            "test_a_journal_goes_from_draft_through_the_ledger_to_the_erp_on_the_stack",
            "test_the_audit_chain_verifies_after_the_whole_suite",
            at_least=2,
        ),
    ),
    (
        "Migration and contracts: DDL V007 applies through ddl_apply (and a rerun applies nothing), every "
        "registered table matches its contract, and the posting job uses the run's clock, never the wall clock",
        lambda _: _combine(
            _tests(
                "spark",
                "test_every_registered_table_matches_its_contract",
                "test_ddl_apply_is_fast_and_a_rerun_applies_nothing",
                "test_migration_versions_are_contiguous_and_checksummed",
                at_least=3,
            ),
            _tests("unit", "test_cli_fails_on_violations_and_passes_on_engine_src"),
        ),
    ),
    ("JSON Schema snapshots: 0 drift, with the ledger tables in the table registry", _ledger_schemas),
    ("ADRs written (0001-0017)", _adrs_7b),
]


def _gate_7b() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (7a): {name}", check)
        for name, check in GATES["7a"].criteria
        if not name.startswith("ADRs written")
    ]
    return Gate(
        number="7b",
        title="Stage 7b: posting to the Databricks ledger, the ERP write-back, trial balance and XLSX import, on "
        "sample inputs",
        steps=_6ref_steps("7b"),
        criteria=[*_7B_CRITERIA, *regression],
    )


GATES["7b"] = _gate_7b()


# ---------------------------------------------------------------- Stage 7c: multi-currency manual journals


def _fx_schemas(r: dict[str, StepResult]) -> tuple[bool, str]:
    folder = REPO / "libs" / "contracts" / "src" / "close_contracts" / "schemas"
    expected = {
        "journal_draft.schema.json": '"currency"',
        "journal_template.schema.json": '"currencies"',
        "recurring_journal.schema.json": '"currency"',
        "table_registry.schema.json": '"fx_rate"',
    }
    missing = [name for name, needle in expected.items() if needle not in (folder / name).read_text(encoding="utf-8")]
    ok, detail = _schemas(r)
    found = f"; not yet in: {', '.join(missing)}" if missing else "; the 4 changed snapshots carry the currency fields"
    return ok and not missing, detail + found


def _parity_19(r: dict[str, StepResult]) -> tuple[bool, str]:
    runs = re.findall(r"(\d+) passed", r["S2 parity x3 on SeaweedFS"].output)
    ok = len(runs) == 3 and set(runs) == {"19"}
    return ok, f"parity runs {runs}: ADD COLUMNS on an append-only table is feature 19 (ADR-0002)"


def _adrs_7c(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 19)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0018, incl. multi-currency)"


_7C_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "D9 conversion: over 10,000 generated journals in currencies with 0, 2 and 3 decimals, every line equals "
        "convert_minor and the functional debits equal the credits with one rounding line of at most half a minor "
        "unit per line; a submitted EUR journal freezes its rate, its lines and the rounding line",
        lambda _: _combine(
            _tests(
                "unit",
                "test_every_conversion_balances_within_half_a_minor_unit_per_line",
                "test_a_conversion_rounds_each_line_and_balances_on_one_rounding_line",
                at_least=2,
            ),
            _tests("app", "test_a_foreign_currency_journal_is_converted_at_submit_and_bound_into_its_approvals"),
        ),
    ),
    (
        "Frozen and bound: a rate published later never changes a submitted journal, a recall and resubmit "
        "converts again, every approval records the conversion hash, a changed conversion row is caught when "
        "approving, and a missing rate refuses the submit",
        lambda _: _tests(
            "app",
            "test_a_rate_published_later_never_changes_a_submitted_journal",
            "test_a_changed_conversion_is_caught_when_approving",
            "test_a_missing_rate_refuses_the_submit",
            at_least=3,
        ),
    ),
    (
        "Functional terms: routing and bypass caps use the functional total; a reversal that is still the plain "
        "flip of its original reuses the original's rate and nets to zero on every account, an edited one converts "
        "afresh, and an automatic reversal bypasses at the original's rate",
        lambda _: _combine(
            _tests(
                "app",
                "test_routing_uses_the_functional_total",
                "test_reversals_reuse_the_original_rate_and_net_to_zero",
                "test_an_automatic_reversal_bypasses_at_the_original_rate",
                at_least=3,
            ),
            _tests(
                "unit",
                "test_routing_uses_the_functional_total_it_is_given",
                "test_only_an_unedited_reversal_reuses_the_original_rate",
                at_least=2,
            ),
        ),
    ),
    (
        "Narrow rates: typed keys, the latest version read at one pinned Delta version, nothing for a missing key "
        "or table; ref.fx_rates is not queryable through specs; every authorization, ETag and state check comes "
        "before the lookup, which holds no lock (another transaction can lock the journal while it waits), and a "
        "duplicate submit that lost the race to the first still replays",
        lambda _: _combine(
            _tests("unit", "test_a_key_is_typed", "test_rates_are_exact_text_and_the_latest_version_wins", at_least=2),
            _tests("unit", "test_registry_holds_only_the_allowlisted_tables"),
            _tests(
                "platform",
                "test_the_latest_version_at_one_pinned_table_version",
                "test_no_table_means_no_rates",
                at_least=2,
            ),
            _tests(
                "app",
                "test_every_check_comes_before_the_rate_lookup",
                "test_the_lookup_holds_no_lock",
                "test_a_duplicate_submit_that_lost_the_race_replays",
                at_least=3,
            ),
        ),
    ),
    (
        "Batches and recurring journals: every member is converted at the batch's submit and one missing rate "
        "refuses the batch; an auto-approved recurring journal is skipped (and its preparer told) until its rate "
        "is published, then converted as it bypasses approval",
        lambda _: _tests(
            "app",
            "test_a_batch_converts_every_member_and_one_missing_rate_refuses_it",
            "test_an_auto_approved_recurring_journal_converts_when_its_rate_is_published",
            at_least=2,
        ),
    ),
    (
        "Posting: ledger lines carry both amounts, the rate with its date, type and version, and the rounding line "
        "(line_kind fx_rounding); debits and credits are functional, the trial balance balances and the tie-out "
        "holds; the ERP feed carries the conversion",
        lambda _: _combine(
            _tests("app", "test_posting_writes_functional_amounts_the_rate_and_the_rounding_line"),
            _tests("spark", "test_a_foreign_currency_journal_posts_functional_amounts_its_rate_and_a_rounding_line"),
            _tests("unit", "test_a_foreign_currency_journal_balances_in_both_currencies"),
        ),
    ),
    (
        "Import, evidence and the rate route: a currency column reads each currency's decimals (none for JPY, "
        "three for KWD) and refuses extra ones; the population shows the currency, rate and rounding; "
        "GET /fx-rates answers journal readers and refuses bad requests",
        lambda _: _tests(
            "app",
            "test_an_import_reads_each_currency_with_its_own_decimals",
            "test_the_population_shows_the_conversion",
            "test_the_rate_route",
            at_least=3,
        ),
    ),
    (
        "Compatibility: a functional-currency draft hashes exactly as before Stage 7c, the upgrade backfills every "
        "live journal and a journal pending across it still approves, and the downgrade refuses while conversions "
        "exist",
        lambda _: _combine(
            _tests("unit", "test_a_functional_currency_draft_hashes_as_before_stage_7c"),
            _tests(
                "app",
                "test_the_upgrade_backfills_live_journals_and_they_still_approve",
                "test_the_downgrade_refuses_while_conversions_exist",
                at_least=2,
            ),
        ),
    ),
    (
        "Ledger schema: DDL V008 evolves ledger.journal_lines with ADD COLUMNS (parity feature 19, 3 of 3 runs on "
        "the S3-compatible store), every registered table matches its contract, and the evolved table still serves "
        "the read path",
        lambda r: _combine(
            _parity_19(r),
            _tests(
                "spark",
                "test_every_registered_table_matches_its_contract",
                "test_migration_versions_are_contiguous_and_checksummed",
                at_least=2,
            ),
        ),
    ),
    (
        "Governance covers every new operation: the authorization matrix (the rate route), the route inventory and "
        "idempotency; migration 0006 runs up, down and up with the conversion table insert-only",
        lambda _: _combine(
            _tests("app", "test_authorization_matrix", "test_the_matrix_covers_every_operation", at_least=2),
            _tests("app", "test_route_inventory", at_least=5),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "Through the stack: the generator's rates are in the local lake; alice prepares a EUR journal in US01 at "
        "the rate the route shows, dave and erin approve, dave posts; its ledger lines are USD under D9, the trial "
        "balance balances, the tie-out holds and the stub ERP confirms it; the audit chain verifies",
        lambda _: _tests(
            "e2e",
            "test_a_euro_journal_is_converted_posted_and_confirmed_on_the_stack",
            "test_the_audit_chain_verifies_after_the_whole_suite",
            at_least=2,
        ),
    ),
    (
        "JSON Schema snapshots: 0 drift, with the journal currency, template currencies and ledger rate columns",
        _fx_schemas,
    ),
    ("ADRs written (0001-0018)", _adrs_7c),
]


def _gate_7c() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (7b): {name}", check)
        for name, check in GATES["7b"].criteria
        if not name.startswith("ADRs written")
    ]
    return Gate(
        number="7c",
        title="Stage 7c: multi-currency manual journals (D9 at submit, the narrow rate lookup), on sample inputs",
        steps=_6ref_steps("7c"),
        criteria=[*_7C_CRITERIA, *regression],
    )


GATES["7c"] = _gate_7c()


# ---------------------------------------------------------------- Stage 8a: the general ledger


def _rollup_schemas(r: dict[str, StepResult]) -> tuple[bool, str]:
    registry = REPO / "libs" / "contracts" / "src" / "close_contracts" / "schemas" / "table_registry.schema.json"
    text = registry.read_text(encoding="utf-8")
    missing = [c for c in ("functional_debit_minor", "functional_credit_minor") if c not in text]
    ok, detail = _schemas(r)
    found = f"; not yet in the table registry: {', '.join(missing)}" if missing else "; the rollups' functional amounts"
    return ok and not missing, detail + found


def _adrs_8a(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 20)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0019, incl. the ledger)"


_8A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The stand-in equals the engine through Delta: the generator's tiny rows (seed 11) journaled for US01 equal "
        "the reference engine run in memory, line for line and rollup for rollup (decimals, dates, maps and nulls "
        "after the round trip), and the rollups sum to their lines",
        lambda _: _tests("spark", "test_the_stand_in_writes_what_the_engine_books_in_memory"),
    ),
    (
        "Reruns: a rerun writes nothing; more landing data and a changed configuration are refused, by the pins "
        "and, for a ledger no run has pinned, by comparing what is already written; a run waits for the previous "
        "one to be settled, so it always sees the pin",
        lambda _: _combine(
            _tests(
                "spark",
                "test_a_rerun_writes_nothing_and_anything_changed_is_refused",
                "test_rows_an_unpinned_run_would_not_write_as_they_are_are_refused",
                at_least=2,
            ),
            _tests(
                "app",
                "test_a_run_snapshots_what_it_depends_on_and_its_first_success_pins_the_ledger",
                "test_a_changed_configuration_is_refused_and_refusals_and_failures_are_recorded",
                "test_a_run_waits_for_the_previous_one_to_be_settled_not_only_for_the_lease",
                at_least=3,
            ),
        ),
    ),
    (
        "Snapshots and periods: a run uses the configuration, entity set and period statuses frozen by hash when it "
        "started, and a changed snapshot is refused; snapshots are insert-only; the reader role sees only snapshots "
        "of runs in progress; an event dated in a closed period lands in the first open one; a period can't close "
        "while a run is in progress",
        lambda _: _combine(
            _tests(
                "app",
                "test_a_run_snapshots_what_it_depends_on_and_its_first_success_pins_the_ledger",
                "test_the_reader_role_sees_only_snapshots_of_runs_in_progress",
                "test_a_period_cannot_close_while_a_run_is_in_progress",
                "test_up_down_up_is_clean_and_keeps_the_privilege_rules",
                at_least=4,
            ),
            _tests(
                "spark",
                "test_an_event_in_a_closed_period_lands_in_the_first_open_one",
                "test_a_rerun_writes_nothing_and_anything_changed_is_refused",
                at_least=2,
            ),
        ),
    ),
    (
        "Balances: over both sources (the engine's rollups and the posted manual journals), opening plus activity "
        "equals closing for every account and period, each period opens where the last closed (a break is "
        "reported), debits equal credits, and a rollup without functional amounts fails loudly",
        lambda _: _tests(
            "app",
            "test_balances_roll_forward_and_trial_balance_read_both_sources",
            "test_the_roll_forward_reports_a_break_and_a_rollup_without_functional_amounts_fails",
            at_least=2,
        ),
    ),
    (
        "The ERP tie-out: a matching extract ties; an ERP-only entry is reported against its account; an account "
        "only one side has, a sign error and an extract for the wrong period are each caught; a bad extract creates "
        "nothing, names its row and is kept; balances are read exactly in each currency's decimals",
        lambda _: _combine(
            _tests(
                "app",
                "test_an_erp_extract_ties_and_every_difference_is_reported",
                "test_a_bad_extract_is_refused_with_its_rows_and_kept",
                "test_the_extract_parser_reads_each_currency_exactly_and_refuses_what_it_cannot_read",
                at_least=3,
            ),
            _tests("unit", "test_the_stub_trial_balance_is_the_gl_plus_erp_only_entries"),
        ),
    ),
    (
        "Exactly once: a run that dies between its line and rollup commits is completed by the retry, each line "
        "written once; a fence check precedes every commit, so a writer fenced after its line commit writes no "
        "rollups (and a posting run no feed); the ledger lease keeps journaling and posting apart",
        lambda _: _combine(
            _tests(
                "spark",
                "test_a_run_that_dies_between_lines_and_rollups_is_completed_by_the_retry",
                "test_a_crash_between_the_two_commits_is_finished_by_the_rerun",
                "test_a_stale_writer_is_fenced_before_it_writes",
                "test_a_writer_fenced_between_its_commits_writes_no_rollups",
                "test_a_writer_fenced_between_its_commits_writes_no_feed",
                at_least=5,
            ),
            _tests("app", "test_the_ledger_lease_keeps_journaling_and_posting_apart"),
        ),
    ),
    (
        "Governance: the authorization matrix, route inventory and idempotency cover every new operation; the "
        "reader role is checked in Postgres and from inside the jobs container; migration 0007 runs up, down and "
        "up; the audit chain verifies",
        lambda _: _combine(
            _tests("app", "test_authorization_matrix", "test_the_matrix_covers_every_operation", at_least=2),
            _tests("app", "test_route_inventory", at_least=5),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests(
                "app",
                "test_up_down_up_is_clean_and_keeps_the_privilege_rules",
                "test_the_reader_role_sees_only_snapshots_of_runs_in_progress",
                at_least=2,
            ),
            _tests(
                "e2e",
                "test_the_ledger_reader_can_read_only_its_views",
                "test_the_audit_chain_verifies_after_the_whole_suite",
                at_least=2,
            ),
        ),
    ),
    (
        "Through the stack: the generator's tiny data is journaled for US01 and a rerun writes nothing; the "
        "balances balance and the roll-forward ties; the stub ERP's extract is uploaded and the tie-out reports "
        "exactly its ERP-only entry; the audit chain verifies",
        lambda _: _tests("e2e", "test_the_general_ledger_is_journaled_balanced_and_tied_to_the_erp_on_the_stack"),
    ),
    (
        "Contracts: the JSON Schema snapshots show 0 drift after the deliberate regeneration, with the rollups' "
        "functional amounts",
        _rollup_schemas,
    ),
    ("ADRs written (0001-0019)", _adrs_8a),
]


def _gate_8a() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (7c): {name}", check)
        for name, check in GATES["7c"].criteria
        if not name.startswith("ADRs written")
    ]
    return Gate(
        number="8a",
        title="Stage 8a: the general ledger (the journaling stand-in, balances, the ERP tie-out), on sample inputs",
        steps=_6ref_steps("8a"),
        criteria=[*_8A_CRITERIA, *regression],
    )


GATES["8a"] = _gate_8a()


# ---------------------------------------------------------------- Stage 8b: the close


def _close_schemas(r: dict[str, StepResult]) -> tuple[bool, str]:
    folder = REPO / "libs" / "contracts" / "src" / "close_contracts" / "schemas"
    missing = [n for n in ("close_checklist", "flux_rules") if not (folder / f"{n}.schema.json").is_file()]
    ok, detail = _schemas(r)
    found = f"; missing: {', '.join(missing)}" if missing else "; the close checklist and flux rules frozen"
    return ok and not missing, detail + found


def _adrs_8b(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 21)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0020, incl. the close)"


_8B_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The soft close: a soft-closed period takes manual entries (journals created, edited, approved, imported "
        "and posted) and refuses automated ones (recurring journals, automatic reversals, the journaling engine, "
        "which books its events in the first open period); a soft close waits for a journaling run",
        lambda _: _combine(
            _tests(
                "app",
                "test_a_soft_closed_period_takes_manual_entries",
                "test_a_soft_closed_period_refuses_automated_entries",
                "test_a_soft_close_waits_for_a_journaling_run",
                at_least=3,
            ),
            _tests("spark", "test_an_event_in_a_closed_period_lands_in_the_first_open_one"),
        ),
    ),
    (
        "The checklist's configuration: duplicate ids, unknown dependencies, cycles, a reviewer who is the "
        "preparer, a manual task without a reviewer, and a dependency on a narrower task are refused; on "
        "activation a preparer or reviewer without the role, and an entity outside the set, are refused",
        lambda _: _combine(
            _tests(
                "unit",
                "test_a_task_is_manual_or_automatic_with_distinct_people",
                "test_a_checklist_has_unique_tasks_known_dependencies_and_no_cycle",
                at_least=15,
            ),
            _tests("app", "test_a_checklist_needs_people_with_the_roles_and_entities_in_the_set"),
        ),
    ),
    (
        "Due dates: test vectors pin BD+n and BD-n, a month ending on a weekend and one ending on a holiday; "
        "generation reads the entity's calendar through the narrow lookup (one pinned version, nothing without a "
        "calendar code or the tables), freezes the tasks, and is refused when the calendar can't give the dates",
        lambda _: _combine(
            _tests(
                "unit",
                "test_due_dates_count_business_days_from_the_period_end",
                "test_a_month_that_ends_on_a_holiday",
                "test_a_calendar_that_stops_short_gives_no_date",
                at_least=12,
            ),
            _tests(
                "platform",
                "test_an_entity_gets_its_calendar_days_at_one_pinned_version",
                "test_no_tables_means_no_calendar",
                at_least=2,
            ),
            _tests(
                "app",
                "test_a_checklist_is_generated_with_business_day_due_dates_and_frozen",
                "test_generating_is_refused_without_a_calendar_or_a_checklist",
                at_least=2,
            ),
        ),
    ),
    (
        "Tasks: dependencies are enforced, only the assignee acts, a reviewer never reviews their own "
        "preparation, a send-back, a reopen and a reassignment are kept and audited, and an automatic task records "
        "its check and evidence",
        lambda _: _tests(
            "app",
            "test_tasks_follow_their_dependencies_assignees_and_reviewers",
            "test_an_automatic_task_records_its_check_and_evidence",
            at_least=2,
        ),
    ),
    (
        "Reminders: once a day from the due date, to the preparer or the reviewer the task waits on, and to the "
        "controller after the checklist's days overdue",
        lambda _: _tests("app", "test_reminders_go_once_a_day_to_whoever_a_task_waits_on"),
    ),
    (
        "Flux: thresholds per type, override, currency and operator, closing balances or activity by type, and a "
        "change from zero over any percent; an explanation is bound to the server's amounts and goes stale; the "
        "review needs every line explained, by others, and its hash detects a later change",
        lambda _: _combine(
            _tests(
                "unit",
                "test_a_threshold_joins_its_amount_and_percent",
                "test_flux_rules_cover_every_account_type",
                "test_a_flux_line_measures_by_account_type",
                "test_the_flux_hash_binds_lines_and_explanations",
                at_least=4,
            ),
            _tests(
                "app",
                "test_each_account_is_compared_with_the_prior_period",
                "test_an_explanation_is_bound_to_the_servers_amounts_and_goes_stale",
                "test_a_review_needs_every_line_explained_by_others_and_binds_to_them",
                at_least=3,
            ),
        ),
    ),
    (
        "The hard close: a period with a checklist is soft-closed first and closes only when every task is done, "
        "never on a GL check made before the ledger's last change; a period without one closes as before",
        lambda _: _tests(
            "app",
            "test_a_period_with_a_checklist_closes_once_every_task_is_done",
            "test_a_gl_check_made_before_the_ledger_changed_is_made_again",
            at_least=2,
        ),
    ),
    (
        "Governance: the authorization matrix, route inventory and idempotency cover every new operation; "
        "migration 0008 runs up, down and up, and its downgrade refuses while a period is soft-closed; the audit "
        "chain verifies",
        lambda _: _combine(
            _tests("app", "test_authorization_matrix", "test_the_matrix_covers_every_operation", at_least=2),
            _tests("app", "test_route_inventory", at_least=5),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests(
                "app",
                "test_up_down_up_is_clean_and_keeps_the_privilege_rules",
                "test_the_downgrade_refuses_while_a_period_is_soft_closed",
                at_least=2,
            ),
            _tests("e2e", "test_the_audit_chain_verifies_after_the_whole_suite"),
        ),
    ),
    (
        "Through the stack: dave generates US01's July checklist from the sample (due dates from US_FED in the "
        "lake) and soft-closes July; alice explains the flux and erin reviews it; the manual tasks are prepared "
        "and reviewed and the automatic checks pass; dave closes July",
        lambda _: _tests("e2e", "test_a_period_is_soft_closed_reviewed_and_closed_on_the_stack"),
    ),
    (
        "Contracts: the JSON Schema snapshots show 0 drift after the deliberate regeneration, with the close "
        "checklist and the flux rules",
        _close_schemas,
    ),
    ("ADRs written (0001-0020)", _adrs_8b),
]


def _gate_8b() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (8a): {name}", check)
        for name, check in GATES["8a"].criteria
        if not name.startswith("ADRs written")
    ]
    return Gate(
        number="8b",
        title="Stage 8b: the close (the soft close, the close checklist, flux analysis), on sample inputs",
        steps=_6ref_steps("8b"),
        criteria=[*_8B_CRITERIA, *regression],
    )


GATES["8b"] = _gate_8b()

# ---------------------------------------------------------------- Stage 10a: the app and Lakebase on a workspace
_DEV_WORKSPACE = "dev workspace: migration job checks, app running behind its health check"


def _dev_workspace(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r[_DEV_WORKSPACE]
    lines = [ln for ln in step.output.splitlines() if ln.startswith("CLOSE_DEV_VERIFY ")]
    if not lines:
        return False, "no CLOSE_DEV_VERIFY line (is DATABRICKS_HOST set, and the app deployed?)"
    data = json.loads(lines[-1].split(" ", 1)[1])
    checks = data.get("checks", {})
    passed = sum(1 for ok in checks.values() if ok)
    failed = sorted(name for name, ok in checks.items() if not ok)
    detail = (
        f"migration job checks {passed}/{len(checks)} passed{f' (failed: {failed})' if failed else ''}; "
        f"app {data.get('app')}, active deployment {data.get('deployment')}, "
        f"database resources {data.get('database_resources')}"
    )
    return step.ok and bool(data.get("ok")), detail


def _adrs_10a(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 22)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(
        names
    ), f"{len(present)}/{len(names)} ADRs present (0001-0021, incl. the app on Lakebase)"


_10A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Lakebase credentials: the minter asks for the named endpoint with the process's identity and returns an "
        "aware expiry; inside a Databricks App the password is always a Lakebase token, never a static one",
        lambda _: _combine(
            _tests("platform", "test_the_lakebase_minter_asks_for_the_named_endpoint_and_returns_an_aware_expiry"),
            _tests("app", "test_inside_a_databricks_app_the_password_is_a_lakebase_token_never_a_static_one"),
        ),
    ),
    (
        "No jobs until 10b: the job ids are optional, a deployment without jobs is ready without asking the Jobs "
        "API, and a route that would start a job answers 503",
        lambda _: _tests(
            "app",
            "test_the_jobs_are_optional_until_stage_10b",
            "test_a_deployment_without_jobs_is_ready_and_answers_503_for_runs",
            at_least=2,
        ),
    ),
    (
        "The role design on Lakebase: the group roles and a close schema owned by close_migrator, migrations under "
        "SET ROLE, an app role that writes data and the audit log but can't create objects or update or delete "
        "audit events; the setup is idempotent and refuses role names it can't quote",
        lambda _: _tests(
            "app",
            "test_the_setup_gives_lakebase_the_local_role_design",
            "test_the_statements_quote_identities_and_refuse_anything_else",
            at_least=2,
        ),
    ),
    (
        "The first platform admin: the named email only, once, audited, never while an admin exists, and one "
        "grant when first requests race",
        lambda _: _tests(
            "app",
            "test_the_named_email_becomes_the_first_admin_once_and_it_is_audited",
            "test_nobody_else_and_never_while_an_admin_exists",
            "test_two_racing_first_requests_grant_once",
            at_least=3,
        ),
    ),
    (
        "The Databricks artifact: Python 3.12 through the Apps runtime's uv (no requirements.txt), every dependency "
        "pinned at its locked version, our wheels as path sources, and an app.yaml rendered with the endpoint and "
        "the /readyz health check",
        lambda _: _tests(
            "unit",
            "test_the_databricks_pyproject_pins_everything_and_sources_our_wheels",
            "test_the_app_yaml_renders_every_value_quoted",
            "test_the_migration_job_gets_its_endpoint_role_and_migrations",
            "test_the_setup_result_is_one_line_or_nothing",
            at_least=4,
        ),
    ),
    (
        "On the dev workspace: the migration job (serverless, as the deploying identity) passes its privilege, "
        "schema and audit-chain checks, and the app runs with the Lakebase database attached, its deployment live "
        "behind /readyz",
        _dev_workspace,
    ),
    ("ADRs written (0001-0021)", _adrs_10a),
]


def _gate_10a() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (8b): {name}", check)
        for name, check in GATES["8b"].criteria
        if not name.startswith("ADRs written")
    ]
    steps = [*_6ref_steps("10a"), (_DEV_WORKSPACE, [*RUN, "python", "tools/databricks_dev.py", "verify"], 0)]
    return Gate(
        number="10a",
        title="Stage 10a: the app and its database on a Databricks workspace (Lakebase, the migration job, the App)",
        steps=steps,
        criteria=[*_10A_CRITERIA, *regression],
    )


GATES["10a"] = _gate_10a()


# ---------------------------------------------------------------- Stage 9a: the enterprise UI's shell and journals
_UI_CHECKS = "UI static checks (OpenAPI and types drift, tsc, ESLint)"
_UI_TESTS = "UI unit and component tests (Vitest)"
_UI_BUILD = "UI build and size budget"
_UI_AUDIT = "npm audit of the UI's packages"
_UI_APP = "the app artifact holds the built UI (dist/app)"
_UI_DATABRICKS = "the Databricks artifact holds the built UI (dist/app-databricks)"
_UI_BROWSERS = "browser suite (Playwright and axe: Chromium, Firefox, WebKit)"
_UI_RESULTS = REPO / "frontend" / "test-results" / "results.json"
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _9a_steps(stage: str = "9a") -> list[tuple[str, list[str], int]]:
    """Every 10a step, the UI's checks, tests, build, audit and artifacts after the workflow lint, and the browser
    suite on the stack after the end-to-end suite (inside the stack's phase, so a resume brings the stack up).
    Stage 9b runs the same steps, with its JUnit reports under its own name."""
    steps: list[tuple[str, list[str], int]] = []
    for step in [*_6ref_steps(stage), (_DEV_WORKSPACE, [*RUN, "python", "tools/databricks_dev.py", "verify"], 0)]:
        steps.append(step)
        if step[0] == "workflow lint (actionlint, zizmor)":
            steps += [
                (_UI_CHECKS, ["make", "ui-check"], 0),
                (_UI_TESTS, ["make", "ui-test"], 0),
                (_UI_BUILD, ["make", "ui"], 0),
                (_UI_AUDIT, ["make", "ui-audit"], 0),
                (_UI_APP, ["make", "app-dist"], 0),
                (_UI_DATABRICKS, [*RUN, "python", "tools/build_dist.py", "app-databricks"], 0),
            ]
        if step[0] == "end-to-end suite":
            steps.append((_UI_BROWSERS, ["make", "ui-e2e"], 0))
    return steps


def _vitest(r: dict[str, StepResult], at_least: int = 25) -> tuple[bool, str]:
    step = r[_UI_TESTS]
    found = re.search(r"Tests\s+(\d+) passed \((\d+)\)", _ANSI.sub("", step.output))
    if found is None:
        return False, "no Vitest summary"
    passed, total = int(found[1]), int(found[2])
    return step.ok and passed == total and passed >= at_least, f"{passed}/{total} passed"


def _vitest_file(r: dict[str, StepResult], path: str) -> tuple[bool, str]:
    """Vitest ran the test file at ``path`` (its reporter lists each file it ran)."""
    ran = path in _ANSI.sub("", r[_UI_TESTS].output)
    return ran, f"{path} {'ran' if ran else 'did not run'}"


def _budget(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r[_UI_BUILD]
    line = next((ln for ln in step.output.splitlines() if ln.startswith("UI_BUDGET ")), None)
    if line is None:
        return False, "no UI_BUDGET line"
    data = json.loads(line.split(" ", 1)[1])
    detail = (
        f"the shell's JavaScript {data['shell_js_gzip'] / 1024:.1f} KiB gzipped (limit {data['limit'] / 1024:.0f}); "
        f"CSS {data['css_gzip'] / 1024:.1f} KiB; {len(data['pages_gzip'])} pages loaded on demand, the largest "
        f"{max(data['pages_gzip'].values(), default=0) / 1024:.1f} KiB"
    )
    return step.ok and bool(data["ok"]), detail


def _npm_audit(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r[_UI_AUDIT]
    line = next((ln.strip() for ln in step.output.splitlines() if "vulnerabilit" in ln), "no npm audit summary")
    return step.ok, line


def _artifacts(r: dict[str, StepResult]) -> tuple[bool, str]:
    app, databricks = r[_UI_APP], r[_UI_DATABRICKS]
    return app.ok and databricks.ok, (
        f"dist/app {'holds' if app.ok else 'does not hold'} it; dist/app-databricks "
        f"{'holds' if databricks.ok else 'does not hold'} it (build_dist checks the wheel byte for byte)"
    )


def _browsers(r: dict[str, StepResult], want: dict[str, int] | None = None) -> tuple[bool, str]:
    """Each browser ran at least ``want`` tests (9a's counts by default), and every test passed first time."""
    step = r[_UI_BROWSERS]
    try:
        data = json.loads(_UI_RESULTS.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"no Playwright results: {exc}"
    counts: dict[str, dict[str, int]] = {}

    def walk(suite: dict[str, Any]) -> None:
        for child in suite.get("suites", []):
            walk(child)
        for spec in suite.get("specs", []):
            for test in spec.get("tests", []):
                by = counts.setdefault(test.get("projectName", "?"), {})
                by[test.get("status", "?")] = by.get(test.get("status", "?"), 0) + 1

    for suite in data.get("suites", []):
        walk(suite)
    want = want or {"chromium": 12, "firefox": 5, "webkit": 5}
    ok = step.ok and all(
        counts.get(project, {}).get("expected", 0) >= at_least and set(counts.get(project, {})) <= {"expected"}
        for project, at_least in want.items()
    )
    detail = "; ".join(
        f"{project} {by.get('expected', 0)} passed"
        + "".join(f", {n} {status}" for status, n in sorted(by.items()) if status != "expected")
        for project, by in sorted(counts.items())
    )
    return ok, detail or "no tests ran"


def _adrs_9a(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 23)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0022, incl. the UI)"


_9A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The UI's static checks: the OpenAPI snapshot and the TypeScript types generated from it are current; "
        "TypeScript strict, typescript-eslint's strict type-checked rules and jsx-a11y's strict rules are clean",
        lambda r: (r[_UI_CHECKS].ok, "make ui-check clean" if r[_UI_CHECKS].ok else "make ui-check failed"),
    ),
    (
        "The UI's unit tests: money read, written and formatted exactly (2**60 round trip), the API client (ETag, "
        "an idempotency key its retries reuse, busy 503s retried, problems in people's words), the editor's rules "
        "and the browser support check",
        _vitest,
    ),
    ("Size budget: the shell's JavaScript at most 250 KB gzipped, every page loaded on demand", _budget),
    ("npm audit: no high or critical advisory in the UI's locked packages", _npm_audit),
    ("Both app artifacts hold the built UI, byte for byte, so a Databricks App needs no Node.js", _artifacts),
    (
        "The app serves the UI: index.html for the UI's addresses, hashed assets cached for a year, a content "
        "security policy allowing only this origin, nothing outside the build or hidden; the API, the health "
        "checks and devproxy's paths are never the UI",
        lambda _: _tests(
            "app",
            "test_the_ui_and_its_addresses_load",
            "test_files_are_served_with_their_cache_rules",
            "test_nothing_outside_the_build_or_hidden_is_served",
            "test_the_api_and_the_health_checks_are_never_the_ui",
            "test_without_a_built_ui_the_root_says_how_to_build_one",
            at_least=5,
        ),
    ),
    (
        "What the UI reads: whoami's permissions; journal pages by a cursor bound to the caller and the filters; "
        "mine; awaiting=me by the approve step's rules (delegations, never the preparer, one level each, batches "
        "apart); the editor's setup; the people directory; each journal's allowed actions",
        lambda _: _tests(
            "app",
            "test_whoami_lists_the_actions_held_in_each_scope",
            "test_journal_list_pages_by_cursor_without_gaps_or_repeats",
            "test_a_cursor_works_only_for_its_own_list_and_caller",
            "test_mine_keeps_the_callers_own_journals",
            "test_awaiting_me_lists_what_the_caller_may_approve_now",
            "test_awaiting_me_follows_delegations",
            "test_journal_setup_gives_an_editor_the_active_configuration",
            "test_people_names_colleagues_and_hides_strangers",
            "test_a_journal_says_what_the_caller_may_do_to_it_now",
            at_least=9,
        ),
    ),
    (
        "Every described response matches its description: the OpenAPI models checked against real answers, with "
        "unknown fields refused",
        lambda _: _tests("app", "test_every_described_route_answers_as_described"),
    ),
    (
        "Migration 0009 (the people directory) runs up, down and up, and nobody's name can be deleted",
        lambda _: _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
    ),
    (
        "The browser suite on the stack: every flow in Chromium, with axe on each page (WCAG 2.2 AA, no serious or "
        "critical finding) and no content security policy refusal; the smoke flows in Firefox and WebKit too",
        _browsers,
    ),
    ("ADRs written (0001-0022)", _adrs_9a),
]


def _gate_9a() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (10a): {name}", check)
        for name, check in GATES["10a"].criteria
        if not name.startswith("ADRs written")
    ]
    return Gate(
        number="9a",
        title="Stage 9a: the enterprise UI's shell and journals (React, IBM Carbon, the browser suite)",
        steps=_9a_steps(),
        criteria=[*_9A_CRITERIA, *regression],
    )


GATES["9a"] = _gate_9a()


# ---------------------------------------------------------------- Stage 9b: the close's screens
_9B_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The close's answers are described and checked against real ones: periods, the checklist and a task with its "
        "history, the flux review, balances, the roll-forward and the ledger's lines",
        lambda _: _tests(
            "app",
            ".test_close::",  # JUnit names a test package.module::name: a file path matches nothing (gate 9b)
            ".test_flux::",
            "test_balances_roll_forward_and_trial_balance_read_both_sources",
            "test_a_run_posts_the_approved_journals_and_the_ledger_ties_out",
            at_least=20,
        ),
    ),
    (
        "Journal imports: all or nothing; a rejected file is a problem document (status 422) whose issues name the "
        "file's own line and column (amount, dim:..., value:...); every import keeps a record of what it created or "
        "why not; the journal list finds an import's journals, and filters by source and batch",
        lambda _: _tests(
            "app",
            "test_a_valid_file_creates_every_journal",
            "test_a_bad_file_creates_nothing_and_says_where",
            "test_an_issue_names_the_files_own_row_and_column",
            "test_the_list_finds_an_imports_journals",
            at_least=4,
        ),
    ),
    (
        "Batches: the list pages summaries by a cursor bound to its filters; a batch says what each caller may do "
        "(add, submit, cancel, recall, approve, reject) by the rules its moves check; the drafts to add are the "
        "caller's own in no batch",
        lambda _: _tests(
            "app",
            "test_a_batch_says_what_each_caller_may_do",
            "test_the_list_pages_batch_summaries",
            "test_a_batch_is_approved_all_or_none",
            at_least=3,
        ),
    ),
    (
        "Tie-outs: the GL against the ERP's latest accepted trial balance, every difference listed; a rejected ERP "
        "upload is a problem document; the posting tie-out's sums are money a client reads exactly (debit_minor, "
        "credit_minor)",
        lambda _: _tests(
            "app",
            "test_an_erp_extract_ties_and_every_difference_is_reported",
            "test_a_bad_extract_is_refused_with_its_rows_and_kept",
            "test_a_run_posts_the_approved_journals_and_the_ledger_ties_out",
            at_least=3,
        ),
    ),
    (
        "Recurring journals: each active one's schedule and amount, its next due period, the periods due with no "
        "journal, and what it made",
        lambda _: _tests("app", "test_the_schedule_shows_each_recurring_journal_and_what_it_made"),
    ),
    (
        "An unbalanced journal says its totals as people write them (10.00 USD), never in minor units",
        lambda _: _tests("unit", "test_an_unbalanced_journal_says_its_totals_as_people_write_them"),
    ),
    (
        "Migration 0010 (journals by import) runs up, down and up with the privilege rules kept",
        lambda _: _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
    ),
    (
        "The UI's unit tests, 9b's too: an import's issues by line and column, a starting file per template, and a "
        "file sent as it is with its content type",
        lambda r: _vitest(r, at_least=30),
    ),
    (
        "The browser suite on the stack, 9b's flows too: periods, the checklist board, flux, the ledger, imports, "
        "batches, the tie-outs and recurring journals, in Chromium with axe on each page (WCAG 2.2 AA, no serious "
        "or critical finding) and no content security policy refusal; the smoke flows in Firefox and WebKit too",
        lambda r: _browsers(r, {"chromium": 25, "firefox": 10, "webkit": 10}),
    ),
]


def _gate_9b() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (9a): {name}", check)
        for name, check in GATES["9a"].criteria
    ]
    return Gate(
        number="9b",
        title="Stage 9b: the close's screens (periods, the checklist, flux, the ledger, imports, batches, tie-outs)",
        steps=_9a_steps("9b"),
        criteria=[*_9B_CRITERIA, *regression],
    )


GATES["9b"] = _gate_9b()


# ---------------------------------------------------------------- Stage 9c: governance and administration
_9C_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A configuration version says what the caller may do to it, by the rules its edit and transitions check (the "
        "role where it lives; no author approves or activates it), through its whole life cycle",
        lambda _: _tests("app", "test_a_configuration_version_says_what_each_caller_may_do"),
    ),
    (
        "The audit log pages newest first, and the hash chain is verified a slice at a time from where the last "
        "stopped, every record and link recomputed: a tamper is found in its slice, and the command line agrees",
        lambda _: _tests(
            "app",
            "test_the_audit_log_pages_newest_first",
            "test_the_chain_is_verified_a_slice_at_a_time",
            "test_tampering_as_the_migrator_is_detected",
            at_least=8,
        ),
    ),
    (
        "People are found by name, email or id among those the caller may see (everyone for an access "
        "administrator), with the search's wildcards taken literally",
        lambda _: _tests("app", "test_people_are_found_by_name_email_or_id_among_those_the_caller_may_see"),
    ),
    (
        "Every governance answer is as described: configurations, roles, users, assignments, delegations, the audit "
        "log, the verification, and journaling and posting runs",
        lambda _: _tests(
            "app",
            "test_every_governance_answer_is_as_described",
            "test_delegation",
            "test_a_run_snapshots_what_it_depends_on_and_its_first_success_pins_the_ledger",
            "test_a_run_posts_the_approved_journals_and_the_ledger_ties_out",
            at_least=4,
        ),
    ),
    (
        "The UI's unit tests, 9c's too: a configuration's changes path by path, records matched by the field that "
        "names them",
        lambda r: _vitest(r, at_least=35),
    ),
    (
        "The browser suite on the stack, 9c's flows too: a template through maker-checker by two people and retired, "
        "a role granted and revoked, a delegation, the audit log verified to its head, and the runs; in Chromium with "
        "axe on each page, and the smoke flows in Firefox and WebKit too",
        lambda r: _browsers(r, {"chromium": 30, "firefox": 11, "webkit": 11}),
    ),
]


def _gate_9c() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (9b): {name}", check)
        for name, check in GATES["9b"].criteria
    ]
    return Gate(
        number="9c",
        title="Stage 9c: governance and administration (configurations, access, delegations, the audit log, runs)",
        steps=_9a_steps("9c"),
        criteria=[*_9C_CRITERIA, *regression],
    )


GATES["9c"] = _gate_9c()

# ---------------------------------------------------------------- Stage 8c-1: account reconciliations


def _adrs_8c1(_: dict[str, StepResult]) -> tuple[bool, str]:
    names = [f"{n:04d}-" for n in range(1, 24)]
    present = [n for n in names if list((REPO / "docs/adr").glob(f"{n}*.md"))]
    return len(present) == len(names), f"{len(present)}/{len(names)} ADRs present (0001-0023, incl. reconciliations)"


_8C1_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Profiles: duplicate ids, an account reconciled twice in an entity, a preparer who reviews or approves, high "
        "risk without an approver or with a rule, an unknown account or entity, and a person without the close's "
        "role are each refused",
        lambda _: _combine(
            _tests(
                "unit",
                "test_a_profile_refuses_what_could_not_be_certified",
                "test_profiles_are_unique_and_an_account_is_reconciled_once_per_entity",
                at_least=2,
            ),
            _tests("app", "test_profiles_need_accounts_in_the_chart_entities_in_the_set_and_people_with_the_roles"),
        ),
    ),
    (
        "Generation: monthly and quarterly profiles make the right reconciliations, frozen against later versions "
        "(generating again adds only what a new version made due), and items carry from the previous certified "
        "reconciliation with the days they arose, but not adjustments whose journal has posted",
        lambda _: _tests(
            "app",
            "test_generating_makes_the_due_reconciliations_frozen_against_later_versions",
            "test_items_carry_from_the_previous_certified_reconciliation_with_the_days_they_arose",
            at_least=2,
        ),
    ),
    (
        "Balances and items: the unexplained difference is exact in minor units, items age from the day they arose, "
        "and a GL balance read before the ledger last changed is refused at a sign-off and at the close",
        lambda _: _combine(
            _tests(
                "unit",
                "test_the_unexplained_difference_and_the_tolerance_are_exact",
                "test_an_item_ages_from_the_day_it_arose",
                at_least=2,
            ),
            _tests("app", "test_the_unexplained_difference_is_exact_and_items_age_from_the_day_they_arose"),
        ),
    ),
    (
        "Certification: only the assignee acts, nobody reviews or approves their own preparation, high risk needs "
        "its approver, a send-back reopens, and reopens and reassignments are kept in the history and audited",
        lambda _: _tests("app", "test_certification_follows_its_people"),
    ),
    (
        "Auto-certification: each rule certifies when it holds (a zero balance, no activity at the last certified "
        "balance, within the tolerance of it), never for high risk, with its evidence; one that doesn't hold says "
        "why, and a person who reopens one turns its rule off",
        lambda _: _combine(
            _tests("unit", "test_each_auto_certification_rule"),
            _tests(
                "app",
                "test_each_auto_certification_rule_certifies_when_it_holds_and_never_for_high_risk",
                "test_a_rule_that_doesnt_hold_leaves_the_reconciliation_open_with_its_reason",
                at_least=2,
            ),
        ),
    ),
    (
        "The close: a period with reconciliations closes only when every one is certified on a current GL balance "
        "(an unchanged balance read again keeps its certification, a moved one goes back to open), and "
        "reconciliations_certified passes only when every due one is generated and certified",
        lambda _: _tests(
            "app",
            "test_the_close_waits_for_every_reconciliation_certified_and_current",
            "test_the_close_task_checks_every_due_reconciliation_is_generated_and_certified",
            at_least=2,
        ),
    ),
    (
        "Governance: the authorization matrix, the route inventory and idempotency cover every new operation, "
        "migration 0011 runs up, down and up and its downgrade refuses while a reconciliation exists",
        lambda _: _tests(
            "app",
            "test_authorization_matrix",
            "test_the_matrix_covers_every_operation",
            "test_every_post_replays_byte_identically_without_a_second_effect",
            "test_every_operation_declares_its_access",
            "test_up_down_up_is_clean_and_keeps_the_privilege_rules",
            "test_the_downgrade_refuses_while_a_reconciliation_exists",
            at_least=6,
        ),
    ),
    ("The UI's unit tests, 8c-1's too", lambda r: _vitest(r, at_least=39)),
    (
        "The browser suite on the stack, 8c-1's flows too: the period's reconciliations by status and risk, "
        "generated and refreshed by the controller, and a high-risk one from its preparer through review to "
        "approval; in Chromium with axe on each page, and the smoke flows in Firefox and WebKit too",
        lambda r: _browsers(r, {"chromium": 33, "firefox": 12, "webkit": 12}),
    ),
    ("ADRs written (0001-0023)", _adrs_8c1),
]


def _gate_8c1() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (9c): {name}", check)
        for name, check in GATES["9c"].criteria
        if "ADRs written" not in name
    ]
    return Gate(
        number="8c1",
        title="Stage 8c-1: account reconciliations (profiles, generation, balances, items, certification, the close)",
        steps=_9a_steps("8c1"),
        criteria=[*_8C1_CRITERIA, *regression],
    )


GATES["8c1"] = _gate_8c1()

# ---------------------------------------------------------------- Stage 8c-2: supporting balances

_8C2_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Computations: the stored-value roll-forward, the open seller payables and the providers' balances are "
        "exact on hand-made rows, each entry converted at its own day's rate, a payout that never completed paying "
        "nothing, and the providers' payouts included; a missing rate or an unknown entry is an error",
        lambda _: _tests(
            "reference",
            "test_stored_value_rolls_forward_each_entry_at_its_own_days_rate",
            "test_seller_payables_are_open_until_a_payout_item_completes",
            "test_the_providers_balances_include_their_payouts_and_only_the_entitys_accounts",
            "test_compute_covers_every_period_from_the_first_with_data",
            "test_amounts_and_days_are_read_exactly",
            at_least=5,
        ),
    ),
    (
        "The job on the host Spark: its balances for every period and source equal the reference on the lake's "
        "rows, it reports the digest of its inputs, and an entity the reference data doesn't know is refused",
        lambda _: _tests(
            "spark",
            "test_the_job_equals_the_reference_on_the_lakes_rows",
            "test_an_entity_the_reference_data_doesnt_know_is_refused",
            at_least=2,
        ),
    ),
    (
        "Runs: started by the controller only, through the entity's latest period, never two at once for an entity; "
        "settled with their balances, refused with the reason, or failed with nothing kept",
        lambda _: _tests(
            "app",
            "test_a_run_is_started_by_the_controller_through_the_latest_period_and_never_twice_at_once",
            "test_a_settled_run_keeps_its_balances_and_a_bad_result_keeps_nothing",
            at_least=2,
        ),
    ),
    (
        "Reconciliations: a refresh records the latest settled run's balance and its run, a computed balance can't "
        "be typed in, one no run has computed says so, and a moved balance sends a certified one back to open",
        lambda _: _tests("app", "test_a_reconciliation_reads_the_latest_runs_balance_and_its_run"),
    ),
    (
        "Governance: the authorization matrix, the route inventory and idempotency cover the runs, and migration "
        "0012 runs up, down and up",
        lambda _: _tests(
            "app",
            "test_authorization_matrix",
            "test_the_matrix_covers_every_operation",
            "test_every_post_replays_byte_identically_without_a_second_effect",
            "test_up_down_up_is_clean_and_keeps_the_privilege_rules",
            at_least=4,
        ),
    ),
    (
        "The browser suite on the stack, 8c-2's flow too: the controller computes the supporting balances with the "
        "job on the stack, and a computed reconciliation reads them; in Chromium with axe on each page, and the "
        "smoke flows in Firefox and WebKit too",
        lambda r: _browsers(r, {"chromium": 34, "firefox": 12, "webkit": 12}),
    ),
]


def _gate_8c2() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (8c-1): {name}", check)
        for name, check in GATES["8c1"].criteria
        if not name.startswith("The browser suite on the stack, 8c-1")
    ]
    return Gate(
        number="8c2",
        title="Stage 8c-2: supporting balances (the subledger side of templates 8 and 12, computed by a job)",
        steps=_9a_steps("8c2"),
        criteria=[*_8C2_CRITERIA, *regression],
    )


GATES["8c2"] = _gate_8c2()

# ---------------------------------------------------------------- Stage 10b: the engine on serverless and Unity Catalog
_DEV_ENGINE = "dev workspace: the engine's jobs on serverless against the catalog, started as the app starts them"


def _dev_engine(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r[_DEV_ENGINE]
    lines = [ln for ln in step.output.splitlines() if ln.startswith("CLOSE_DEV_ENGINE ")]
    if not lines:
        return False, "no CLOSE_DEV_ENGINE line (is DATABRICKS_HOST set, and `databricks_dev.py engine` run?)"
    data = json.loads(lines[-1].split(" ", 1)[1])
    checks = data.get("checks", {})
    failed = sorted(name for name, ok in checks.items() if not ok)
    passed = sum(1 for ok in checks.values() if ok)
    journaling = (data.get("results", {}).get("journal_ref") or {}).get("result") or {}
    settled = (data.get("journaling_run") or {}).get("settled") or {}
    detail = (
        f"{passed}/{len(checks)} passed in catalog {data.get('catalog')}"
        + (f" (failed: {failed})" if failed else "")
        + f"; the check's journaling run {settled.get('status', 'not settled')}: {journaling.get('lines')} lines, "
        f"{journaling.get('lines_written')} written"
    )
    return step.ok and bool(data.get("ok")), detail


def _adr_10b(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0021-the-app-and-lakebase-on-databricks.md"
    found = adr.exists() and "## Stage 10b" in adr.read_text(encoding="utf-8")
    return found, "ADR-0021 has its Stage 10b section" if found else "ADR-0021 has no Stage 10b section"


_10B_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A run's root names its resolver: a storage root gives Delta paths, uc://<catalog> the catalog's names with "
        "its evidence in a volume, and nothing else is accepted",
        lambda _: _tests("unit", "test_a_runs_root_names_its_resolver"),
    ),
    (
        "The jobs read Postgres as close_ledger_reader: on Databricks with a token minted for their identity over TLS "
        "(the endpoint, host and database all given, or none for the jobs service), in a process of their own whose "
        "rows come back with their types; a Spark setting serverless refuses to change passes only if it already "
        "holds the pinned value or serverless fixes it, a commit goes without its metadata only where serverless "
        "refuses the setting, and the reading process gets no FIPS switch that says off",
        lambda _: _tests(
            "spark",
            "test_the_lakebase_target_is_all_three_parameters_or_none",
            "test_a_job_logs_in_as_its_identity_with_a_fresh_token_over_tls",
            "test_rows_read_in_a_fresh_process_come_back_with_their_types",
            "test_a_refused_setting_passes_only_when_it_holds_the_pinned_value_or_serverless_fixes_it",
            "test_commit_metadata_is_skipped_only_where_serverless_refuses_it",
            "test_the_reading_process_runs_without_a_fips_switch_that_says_off",
            at_least=6,
        ),
    ),
    (
        "Every bundle job becomes a serverless wheel job (environment 6, our wheels and the pinned dependencies, no "
        "retries, the catalog's root); the app gets its jobs' ids from its resources, and the migration job grants "
        "the jobs' identity the reader role",
        lambda _: _tests(
            "unit",
            "test_every_engine_job_becomes_a_serverless_wheel_job_without_retries",
            "test_the_app_yaml_gives_the_app_its_lake_root_and_job_ids_from_its_resources",
            "test_the_migration_job_grants_the_jobs_identity_the_reader_role",
            "test_the_serverless_pins_are_plain_versions_for_linux",
            at_least=4,
        ),
    ),
    (
        "The engine check's journaling run is opened and settled with the app's own code: refused while another run "
        "of the app's is in progress, reconciled and pinned as the app's first run would be (the app's own runs "
        "carry on from that pin), and settled as failed when its job never started or an earlier check left it "
        "open, so the entity is freed",
        lambda _: _tests(
            "app",
            "test_the_deploy_check_opens_and_settles_its_run_as_the_app_does_and_pins_what_the_app_would",
            "test_a_check_whose_job_never_started_or_was_left_open_is_settled_as_failed_and_frees_the_entity",
            at_least=2,
        ),
    ),
    (
        "On the dev workspace: ddl_apply, smoke, journal_ref (reading its snapshot as close_ledger_reader and writing "
        "US01's ledger under the catalog's names), post_journals and supporting_ref each succeed on serverless with "
        "the control plane's parameters, and the app has each job it starts as a CAN_MANAGE_RUN resource",
        _dev_engine,
    ),
    ("ADR-0021 records 10b's decisions", _adr_10b),
]


def _gate_10b() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (8c-2): {name}", check)
        for name, check in GATES["8c2"].criteria
    ]
    steps = [*_9a_steps("10b"), (_DEV_ENGINE, [*RUN, "python", "tools/databricks_dev.py", "verify-engine"], 0)]
    return Gate(
        number="10b",
        title="Stage 10b: the engine on serverless jobs and Unity Catalog (the dev workspace)",
        steps=steps,
        criteria=[*_10B_CRITERIA, *regression],
    )


GATES["10b"] = _gate_10b()

_DEV_READ_PATH = "dev workspace: the read path on the SQL warehouse, held to the reference evaluator"


def _adr_10c(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0021-the-app-and-lakebase-on-databricks.md"
    found = adr.exists() and "## Stage 10c" in adr.read_text(encoding="utf-8")
    return found, "ADR-0021 has its Stage 10c section" if found else "ADR-0021 has no Stage 10c section"


_10C_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The warehouse backend sends the rendered SQL with every caller value a typed parameter and a timeout the "
        "warehouse enforces, reads rows typed by the result's own schema (in chunks; a type it doesn't read fails), "
        "maps each failure to the read path's own, and runs four statements at a time",
        lambda _: _tests(
            "platform",
            "test_a_plan_goes_to_the_warehouse_as_the_rendered_sql_with_typed_parameters",
            "test_the_wait_stays_within_what_the_api_takes",
            "test_a_warehouse_id_is_letters_and_digits",
            "test_rows_come_back_typed_by_the_results_own_schema_and_in_chunks",
            "test_a_type_the_read_path_doesnt_read_fails_the_query_unless_left_out",
            "test_each_failure_is_the_read_paths_own",
            "test_statements_beyond_the_concurrency_wait_for_a_slot_then_are_busy",
            "test_a_tables_version_comes_from_its_history",
            at_least=8,
        ),
    ),
    (
        "Rates and calendars on the warehouse: the rate keys one JSON parameter (never text), the latest of each; a "
        "calendar two pinned reads with its dates as DATE parameters",
        lambda _: _tests(
            "platform",
            "test_rates_go_in_as_one_parameter_and_the_latest_of_each_comes_back",
            "test_a_calendar_is_two_pinned_reads_with_its_dates_as_dates",
            at_least=2,
        ),
    ),
    (
        "The app reads through the warehouse when CLOSE_SQL_WAREHOUSE_ID is set (never with Spark Connect too, and "
        "never without a cursor key); the deploy gives it the warehouse and the key from resources, and SELECT on "
        "the tables it serves, nothing more",
        lambda _: _combine(
            _tests("app", "test_on_databricks_the_read_path_is_a_sql_warehouse"),
            _tests(
                "unit",
                "test_the_app_reads_through_its_warehouse_with_its_cursor_key_from_their_resources",
                "test_the_app_may_use_its_warehouse_read_its_key_and_select_the_tables_it_serves_and_nothing_else",
                at_least=2,
            ),
        ),
    ),
    (
        "On the dev workspace: 300 generated specs on the SQL warehouse return what the reference evaluator returns, "
        "no spec returns a row outside the caller's entities, rates and calendars equal their tables read whole, "
        "and the app's service principal reads the tables it serves and may write none",
        lambda _: _tests(
            "workspace",
            "test_300_generated_specs_return_what_the_reference_evaluator_returns",
            "test_no_spec_returns_a_row_outside_the_callers_entities",
            "test_rates_on_the_warehouse_are_the_latest_of_the_table_read_whole",
            "test_calendars_on_the_warehouse_are_the_tables_read_whole",
            "test_the_app_reads_the_tables_it_serves_and_may_write_none",
            at_least=5,
        ),
    ),
    ("ADR-0021 records 10c's decisions", _adr_10c),
]


def _10c_steps(stage: str) -> list[tuple[str, list[str], int]]:
    """Every 10b step and the read path's workspace check, with the JUnit reports under ``stage``: a later gate that
    runs them reads its own."""
    workspace = [
        "env", "CLOSE_WORKSPACE_CHECK=1", *RUN, "pytest", "libs/platform/tests/test_workspace_read_path.py", "-q",
        "-p", "no:cacheprovider", f"--junitxml={_junit_path('workspace', stage)}",
    ]  # fmt: skip
    return [
        *_9a_steps(stage),
        (_DEV_ENGINE, [*RUN, "python", "tools/databricks_dev.py", "verify-engine"], 0),
        (_DEV_READ_PATH, workspace, 0),
    ]


def _gate_10c() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (10b): {name}", check)
        for name, check in GATES["10b"].criteria
    ]
    return Gate(
        number="10c",
        title="Stage 10c: the read path on a SQL warehouse (the dev workspace)",
        steps=_10c_steps("10c"),
        criteria=[*_10C_CRITERIA, *regression],
    )


GATES["10c"] = _gate_10c()

_DEV_INSTALL = "dev workspace: a clean install (close-test) from nothing, checked, then removed"


def _adr_10d(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0021-the-app-and-lakebase-on-databricks.md"
    found = adr.exists() and "## Stage 10d" in adr.read_text(encoding="utf-8")
    return found, "ADR-0021 has its Stage 10d section" if found else "ADR-0021 has no Stage 10d section"


def _clean_install(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r[_DEV_INSTALL]
    out = step.output
    lines = out.splitlines()

    def passed(prefix: str) -> bool:
        found = [ln for ln in lines if ln.startswith(prefix)]
        return bool(found) and json.loads(found[-1].split(" ", 1)[1]).get("ok") is True

    marks = {
        "planned from nothing": "create  catalog              close_test" in out,
        "applied": "close-test stopped again" in out,
        "jobs as its service principal": "run as close-test-jobs: True" in out,
        "10a's checks": passed("CLOSE_DEV_VERIFY "),
        "the engine's checks": passed("CLOSE_DEV_ENGINE "),
        "the read path's checks": any(
            (m := re.fullmatch(r"(\d+) passed in .*", ln.strip())) and int(m[1]) >= 5 for ln in lines
        ),
        "removed, nothing left": "removed the app close-test" in out and "still there:" not in out,
    }
    detail = ", ".join(f"{k} {'yes' if v else 'NO'}" for k, v in marks.items())
    return step.ok and all(marks.values()), detail


_10D_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The installer: every name of an install from its own, a plan of every object and what the workspace has, "
        "the jobs' grants (the engine's schemas, their wheels, the database, nothing more), their jobs run as the "
        "install's service principal (the installer holding its run-as role), and removal only with the install's "
        "name typed again",
        lambda _: _tests(
            "unit",
            "test_every_name_of_an_install_comes_from_its_own",
            "test_the_plan_lists_every_object_of_an_install_and_what_the_workspace_has",
            "test_the_jobs_may_write_the_engines_schemas_read_their_wheels_and_use_the_database_and_nothing_more",
            "test_removing_an_install_needs_its_name_typed_again",
            "test_the_engines_jobs_run_as_the_installs_service_principal",
            "test_the_installer_may_set_its_jobs_run_as_and_the_principals_other_holders_stay",
            at_least=6,
        ),
    ),
    (
        "On the dev workspace: close-test planned from nothing, installed, its checks passing with its jobs running "
        "as its service principal, then removed with nothing of it left",
        _clean_install,
    ),
    ("ADR-0021 records 10d's decisions", _adr_10d),
]


def _gate_10d() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (10c): {name}", check)
        for name, check in GATES["10c"].criteria
    ]
    install = ["bash", "tools/clean_install_check.sh", "test"]
    return Gate(
        number="10d",
        title="Stage 10d: one installer for any workspace (a clean install on the dev workspace)",
        steps=[*_10c_steps("10d"), (_DEV_INSTALL, install, 0)],  # its JUnit reports under its own name
        criteria=[*_10D_CRITERIA, *regression],
    )


GATES["10d"] = _gate_10d()


# ---------------------------------------------------------------- Stage 11a: evidence an auditor can take away
_WRITER_CHECK = re.compile(r"^CLOSE_WRITER_CHECK (\{.*\})$")


def _adr_11a(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0024-compliance-evidence.md"
    text = adr.read_text(encoding="utf-8") if adr.exists() else ""
    found = "Status: proposed with Stage 11a" in text and all(
        part in text for part in ("The evidence pack", "Access reviews", "The change log", "The writer check")
    )
    return found, "ADR-0024 records the pack, access reviews, the change log and the writer check" if found else (
        "ADR-0024 is missing, or lacks one of 11a's decisions"
    )


def _install_writer_check(r: dict[str, StepResult]) -> tuple[bool, str]:
    """The clean install's writer check, from the counts its workspace check prints (no identity is printed)."""
    lines = r[_DEV_INSTALL].output.splitlines()
    found = [json.loads(m[1]) for ln in lines if (m := _WRITER_CHECK.match(ln.strip()))]
    if not found:
        return False, "no CLOSE_WRITER_CHECK line from the install's checks"
    last = found[-1]
    ok = bool(last["passed"]) and last["tables"] == 14 and last["commits"] > 0
    ok = ok and not last["exceptions"] and not last["incomplete"]
    return ok, (
        f"close-test: {last['tables']} tables, {last['commits']} commits ({last['maintenance']} maintenance), "
        f"{len(last['exceptions'])} exceptions, {len(last['incomplete'])} incomplete; operations "
        f"{', '.join(last['operations'])}"
    )


def _browser_tests(*titles: str, project: str = "chromium") -> tuple[bool, str]:
    """Each of ``titles`` ran in ``project`` and passed first time."""
    try:
        data = json.loads(_UI_RESULTS.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"no Playwright results: {exc}"
    outcomes: dict[str, str] = {}

    def walk(suite: dict[str, Any]) -> None:
        for child in suite.get("suites", []):
            walk(child)
        for spec in suite.get("specs", []):
            for test in spec.get("tests", []):
                if test.get("projectName") == project:
                    outcomes[str(spec.get("title"))] = str(test.get("status"))

    for suite in data.get("suites", []):
        walk(suite)
    missing = [t for t in titles if outcomes.get(t) != "expected"]
    return not missing, f"{len(titles) - len(missing)}/{len(titles)} passed in {project}" + (
        f"; not passed: {', '.join(missing)}" if missing else ""
    )


_11A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The evidence pack: one ZIP per entity and period, every file it lists in it with that SHA-256, exactly the "
        "period's journals, approvals, lines and audit events of its entity and nothing of another, the change log "
        "and who held access; the same bytes for the same record; its generation audited with its SHA-256; for "
        "controllers and auditors only",
        lambda _: _combine(
            _tests(
                "app",
                "test_the_pack_holds_the_period_of_its_entity_and_its_manifest_checks_every_file",
                "test_only_those_who_may_export_evidence_get_a_pack_and_a_pack_is_the_same_bytes_for_the_same_record",
                at_least=2,
            ),
            _tests("app", "test_authorization_matrix", "test_the_matrix_covers_every_operation", at_least=2),
        ),
    ),
    (
        "Access reviews: an item for every assignment active in scope, one review open at a time, opened by a platform "
        "admin; each decided in its scope and never by its own user (the table refuses it too), a revocation with a "
        "reason; closing waits for every decision and revokes exactly the marked ones, each step audited and "
        "replayed without a second effect; migration 0013 up, down and up",
        lambda _: _tests(
            "app",
            "test_a_review_lists_every_assignment_in_scope_and_only_an_admin_opens_one_at_a_time",
            "test_reviewers_decide_their_scope_never_their_own_access_and_a_revocation_needs_a_reason",
            "test_closing_revokes_exactly_what_was_marked_and_waits_for_every_decision",
            "test_every_post_replays_byte_identically_without_a_second_effect",
            "test_up_down_up_is_clean_and_keeps_the_privilege_rules",
            at_least=5,
        ),
    ),
    (
        "The writer check finds a commit by anyone but the jobs' identity, and passes a period with none: the verdicts "
        "and coverage (a history that doesn't reach the window fails), a real local Delta table with a commit made "
        "outside the engine, the warehouse's statement and the job that committed, the close checklist's "
        "ledger_writers check and the pack's ledger_writers.csv",
        lambda _: _combine(
            _tests("platform", "test_query_writers::", at_least=10),
            _tests("platform", "test_writers_spark::", at_least=1),
            _tests(
                "platform",
                "test_the_writer_checks_history_is_describe_history_with_the_job_that_committed",
                "test_a_struct_is_read_only_where_a_caller_names_it_and_only_as_a_json_object",
                at_least=2,
            ),
            _tests("app", "test_ledger_writers::", at_least=4),
        ),
    ),
    (
        "The engine's tables keep 400 days of history, and every commit the engine makes on them names its run, the "
        "migrations' own included",
        lambda _: _tests(
            "spark",
            "test_the_engines_tables_keep_their_history_for_400_days",
            "test_every_commit_the_migrations_make_on_the_engines_tables_names_their_run",
            at_least=2,
        ),
    ),
    (
        "On the stack: the close's writer check passes, every commit to the engine's 14 tables naming an engine run, "
        "read from their Delta history through Spark Connect",
        lambda _: _tests("e2e", "test_a_period_is_soft_closed_reviewed_and_closed_on_the_stack"),
    ),
    (
        "On the dev workspace: the writer check passes on close-dev's tables against the deploying user, and on a "
        "clean install's against its jobs' service principal",
        lambda r: _combine(
            _tests("workspace", "test_only_the_jobs_identity_wrote_the_engines_tables"), _install_writer_check(r)
        ),
    ),
    (
        "The UI: the period's evidence pack downloads from the periods page, and an access review is opened, decided "
        "and seen on the governance pages, in Chromium with axe; every browser test passing",
        lambda r: _combine(
            _browser_tests(
                "the controller downloads a period's evidence pack, one ZIP",
                "an administrator opens an access review, and US01's controller keeps a colleague's role, never their "
                "own",
            ),
            _browsers(r, {"chromium": 36, "firefox": 12, "webkit": 12}),
        ),
    ),
    ("ADR-0024 records 11a's decisions", _adr_11a),
]


def _gate_11a() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (10d): {name}", check)
        for name, check in GATES["10d"].criteria
    ]
    install = ["bash", "tools/clean_install_check.sh", "test"]
    return Gate(
        number="11a",
        title="Stage 11a: evidence an auditor can take away (the pack, access reviews, the writer check)",
        steps=[*_10c_steps("11a"), (_DEV_INSTALL, install, 0)],
        criteria=[*_11A_CRITERIA, *regression],
    )


GATES["11a"] = _gate_11a()


# ---------------------------------------------------------------- Stage 11b: the threat model
def _threat_model(_: dict[str, StepResult]) -> tuple[bool, str]:
    """Every test the threat model names passed in this run (ADR-0025): no row claims a control nobody checks."""
    from tools.threat_model import load

    try:
        threats = load()
    except (OSError, ValueError) as exc:
        return False, f"the threat model can't be read: {exc}"
    failed, named = [], 0
    for threat in threats:
        for suite, name in threat.tests:
            named += 1
            ok, detail = _browser_tests(name) if suite == "browser" else _tests(suite, name)
            if not ok:
                failed.append(f"{threat.id} {suite}::{name} ({detail})")
    accepted = sum(1 for t in threats if t.status == "accepted")
    fixed = sum(1 for t in threats if t.status == "fixed")
    detail = (
        f"{len(threats)} threats: {len(threats) - accepted - fixed} held, {fixed} fixed in 11b, {accepted} accepted; "
        f"{named} named tests"
    )
    return not failed, detail + (f"; not passing: {'; '.join(failed[:8])}" if failed else ", every one passing")


def _adr_11b(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0025-the-threat-model.md"
    found = adr.exists() and "Status: proposed with Stage 11b" in adr.read_text(encoding="utf-8")
    return found, "ADR-0025 records 11b's decisions" if found else "ADR-0025 is missing"


_11B_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The threat model (docs/security/threat-model.md): every threat by STRIDE at the system's trust boundaries "
        "holds, is fixed, or is accepted with its reason, and every test it names passed in this run",
        _threat_model,
    ),
    (
        "The model's table is well formed: every kind of threat considered, and only tests that exist named",
        lambda _: _tests(
            "unit", "test_the_models_threats_are_well_formed_and_every_test_they_name_exists", "test_a_malformed_row"
        ),
    ),
    (
        "What the model found, fixed: a body's size and length, writes from another site, each user's write rate, the "
        "security headers on every answer, no API documentation served, the caller in the access log, the bootstrap "
        "admin once ever, no statement's values in an error, no exception text on readiness, the population export "
        "audited, stored answers purged",
        lambda _: _tests(
            "app",
            "test_a_body_larger_than_any_route_takes_or_of_no_stated_length_is_refused_before_it_is_read",
            "test_a_write_from_another_site_is_refused_and_the_apps_own_and_machine_clients_pass",
            "test_each_users_writes_are_a_token_bucket_and_a_write_over_it_says_when_to_retry",
            "test_every_answer_carries_the_security_headers_unless_it_sets_its_own",
            "test_there_is_no_interactive_api_documentation_or_schema_to_fetch",
            "test_the_access_log_names_who_asked_and_never_an_unchecked_value",
            "test_once_an_admin_has_existed_revoking_every_admin_never_hands_the_role_back",
            "test_a_database_error_never_lists_the_statements_values",
            "test_a_failing_dependency_makes_the_instance_unready_and_says_only_what_kind_of_failure",
            "test_an_export_of_the_population_is_audited_with_exactly_what_it_took",
            "test_expired_stored_responses_are_purged_in_batches_and_live_ones_stay",
            at_least=11,
        ),
    ),
    (
        "And in the build: no container of the stack can gain privileges, every third-party image is pinned by its "
        "digest, the workflows hold no standing permissions and pin every action, the production UI has no dev "
        "sign-in, and the jar fetcher tries again when Maven Central is busy",
        lambda _: _tests(
            "unit",
            "test_no_container_of_the_stack_can_gain_privileges_and_most_have_no_capabilities",
            "test_every_third_party_image_is_pinned_by_its_digest",
            "test_every_workflow_has_no_standing_permissions_and_pins_every_action",
            "test_the_production_build_has_no_dev_sign_in",
            "test_a_busy_or_dropped_answer_is_tried_again_after_the_pause_it_asks_for",
            at_least=7,
        ),
    ),
    (
        "Controls that held untested, now tested: every request body refuses unknown fields, the import's limits, a "
        "workbook's limits and nested entities, and the access reviews' tables kept",
        lambda _: _tests(
            "app",
            "test_every_request_body_refuses_fields_it_does_not_know",
            "test_a_file_over_its_limits_is_refused_whole_and_recorded",
            "test_a_workbook_of_too_many_parts_or_too_large_or_of_nested_entities_is_refused_and_the_app_stays_up",
            "test_up_down_up_is_clean_and_keeps_the_privilege_rules",
            at_least=4,
        ),
    ),
    ("ADR-0025 records 11b's decisions", _adr_11b),
]


def _gate_11b() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (11a): {name}", check)
        for name, check in GATES["11a"].criteria
    ]
    install = ["bash", "tools/clean_install_check.sh", "test"]
    return Gate(
        number="11b",
        title="Stage 11b: the threat model, and what it found fixed",
        steps=[*_10c_steps("11b"), (_DEV_INSTALL, install, 0)],
        criteria=[*_11B_CRITERIA, *regression],
    )


GATES["11b"] = _gate_11b()


# ---------------------------------------------------------------- Stage 11c: backup, restore and DR, rehearsed
_DEV_DRILL = "dev workspace: a restore drill (Lakebase to a moment on a branch, the lake's tables to a version), timed"
_DRILL_LINE = re.compile(r"^CLOSE_DRILL (\{.*\})$")
_BACKUPS_LINE = re.compile(r"^CLOSE_BACKUPS (\{.*\})$")


def _last_json(output: str, line: re.Pattern[str]) -> dict[str, Any] | None:
    found = [json.loads(m[1]) for ln in output.splitlines() if (m := line.match(ln.strip()))]
    return found[-1] if found else None


def _drill(r: dict[str, StepResult]) -> tuple[bool, str]:
    step = r[_DEV_DRILL]
    found = _last_json(step.output, _DRILL_LINE)
    if found is None:
        return False, "no CLOSE_DRILL line (is DATABRICKS_HOST set?)"
    base, lake = found.get("lakebase", {}), found.get("delta", {})
    detail = (
        f"restored to {found.get('restore_point')}: the chain whole {base.get('chain_ok')}, the head's event there "
        f"{base.get('head_found')}, events lost {base.get('events_lost')}, counts equal {base.get('counts_match')}; "
        f"{lake.get('tables')} tables cloned at that version, counts equal {lake.get('ok')}; a usable copy in "
        f"{found.get('to_a_usable_copy_s')} s against an RTO of {found.get('rto_target_s')} s; phases "
        f"{found.get('seconds')}; left behind {found.get('left_behind')}"
    )
    return step.ok and found.get("ok") is True, detail


def _install_backups(r: dict[str, StepResult]) -> tuple[bool, str]:
    found = _last_json(r[_DEV_INSTALL].output, _BACKUPS_LINE)
    if found is None:
        return False, "no CLOSE_BACKUPS line from the install's verify"
    days = (found.get("history_s") or 0) / 86400
    return bool(found.get("ok")), f"close-test: history {days:g} days, snapshots {found.get('snapshots')}"


def _adr_11c(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr, runbook = REPO / "docs/adr/0026-backup-restore-and-dr.md", REPO / "docs/ops/disaster-recovery.md"
    found = adr.exists() and "Status: proposed with Stage 11c" in adr.read_text(encoding="utf-8") and runbook.exists()
    return found, "ADR-0026 and the runbook" if found else "ADR-0026 or the runbook is missing"


_11C_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "On the dev workspace, the restore drill: Lakebase branched at the moment after the audit chain's head was "
        "read, the whole chain verified on the branch with that head's event in it and the key tables' counts equal; "
        "every engine table cloned at its version from that moment, its count equal; a usable copy within the RTO; "
        "nothing of the drill left",
        _drill,
    ),
    (
        "An install keeps a week of history and a month of daily snapshots, set by apply and read back by verify",
        lambda r: _combine(
            _install_backups(r),
            _tests("unit", "test_an_install_keeps_a_week_of_history_and_a_month_of_daily_snapshots"),
        ),
    ),
    (
        "The drill's tests: its checks on a database (a copy without the head's event, or with a broken chain, "
        "fails), and its orchestration (the branch at the moment with its TTL, its endpoint, the clones at the right "
        "version, nothing left behind whatever fails)",
        lambda _: _combine(
            _tests(
                "app",
                "test_a_copy_holding_the_head_read_before_it_was_made_passes_and_one_without_it_fails",
                "test_a_copy_whose_chain_breaks_fails",
                "test_a_position_is_a_sequence_and_a_hash",
                at_least=3,
            ),
            _tests(
                "unit",
                "test_a_branch_is_made_at_the_moment_and_removes_itself_within_the_hour",
                "test_a_branch_keeps_the_endpoint_it_was_made_with_or_gets_one",
                "test_each_engine_table_is_cloned_at_its_version_from_the_moment_and_counted",
                "test_a_drill_restores_checks_and_leaves_nothing_behind",
                "test_a_drill_that_fails_halfway_still_deletes_its_branch_its_schema_and_its_folder",
                "test_a_copy_without_the_head_or_with_other_counts_fails_the_drill",
                at_least=6,
            ),
        ),
    ),
    ("ADR-0026 records 11c's decisions, and the runbook gives the steps", _adr_11c),
]


def _gate_11c() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (11b): {name}", check)
        for name, check in GATES["11b"].criteria
    ]
    install = ["bash", "tools/clean_install_check.sh", "test"]
    drill = [*RUN, "python", "tools/databricks_drill.py", "run"]
    return Gate(
        number="11c",
        title="Stage 11c: backup, restore and DR, rehearsed on the dev workspace",
        steps=[*_10c_steps("11c"), (_DEV_INSTALL, install, 0), (_DEV_DRILL, drill, 0)],
        criteria=[*_11C_CRITERIA, *regression],
    )


GATES["11c"] = _gate_11c()


# ---------------------------------------------------------------------------------------------- Stage 11d

_PII_LINE = re.compile(r"^CLOSE_PII (\{.*\})$")
_VAULT_LINE = re.compile(r"^CLOSE_VAULT_CHECK (\{.*\})$")
PII_VIEWER_TEST = "a personal-data viewer finds a seller's tokens by part of the id and reveals one"
PII_ERASURE_TEST = "a privacy officer erases a bank line's text from the vault"


def _install_pii(r: dict[str, StepResult]) -> tuple[bool, str]:
    found = _last_json(r[_DEV_INSTALL].output, _PII_LINE)
    if found is None:
        return False, "no CLOSE_PII line from the install's verify"
    return bool(found.get("ok")), (
        f"close-test: the key in its own scope {found.get('key')}, the jobs may read it {found.get('jobs_read')}, "
        f"the app may not {found.get('app_cannot')}, the vault there {found.get('vault')}"
    )


def _install_vault(r: dict[str, StepResult]) -> tuple[bool, str]:
    found = _last_json(r[_DEV_INSTALL].output, _VAULT_LINE)
    if found is None:
        return False, "no CLOSE_VAULT_CHECK line from the install's checks"
    ok = found.get("revealed") == 1 and found.get("found_again") is True
    return ok, f"close-test: a landed {found.get('column')} revealed, and found again by part of its value"


def _adr_11d(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0027-tokenized-personal-data.md"
    found = adr.exists() and "Status: proposed with Stage 11d" in adr.read_text(encoding="utf-8")
    return found, "ADR-0027" if found else "ADR-0027 is missing"


_11D_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Personal values leave the generator, and land, as tokens: no clear value in a landing table, the answer key "
        "or the break log; every token is in the vault for its row's scope, once, when the run ends; another key "
        "gives other tokens and the same books",
        lambda _: _combine(
            _tests(
                "unit",
                "test_no_personal_value_leaves_the_generator_in_clear",
                "test_every_token_is_in_the_vault_for_the_scope_of_its_row",
                "test_another_key_gives_other_tokens_and_the_same_books",
                "test_a_sink_gets_every_tokens_vault_row_once_by_the_end_of_the_run",
                at_least=4,
            ),
            _tests("spark", "test_the_lake_holds_personal_values_only_in_the_vault"),
        ),
    ),
    (
        "A token is HMAC-SHA256 under the install's key in one domain for every column, null and empty kept, free "
        "text keeping only the providers' names, identity keys re-keyed; the shared vectors hold",
        lambda _: _tests("unit", "test_personal::", at_least=10),
    ),
    (
        "Matching and the books are unchanged: every template family still scores perfectly, the journal engine "
        "equals its oracle, and only the two digests that carry a payout's identity were pinned again",
        lambda _: _tests(
            "reference",
            "test_every_template_family_scores_perfectly",
            "test_tiny_decisions_match_the_golden_digests",
            "test_the_engine_books_what_the_oracle_books",
            "test_the_sample_books_match_the_golden_digest",
            at_least=7,
        ),
    ),
    (
        "An erasure deletes a person's vault rows in every scope and leaves their tokens in the books; the files that "
        "held the values go at the vacuum, and the log never held them; a fenced or malformed erasure deletes nothing",
        lambda _: _tests("spark", "test_pii_erase::", at_least=4),
    ),
    (
        "Reveal and search need pii.read in the scope asked and find only its tokens; a refusal is audited; every "
        "reveal and search is audited with tokens before its answer, never a value or the searched text; an erasure is "
        "a privacy officer's at GLOBAL, in turn, settled from the job's result",
        lambda _: _combine(
            _tests("app", "test_personal_data::", at_least=7), _tests("app", "test_authorization_matrix")
        ),
    ),
    (
        "The vault lookup on Spark Connect and on the SQL warehouse reads the current version, with tokens, scope and "
        "the searched value as parameters, and nothing for a lake without the vault",
        lambda _: _combine(
            _tests("platform", "test_vault_spark::", at_least=3),
            _tests(
                "platform",
                "test_a_reveal_is_one_read_of_the_current_vault",
                "test_a_search_keeps_the_searched_value_out_of_the_statement",
                "test_the_vault_refuses_a_bad_request_before_reading",
                "test_a_vault_not_written_yet_reveals_nothing",
                at_least=4,
            ),
        ),
    ),
    (
        "The key is the jobs' alone: locally their own env file; on Databricks a scope of its own, made before data "
        "lands, that the jobs' principal may read and the app's may not (close-test's verify)",
        lambda r: _combine(
            _install_pii(r),
            _tests(
                "unit",
                "test_only_the_jobs_get_the_personal_data_key",
                "test_the_personal_data_key_is_made_once_in_its_own_scope_for_the_jobs_to_read",
                "test_verify_holds_the_key_to_the_jobs_and_away_from_the_app",
                at_least=3,
            ),
        ),
    ),
    (
        "On a clean install, a landed token is revealed through the SQL warehouse in its row's entity, and found "
        "again by part of its value",
        _install_vault,
    ),
    (
        "The UI's personal-data page, in the browser suite with axe: a viewer finds a seller's tokens and reveals one; "
        "a privacy officer erases a token",
        lambda _: _browser_tests(PII_VIEWER_TEST, PII_ERASURE_TEST),
    ),
    ("ADR-0027 records 11d's decisions; the threat model holds T40 fixed and T44 to T47", _adr_11d),
]


def _gate_11d() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (11c): {name}", check)
        for name, check in GATES["11c"].criteria
    ]
    install = ["bash", "tools/clean_install_check.sh", "test"]
    drill = [*RUN, "python", "tools/databricks_drill.py", "run"]
    return Gate(
        number="11d",
        title="Stage 11d: personal data, tokenized where it lands",
        steps=[*_10c_steps("11d"), (_DEV_INSTALL, install, 0), (_DEV_DRILL, drill, 0)],
        criteria=[*_11D_CRITERIA, *regression],
    )


GATES["11d"] = _gate_11d()


# ---------------------------------------------------------------------------------------------- Stage 12a

_LOAD = "load test: a close's mix for 10,000 people, from beside the app on the stack's network"
_LOAD_LINE = re.compile(r"^LOAD_RESULT (\{.*\})$")
LOAD_BUDGET = REPO / "tools" / "load_budget.json"


def _load_result(r: dict[str, StepResult]) -> dict[str, Any] | None:
    return _last_json(r[_LOAD].output, _LOAD_LINE)


def _load(r: dict[str, StepResult]) -> tuple[bool, str]:
    found = _load_result(r)
    if found is None:
        return False, "no LOAD_RESULT line from the load test"
    budget = json.loads(LOAD_BUDGET.read_text(encoding="utf-8")) if LOAD_BUDGET.exists() else {}
    ops = found.get("operations", {})
    slowest = max(ops.items(), key=lambda kv: kv[1]["p95"], default=("none", {"p95": 0}))
    ok = (
        found.get("people") == 10_000
        and found.get("server_errors") == 0
        and found.get("transport_errors") == 0
        and found.get("busy_without_retry_after") == 0
        and not found.get("over_budget")
        and bool(budget)
        and set(budget) - {"_about"} <= set(ops)
    )
    return ok, (
        f"{found.get('people')} people, {found.get('clients')} clients, {found.get('requests')} requests in "
        f"{found.get('seconds')} s ({found.get('throughput_rps')}/s): {found.get('server_errors')} server errors, "
        f"{found.get('busy')} busy answers ({found.get('busy_without_retry_after')} without Retry-After); the slowest "
        f"p95 {slowest[0]} {slowest[1]['p95']} ms; over budget: {found.get('over_budget') or 'none'}"
    )


def _load_chain(r: dict[str, StepResult]) -> tuple[bool, str]:
    found = _load_result(r)
    chain = (found or {}).get("chain", {})
    return bool(
        chain.get("ok")
    ), f"{chain.get('events')} events verified after the load test, head {chain.get('head_seq')}"


_12A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The load test at 10,000 people: no 500s, every 503 carries Retry-After, and each operation's p95 is within "
        "the budget set from the first baseline (tools/load_budget.json)",
        _load,
    ),
    (
        "Each new index serves its query, shown by the planner (sequential scans priced out); who holds a role reads "
        "its entity's assignments only, on 20,000 seeded",
        lambda _: _tests("app", "test_scale_indexes::", at_least=33),  # 31 hot queries, an audit window, role holders
    ),
    (
        "Backpressure: an exhausted pool answers 503 with Retry-After within its wait, a busy or unreachable read path "
        "anywhere answers the same, the warehouse waits for a slot and not the statement's timeout, and the handlers' "
        "threads are a setting",
        lambda _: _combine(
            _tests("app", "test_backpressure::", at_least=5),
            _tests("platform", "test_a_busy_warehouse_answers_after_its_slot_wait_not_the_statements_timeout"),
            _tests("app", "test_one_workbook_is_read_at_a_time"),
        ),
    ),
    (
        "An install is sized within Lakebase's documented limits: its range, its app's size and instances, and pools "
        "that fit the connections Lakebase accepts",
        lambda _: _tests("unit", "test_databricks_sizing::", at_least=26),
    ),
    (
        "The scheduler's work grows with what is due, not with history: a tick's statements are the same for one "
        "waiting journal or five, only the latest reminder is written, a made recurring journal costs no rate lookup; "
        "the purges loop until done and take only what is past its retention",
        lambda _: _combine(
            _tests(
                "app",
                "test_a_ticks_statements_do_not_grow_with_what_waits",
                "test_reminders_and_escalation",
                "test_an_auto_approved_recurring_journal_converts_when_its_rate_is_published",
                at_least=3,
            ),
            _tests("app", "test_housekeeping::", at_least=3),
        ),
    ),
    (
        "Every list is paged or bounded by its parent (the route inventory), pages hold their order and their cursors "
        "only their own list and person, and the UI pages them",
        lambda r: _combine(
            _tests("app", "test_every_list_is_paged_or_bounded_by_its_parent"),
            _tests("app", "test_paging::", "test_paging_rows_returns_the_callers_rows_exactly_once", at_least=9),
            _vitest(r, at_least=45),
        ),
    ),
    (
        "The audit chain verifies after the load test, and the chain function's hashes equal the Python verifier's, "
        "appended in one statement",
        lambda r: _combine(
            _load_chain(r),
            _tests(
                "app",
                "test_the_pieces_around_the_time_and_position_are_the_records_canonical_json",
                "test_a_commit_appends_its_events_in_one_statement",
                "test_payloads_round_trip_exactly",
                at_least=5,
            ),
        ),
    ),
]


def _12a_steps(stage: str) -> list[tuple[str, list[str], int]]:
    """Every 11d step, and the load test on the stack after the browser suite (inside the stack's phase)."""
    steps: list[tuple[str, list[str], int]] = []
    for step in [
        *_10c_steps(stage),
        (_DEV_INSTALL, ["bash", "tools/clean_install_check.sh", "test"], 0),
        (_DEV_DRILL, [*RUN, "python", "tools/databricks_drill.py", "run"], 0),
    ]:
        steps.append(step)
        if step[0] == _UI_BROWSERS:
            steps.append((_LOAD, ["make", "load-test"], 0))
    return steps


def _gate_12a() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (11d): {name}", check)
        for name, check in GATES["11d"].criteria
    ]
    return Gate(
        number="12a",
        title="Stage 12a: one install for 10,000 people",
        steps=_12a_steps("12a"),
        criteria=[*_12A_CRITERIA, *regression],
    )


GATES["12a"] = _gate_12a()

# ---------------------------------------------------------------------------------------------- Stage 13a
_IDENTITY_CHECKS: Final = (
    "user authorization is on, with its default scopes",
    "the identity endpoint gives a person's groups as the app reads them",
    "app role can't delete group grants or write who holds a role",
)
_GROUPS_SCHEMA: Final = "0019"  # 13a's migration: the group grants and their rules


def _schema_at_head(checks: dict[str, Any], since: str) -> bool:
    """The deployed migration job found Lakebase at its code's head (the check is named after it), and that head is
    ``since`` or later: close-dev runs whatever was last deployed there, which a gate doesn't redeploy."""
    heads = {name.removeprefix("schema at "): ok for name, ok in checks.items() if name.startswith("schema at ")}
    return bool(heads) and all(heads.values()) and min(heads) >= since


def _dev_identity(r: dict[str, StepResult]) -> tuple[bool, str]:
    """Gate 13a, item 6: what the dev workspace proves without a person signing in through a browser, and how many
    people's groups the app has read there with their own tokens (none until someone signs in: the owner's)."""
    step = r[_DEV_WORKSPACE]
    lines = [ln for ln in step.output.splitlines() if ln.startswith("CLOSE_DEV_VERIFY ")]
    if not lines:
        return False, "no CLOSE_DEV_VERIFY line (is DATABRICKS_HOST set, and the app deployed?)"
    data = json.loads(lines[-1].split(" ", 1)[1])
    checks = data.get("checks", {})
    missing = [name for name in _IDENTITY_CHECKS if not checks.get(name)]
    if not _schema_at_head(checks, _GROUPS_SCHEMA):
        missing.append(f"schema at its head, {_GROUPS_SCHEMA} or later")
    read = data.get("memberships_read")
    seen = "none yet: a person signs in through a browser for that" if not read else f"{read} (read through the app)"
    total = len(_IDENTITY_CHECKS) + 1
    detail = (
        f"{total - len(missing)}/{total} identity checks passed"
        f"{f' (failed: {missing})' if missing else ''}; people whose groups close-dev has read with their own "
        f"tokens: {seen}"
    )
    return step.ok and not missing, detail


def _adr_13a(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0028-roles-granted-to-groups.md"
    model = (REPO / "docs/security/threat-model.md").read_text(encoding="utf-8")
    recorded = adr.exists() and "Status: proposed with Stage 13a" in adr.read_text(encoding="utf-8")
    threats = all(f"| T{n} |" in model for n in range(48, 52))
    return recorded and threats, (
        f"ADR-0028 {'records' if recorded else 'does not record'} 13a's decisions; the threat model "
        f"{'has' if threats else 'lacks'} T48 to T51"
    )


_13A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A group's grant gives its members the role in its scope, and revoking it takes the role away at their next "
        "request; the authorization matrix holds with every role held through a group, and on the stack",
        lambda _: _combine(
            _tests(
                "app",
                "test_a_groups_grant_gives_its_members_the_role_in_its_scope_and_revoking_takes_it",
                "test_authorization_matrix_through_groups",
                at_least=2,
            ),
            _tests("e2e", "test_a_groups_grant_reaches_its_member_until_it_is_revoked"),
        ),
    ),
    (
        "Separation of duties counts roles held through groups: nobody approves their own journal with a group's "
        "role, grants a role to a group they are in, or grants one while their own groups are unknown",
        lambda _: _combine(
            _tests(
                "app",
                "test_separation_of_duties_counts_roles_held_through_groups",
                "test_nobody_grants_a_role_to_their_own_group_or_without_known_groups",
                "test_separation_of_duties_waits_for_groups_read_just_now",
                at_least=3,
            ),
            _tests("e2e", "test_nobody_grants_a_role_to_their_own_group"),
        ),
    ),
    (
        "The cache fails closed: a person's groups are read again after their time, a failed read stands only so "
        "long (never past the database's day), a token naming someone else gives none, and without a token a person "
        "holds only their own grants; the stack reads them with the proxy's token from the emulator",
        lambda _: _combine(
            _tests(
                "app",
                "test_groups_are_read_again_after_their_time_and_a_failed_read_stands_only_so_long",
                "test_without_a_token_a_person_holds_only_their_own_grants",
                "test_group_windows_stay_within_what_the_database_counts",
                "test_a_read_is_kept_only_until_its_own_time_and_a_slower_read_never_overwrites_a_newer",
                "test_a_refused_token_is_that_persons_and_does_not_back_off_everyone",
                at_least=9,
            ),
            _tests("e2e", "test_a_persons_groups_are_read_with_their_token"),
            _tests("emulator", "test_the_identity_endpoint_gives_a_dev_users_groups_for_their_token"),
        ),
    ),
    (
        "Reminders and approvers find people who hold a role through a group",
        lambda _: _tests("app", "test_reminders_find_people_who_hold_a_role_through_a_group"),
    ),
    (
        "Access reviews keep or revoke group grants, with the members the app knows of, and closing a review revokes "
        "what it marked; the new writes replay exactly",
        lambda _: _combine(
            _tests("app", "test_an_access_review_keeps_or_revokes_group_grants"),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
        ),
    ),
    (
        "On the dev workspace: close-dev has user authorization on with its default scopes, the identity endpoint "
        "gives a person's groups as the app reads them, and Lakebase is at its head, 0019 (the group grants' rules) "
        "or later. That the proxy forwards a person's token, and their groups are read through the app, needs a "
        "browser sign-in (the owner's): the detail counts the people read",
        _dev_identity,
    ),
    (
        "In the browser suite: a group granted a role, a member acting with it, the grant revoked; Home shows where "
        "each of a person's roles comes from",
        lambda r: _combine(
            _browser_tests(
                "an administrator grants a role to a group, a member acts with it, and the grant is revoked"
            ),
            _browsers(r, {"chromium": 39, "firefox": 12, "webkit": 12}),
            _vitest(r, at_least=47),
        ),
    ),
    ("ADR-0028 records 13a's decisions, and the threat model covers groups (T48 to T51)", _adr_13a),
]


def _gate_13a() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (12a): {name}", check)
        for name, check in GATES["12a"].criteria
    ]
    return Gate(
        number="13a",
        title="Stage 13a: roles granted to groups",
        steps=_12a_steps("13a"),
        criteria=[*_13A_CRITERIA, *regression],
    )


GATES["13a"] = _gate_13a()


# ---------------------------------------------------------------------------------------------- Stage 13c
def _dev_directory(r: dict[str, StepResult]) -> tuple[bool, str]:
    """Gate 13c, item 5: whether close-dev's identity may read the workspace's users, as the app recorded it at its
    last start (its scan runs then), reported by verify. Either answer passes: it is a finding, and without the
    permission only dormant people are found."""
    step = r[_DEV_WORKSPACE]
    lines = [ln for ln in step.output.splitlines() if ln.startswith("CLOSE_DEV_VERIFY ")]
    if not lines:
        return False, "no CLOSE_DEV_VERIFY line (is DATABRICKS_HOST set, and the app deployed?)"
    found = json.loads(lines[-1].split(" ", 1)[1]).get("directory")
    if not found:
        return False, "close-dev has not recorded whether it may read the workspace's users (it does as it starts)"
    may = "may" if found.get("readable") else "may not"
    return (
        step.ok,
        f"close-dev {may} read the workspace's users ({found.get('users')} read, at {found.get('checked_at')})",
    )


def _adr_13c(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0029-leavers.md"
    model = (REPO / "docs/security/threat-model.md").read_text(encoding="utf-8")
    recorded = adr.exists() and "Status: proposed with Stage 13c" in adr.read_text(encoding="utf-8")
    threat = "| T52 |" in model
    return recorded and threat, (
        f"ADR-0029 {'records' if recorded else 'does not record'} 13c's decisions; the threat model "
        f"{'has' if threat else 'lacks'} T52"
    )


_13C_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A person's last sign-in day is kept, written once a day per person and instance, and a request clears a mark "
        "that the workspace listed them as gone",
        lambda _: _tests("app", "test_a_persons_last_sign_in_day_is_kept_once_a_day_and_a_request_clears_a_gone_mark"),
    ),
    (
        "Dormant and gone people are found among those with grants of their own: the workspace's users read with the "
        "app's own identity (the SDK's paging, on the emulator and on the stack), each person the list leaves out "
        "looked up on their own and not marked on a day they were seen, an empty list or a mass marking refused, and "
        "without the users only dormant people; the settings are bounded",
        lambda _: _combine(
            _tests(
                "app",
                "test_the_scan_marks_people_the_workspace_lists_as_inactive_or_not_at_all_and_clears_them",
                "test_a_scan_that_would_mark_too_many_marks_nobody",
                "test_without_the_workspaces_users_only_dormant_people_are_found",
                "test_a_grant_never_used_becomes_dormant_after_the_days",
                "test_leaver_settings_are_bounded",
                "test_the_guard_lets_one_go_and_never_all_of_two_or_more",
                "test_a_person_unlisted_on_a_day_they_were_seen_or_found_on_their_own_is_never_marked",
                at_least=14,
            ),
            _tests("emulator", "test_the_app_reads_the_workspaces_users_with_its_own_identity"),
            _tests(
                "e2e",
                "test_the_app_reads_the_workspaces_users_with_its_own_identity",
                "test_a_person_the_workspace_lists_as_gone_is_marked_until_listed_again",
                at_least=3,
            ),
        ),
    ),
    (
        "The access page and access reviews mark them (dormant, inactive or not in the workspace), with the groups the "
        "app last read for them",
        lambda _: _tests("app", "test_lists_and_reviews_say_who_has_left_with_the_groups_last_read"),
    ),
    (
        "Who holds a role skips people the workspace says are gone, so reminders and approver lists don't count them",
        lambda _: _tests("app", "test_who_holds_a_role_skips_people_the_workspace_says_are_gone"),
    ),
    (
        "On the dev workspace: whether the app's identity may read the workspace's users is recorded and reported",
        _dev_directory,
    ),
    (
        "In the browser suite: a person the workspace deactivated, marked on the access page and their grant "
        "revoked; the leaver tags' wording",
        lambda r: _combine(
            _browser_tests("a person the workspace deactivated is marked on the access page, and their grant revoked"),
            _browsers(r, {"chromium": 40, "firefox": 12, "webkit": 12}),
            _vitest(r, at_least=49),
        ),
    ),
    (
        "Evidence: a period's pack carries the groups' grants in its entity or global, their review items, and the "
        "access events of no one entity (global grants, people found gone)",
        lambda _: _tests("app", "test_the_pack_holds_the_period_of_its_entity_and_its_manifest_checks_every_file"),
    ),
    ("ADR-0029 records 13c's decisions, and the threat model covers leavers (T52)", _adr_13c),
]


def _gate_13c() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (13a): {name}", check)
        for name, check in GATES["13a"].criteria
    ]
    return Gate(
        number="13c",
        title="Stage 13c: leavers, found as dormant or gone and decided by a reviewer",
        steps=_12a_steps("13c"),
        criteria=[*_13C_CRITERIA, *regression],
    )


GATES["13c"] = _gate_13c()


# ---------------------------------------------------------------------------------------------- Stage 14a
# The screens 14a moved onto Mantine and AG Grid (ADR-0030), with the shared pieces they are built from.
_MOVED_14A: Final = (
    "src/app/Shell.tsx",
    "src/app/theme.tsx",
    "src/components/common.tsx",
    "src/components/Pager.tsx",
    "src/pages/Home.tsx",
    "src/pages/approvals/Approvals.tsx",
    "src/pages/batches/BatchesPage.tsx",
    "src/pages/batches/BatchDetail.tsx",
    "src/pages/journals/ImportPage.tsx",
    "src/pages/journals/JournalDetail.tsx",
    "src/pages/journals/JournalEditor.tsx",
    "src/pages/journals/JournalList.tsx",
    "src/pages/journals/JournalTable.tsx",
    "src/pages/journals/RecurringPage.tsx",
)


def _moved_14a(_: dict[str, StepResult]) -> tuple[bool, str]:
    """14a's screens use no Carbon component (its icons stay, approved, until an icon set is chosen); theme.tsx keeps
    Carbon's theme for the pages 14b and 14c move."""
    still = [
        name
        for name in _MOVED_14A
        if name != "src/app/theme.tsx" and '"@carbon/react"' in (REPO / "frontend" / name).read_text(encoding="utf-8")
    ]
    return not still, (
        f"{len(_MOVED_14A) - 1} screens and shared pieces on Mantine and AG Grid"
        if not still
        else f"still on Carbon's components: {', '.join(still)}"
    )


def _brand_14a(r: dict[str, StepResult]) -> tuple[bool, str]:
    brand = REPO / "frontend/src/app/brand.ts"
    tests = REPO / "frontend/src/app/brand.test.ts"
    text = brand.read_text(encoding="utf-8") if brand.exists() else ""
    defined = 'PRODUCT = "Closewise"' in text and "STATUS_COLOURS" in text and "cssVariables" in text
    tested = tests.exists() and "reads white text on every filled colour" in tests.read_text(encoding="utf-8")
    return _combine(
        (
            defined and tested,
            f"brand.ts {'defines' if defined else 'lacks'} the brand, the status colours and the "
            f"contrast variables; brand.test.ts {'holds' if tested else 'does not hold'} every colour to AA",
        ),
        _vitest(r, at_least=56),
    )


def _adr_14a(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0030-closewise-design-system.md"
    recorded = adr.exists() and "Status: proposed with Stage 14a" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0030 {'records' if recorded else 'does not record'} 14a's decisions"


_14A_BROWSER: Final = (
    "@smoke a preparer sees their navigation and home page, with no accessibility findings",
    "someone without access to journals sees only the home page",
    "the theme follows the user's choice, and is kept",
    "@smoke a preparer writes a journal in the editor, saves it and submits it",
    "the editor says what to fix, and the server's refusal shows on the page",
    "the list filters by status and by the preparer",
    "@smoke an approver approves a journal from the inbox",
    "rejecting needs a reason, and the preparer reads it in the history",
    "a journal someone else changed says so, and offers a reload",
    "@smoke amounts are shown to the last digit",
    "a preparer batches two drafts and an approver approves them together",
    "a rejected batch sends every journal back as a draft",
    "a preparer imports a file of journals, all of them together @smoke",
    "a file with problems creates nothing and says where each one is @smoke",
    "@smoke a preparer sees the recurring journals with their schedules",
    "a hovered row's links keep their contrast",
)

_14A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Closewise's brand is defined once (the palette, the status colours, light and dark from the same tokens), "
        "and every colour the theme puts text in reads at WCAG AA, held by unit tests",
        _brand_14a,
    ),
    (
        "14a's screens (the shell, Home, and Journal Entry: journals, the editor, approvals, batches, imports, "
        "recurring journals) and the shared pieces are on Mantine and AG Grid, with no Carbon component left in them",
        _moved_14a,
    ),
    (
        "The browser suite on the moved screens, with axe on each: the navigation by module, the theme, the journal's "
        "life from the editor to approval, the grid's filters, batches, imports, recurring journals, and a hovered "
        "row's contrast read from the screen; the smoke flows in Firefox and WebKit",
        lambda r: _combine(
            _browser_tests(*_14A_BROWSER),
            _browsers(r, {"chromium": 40, "firefox": 12, "webkit": 12}),
        ),
    ),
    (
        "The bundle budget: the shell's JavaScript within 250 KiB gzipped; the grid loads with the pages that use it",
        _budget,
    ),
    ("ADR-0030 records 14a's decisions", _adr_14a),
]


def _gate_14a() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (13c): {name}", check)
        for name, check in GATES["13c"].criteria
    ]
    return Gate(
        number="14a",
        title="Stage 14a: Closewise's design system, the shell, and Journal Entry in the new design",
        steps=_12a_steps("14a"),
        criteria=[*_14A_CRITERIA, *regression],
    )


GATES["14a"] = _gate_14a()


# ---------------------------------------------------------------------------------------------- Stage 14b
# The close's screens 14b moved onto Mantine and AG Grid (ADR-0030).
_MOVED_14B: Final = (
    "src/components/PeoplePicker.tsx",
    "src/pages/close/ChecklistPage.tsx",
    "src/pages/close/FluxPage.tsx",
    "src/pages/close/PeriodsPage.tsx",
    "src/pages/close/ReconciliationPage.tsx",
    "src/pages/close/ReconciliationsPage.tsx",
    "src/pages/ledger/LedgerLinesPage.tsx",
    "src/pages/ledger/LedgerPage.tsx",
    "src/pages/ledger/TieOutsPage.tsx",
    "src/pages/admin/RunsPage.tsx",
)


def _moved_14b(_: dict[str, StepResult]) -> tuple[bool, str]:
    still = [name for name in _MOVED_14B if '"@carbon/react"' in (REPO / "frontend" / name).read_text(encoding="utf-8")]
    return not still, (
        f"{len(_MOVED_14B)} screens and shared pieces on Mantine and AG Grid"
        if not still
        else f"still on Carbon's components: {', '.join(still)}"
    )


_14B_BROWSER: Final = (
    "@smoke the controller sees an entity's periods and the moves each allows",
    "the controller downloads a period's evidence pack, one ZIP",
    "@smoke the board shows a period's tasks by status, and a task its history",
    "a preparer marks a close task prepared on the board",
    "the flux review shows each account's change and what still needs explaining",
    "the ledger shows September's balances and drills down to an account's posted lines",
    "@smoke a period's reconciliations are counted by status and risk",
    "the controller generates a period's reconciliations and reads every GL balance",
    "a high-risk reconciliation goes from its preparer through review to approval",
    "the controller computes the supporting balances, and a computed reconciliation reads them",
    "a controller reads the ERP tie-out, the ERP's uploads and the posting tie-out",
    "a preparer doesn't see the tie-outs",
    "a controller sees the entity's journaling and posting runs",
)

_14B_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The close's screens (periods, the checklist board, flux, account reconciliations, the ledger and its lines, "
        "the tie-outs, runs) and the people picker are on Mantine and AG Grid, with no Carbon component left in them",
        _moved_14b,
    ),
    (
        "The browser suite on the close's screens, with axe on each: a period's moves and evidence pack, the board and "
        "a task prepared, the flux review, the ledger's drill-down and roll-forward, a reconciliation from preparer to "
        "approval and the supporting balances, the tie-outs and the runs; the periods offered read from the dropdown, "
        "so a stack that has them never skips",
        lambda r: _combine(
            _browser_tests(*_14B_BROWSER),
            _browsers(r, {"chromium": 40, "firefox": 12, "webkit": 12}),
        ),
    ),
]


def _gate_14b() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (14a): {name}", check)
        for name, check in GATES["14a"].criteria
    ]
    return Gate(
        number="14b",
        title="Stage 14b: the close's screens in the new design",
        steps=_12a_steps("14b"),
        criteria=[*_14B_CRITERIA, *regression],
    )


GATES["14b"] = _gate_14b()


# ---------------------------------------------------------------------------------------------- Stage 14c
_MOVED_14C: Final = (
    "src/pages/admin/AccessPage.tsx",
    "src/pages/admin/AccessReviewsPage.tsx",
    "src/pages/admin/AuditPage.tsx",
    "src/pages/admin/ConfigEditor.tsx",
    "src/pages/admin/ConfigurationPage.tsx",
    "src/pages/admin/ConfigurationsPage.tsx",
    "src/pages/admin/DelegationsPage.tsx",
    "src/pages/admin/GroupGrants.tsx",
    "src/pages/admin/Leavers.tsx",
    "src/pages/admin/PersonalDataPage.tsx",
    "src/pages/SignedOut.tsx",
)


def _carbon_gone(_: dict[str, StepResult]) -> tuple[bool, str]:
    """14c: no screen uses a Carbon component, the package and Sass are gone, and Carbon's stylesheet with them."""
    front = REPO / "frontend"
    users = [
        str(path.relative_to(front))
        for path in sorted((front / "src").rglob("*.ts*"))
        if '"@carbon/react"' in path.read_text(encoding="utf-8")
    ]
    manifest = json.loads((front / "package.json").read_text(encoding="utf-8"))
    packages = {**manifest.get("dependencies", {}), **manifest.get("devDependencies", {})}
    left = [name for name in ("@carbon/react", "sass") if name in packages]
    scss = (front / "src/styles/index.scss").exists()
    ok = not users and not left and not scss
    detail = (
        f"{len(_MOVED_14C)} more screens on Mantine; no file imports @carbon/react; the package and Sass removed"
        if ok
        else f"still on Carbon: {users or '-'}; packages {left or '-'}; index.scss {'present' if scss else 'gone'}"
    )
    return ok, detail


def _adr_14c(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = (REPO / "docs/adr/0030-closewise-design-system.md").read_text(encoding="utf-8")
    model = (REPO / "docs/security/threat-model.md").read_text(encoding="utf-8")
    recorded = "## Extended with Stage 14c" in adr
    threat = "nonce" in next((line for line in model.splitlines() if line.startswith("| T05 |")), "")
    return recorded and threat, (
        f"ADR-0030 {'records' if recorded else 'does not record'} 14c's decisions; the threat model's T05 "
        f"{'names' if threat else 'does not name'} the nonce"
    )


_14C_BROWSER: Final = (
    "a template goes from draft to active and is retired, with two people",
    "an administrator grants a role to a colleague found by name, and revokes it",
    "an administrator grants a role to a group, a member acts with it, and the grant is revoked",
    "a person the workspace deactivated is marked on the access page, and their grant revoked",
    "an administrator opens an access review, and US01's controller keeps a colleague's role, never their own",
    "an approver delegates next year's approvals and ends the delegation",
    "@smoke an auditor reads the audit log and verifies the chain to its head",
    "a personal-data viewer finds a seller's tokens by part of the id and reveals one",
    "a privacy officer erases a bank line's text from the vault",
    "@smoke without a sign-in the page says so",
)

_14C_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Administration (access and group grants, access reviews, delegations, the audit log, personal data, "
        "configurations) and the signed-out page are on Mantine; Carbon's components, its styles and Sass are gone",
        _carbon_gone,
    ),
    (
        "The content security policy still refuses inline styles and scripts: the theme's <style> elements carry the "
        "page's own nonce, a new one each page, and the page is never stored",
        lambda _: _tests("app", "test_each_page_has_a_nonce_of_its_own_and_only_its_styles_are_allowed"),
    ),
    (
        "The browser suite on administration, with axe on each, and no page refused by the content security policy: "
        "a configuration through maker-checker, roles granted to people and groups and revoked, a leaver marked, an "
        "access review, a delegation, the audit chain verified, personal data revealed and erased",
        lambda r: _combine(
            _browser_tests(*_14C_BROWSER),
            _browsers(r, {"chromium": 40, "firefox": 12, "webkit": 12}),
        ),
    ),
    ("ADR-0030 records 14c's decisions, and the threat model names the nonce (T05)", _adr_14c),
]


def _gate_14c() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (14b): {name}", check)
        for name, check in GATES["14b"].criteria
    ]
    return Gate(
        number="14c",
        title="Stage 14c: administration in the new design, and Carbon removed",
        steps=_12a_steps("14c"),
        criteria=[*_14C_CRITERIA, *regression],
    )


GATES["14c"] = _gate_14c()


# ---------------------------------------------------------------------------------------------- Stage 14d
def _typeface_and_icons_14d(_: dict[str, StepResult]) -> tuple[bool, str]:
    """14d: Tabler's icons through one module, Carbon's icon package gone, and Inter self-hosted and named first."""
    front = REPO / "frontend"
    users = [
        str(path.relative_to(front))
        for path in sorted((front / "src").rglob("*.ts*"))
        if "@carbon/" in path.read_text(encoding="utf-8")
    ]
    manifest = json.loads((front / "package.json").read_text(encoding="utf-8"))
    packages = {**manifest.get("dependencies", {}), **manifest.get("devDependencies", {})}
    carbon = sorted(name for name in packages if name.startswith("@carbon/"))
    icons = (front / "src/ui/icons.tsx").read_text(encoding="utf-8")
    brand = (front / "src/app/brand.ts").read_text(encoding="utf-8")
    fonts = sorted(p.name for p in (front / "dist/assets").glob("inter-latin-*.woff2"))
    ok = (
        not users
        and not carbon
        and "@tabler/icons-react" in icons
        and "aria-hidden" in icons
        and '"Inter Variable"' in brand
        and "@fontsource-variable/inter" in packages
        and bool(fonts)
    )
    detail = (
        f"no file imports Carbon, no Carbon package; the icons through src/ui/icons.tsx; Inter named first, "
        f"its fonts built ({', '.join(fonts)})"
        if ok
        else f"Carbon in {users or '-'}, packages {carbon or '-'}; Inter's fonts built: {fonts or 'none'}"
    )
    return ok, detail


_14D_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Carbon is gone, its icons too: the screens use Tabler's icons through one module, decorative unless "
        "labelled; Inter is self-hosted (font-src 'self'), named first in the theme, and built into the UI",
        _typeface_and_icons_14d,
    ),
    (
        "The shell's JavaScript stays within its budget with the new icons, and every UI unit test passes",
        lambda r: _combine(_budget(r), _vitest(r)),
    ),
]


def _gate_14d() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (14c): {name}", check)
        for name, check in GATES["14c"].criteria
    ]
    return Gate(
        number="14d",
        title="Stage 14d: the Inter typeface and Tabler's icons",
        steps=_12a_steps("14d"),
        criteria=[*_14D_CRITERIA, *regression],
    )


GATES["14d"] = _gate_14d()


# ---------------------------------------------------------------------------------------------- Stage 15a
def _adr_15a(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0031-matching-runs.md"
    recorded = adr.exists() and "Status: proposed with Stage 15a" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0031 {'records' if recorded else 'does not record'} 15a's decisions"


_15A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A run continues from the match set's state: every template's first run on tiny, for each entity it covers, "
        "decides what the reference matcher decides (groups, statuses, digest); a rerun of the same inputs writes "
        "nothing; a corrected row breaks its group and is matched again; rows out of scope, gone and put back are "
        "voided and restored; suggestions are kept, or superseded; orphans of an incomplete run are superseded; "
        "items in transit lapse; an item that moved entity, a rejected row and a match set the stand-in can't run "
        "are refused",
        lambda _: _tests("reference", "test_match_run", at_least=60),
    ),
    (
        "The match_ref job on a local lake: its Delta rows equal the plan and its digest the reference matcher's; a "
        "rerun commits nothing to the match set's tables; a correction in Delta is matched again; a run that dies "
        "before its items is completed by the retry from the inputs its first attempt pinned; refusals and a fenced "
        "writer commit no items",
        lambda _: _tests("spark", "test_match_reference", at_least=3),
    ),
    (
        "The app: a run snapshots the match set's and its data sources' active versions, starts the job under "
        "match:<match set>.<entity>, one at a time, and settles with its totals; refusals and failures keep their "
        "reasons; runs are refused before they start without an active version, the entity or matching.run; lists "
        "cover only the caller's entities, by page; the job's parameters render through the bundle",
        lambda _: _tests("app", "test_matching::", at_least=5),
    ),
    (
        "matching.run and matching.read in the authorization matrix (match preparers and controllers run; match "
        "approvers and auditors read), every write replayed by its idempotency key, the migration's runs kept",
        lambda _: _tests(
            "app",
            "test_authorization_matrix",
            "test_every_post_replays_byte_identically",
            "test_up_down_up_is_clean_and_keeps_the_privilege_rules",
            at_least=3,
        ),
    ),
    (
        "On the stack: a match set authored, approved and activated, run through the coordinator and the jobs "
        "emulator, its digest the plan's on the same rows, and a rerun writing nothing",
        lambda _: _tests("e2e", "test_20_matching"),
    ),
    ("ADR-0031 records 15a's decisions", _adr_15a),
]


def _gate_15a() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (14d): {name}", check)
        for name, check in GATES["14d"].criteria
    ]
    return Gate(
        number="15a",
        title="Stage 15a: matching runs, with the stand-in job",
        steps=_12a_steps("15a"),
        criteria=[*_15A_CRITERIA, *regression],
    )


GATES["15a"] = _gate_15a()


# ---------------------------------------------------------------------------------------------- Stage 15c
_15C_BROWSER = (
    "a match preparer reads a match set's rules in words and runs it",
    "a data source and a match set built on screen, approved and activated by a second person, and run",
)


def _adr_15c(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0032-matching-builders.md"
    recorded = adr.exists() and "Status: proposed with Stage 15c" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0032 {'records' if recorded else 'does not record'} 15c's decisions"


_15C_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "One catalog for the builders, from the contracts and for config.read: the landing tables with their columns "
        "and types, the canonical item fields, the rule language's functions and every choice a match set offers; and "
        "the match set library, each visible set with its last run in each of the caller's entities",
        lambda _: _tests(
            "app",
            "test_the_catalog_offers_what_the_contracts_allow",
            "test_the_library_shows_each_visible_match_set",
            at_least=2,
        ),
    ),
    (
        "The rule language in words: its text form reads back every expression of the templates and the default data "
        "sources exactly; conditions, pass rules and timing rules read as sentences; the builders' changes leave a "
        "draft the server reads as the forms show it (sides, kinds, modes, calendars, grouping); an expression that "
        "doesn't read holds saving up until it does or goes; every UI unit test passes",
        lambda r: _vitest(r, at_least=80),
    ),
    (
        "In the browser with axe: the Matching module (the library, a match set's rules in words, Run now, the data "
        "sources, the runs), and a data source and a match set built on screen by an author, approved and activated "
        "by a second person, and run by a match preparer, its totals shown",
        lambda _: _browser_tests(*_15C_BROWSER),
    ),
    (
        "The shell's JavaScript stays within its budget, the Matching module and its builders loaded when opened",
        _budget,
    ),
    ("ADR-0032 records 15c's decisions", _adr_15c),
]


def _gate_15c() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (15a): {name}", check)
        for name, check in GATES["15a"].criteria
    ]
    return Gate(
        number="15c",
        title="Stage 15c: the Matching module and its builders",
        steps=_12a_steps("15c"),
        criteria=[*_15C_CRITERIA, *regression],
    )


GATES["15c"] = _gate_15c()


# ---------------------------------------------------------------------------------------------- Stage 15b-1
def _adr_15b1(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0033-matching-results.md"
    recorded = adr.exists() and "Status: proposed with Stage 15b" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0033 {'records' if recorded else 'does not record'} 15b-1's decisions"


_15B1_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A run writes each item's row with its version's fields, and each group's with its entity and size; rows "
        "written before Stage 15b get them from the next run, once, and a rerun after that writes nothing",
        lambda _: _tests(
            "reference",
            "test_an_items_row_carries_its_versions_fields",
            "test_rows_written_before_stage_15b_get_their_fields",
            at_least=3,
        ),
    ),
    (
        "Migration V012 adds the columns, every registered table matches its contract, and the match_ref job's Delta "
        "rows equal its plan",
        lambda _: _tests(
            "spark", "test_every_registered_table_matches_its_contract", "test_match_reference", at_least=4
        ),
    ),
    (
        "The read path reads stored dates, ints and timestamps as its own types, its executors agreeing; every "
        "queryable column is its table's, read as one of the read path's types",
        lambda _: _combine(
            _tests("platform", "test_stored_dates_ints_and_timestamps"),
            _tests(
                "unit",
                "test_every_queryable_column_is_its_tables_column",
                "test_a_stored_type_is_read_as_its_own_type_only",
                at_least=2,
            ),
        ),
    ),
    (
        "The API: a match set's items a page at a time, filtered and sorted, the first page with the totals of all the "
        "filter finds; its groups, a group's members and an item's moves; matching.read in the entity, and nothing of "
        "another entity",
        lambda _: _tests("app", "test_matching_results", at_least=5),
    ),
    (
        "On the stack: the results read back through the read path are the plan's: every item, the matches as the "
        "plan grouped the items, a group's members and an item's moves",
        lambda _: _tests("e2e", "test_20_matching"),
    ),
    (
        "In the browser with axe: a match set's results after its run, a group with its members and an item with its "
        "moves",
        lambda _: _browser_tests("a match preparer reads a match set's rules in words and runs it"),
    ),
    ("ADR-0033 records 15b-1's decisions", _adr_15b1),
]


def _gate_15b1() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (15c): {name}", check)
        for name, check in GATES["15c"].criteria
    ]
    return Gate(
        number="15b1",
        title="Stage 15b-1: matching results through the read path",
        steps=_12a_steps("15b1"),
        criteria=[*_15B1_CRITERIA, *regression],
    )


GATES["15b1"] = _gate_15b1()

# ---------------------------------------------------------------------------------------------- Stage 15b-2


def _adr_15b2(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0034-matching-commands.md"
    recorded = adr.exists() and "Status: proposed with Stage 15b" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0034 {'records' if recorded else 'does not record'} 15b-2's decisions"


_15B2_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The stand-in applies people's commands first, in order: a suggestion confirmed or rejected, a group "
        "unmatched, items matched by hand within the match set's limits, held and released. A command whose items "
        "changed since is refused whole, and the others still apply; a held item keeps its hold until a person or a "
        "correction moves it; a retry writes the same rows, and replayed commands are refused",
        lambda _: _tests("reference", "test_match_commands::", at_least=10),
    ),
    (
        "The commands' contract: each kind's shape, and the match set's limits for matching by hand (a difference "
        "always waits for a second person)",
        lambda _: _tests("unit", "test_matching_command_contract::", at_least=14),
    ),
    (
        "Migration V013 adds the commands' columns, every registered table matches its contract, and the match_ref "
        "job applies its snapshot's commands through Delta, reporting each outcome in its result line and metrics",
        lambda _: _tests(
            "spark",
            "test_every_registered_table_matches_its_contract",
            "test_peoples_commands_in_the_snapshot_are_applied_first",
            at_least=2,
        ),
    ),
    (
        "The API: a command is checked against the results as they are now; maker-checker with matching.command and "
        "matching.approve, never one's own; a command ready to apply starts a run or waits for the one in progress; "
        "each outcome is recorded when the run settles, a failed run gives its commands back; every POST replays, and "
        "the authorization matrix holds",
        lambda _: _combine(
            _tests("app", "test_matching_commands::", at_least=8),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "On the stack: two matches unmatched, matches by hand across them that a controller approves or declines, "
        "each applied by the next run and read back, the moves naming their commands",
        lambda _: _tests("e2e", "test_peoples_commands_are_applied_by_the_next_run_and_read_back"),
    ),
    (
        "In the browser with axe: suggestions confirmed and rejected, a match by hand and an unmatch that a second "
        "person approves on the approvals page, each applied by the next run and read back",
        lambda _: _browser_tests(
            "people's commands on the results are applied by the next run: confirm, reject, match by hand, unmatch"
        ),
    ),
    (
        "The UI's unit tests: a match by hand's difference and limits figured as the server figures them, and what a "
        "selection of items allows",
        lambda r: _combine(_vitest(r, at_least=91), _vitest_file(r, "src/matching/commands.test.ts")),
    ),
    ("ADR-0034 records 15b-2's decisions", _adr_15b2),
]


def _gate_15b2() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (15b-1): {name}", check)
        for name, check in GATES["15b1"].criteria
    ]
    return Gate(
        number="15b2",
        title="Stage 15b-2: people's commands on matching results",
        steps=_12a_steps("15b2"),
        criteria=[*_15B2_CRITERIA, *regression],
    )


GATES["15b2"] = _gate_15b2()

# ---------------------------------------------------------------------------------------------- Stage 15b-3


def _adr_15b3(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0035-matching-reasons-comments-exceptions.md"
    recorded = adr.exists() and "Status: proposed with Stage 15b" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0035 {'records' if recorded else 'does not record'} 15b-3's decisions"


_15B3_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The stand-in reports the items a match set leaves open past its threshold as exceptions, the oldest first and "
        "at most 1,000, its totals counting them all, and the items a run matched or voided that were neither before; "
        "matched, suggested, held and voided items are no exceptions, and a match set without a threshold has none",
        lambda _: _tests("reference", "test_match_exceptions::", at_least=3),
    ),
    (
        "The match set's contract: its reason codes unique slugs, each for the commands it names; a command that must "
        "give a reason has a code for it; an exception threshold of 1 to 3,650 days",
        lambda _: _tests("unit", "test_a_match_sets_reason_codes_are_unique_and_a_required_reason_has_a_code"),
    ),
    (
        "The API: a command gives one of its match set's reason codes, and one it must give; comments on an item or a "
        "group the results have, by those who command or approve matching, never edited; exceptions kept one per item "
        "as each run settles, a person's resolution of an unchanged item standing; assigned to someone who commands "
        "matching in the entity, looked into, resolved and opened again, each audited; every POST replays, the "
        "authorization matrix holds, and migration 0023 goes down and up again",
        lambda _: _combine(
            _tests("app", "test_matching_review::", at_least=3),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "On the stack: a run finds the items open past a day's threshold as exceptions; one is taken, looked into, "
        "commented on and resolved, and the next run leaves the resolution as it is; a hold must give its reason",
        lambda _: _tests("e2e", "test_exceptions_reasons_and_comments_on_the_stack"),
    ),
    (
        "In the browser with axe: a match set's exceptions and one's own on the Exceptions page, one taken, looked "
        "into, commented on and resolved; a hold that waits for the match set's reason, applied by the next run",
        lambda _: _browser_tests(
            "exceptions past the threshold: one taken, looked into, commented on and resolved; a hold gives a reason"
        ),
    ),
    (
        "The UI's unit tests: a command offered its match set's reasons, and a reason required only while a code is "
        "for the command",
        lambda r: _combine(_vitest(r, at_least=93), _vitest_file(r, "src/matching/commands.test.ts")),
    ),
    ("ADR-0035 records 15b-3's decisions", _adr_15b3),
]


def _gate_15b3() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (15b-2): {name}", check)
        for name, check in GATES["15b2"].criteria
    ]
    return Gate(
        number="15b3",
        title="Stage 15b-3: reason codes, comments and exceptions on matching results",
        steps=_12a_steps("15b3"),
        criteria=[*_15B3_CRITERIA, *regression],
    )


GATES["15b3"] = _gate_15b3()

# ---------------------------------------------------------------------------------------------- Stage 15d


def _adr_15d(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0036-matching-workspace.md"
    recorded = adr.exists() and "Status: proposed with Stage 15d" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0036 {'records' if recorded else 'does not record'} 15d's decisions"


_15D_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The match set's contract: the workspace's columns name each bound side once at most, each column a field the "
        "results carry, once",
        lambda _: _tests("unit", "test_matching_workspace_contract::", at_least=2),
    ),
    (
        "The API: a batch of up to 100 commands, its groups' items read in one call, checked against one read and "
        "made together or not at all, naming each refused command; views their owners', a shared one read in the "
        "entity and sharing held to those who work on matching, changed with their ETag, 50 a person; the library's "
        "counts of what waits; every POST replays, the authorization matrix holds, every list is bounded, migration "
        "0024 goes down and up again",
        lambda _: _combine(
            _tests("app", "test_matching_workspace::", at_least=3),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_every_list_is_paged_or_bounded_by_its_parent"),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "On the stack: three suggestions confirmed in one batch, which the run it starts applies, and the same batch "
        "refused whole again; a view shared, read by another person, changed and removed",
        lambda _: _tests("e2e", "test_suggestions_confirmed_in_one_batch_and_a_shared_view_on_the_stack"),
    ),
    (
        "In the browser with axe: suggestions confirmed and rejected in bulk, each batch applied by the next run; the "
        "workspace's two grids, a match by hand picked across them with each side's picks and the difference shown, "
        "and a view saved, shared and applied again",
        lambda _: _browser_tests(
            "the workspace: suggestions worked in bulk, a match by hand across both grids, and a view saved and applied"
        ),
    ),
    (
        "The UI's unit tests: a side's query from its filters, its columns, each side's picks, a view kept and opened "
        "again, and commands on picked groups naming their items",
        lambda r: _combine(_vitest(r, at_least=101), _vitest_file(r, "src/matching/workspace.test.ts")),
    ),
    ("ADR-0036 records 15d's decisions", _adr_15d),
]


def _gate_15d() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (15b-3): {name}", check)
        for name, check in GATES["15b3"].criteria
    ]
    return Gate(
        number="15d",
        title="Stage 15d: the matching workspace",
        steps=_12a_steps("15d"),
        criteria=[*_15D_CRITERIA, *regression],
    )


GATES["15d"] = _gate_15d()


def _adr_15e1(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0037-uploaded-files-as-data-sources.md"
    recorded = adr.exists() and "Status: proposed with Stage 15e-1" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0037 {'records' if recorded else 'does not record'} 15e-1's decisions"


_15E1_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "An upload data source's contract: its file layout names and types its columns, their headers distinct and "
        "none blank; its identity key names them; its mapping and filter type against the layout and the upload's "
        "entity; only an upload source reads landing.matching_uploads, which the builders don't offer as a table",
        lambda _: _tests("unit", "test_upload_source_contract::", at_least=15),
    ),
    (
        "A run types an upload source's rows by its layout; in each entity the latest upload of a row's identity "
        "wins, and a row uploaded again with another value is its item's next version",
        lambda _: _tests("reference", "test_match_uploads::", at_least=2),
    ),
    (
        "Migration V014 makes landing.matching_uploads, append-only, as its contract says; the upload_ref job writes "
        "an upload's rows once (a retry writes none), refuses an upload whose rows its ingest doesn't show and writes "
        "none fenced; the match_ref job matches an uploaded row with its payout, and a correction breaks the match",
        lambda _: _tests(
            "spark",
            "test_every_registered_table_matches_its_contract",
            "test_upload_reference::",
            at_least=3,
        ),
    ),
    (
        "The API: a file (CSV, or a workbook's first sheet) checked against its source's layout, a header's case and "
        "spaces aside; its rows rejected with why, kept and offered as CSV a spreadsheet won't run; a file with no "
        "row accepted refused; matching.upload to upload; one ingest of a source and entity at a time, settled from "
        "the job's count, and the match sets reading the source run; every POST replays, the authorization matrix "
        "holds, every list is paged, migration 0025 goes down and up again",
        lambda _: _combine(
            _tests("app", "test_matching_uploads::", at_least=3),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_every_list_is_paged_or_bounded_by_its_parent"),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "On the stack: a file uploaded to an upload source lands through the upload_ref job, its bad row kept with "
        "why, and the match set reading the source runs by itself and matches the uploaded row with its payout",
        lambda _: _tests("e2e", "test_an_uploaded_file_lands_and_the_match_set_reading_it_runs_on_the_stack"),
    ),
    (
        "In the browser with axe: an upload data source laid out in the builder, approved by a second person; a file "
        "uploaded on its page, its good row landed and its bad one offered as CSV; a file missing a column refused",
        lambda _: _browser_tests(
            "an upload data source laid out in the builder, and a file uploaded with a rejected row"
        ),
    ),
    (
        "The UI's unit tests: an upload source's columns as the editors read them, a column named from its header, "
        "switching between a landing table and uploads, and a layout's problems as the server finds them",
        lambda r: _combine(_vitest(r, at_least=108), _vitest_file(r, "src/matching/uploads.test.ts")),
    ),
    ("ADR-0037 records 15e-1's decisions", _adr_15e1),
]


def _gate_15e1() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (15d): {name}", check)
        for name, check in GATES["15d"].criteria
    ]
    return Gate(
        number="15e1",
        title="Stage 15e-1: uploaded files as a data source",
        steps=_12a_steps("15e1"),
        criteria=[*_15E1_CRITERIA, *regression],
    )


GATES["15e1"] = _gate_15e1()


def _adr_15e2(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0038-tables-already-in-databricks-as-data-sources.md"
    recorded = adr.exists() and "Status: proposed with Stage 15e-2" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0038 {'records' if recorded else 'does not record'} 15e-2's decisions"


_15E2_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A data source may name a table already in Databricks by its three-part name, typed against the columns "
        "registered for it (whole numbers as bigint, timestamp_ntz as timestamp, floating point never read); one the "
        "app doesn't know is refused; the resolver finds it in the lake's external/ on the stack and by its Unity "
        "Catalog name on Databricks, never in the install's own catalog",
        lambda _: _tests("unit", "test_registered_tables_contract::", at_least=19),
    ),
    (
        "A run reads a registered table at the version it pinned, typed as its snapshot carries the columns; a "
        "snapshot without a table's columns is refused",
        lambda _: _combine(
            _tests("reference", "test_match_registered::", at_least=2),
            _tests("spark", "test_registered_reference::", at_least=2),
        ),
    ),
    (
        "Reading a registered table's columns: on the stack its Delta schema in order (NOT NULL kept), none for a "
        "table that isn't there; on a SQL warehouse the information schema's, the name only as parameters, none for "
        "a table that isn't Delta or the app can't see; a name that isn't three parts, or is in the install's own "
        "catalog, refused before any read; more than 500 columns refused; and the workspace's own information schema "
        "read so, for the read path check's table",
        lambda _: _combine(
            _tests("platform", "test_tables_spark::", at_least=2),
            _tests("workspace", "test_a_registered_tables_columns_come_from_the_information_schema"),
            _tests(
                "platform",
                "test_query_warehouse::test_a_registered_tables_columns",
                "test_query_warehouse::test_a_table_the_app_cant_see",
                "test_query_warehouse::test_a_name_in_the_installs_own_catalog",
                "test_query_warehouse::test_a_table_with_more_columns",
                at_least=4,
            ),
        ),
    ),
    (
        "The API: a platform administrator registers a table (its columns read from the workspace first; 404 for "
        "one the app can't read, 422 for one in the install's own catalog or with no column the rules read), reads "
        "its columns again, and removes one no data source names; anyone who reads configuration lists them, with "
        "their column counts, and reads one with its columns; each step audited, changes need the ETag, which a "
        "registration anew changes; a run's snapshot carries the columns; every POST replays, the authorization "
        "matrix holds, every list is paged or bounded, migration 0026 goes down and up again",
        lambda _: _combine(
            _tests("app", "test_matching_tables::", at_least=4),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_every_list_is_paged_or_bounded_by_its_parent"),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "On the stack: a table in the lake's external/ registered by an administrator, its columns read through the "
        "read path; a data source reads it, and its match set's run, pinned to the table's new version, matches an "
        "appended credit with its payout; the table can't be removed while the data source names it",
        lambda _: _tests("e2e", "test_a_registered_table_is_read_by_a_data_source_and_its_match_set_runs_on_the_stack"),
    ),
    (
        "In the browser with axe: a table registered on its page (a malformed name refused before it is sent, one "
        "that isn't there refused by the server), its columns and which the rules read; the builder offers it beside "
        "the landing tables, with its columns; removed again",
        lambda _: _browser_tests(
            "a table already in Databricks: registered by an administrator, offered in the builder with its columns, "
            "removed"
        ),
    ),
    (
        "The UI's unit tests: a registered table's name checked as the contracts check it, and its columns offered "
        "to the builder with the rules' types, those the rules can't read left out",
        lambda r: _combine(_vitest(r, at_least=111), _vitest_file(r, "src/matching/tables.test.ts")),
    ),
    ("ADR-0038 records 15e-2's decisions", _adr_15e2),
]


def _gate_15e2() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (15e-1): {name}", check)
        for name, check in GATES["15e1"].criteria
    ]
    return Gate(
        number="15e2",
        title="Stage 15e-2: tables already in Databricks as data sources",
        steps=_12a_steps("15e2"),
        criteria=[*_15E2_CRITERIA, *regression],
    )


GATES["15e2"] = _gate_15e2()


def _adr_15e3(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0039-reconciliations-and-journals-from-matching.md"
    recorded = adr.exists() and "Status: proposed with Stage 15e-3" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0039 {'records' if recorded else 'does not record'} 15e-3's decisions"


_15E3_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A matched item carries the day its match cleared, the latest transaction date among its members, and no "
        "other item does; rows written before the items table had the column get theirs from the next run, once; "
        "the stand-in job writes it, and the items table has it after V015",
        lambda _: _combine(
            _tests(
                "reference",
                "test_match_run::test_a_matched_item_carries_when_its_match_cleared",
                "test_match_run::test_rows_written_before_v015",
                at_least=2,
            ),
            _tests("spark", "test_match_reference::", at_least=4),
            _tests("spark", "test_migrations::test_every_registered_table_matches_its_contract"),
        ),
    ),
    (
        "A reconciliation profile's supporting balance may be one side of a match set's items open at the period's "
        "end (negated where the account carries the opposite sign), and names the match set only then; the match set "
        "is saved (active, at activation) and matches in the profile's entities; the read path reads a first page or "
        "a group at a version named, so several reads see one moment",
        lambda _: _combine(
            _tests("unit", "test_reconciliation::test_a_supporting_balance_from_a_match_set"),
            _tests("app", "test_reconciliations::test_profiles_need_accounts_in_the_chart"),
            _tests("platform", "test_query_engine::test_a_first_page_may_read_a_version_named"),
        ),
    ),
    (
        "A refresh reads the side's items open at the period's end and those a match cleared after it, in the "
        "reconciliation's currency (others counted apart), at one version, and records them with the run they come "
        "from; the items are listed at that version to its readers, and no one else; its supporting balance can't be "
        "typed in",
        lambda _: _tests("app", "test_reconciliations_matching::", at_least=3),
    ),
    (
        "Picked items (1 to 100, at the version seen, in one currency, none voided) become one reconciling item on a "
        "reconciliation of the period, by its preparer, or a draft journal from a template with a line each and a "
        "balancing line; each is linked to the items and audited; an item a listed reconciling item or a journal not "
        "cancelled holds is refused until let go, and a reconciliation counting the same match set takes none; every "
        "POST replays, the authorization matrix holds, every list is paged or bounded, migration 0027 goes down and "
        "up again",
        lambda _: _combine(
            _tests("app", "test_matching_handoff::", at_least=3),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_every_list_is_paged_or_bounded_by_its_parent"),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "On the stack: a late credit suggested, then confirmed; the reconciliation of US01's October counts the "
        "payouts open at its end before and after that match, which cleared in November, and lists them; one payout "
        "handed to October's cash reconciliation as a timing item (refused for the one counting it), another to a "
        "draft journal, which is cancelled; each linked to what holds it",
        lambda _: _tests("e2e", "test_a_reconciliation_counts_a_match_sets_items_open_at_its_end"),
    ),
    (
        "In the browser with axe: a reconciliation's match set items read on its page, open and cleared after the "
        "period's end; two payouts picked in the workspace become a timing item on another reconciliation (the one "
        "counting them isn't offered), and a third a draft journal from the standard template",
        lambda _: _browser_tests(
            "a reconciliation reads a match set's open items; picked items become a reconciling item and a draft "
            "journal"
        ),
    ),
    (
        "The UI's unit tests: a period's last day, and the picks' total in their one currency",
        lambda r: _combine(_vitest(r, at_least=113), _vitest_file(r, "src/pages/matching/handoff.test.ts")),
    ),
    ("ADR-0039 records 15e-3's decisions", _adr_15e3),
]


def _gate_15e3() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (15e-2): {name}", check)
        for name, check in GATES["15e2"].criteria
    ]
    return Gate(
        number="15e3",
        title="Stage 15e-3: reconciliations and journals from matching",
        steps=_12a_steps("15e3"),
        criteria=[*_15E3_CRITERIA, *regression],
    )


GATES["15e3"] = _gate_15e3()


def _adr_16a(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0040-journal-builders-and-configuration-bundles.md"
    recorded = adr.exists() and "Status: proposed with Stage 16a" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0040 {'records' if recorded else 'does not record'} 16a's decisions"


_16A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "An approval matrix's routing rule may also ask for a total from an amount in a currency and for header "
        "values; a rule's header column is one its templates have, and its currency one with a threshold, when saved "
        "and when activated; a template keeps the header columns a rule asks for",
        lambda _: _combine(
            _tests("unit", "test_journal_workflow::test_a_rule_may_ask_for_an_amount_and_header_values_too"),
            _tests(
                "app",
                "test_workflow_configs_api::test_routing_rules_name_header_columns_their_templates_have_and_"
                "currencies_with_thresholds",
            ),
            _tests("app", "test_workflow_configs_api::", at_least=9),
        ),
    ),
    (
        "An export is the active versions of the kinds asked for that the caller may read, each with its content's "
        "hash, under one hash, in the order an import makes them, and is audited; an import checks every hash, then "
        "makes a draft of each changed item as its author would (dated after the active version), all or nothing, "
        "and skips the unchanged; a dry run makes nothing; an auditor can't import, nor anyone send more than 500 "
        "items or 5 MiB",
        lambda _: _tests("app", "test_config_bundles::", at_least=3),
    ),
    (
        "Every POST replays (the import included), the authorization matrix holds, every list is paged or bounded "
        "(the export by its kinds), and the UI offers every kind of configuration the API serves",
        lambda _: _combine(
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_every_list_is_paged_or_bounded_by_its_parent"),
            _tests("unit", "test_ui_configuration_kinds::test_the_ui_offers_every_kind_the_api_serves"),
        ),
    ),
    (
        "In the browser with axe: a journal template built on screen, with a header column of allowed values, and "
        "the approval matrix's next version given a rule for that template and value at three levels, each through "
        "maker-checker",
        lambda _: _browser_tests("a template and an approval matrix rule built on screen, each through maker-checker"),
    ),
    (
        "In the browser with axe: the journal templates exported to a file, and that file's import checked against "
        "this install (nothing differs); a file that isn't a bundle refused",
        lambda _: _browser_tests("configuration exported to a file, and an import of it checked against this install"),
    ),
    (
        "The UI's unit tests: the builders read a whole template or matrix back as it is (amounts exact), fill in "
        "the contract's defaults, and tell a column's, a rule's and a threshold's problem before the server does",
        lambda r: _combine(_vitest(r, at_least=118), _vitest_file(r, "src/journals/specs.test.ts")),
    ),
    ("ADR-0040 records 16a's decisions", _adr_16a),
]


def _gate_16a() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (15e-3): {name}", check)
        for name, check in GATES["15e3"].criteria
    ]
    return Gate(
        number="16a",
        title="Stage 16a: journal builders and configuration bundles",
        steps=_12a_steps("16a"),
        criteria=[*_16A_CRITERIA, *regression],
    )


GATES["16a"] = _gate_16a()


def _adr_16b1(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0041-journal-rules.md"
    recorded = adr.exists() and "Status: proposed with Stage 16b-1" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0041 {'records' if recorded else 'does not record'} 16b-1's decisions"


_16B1_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A journal rule reads a match set's differences, its open items past some days (capped per currency, if it "
        "says) or a reconciliation profile's adjustments; it is refused when it contradicts itself; a source becomes "
        "a two-line journal sided by the sign of its amount; a rule journal skips approval only where the matrix "
        "lets it, within its cap",
        lambda _: _tests("unit", "test_journal_rules::", at_least=13),
    ),
    (
        "Saving a rule checks its journal against its template, the chart and the dimensions, and its source covers "
        "its entity; activating it also needs an owner who prepares journals there and, to post directly, a matrix "
        "that allows it; nothing an active rule reads or books through can be retired, or dropped by a new version",
        lambda _: _tests("app", "test_journal_rule_configs::", at_least=3),
    ),
    (
        "Every sample (50, with the two rules) goes from draft to active; every POST replays, the rule's maker-checker "
        "included; the authorization matrix covers the rules' routes in their entity; the UI offers every kind of "
        "configuration the API serves; migration 0028 goes down and up again",
        lambda _: _combine(
            _tests("app", "test_journaling_configs_api::test_every_sample_goes_from_draft_to_active"),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("unit", "test_ui_configuration_kinds::test_the_ui_offers_every_kind_the_api_serves"),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "The UI's unit tests: the matrix builder reads the sample matrix back as it is, rule journals' bypass included",
        lambda r: _combine(_vitest(r, at_least=118), _vitest_file(r, "src/journals/specs.test.ts")),
    ),
    ("ADR-0041 records 16b-1's decisions", _adr_16b1),
]


def _gate_16b1() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16a): {name}", check)
        for name, check in GATES["16a"].criteria
    ]
    return Gate(
        number="16b1",
        title="Stage 16b-1: journal rules as configuration",
        steps=_12a_steps("16b1"),
        criteria=[*_16B1_CRITERIA, *regression],
    )


GATES["16b1"] = _gate_16b1()


def _adr_41_records(part: str, heading: str) -> bool:
    """ADR-0041's status line names the part, and the record has the part's section (Stage 16b's parts add to it)."""
    adr = REPO / "docs/adr/0041-journal-rules.md"
    content = adr.read_text(encoding="utf-8") if adr.exists() else ""
    status = next((line for line in content.splitlines() if line.startswith("Status: proposed with Stage ")), "")
    return part in status and heading in content


def _adr_16b2(_: dict[str, StepResult]) -> tuple[bool, str]:
    recorded = _adr_41_records("16b-2", "### Running a rule (16b-2)")
    return recorded, f"ADR-0041 {'records' if recorded else 'does not record'} 16b-2's decisions"


_16B2_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A rule's run books a match set's differences once each, in the period they cleared in or as prior-period "
        "adjustments in the first open one after it; open items past their days, up to the cap, for review; a "
        "reconciliation's adjustments at its period's end, linked; a journal whose submission is refused stays a "
        "draft and the run says why; a run books at most its limit and says more wait; what the owner can no longer "
        "prepare is skipped with why; runs are queued by preparers or settled matching runs, run by the scheduler, "
        "and a run a stopped instance left is failed",
        lambda _: _tests("app", "test_journal_rule_runs::", at_least=7),
    ),
    (
        "Every POST replays, a run queued included; the authorization matrix covers the runs' routes in their entity; "
        "every route declares its access and pages its lists; the runs are kept and the groups' links can't change; "
        "migration 0029 goes down and up again; the evidence pack holds every table, the runs and links included",
        lambda _: _combine(
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_route_inventory", at_least=5),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
            _tests("app", "test_the_pack_holds_the_period_of_its_entity_and_its_manifest_checks_every_file"),
        ),
    ),
    ("ADR-0041 records 16b-2's decisions", _adr_16b2),
]


def _gate_16b2() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16b-1): {name}", check)
        for name, check in GATES["16b1"].criteria
    ]
    return Gate(
        number="16b2",
        title="Stage 16b-2: running journal rules",
        steps=_12a_steps("16b2"),
        criteria=[*_16B2_CRITERIA, *regression],
    )


GATES["16b2"] = _gate_16b2()


def _adr_16b3(_: dict[str, StepResult]) -> tuple[bool, str]:
    recorded = _adr_41_records("16b-3", "### On screen (16b-3)")
    return recorded, f"ADR-0041 {'records' if recorded else 'does not record'} 16b-3's decisions"


_16B3_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "On the stack, a matching run is followed by its rule's journals: settling the run queues the rule's run, the "
        "scheduler runs it through the read path, and a run for October books the rest; each open payout has one "
        "journal, for review, made by the rule and listed by it, and a run again books nothing",
        lambda _: _tests("e2e", "test_a_matching_run_is_followed_by_its_rules_journals"),
    ),
    (
        "In the browser with axe: a journal rule built on screen, through maker-checker by two people, and run for a "
        "period from the Journal rules page; its run succeeds and the journal it made says which rule made it",
        lambda _: _browser_tests("a journal rule built on screen, through maker-checker, and run for a period"),
    ),
    (
        "An entity's active rules are summarised with their latest run for its journal readers; the journals list "
        "takes a rule, and at volume reads the rule's index; every rule-run test still passes",
        lambda _: _combine(
            _tests("app", "test_an_entitys_active_rules_are_summarised_with_their_latest_run_for_its_journal_readers"),
            _tests("app", "test_a_rules_journals_are_listed_from_the_rule_index"),
            _tests("app", "test_journal_rule_runs::", at_least=8),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_route_inventory", at_least=5),
        ),
    ),
    (
        "The UI's unit tests: the rule builder reads both published rules back as they are, keeps only a source "
        "kind's own fields, tells what the contract would refuse before saving, and says a rule in words",
        lambda r: _combine(_vitest(r, at_least=123), _vitest_file(r, "src/journals/ruleSpecs.test.ts")),
    ),
    ("ADR-0041 records 16b-3's decisions", _adr_16b3),
]


def _gate_16b3() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16b-2): {name}", check)
        for name, check in GATES["16b2"].criteria
    ]
    return Gate(
        number="16b3",
        title="Stage 16b-3: journal rules on screen",
        steps=_12a_steps("16b3"),
        criteria=[*_16B3_CRITERIA, *regression],
    )


GATES["16b3"] = _gate_16b3()


def _adr_16c1(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0042-erp-adapter.md"
    recorded = adr.exists() and "Status: proposed with Stage 16c-1" in adr.read_text(encoding="utf-8")
    return recorded, f"ADR-0042 {'records' if recorded else 'does not record'} 16c-1's decisions"


_16C1_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "With an ERP adapter, a posting run checks its journals first: one the ERP refuses stays approved with the "
        "ERP's reason, the rest post, a batch waits whole, and an ERP that can't be asked posts nothing and says why; "
        "posted journals are sent and confirmed or rejected, and sent again after an outage; a rejected journal's "
        "reversal is never sent and its copy is a new draft; a confirmed one's reversal reverses its document; the "
        "write-back takes a rejection beside a confirmation; without an adapter nothing is checked or sent",
        lambda _: _tests("app", "test_erp::", at_least=5),
    ),
    (
        "The stand-in ERP takes its rules from its environment, refuses an unknown account or a closed period, "
        "answers a journal and revision once, rejects above its limit, reverses a document once, and won't run "
        "outside local; the adapter's client maps its answers, keeps only http or https links, and answers failed "
        "for an ERP it can't reach",
        lambda _: _tests("app", "test_erp_standin::", at_least=8),
    ),
    (
        "Every POST replays, a copy included; the authorization matrix covers the copy and a journal's ERP answers; "
        "every route declares its access and bounds its lists; migration 0030 goes down and up again, and the app "
        "can't change or delete the ERP's answers; the evidence pack holds every table, the answers included",
        lambda _: _combine(
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_route_inventory", at_least=5),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
            _tests("app", "test_the_pack_holds_the_period_of_its_entity_and_its_manifest_checks_every_file"),
        ),
    ),
    ("ADR-0042 records 16c-1's decisions", _adr_16c1),
]


def _gate_16c1() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16b-3): {name}", check)
        for name, check in GATES["16b3"].criteria
    ]
    return Gate(
        number="16c1",
        title="Stage 16c-1: the ERP adapter",
        steps=_12a_steps("16c1"),
        criteria=[*_16C1_CRITERIA, *regression],
    )


GATES["16c1"] = _gate_16c1()


def _adr_42_records(part: str, heading: str) -> bool:
    """ADR-0042's status line names the part, and the record has the part's section (Stage 16c's parts add to it)."""
    adr = REPO / "docs/adr/0042-erp-adapter.md"
    content = adr.read_text(encoding="utf-8") if adr.exists() else ""
    status = next((line for line in content.splitlines() if line.startswith("Status: proposed with Stage ")), "")
    return part in status and heading in content


def _adr_16c2(_: dict[str, StepResult]) -> tuple[bool, str]:
    recorded = _adr_42_records("16c-2", "### File extracts (16c-2)")
    return recorded, f"ADR-0042 {'records' if recorded else 'does not record'} 16c-2's decisions"


_16C2_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "An extract holds the period's posted journals the ERP hasn't answered for, in number order, as CSV and as "
        "JSON lines (a foreign-currency journal's functional amounts and FX rounding line as the GL took them), with "
        "a manifest of its counts, totals per currency and each file's rows, bytes and SHA-256; text that starts like "
        "a formula is guarded in the CSV and exact in the JSON lines; each journal goes into one extract and the next "
        "takes the rest; what the ERP answered for or never takes is left out",
        lambda _: _tests("app", "test_journal_extracts::", at_least=7),
    ),
    (
        "A download makes the files again, the same bytes every time and in any session time zone, and refuses an "
        "extract whose journals or record changed; an entity whose journals go through the ERP's connector has no "
        "extracts, and the connector never sends an extracted journal; extracts are listed newest first a page at a "
        "time, with the journals each holds, audited, and in the period's evidence pack",
        lambda _: _combine(
            _tests("app", "test_an_extract_that_no_longer_matches_its_record_refuses_its_download"),
            _tests("app", "test_the_files_are_made_the_same_in_any_session_time_zone"),
            _tests("app", "has_no_extracts_and_it_never_sends_an_extracted_one"),
            _tests("app", "test_extracts_are_listed_newest_first_with_the_journals_each_holds_and_in_the_evidence"),
        ),
    ),
    (
        "Every POST replays, an extract included; the authorization matrix covers making, listing, reading and "
        "downloading extracts; every route declares its access and bounds its lists; the extracts' queries and the "
        "connector's read an index; migration 0031 goes down and up again, and the app can't change or delete an "
        "extract's record",
        lambda _: _combine(
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_route_inventory", at_least=5),
            _tests(
                "app",
                "an_index[journals_to_erp",
                "an_index[journals_to_extract",
                "an_index[journal_extracts_by",
                at_least=4,
            ),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    ("ADR-0042 records 16c-2's decisions", _adr_16c2),
]


def _gate_16c2() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16c-1): {name}", check)
        for name, check in GATES["16c1"].criteria
    ]
    return Gate(
        number="16c2",
        title="Stage 16c-2: journal file extracts",
        steps=_12a_steps("16c2"),
        criteria=[*_16C2_CRITERIA, *regression],
    )


GATES["16c2"] = _gate_16c2()


def _adr_16c3(_: dict[str, StepResult]) -> tuple[bool, str]:
    recorded = _adr_42_records("16c-3", "### On screen, and imports that submit (16c-3)")
    return recorded, f"ADR-0042 {'records' if recorded else 'does not record'} 16c-3's decisions"


_16C3_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "On the stack, EU01 through the stand-in ERP: a posting run where the ERP's check refuses a journal on an "
        "account it lacks, which stays approved with why and is listed as left out, and the rest post; the ERP "
        "confirms one with its document and link and rejects one above its limit; the rejection is corrected by a "
        "reversal that posts and is never sent, and a copy the ERP confirms",
        lambda _: _tests("e2e", "test_the_erp_checks_before_posting_confirms_or_rejects_after_and_a_rejection_is_corr"),
    ),
    (
        "In the browser with axe: a journal the ERP rejected is corrected from its page (a reversal and a copy, both "
        "drafts); an extract of an entity's posted journals is made and downloaded, and the journal says so",
        lambda _: _browser_tests(
            "a journal the ERP rejected is corrected from its page",
            "an extract of an entity's posted journals is made and downloaded",
        ),
    ),
    (
        "An import may submit what it creates, each journal routed as if submitted by hand; one that can't be "
        "submitted, or whose rate isn't published, refuses the whole import with why at its row; a journal says "
        "which extract holds it; posting runs' left-out journals are typed in the API",
        lambda _: _combine(
            _tests("app", "test_journal_import_submit::", at_least=3),
            _tests("app", "test_an_extract_holds_the_periods_posted_journals_and_its_files_agree_with_its_manifest"),
            _tests("app", "test_erp::", at_least=5),
            _tests("app", "test_route_inventory", at_least=5),
        ),
    ),
    ("The UI's unit tests all pass", lambda r: _vitest(r, at_least=123)),
    ("ADR-0042 records 16c-3's decisions", _adr_16c3),
]


def _gate_16c3() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16c-2): {name}", check)
        for name, check in GATES["16c2"].criteria
    ]
    return Gate(
        number="16c3",
        title="Stage 16c-3: the ERP on screen, and imports that submit",
        steps=_12a_steps("16c3"),
        criteria=[*_16C3_CRITERIA, *regression],
    )


GATES["16c3"] = _gate_16c3()


def _adr_43_records(part: str, heading: str) -> bool:
    """ADR-0043's status line names the part, and the record has the part's section (Stage 16d's parts add to it)."""
    adr = REPO / "docs/adr/0043-journal-collaboration.md"
    content = adr.read_text(encoding="utf-8") if adr.exists() else ""
    status = next((line for line in content.splitlines() if line.startswith("Status: proposed with Stage ")), "")
    return part in status and heading in content


def _adr_16d1(_: dict[str, StepResult]) -> tuple[bool, str]:
    recorded = _adr_43_records("16d-1", "### Comments and links (16d-1)")
    return recorded, f"ADR-0043 {'records' if recorded else 'does not record'} 16d-1's decisions"


_16D1_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "Anyone who may read a journal comments on it, at any status, in 1 to 4,000 characters kept as written; the "
        "comments are read oldest first with who wrote each, up to their limit with how many there are, audited, and "
        "in the period's evidence pack; outside the journal's entity it isn't there",
        lambda _: _combine(
            _tests("app", "test_anyone_who_may_read_a_journal_comments_on_it_and_the_comments_are_kept_as_written"),
            _tests("app", "test_a_journals_comments_are_read_up_to_their_limit_with_how_many_there_are"),
        ),
    ),
    (
        "Its preparer adds and removes https links while the journal is a draft, at most 20 live; another person, a "
        "later status or another kind of address is refused, and a removed link is kept, marked removed",
        lambda _: _combine(
            _tests("app", "test_its_preparer_adds_and_removes_https_links_on_a_draft"),
            _tests("app", "test_a_journal_has_at_most_twenty_live_links"),
        ),
    ),
    (
        "Every POST replays, comments and links included; the authorization matrix covers the five routes; every "
        "route declares its access and bounds its lists; migration 0032 goes down and up again, and the app can't "
        "change or delete a comment, or change a link's address",
        lambda _: _combine(
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
            _tests("app", "test_route_inventory", at_least=5),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "In the browser with axe: a link added to a draft on its page, opening in a new tab without the app as its "
        "referrer, and comments from its preparer and from an approver",
        lambda _: _browser_tests("@smoke a link and comments added on a journal's page"),
    ),
    (
        "The UI's unit tests pass, the link checks among them: https only, as the server takes them",
        lambda r: _combine(_vitest(r, at_least=125), _vitest_file(r, "src/pages/journals/links.test.ts")),
    ),
    ("ADR-0043 records 16d-1's decisions", _adr_16d1),
]


def _gate_16d1() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16c-3): {name}", check)
        for name, check in GATES["16c3"].criteria
    ]
    return Gate(
        number="16d1",
        title="Stage 16d-1: comments and links on a journal",
        steps=_12a_steps("16d1"),
        criteria=[*_16D1_CRITERIA, *regression],
    )


GATES["16d1"] = _gate_16d1()


def _adr_16d2(_: dict[str, StepResult]) -> tuple[bool, str]:
    recorded = _adr_43_records("16d-2", "### The next approvers told (16d-2)")
    return recorded, f"ADR-0043 {'records' if recorded else 'does not record'} 16d-2's decisions"


_16D2_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A journal submitted tells each person who may approve its first level at once, each level's approval tells "
        "those who may approve the next, and the last tells no one; a replayed step tells no one twice, and a new "
        "submission tells them again",
        lambda _: _combine(
            _tests("app", "test_a_submitted_journal_tells_its_first_levels_approvers_and_each_approval_the_next"),
            _tests("app", "test_a_new_submission_tells_them_again_and_a_replay_tells_no_one_twice"),
        ),
    ),
    (
        "Approvers by their own roles, through a group, or as a delegate are told; never the preparer, anyone who has "
        "approved it, or anyone the workspace says is gone; a batch tells its approvers once, about the batch; each "
        "notification puts an event on the outbox, whose handler sends nothing until an email service is chosen",
        lambda _: _combine(
            _tests("app", "test_delegates_and_group_holders_are_told_and_the_gone_are_not"),
            _tests("app", "test_a_batch_tells_its_approvers_once_about_the_batch"),
            _tests("app", "test_the_email_handler_takes_each_event_and_sends_nothing_until_an_email_service_is"),
        ),
    ),
    (
        "On the stack: a journal of two levels tells its level-1 approvers when submitted, and its level-2 approver "
        "when level 1 approves it, never its preparer or the approver who acted",
        lambda _: _tests("e2e", "test_the_next_approvers_are_told_as_a_journal_moves_through_its_levels"),
    ),
    (
        "The reminders, escalations and the close's task reminders still pass with the moved helpers; migration 0033 "
        "goes down and up again; every POST still replays and the authorization matrix holds",
        lambda _: _combine(
            _tests("app", "test_journal_tasks::", at_least=3),
            _tests("app", "test_leavers::", at_least=3),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
        ),
    ),
    ("ADR-0043 records 16d-2's decisions", _adr_16d2),
]


def _gate_16d2() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16d-1): {name}", check)
        for name, check in GATES["16d1"].criteria
    ]
    return Gate(
        number="16d2",
        title="Stage 16d-2: the next approvers told",
        steps=_12a_steps("16d2"),
        criteria=[*_16D2_CRITERIA, *regression],
    )


GATES["16d2"] = _gate_16d2()


def _adr_44_records(part: str, heading: str) -> bool:
    """ADR-0044's status line names the part, and the record has the part's section (Stage 16e's parts add to it)."""
    adr = REPO / "docs/adr/0044-journaling-builders.md"
    content = adr.read_text(encoding="utf-8") if adr.exists() else ""
    status = next((line for line in content.splitlines() if line.startswith("Status: proposed with Stage ")), "")
    return part in status and heading in content


def _adr_16e1(_: dict[str, StepResult]) -> tuple[bool, str]:
    recorded = _adr_44_records("16e-1", "### The catalog and what the builders read (16e-1)")
    return recorded, f"ADR-0044 {'records' if recorded else 'does not record'} 16e-1's decisions"


_16E1_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The journaling catalog comes from the contracts: every landing table but matching's uploads, with the "
        "identity key a lookup names; the event's fields and which every source maps; what a definition reads "
        "besides them; the same functions as matching's; the limits and forms; and the period statuses that take "
        "automated entries",
        lambda _: _tests("app", "test_journaling_catalog::test_the_catalog_offers_what_the_contracts_allow"),
    ),
    (
        "The setup is the latest live version of each event type, mapping and definition, with the chart and the "
        "dimension set, up to its bound and with how many there are, and empty when nothing is configured; both "
        "routes need configuration read somewhere",
        lambda _: _combine(
            _tests("app", "test_journaling_catalog::test_the_setup_is_the_latest_live_version_of_each"),
            _tests("app", "test_journaling_catalog::test_the_setup_reads_up_to_its_bound"),
            _tests("app", "test_journaling_catalog::test_with_nothing_configured_the_setup_is_empty"),
            _tests("app", "test_journaling_catalog::test_both_need_configuration_read_somewhere"),
        ),
    ),
    (
        "An event type that reads matching's uploads, as a source or through a lookup, is refused by the contracts "
        "and on save; every sample still validates",
        lambda _: _combine(
            _tests("unit", "test_journal_config::test_an_event_type_reads_no_matching_uploads"),
            _tests("unit", "test_journal_config::test_every_sample_validates"),
            _tests("app", "test_journaling_catalog::test_an_event_type_reading_matching_uploads_is_refused_on_save"),
        ),
    ),
    (
        "The builders' models read every published event type, definition and mapping back unchanged, print and "
        "read back every expression the same, find no problem in them and tell problems where they are; a "
        "definition's period, accounts and lines in words; a mapping's rows to CSV and back, formulas guarded",
        lambda r: _combine(
            _vitest(r, at_least=141),
            _vitest_file(r, "src/journals/journalingSpecs.test.ts"),
            _vitest_file(r, "src/journals/mappingCsv.test.ts"),
        ),
    ),
    (
        "Every route is still inventoried and bounded, every POST still replays and the authorization matrix holds "
        "with the two new routes",
        lambda _: _combine(
            _tests("app", "test_route_inventory", at_least=5),
            _tests("app", "test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authorization_matrix", at_least=2),
        ),
    ),
    ("ADR-0044 records 16e-1's decisions", _adr_16e1),
]


def _gate_16e1() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16d-2): {name}", check)
        for name, check in GATES["16d2"].criteria
    ]
    return Gate(
        number="16e1",
        title="Stage 16e-1: the journaling catalog and what the builders read",
        steps=_12a_steps("16e1"),
        criteria=[*_16E1_CRITERIA, *regression],
    )


GATES["16e1"] = _gate_16e1()


def _adr_16e2(_: dict[str, StepResult]) -> tuple[bool, str]:
    recorded = _adr_44_records("16e-2", "### The event type and account mapping builders (16e-2)")
    return recorded, f"ADR-0044 {'records' if recorded else 'does not record'} 16e-2's decisions"


_16E2_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The event type and account mapping builders lay out a sample and write it back unchanged; a new event type "
        "starts with a source and says what the contract would refuse; a name taken out of its fields leaves every "
        "mapping; a mapping's keys and rows stay in step, its filter finds rows, its rows come from a CSV file, a "
        "file with swapped columns is refused, and an account that isn't in the chart is told as it is typed",
        lambda r: _combine(
            _vitest(r, at_least=149),
            _vitest_file(r, "src/pages/journaling/builders.test.ts"),
            _vitest_file(r, "src/pages/journaling/builders.render.test.tsx"),
        ),
    ),
    (
        "On the stack, in the browser with axe: an account mapping built on screen with its rows from a CSV file and "
        "an account told as it is typed, and an event type built with a source, a lookup and its mapping, each saved "
        "as a draft as its JSON shows",
        lambda _: _browser_tests(
            "@smoke an account mapping built on screen, its rows from a CSV file",
            "an event type built on screen, with a source, a lookup and its mapping",
        ),
    ),
    (
        "A mapping naming an account the chart lacks is refused when it is saved, wherever its rows came from",
        lambda _: _tests("app", "test_journaling_catalog::test_a_mapping_naming_an_account_the_chart_lacks_is_refused"),
    ),
    ("ADR-0044 records 16e-2's decisions", _adr_16e2),
]


def _gate_16e2() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16e-1): {name}", check)
        for name, check in GATES["16e1"].criteria
    ]
    return Gate(
        number="16e2",
        title="Stage 16e-2: the event type and account mapping builders",
        steps=_12a_steps("16e2"),
        criteria=[*_16E2_CRITERIA, *regression],
    )


GATES["16e2"] = _gate_16e2()


def _adr_16e3(_: dict[str, StepResult]) -> tuple[bool, str]:
    recorded = _adr_44_records("16e-3", "### The definition builder, the period in words, and the definitions (16e-3)")
    return recorded, f"ADR-0044 {'records' if recorded else 'does not record'} 16e-3's decisions"


_16E3_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The definition builder lays out a sample definition, says its period and its lines in words, and writes it "
        "back unchanged; a new one starts with a debit and a credit, tells what is missing, and takes a line's "
        "account from a mapping with a key for each of the mapping's keys; the Definitions page lists the "
        "definitions, event types and mappings with what uses each",
        lambda r: _combine(
            _vitest(r, at_least=152),
            _vitest_file(r, "src/pages/journaling/definitions.render.test.tsx"),
        ),
    ),
    (
        "On the stack: a definition in the JSON its builder writes, taken to active, journals UK01; the subledger "
        "holds its lines, balanced, on the mapping's account and the chart's, none in suspense; it is retired again, "
        "and a stack that journaled UK01 before reads the lines that run wrote",
        lambda _: _tests("e2e", "test_a_definition_built_on_screen_journals_uk01_on_the_stack"),
    ),
    (
        "In the browser with axe: a definition built on screen, one line's account from a mapping and one from the "
        "chart, its period in words in the builder and on its page, saved as a draft and listed on the Definitions "
        "page",
        lambda _: _browser_tests("@smoke a definition built on screen, its period in words"),
    ),
    ("ADR-0044 records 16e-3's decisions", _adr_16e3),
]


def _gate_16e3() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16e-2): {name}", check)
        for name, check in GATES["16e2"].criteria
    ]
    return Gate(
        number="16e3",
        title="Stage 16e-3: the definition builder, the period in words, and the definitions",
        steps=_12a_steps("16e3"),
        criteria=[*_16E3_CRITERIA, *regression],
    )


GATES["16e3"] = _gate_16e3()


def _adr_17a(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0045-reconciliation-thresholds-and-matching.md"
    content = adr.read_text(encoding="utf-8") if adr.exists() else ""
    status = next((line for line in content.splitlines() if line.startswith("Status: proposed with Stage ")), "")
    recorded = "17a" in status and "### The percentage tolerance and the matched rule (17a)" in content
    return recorded, f"ADR-0045 {'records' if recorded else 'does not record'} 17a's decisions"


_17A_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The allowance is the larger of a reconciliation's amount and its percentage of the GL balance, rounded down "
        "to a minor unit; the matched rule is only for a profile supported by a match set, never for high risk, "
        "and its limit only with it; it needs a run after the period's end and no stale item still open",
        lambda _: _combine(
            _tests("unit", "test_reconciliation::test_the_allowance_is_the_larger_of_the_amount_and_the_percentage"),
            _tests("unit", "test_reconciliation::test_the_matched_rule_is_for_a_reconciliation_supported_by_a"),
            _tests("unit", "test_reconciliation::test_the_matched_rule_needs_a_run_after_the_period_and_no_stale"),
        ),
    ),
    (
        "A reconciliation shows its allowance and which of the two gives it; preparing is refused past it, naming "
        "the percentage; the matching certifies a reconciliation it explains, with the run and the oldest open "
        "item's age as evidence; it refuses a run before the period's end or a stale item, saying why; a reopened "
        "reconciliation's rule is off",
        lambda _: _combine(
            _tests("app", "test_reconciliation_allowance::test_the_allowance_is_the_larger_of_the_amount_and_the"),
            _tests("app", "test_reconciliation_allowance::test_the_matching_certifies_a_reconciliation_it_explains"),
            _tests("app", "test_reconciliation_allowance::test_the_matching_rule_refuses_a_stale_item_or_a_run"),
            _tests("app", "test_reconciliation_allowance::test_a_person_who_sends_it_back_turns_the_rule_off"),
        ),
    ),
    (
        "Every earlier reconciliation test still passes with the allowance in place of the amount; migration 0034 "
        "goes down and up again; the page says the tolerance and the matching's evidence in words",
        lambda r: _combine(
            _tests("app", "test_reconciliations::", at_least=10),
            _tests("app", "test_reconciliations_matching::", at_least=3),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
            _vitest_file(r, "src/pages/close/allowance.test.ts"),
        ),
    ),
    ("ADR-0045 records 17a's decisions", _adr_17a),
]


def _gate_17a() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (16e-3): {name}", check)
        for name, check in GATES["16e3"].criteria
    ]
    return Gate(
        number="17a",
        title="Stage 17a: a reconciliation's percentage tolerance, and certification by its matching",
        steps=_12a_steps("17a"),
        criteria=[*_17A_CRITERIA, *regression],
    )


GATES["17a"] = _gate_17a()


def _adr_17b(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0045-reconciliation-thresholds-and-matching.md"
    content = adr.read_text(encoding="utf-8") if adr.exists() else ""
    status = next((line for line in content.splitlines() if line.startswith("Status: proposed with Stage ")), "")
    recorded = "17b" in status and "### Templates and their schedules (17b)" in content
    return recorded, f"ADR-0045 {'records' if recorded else 'does not record'} 17b's decisions"


_17B_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A profile's template names where its supporting balance comes from: a prepaid or accrual one's schedule, "
        "and only theirs, and a bank one's statement, entered; a prepaid line amortizes straight-line with the "
        "rounding in its last month, exact over every month and across a year; an accrual is open until it settles "
        "and overdue after its month; a schedule's balance is its remainders, or its open accruals negated",
        lambda _: _combine(
            _tests("unit", "test_reconciliation::test_a_template_names_where_its_supporting_balance_comes_from"),
            _tests("unit", "test_reconciliation::test_months_count_across_a_year"),
            _tests("unit", "test_reconciliation::test_a_prepaid_line_amortizes_straight_line_with_the_rounding"),
            _tests("unit", "test_reconciliation::test_an_accrual_is_open_until_it_settles_and_overdue_after_its"),
            _tests("unit", "test_reconciliation::test_a_schedules_balance_is_its_remainders_or_its_open_accruals"),
        ),
    ),
    (
        "A prepaid schedule gives the supporting balance, computed again as its preparer adds and removes lines, with "
        "each line's remainder, the period's amortization and its last month; an accrual is open until settled in a "
        "month up to the period, flagged past its month; the live lines carry to the next period; only the preparer "
        "changes an open schedule, the computed balance can't be typed in, a line must fit its template and period, "
        "and a bank reconciliation has none; the evidence pack holds the schedule's lines",
        lambda _: _tests("app", "test_reconciliation_schedules::", at_least=5),
    ),
    (
        "Every schedule route is replayed byte for byte, refused to those without the close's preparer role, and "
        "audited; a schedule line's amount, months and start never change, and it is never deleted; migration 0035 "
        "goes down and up again",
        lambda _: _combine(
            _tests("app", "test_idempotency_all::test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authz_matrix::test_authorization_matrix", at_least=2),
            _tests("app", "test_authz_matrix::test_the_matrix_covers_every_operation"),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "The schedule's words and the bank layout's arithmetic; on screen, a prepaid schedule's remainders and a line "
        "removed, an accrual flagged and settled with how, new lines asked for as the server takes them, and the bank "
        "layout's rows",
        lambda r: _combine(
            _vitest(r, at_least=165),
            _vitest_file(r, "src/pages/close/schedule.test.ts"),
            _vitest_file(r, "src/pages/close/schedule.render.test.tsx"),
        ),
    ),
    (
        "In the browser with axe: the sample carrier accrual's schedule gives its supporting balance, an accrual past "
        "its month flagged and then settled; operating cash laid out as a bank reconciliation, worked to approval",
        lambda _: _browser_tests(
            "an accrual reconciliation's schedule gives its supporting balance, and an accrual is settled",
            "a high-risk reconciliation goes from its preparer through review to approval",
        ),
    ),
    ("ADR-0045 records 17b's decisions", _adr_17b),
]


def _gate_17b() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (17a): {name}", check)
        for name, check in GATES["17a"].criteria
    ]
    return Gate(
        number="17b",
        title="Stage 17b: bank, prepaid and accrual reconciliations, and their schedules",
        steps=_12a_steps("17b"),
        criteria=[*_17B_CRITERIA, *regression],
    )


GATES["17b"] = _gate_17b()


def _adr_17c1(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0046-reconciliation-action-plans-checklists-statements.md"
    content = adr.read_text(encoding="utf-8") if adr.exists() else ""
    status = next((line for line in content.splitlines() if line.startswith("Status: proposed with Stage ")), "")
    recorded = "17c" in status and "### Action plans (17c-1)" in content
    return recorded, f"ADR-0046 {'records' if recorded else 'does not record'} 17c-1's decisions"


_17C1_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A required adjustment gets an action plan from its reconciliation's preparer: an owner who prepares the "
        "close in the entity, a due date and what will be done; the owner hears in the app and on the outbox; "
        "another plan withdraws the open one; the owner or the preparer marks it done, even once the reconciliation "
        "is certified; a plan must fit its item, its owner and its reconciliation; an open plan carries with its "
        "adjustment; an entity's plans are listed by due date, open, overdue, done or the caller's own, paged; the "
        "evidence pack holds them",
        lambda _: _tests("app", "test_reconciliation_plans::", at_least=6),
    ),
    (
        "Both plan moves are replayed byte for byte and refused to those without the close's preparer role, the list "
        "to those who don't read the entity; a plan's owner, date and text never change and it is never deleted; "
        "migration 0036 goes down and up again",
        lambda _: _combine(
            _tests("app", "test_idempotency_all::test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authz_matrix::test_authorization_matrix", at_least=2),
            _tests("app", "test_authz_matrix::test_the_matrix_covers_every_operation"),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "Which plan an item shows, who may set or finish one, a plan's state in words, the plan on screen with its "
        "done form, and the owner's notification leading to the reconciliation",
        lambda r: _combine(_vitest(r, at_least=170), _vitest_file(r, "src/pages/close/plans.test.tsx")),
    ),
    (
        "In the browser with axe: the preparer sets a plan on the carrier accrual's adjustment for dave, who finds "
        "it among his plans on the Action plans page and marks it done",
        lambda _: _browser_tests("a required adjustment's action plan is set, found by its owner and marked done"),
    ),
    ("ADR-0046 records 17c-1's decisions", _adr_17c1),
]


def _gate_17c1() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (17b): {name}", check)
        for name, check in GATES["17b"].criteria
    ]
    return Gate(
        number="17c1",
        title="Stage 17c-1: action plans on required adjustments",
        steps=_12a_steps("17c1"),
        criteria=[*_17C1_CRITERIA, *regression],
    )


GATES["17c1"] = _gate_17c1()


def _adr_17c2(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0046-reconciliation-action-plans-checklists-statements.md"
    content = adr.read_text(encoding="utf-8") if adr.exists() else ""
    recorded = "### Checklists and statements (17c-2)" in content
    return recorded, f"ADR-0046 {'records' if recorded else 'does not record'} 17c-2's decisions"


_17C2_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A profile's checklist has up to 20 questions with distinct ids; a profile set's statements are up to 2,000 "
        "characters each; a checklist is answered when every question is, and every no says why; a statement is "
        "known by the SHA-256 of its text",
        lambda _: _combine(
            _tests("unit", "test_reconciliation::test_a_checklist_and_statements_have_their_limits"),
            _tests("unit", "test_reconciliation::test_a_checklist_is_answered_when_every_no_says_why"),
            _tests("unit", "test_reconciliation::test_a_statement_is_known_by_its_sha256"),
        ),
    ),
    (
        "A reconciliation copies its checklist and statements when generated; its preparer answers while it is open, "
        "a no with its comment; preparing is refused until it is answered, and the preparation's history keeps the "
        "answers; sending back keeps them; each sign-off with a statement is refused without its SHA-256 or with "
        "another's, and the history records which it affirmed",
        lambda _: _tests("app", "test_reconciliation_checklists::", at_least=2),
    ),
    (
        "The answer route is replayed byte for byte and refused to those without the close's preparer role; the "
        "sample's sign-offs are replayed with their statements affirmed; migration 0037 goes down and up again",
        lambda _: _combine(
            _tests("app", "test_idempotency_all::test_every_post_replays_byte_identically_without_a_second_effect"),
            _tests("app", "test_authz_matrix::test_authorization_matrix", at_least=2),
            _tests("app", "test_authz_matrix::test_the_matrix_covers_every_operation"),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "Only the changed answers are sent, a no needs its comment, the reviewers read the answers, and a sign-off "
        "waits until its statement is affirmed",
        lambda r: _combine(_vitest(r, at_least=174), _vitest_file(r, "src/pages/close/checklist.test.tsx")),
    ),
    (
        "In the browser with axe: operating cash's checklist answered, a no with its reason, and each sign-off "
        "affirming its statement in a dialog, from preparation to approval",
        lambda _: _browser_tests("a high-risk reconciliation goes from its preparer through review to approval"),
    ),
    ("ADR-0046 records 17c-2's decisions", _adr_17c2),
]


def _gate_17c2() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (17c-1): {name}", check)
        for name, check in GATES["17c1"].criteria
    ]
    return Gate(
        number="17c2",
        title="Stage 17c-2: checklists and certification statements",
        steps=_12a_steps("17c2"),
        criteria=[*_17C2_CRITERIA, *regression],
    )


GATES["17c2"] = _gate_17c2()


def _adr_17d1(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0047-reconciliation-groups-daily-quantities-builder.md"
    content = adr.read_text(encoding="utf-8") if adr.exists() else ""
    status = next((line for line in content.splitlines() if line.startswith("Status: proposed with Stage ")), "")
    recorded = "17d" in status and "### Account groups (17d-1)" in content
    return recorded, f"ADR-0047 {'records' if recorded else 'does not record'} 17d-1's decisions"


_17D1_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A profile's group is up to 49 more accounts, distinct and not its own; no account is reconciled twice in an "
        "entity, a group's included",
        lambda _: _tests("unit", "test_reconciliation::test_a_group_reconciles_more_accounts_as_one"),
    ),
    (
        "A group's GL balance is the sum of its accounts', closing and lines, and it prepares within its allowance "
        "as any other; every account of a group is in the chart; migration 0038 goes down and up again",
        lambda _: _combine(
            _tests("app", "test_reconciliation_groups::", at_least=2),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "A reconciliation's accounts, its own and then its group's, on screen",
        lambda r: _combine(_vitest(r, at_least=175), _vitest_file(r, "src/pages/close/recs.test.ts")),
    ),
    ("ADR-0047 records 17d-1's decisions", _adr_17d1),
]


def _gate_17d1() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (17c-2): {name}", check)
        for name, check in GATES["17c2"].criteria
    ]
    return Gate(
        number="17d1",
        title="Stage 17d-1: account groups",
        steps=_12a_steps("17d1"),
        criteria=[*_17D1_CRITERIA, *regression],
    )


GATES["17d1"] = _gate_17d1()


def _adr_17d2(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0047-reconciliation-groups-daily-quantities-builder.md"
    content = adr.read_text(encoding="utf-8") if adr.exists() else ""
    recorded = "### The profiles builder (17d-2)" in content
    return recorded, f"ADR-0047 {'records' if recorded else 'does not record'} 17d-2's decisions"


_17D2_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "The profiles builder reads the sample set and writes it back unchanged; a new profile starts with the "
        "contract's defaults; the problems the contract would refuse in a profile and in the set are told as they are "
        "made; the sample's profiles laid out in a table, one edited in its form, and a profile added",
        lambda r: _combine(_vitest(r, at_least=181), _vitest_file(r, "src/pages/close/profiles.test.tsx")),
    ),
    (
        "In the browser with axe: a profile set built on screen, its statement, a profile with its account, people "
        "and a checklist question, a problem shown while a field is wrong, and the set saved as a draft",
        lambda _: _browser_tests("@smoke a reconciliation profile set built on screen and saved as a draft"),
    ),
    ("ADR-0047 records 17d-2's decisions", _adr_17d2),
]


def _gate_17d2() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (17d-1): {name}", check)
        for name, check in GATES["17d1"].criteria
    ]
    return Gate(
        number="17d2",
        title="Stage 17d-2: the reconciliation profiles builder",
        steps=_12a_steps("17d2"),
        criteria=[*_17D2_CRITERIA, *regression],
    )


GATES["17d2"] = _gate_17d2()


def _adr_17d3(_: dict[str, StepResult]) -> tuple[bool, str]:
    adr = REPO / "docs/adr/0047-reconciliation-groups-daily-quantities-builder.md"
    content = adr.read_text(encoding="utf-8") if adr.exists() else ""
    recorded = "### Daily reconciliations (17d-3)" in content
    return recorded, f"ADR-0047 {'records' if recorded else 'does not record'} 17d-3's decisions"


_17D3_CRITERIA: list[tuple[str, Callable[[dict[str, StepResult]], tuple[bool, str]]]] = [
    (
        "A daily reconciliation is a bank one or one a match set supports, due every month; a day's GL balance is the "
        "period's closing less what is dated after it; a side's items open at each day's end are the opening and "
        "what is dated less what cleared; the matched rule says when a day, not the period, ended",
        lambda _: _tests(
            "unit",
            "test_reconciliation::test_a_daily_reconciliation_is_a_bank_one",
            "test_reconciliation::test_a_days_gl_balance_is_the_closing",
            "test_reconciliation::test_a_sides_items_open_at_each_days_end",
            "test_reconciliation::test_the_matched_rule_says_what_ended_for_a_day",
            at_least=4,
        ),
    ),
    (
        "The read path reads the ledger's detail lines with only their account, date, side and functional amount, "
        "and a posted journal line's date; a nullable column groups once a filter leaves its nulls out, on Spark and "
        "in the warehouse's SQL as in the reference",
        lambda _: _combine(
            _tests(
                "unit",
                "test_registry_holds_only_the_allowlisted_tables",
                "test_a_nullable_column_groups_once_a_filter_leaves_its_nulls_out",
                "test_every_queryable_column_is_its_tables_column",
                at_least=3,
            ),
            _tests("platform", "test_stored_dates_ints_and_timestamps"),
        ),
    ),
    (
        "A daily profile's reconciliation has a day for each business day of the entity's calendar, and generating "
        "refuses without one; a day's GL balance comes from the ledger's detail, prior-period lines from the first "
        "day, and a read that doesn't tie isn't recorded; a match set's days are certified by the matched rule, and "
        "left open for a late run, a stale item or a difference; a bank day is explained with its statement's "
        "balance, only once read after it ended; the month waits for its days, and a moved day is open again; the "
        "evidence pack holds each day; migration 0039 goes down and up again",
        lambda _: _combine(
            _tests("app", "test_reconciliation_days::", at_least=7),
            _tests("app", "test_up_down_up_is_clean_and_keeps_the_privilege_rules"),
        ),
    ),
    (
        "Explaining a day is in the access matrix, and replays without a second effect",
        lambda _: _tests(
            "app",
            "test_authz_matrix::test_the_matrix_covers_every_operation",
            "test_every_post_replays_byte_identically_without_a_second_effect",
            at_least=2,
        ),
    ),
    (
        "On screen, each day's balances, difference and state, the days done counted, and an open day explained by "
        "its preparer: a bank day with its statement's balance, a match set's without one",
        lambda r: _combine(_vitest(r, at_least=185), _vitest_file(r, "src/pages/close/days.test.tsx")),
    ),
    (
        "On the stack, a daily reconciliation's days read through Spark Connect from the ledger and a match set, the "
        "month waiting for them",
        lambda _: _tests("e2e", "test_a_daily_reconciliations_days_are_read_on_spark"),
    ),
    (
        "In the browser with axe: a daily bank reconciliation's GL balances read, and an open day explained with the "
        "statement's balance",
        lambda _: _browser_tests(
            "a daily reconciliation's day is explained by its preparer with the statement's balance"
        ),
    ),
    ("ADR-0047 records 17d-3's decisions", _adr_17d3),
]


def _gate_17d3() -> Gate:
    regression = [
        (name if name.startswith("Regression (") else f"Regression (17d-2): {name}", check)
        for name, check in GATES["17d2"].criteria
    ]
    return Gate(
        number="17d3",
        title="Stage 17d-3: daily reconciliations",
        steps=_12a_steps("17d3"),
        criteria=[*_17D3_CRITERIA, *regression],
    )


GATES["17d3"] = _gate_17d3()


def _environment(head: str, clean: bool) -> list[tuple[str, str]]:
    """The machine, and the commit as the run found it when it started (a commit made during the run is not it)."""

    def sh(argv: list[str]) -> str:
        try:
            return subprocess.run(argv, capture_output=True, text=True, check=False).stdout.strip()
        except OSError:  # no such command on this OS
            return ""

    def cpu() -> str:
        if mac := sh(["sysctl", "-n", "machdep.cpu.brand_string"]):
            return mac
        try:  # Linux
            lines = Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        model = next((line.split(":", 1)[1].strip() for line in lines if line.startswith("model name")), "")
        return f"{model or platform.machine()}, {os.cpu_count()} CPUs"

    def memory() -> int:
        if mac := sh(["sysctl", "-n", "hw.memsize"]):
            return int(mac)
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")  # Linux

    commit = (sh(["git", "log", "-1", "--format=%h %s", head]) if head else "") or "no commits yet"
    return [
        ("Host", f"{platform.system()} {platform.release()} ({platform.machine()})"),
        ("CPU", cpu()),
        ("Memory", f"{memory() // 2**30} GiB"),
        ("Docker VM memory", f"{int(sh(['docker', 'info', '--format', '{{.MemTotal}}']) or 0) / 2**30:.2f} GiB"),
        ("Git", commit if clean else f"{commit} (with uncommitted changes)"),
    ]


def write_report(
    gate: Gate,
    results: list[StepResult],
    verdicts: list[tuple[str, bool, str]],
    started: datetime,
    *,
    head: str = "",
    clean: bool = False,
    resumed: tuple[str, ...] = (),
    shared: tuple[str, ...] = (),
) -> Path:
    passed = all(r.ok for r in results) and all(ok for _, ok, _ in verdicts)
    out = REPO / "docs" / "stages" / f"stage-{gate.number}-report.md"
    summary = REPO / "docs" / "stages" / f"stage-{gate.number}-summary.md"
    command = f'make gates GATES="{" ".join(shared)}"' if shared else f"make gate-{gate.number}"
    lines = [
        f"# Stage {gate.number} gate report: {gate.title}",
        "",
        f"**Result: {'PASS' if passed else 'FAIL'}**, generated by `{command}` on "
        f"{started:%Y-%m-%d %H:%M} UTC. Total time {sum(r.seconds for r in results) / 60:.1f} min.",
        "",
    ]
    if shared:
        lines += [
            f"**A shared run.** One run of gate {shared[-1]}'s steps on this commit wrote the reports of gates "
            f"{', '.join(shared)}. Every step of this gate is among them, and this report judges this gate's own "
            "criteria on their results.",
            "",
        ]
    reused = [i for i, r in enumerate(results, 1) if r.reused_from]
    if resumed:
        when = ", ".join(f"{datetime.fromisoformat(t):%Y-%m-%d %H:%M}" for t in resumed)
        kept = f"steps 1 to {reused[-1]} are the earlier attempts' results" if reused else "no step was reused"
        lines += [
            f"**Resumed** at {when} UTC after an interruption: {kept}, on the same commit with a clean working "
            "tree (marked _reused_ below), and the rest ran again.",
            "",
        ]
    if summary.exists():
        lines += [summary.read_text(encoding="utf-8").strip(), ""]
    lines += ["## Gate criteria", "", "| Criterion | Result | Evidence |", "|---|---|---|"]
    lines += [f"| {name} | {'PASS' if ok else 'FAIL'} | {detail} |" for name, ok, detail in verdicts]
    lines += ["", "## Steps", "", "| # | Step | Result | Time | Log |", "|---|---|---|---|---|"]
    for i, r in enumerate(results, 1):
        result = ("ok" if r.ok else "FAILED") + (" (_reused_)" if r.reused_from else "")
        lines.append(f"| {i} | {r.name} | {result} | {r.seconds:.1f}s | `{r.log.relative_to(REPO)}` |")
    lines += ["", "## Environment", "", "| Item | Value |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in _environment(head, clean)]
    lines += ["", "## Command output (tails)", ""]
    for r in results:
        lines += [f"**{r.name}** (`$ {r.command}`)", "", "```text", _tail(r.output), "```", ""]
    text = "\n".join(line.rstrip() for line in "\n".join(lines).splitlines())
    out.write_text(text.rstrip("\n") + "\n", encoding="utf-8")  # clean for the pre-commit fixers
    return out


def shared_run_refusal(gates: list[Gate]) -> str | None:
    """Why these gates can't share one run of the last one's steps, or None if they can: every step of each earlier
    gate must be one of the last gate's, by name (a JUnit report's path differs by gate, and the criteria read the
    run's own)."""
    runner = {name for name, _, _ in gates[-1].steps}
    for gate in gates[:-1]:
        missing = [name for name, _, _ in gate.steps if name not in runner]
        if missing:
            return f"gate {gate.number} has steps gate {gates[-1].number} doesn't run: {missing}"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "gate", nargs="+", choices=sorted(GATES), help="a gate, or several that share one run of the last's steps"
    )
    parser.add_argument("--resume", action="store_true", help="reuse what an interrupted attempt finished")
    args = parser.parse_args(argv)
    gates = [GATES[number] for number in args.gate]
    if len({g.number for g in gates}) != len(gates):
        parser.error("name each gate once")
    if refused_share := shared_run_refusal(gates):
        print(f"[gate] can't share a run: {refused_share}", flush=True)
        return 2
    gate = gates[-1]  # the gate whose steps run; every gate's criteria are judged on them
    CURRENT["stage"] = gate.number
    now = datetime.now(tz=UTC)
    log_dir = REPO / ".local" / "gate" / f"stage-{gate.number}"
    log_dir.mkdir(parents=True, exist_ok=True)
    record_path = log_dir / RECORD
    head, clean = tree_state()
    start = 1
    record: dict[str, Any]
    if args.resume or os.environ.get("GATE_RESUME") == "1":
        earlier = json.loads(record_path.read_text(encoding="utf-8")) if record_path.exists() else None
        refused = resumable(earlier, gate, head, clean)
        if refused or earlier is None:
            print(f"[gate] can't resume: {refused}. Run `make gate-{gate.number}` afresh.", flush=True)
            return 2
        record = earlier
        start = resume_point([name for name, _, _ in gate.steps], {s["index"] for s in record["steps"]})
        record["steps"] = [s for s in record["steps"] if s["index"] < start]
        record["resumed"] = [*record.get("resumed", []), now.isoformat()]
        print(f"[gate] resuming at step {start:02d}: steps before it are the earlier attempts'", flush=True)
    else:
        record = {"gate": gate.number, "started": now.isoformat(), "commit": head, "clean": clean, "steps": []}
    save_record(record_path, record)
    results = [reused_step(step) for step in record["steps"]]
    for i, (name, cmd, exp) in enumerate(gate.steps, 1):
        if i < start:
            continue
        result = _run_step(name, cmd, exp, log_dir, i)
        results.append(result)
        record["steps"].append(
            {"index": i, "name": name, "command": result.command, "returncode": result.returncode,
             "seconds": result.seconds, "log": str(result.log.relative_to(REPO)), "attempt": now.isoformat()}
        )  # fmt: skip
        save_record(record_path, record)
    return 0 if judge(gates, results, record) else 1


def judge(gates: list[Gate], results: list[StepResult], record: dict[str, Any]) -> bool:
    """Each gate's criteria on the run's results, and its report with its own steps; whether every gate passed."""
    started = datetime.fromisoformat(record["started"])
    by_name = {r.name: r for r in results}
    shared = tuple(g.number for g in gates) if len(gates) > 1 else ()
    every = True
    for judged in gates:
        names = {name for name, _, _ in judged.steps}
        own = [r for r in results if r.name in names]
        verdicts = []
        for name, check in judged.criteria:
            try:
                ok, detail = check(by_name)
            except (KeyError, ValueError, AttributeError) as exc:
                ok, detail = False, f"could not evaluate: {exc}"
            verdicts.append((name, ok, detail))
            print(f"[gate] {judged.number} {'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)
        report = write_report(
            judged, own, verdicts, started, head=record["commit"], clean=record["clean"],
            resumed=tuple(record.get("resumed", ())), shared=shared,
        )  # fmt: skip
        passed = all(r.ok for r in own) and all(ok for _, ok, _ in verdicts)
        every = every and passed
        print(f"[gate] Stage {judged.number}: {'PASS' if passed else 'FAIL'}. Report: {report.relative_to(REPO)}")
    return every


if __name__ == "__main__":
    sys.exit(main())
