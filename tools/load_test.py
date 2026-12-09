"""The load test (Stage 12a): one install's close for 10,000 people, from beside the app on the stack's network.

    make load-test                                  # on a running stack (make up, then make ui-sample-data)
    python tools/load_test.py --base http://127.0.0.1:8000 --people 200 --seconds 20   # an app run by hand

It sends the identity headers the Apps proxy sets, so it runs where the proxy would: in a container of the app's own
image on the stack's network (``make load-test``), never through the published dev proxy, which knows six people.

1. **People.** Grants ``--people`` people one role each in US01: most prepare journals, some approve at level 1 or 2,
   a few audit. With the migrator's ``PG*`` settings (``make load-test`` passes them), in two statements; otherwise
   through the API as the stack's platform administrator, waiting out the per-person write limit (Stage 11b) as its
   Retry-After says. A grant already made is left as it is, so a second run seeds nothing new.
2. **A close's mix,** from ``--clients`` concurrent clients for ``--seconds``, each request as a person picked at
   random: who am I, Home's counts, the journal list, the approvals inbox, notifications and periods; drafts,
   submissions and approvals. Paced at ``--rate`` operations a second, by default one each two minutes from every
   person (about 83 a second for 10,000): the close's peak hour, people reading and acting between pauses. A rate
   of 0 sends as fast as the clients can, to find one instance's capacity.
3. **The report:** each operation's count, statuses and latency percentiles, the throughput, every 503 and whether it
   carried Retry-After; then the audit chain is verified, a slice at a time, as the platform administrator. One
   ``LOAD_RESULT`` line of JSON holds it all, and the exit status is 1 on any 500, a 503 without Retry-After, an
   operation over its ``--budget`` (p95, ms), or a chain that doesn't verify.

Standard library only, but for psycopg when seeding through SQL (the app's image has it). The data is sample data
(CLAUDE.md rule 14).
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import random
import sys
import threading
import time
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlencode, urlsplit

ADMIN: Final = "1004"  # dave: the dev stack's platform administrator and auditor at GLOBAL
ENTITY: Final = "US01"
PERIOD_DAY: Final = "2026-12-15"  # 2026-12 is open for US01 (tools/ui_sample_data.py)
ROLES: Final = (  # (role, share of the people)
    ("journal_preparer", 0.80),
    ("journal_approver_l1", 0.12),
    ("journal_approver_l2", 0.05),
    ("auditor", 0.03),
)
# Each operation, how often a client picks it, and who may do it.
MIX: Final = (
    ("whoami", 18, None),
    ("home_counts", 14, None),
    ("journals", 14, None),
    ("approvals", 10, "journal_approver_l1"),
    ("notifications", 10, None),
    ("periods", 6, None),
    ("draft", 14, "journal_preparer"),
    ("submit", 8, "journal_preparer"),
    ("approve", 6, "journal_approver_l1"),
)
PERCENTILES: Final = (50, 95, 99)


def person(n: int) -> str:
    return f"lt{n:05d}"


def roles_of(people: int) -> dict[str, list[str]]:
    """Who holds each role: the people in order, cut by the shares."""
    out: dict[str, list[str]] = {}
    start = 1
    for i, (role, share) in enumerate(ROLES):
        end = people + 1 if i == len(ROLES) - 1 else start + round(people * share)
        out[role] = [person(n) for n in range(start, end)]
        start = end
    return out


@dataclass
class Answer:
    status: int
    body: Any
    headers: dict[str, str]
    ms: float


class Client:
    """One keep-alive connection to the app, as one client of the proxy would hold."""

    def __init__(self, base: str, timeout_s: float = 60.0) -> None:
        parts = urlsplit(base)
        self._host, self._port = parts.hostname or "127.0.0.1", parts.port or 80
        self._timeout_s = timeout_s
        self._conn: http.client.HTTPConnection | None = None

    def call(
        self,
        method: str,
        path: str,
        who: str,
        *,
        query: dict[str, Any] | None = None,
        body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> Answer:
        url = path + ("?" + urlencode({k: v for k, v in (query or {}).items() if v is not None}) if query else "")
        sent = {
            "X-Forwarded-User": who,
            "X-Forwarded-Email": f"{who}@example.com",
            "X-Forwarded-Preferred-Username": who,
            **({"Content-Type": "application/json"} if body is not None else {}),
            **({"Idempotency-Key": f"lt-{uuid.uuid4()}"} if method == "POST" else {}),
            **(headers or {}),
        }
        payload = None if body is None else json.dumps(body).encode()
        for attempt in (1, 2):  # a keep-alive connection the server closed is opened again, once
            if self._conn is None:
                self._conn = http.client.HTTPConnection(self._host, self._port, timeout=self._timeout_s)
            started = time.perf_counter()
            try:
                self._conn.request(method, url, body=payload, headers=sent)
                response = self._conn.getresponse()
                raw = response.read()
            except (ConnectionError, http.client.HTTPException, TimeoutError):
                self._conn.close()
                self._conn = None
                if attempt == 2:
                    raise
                continue
            ms = (time.perf_counter() - started) * 1000
            try:
                parsed = json.loads(raw) if raw else None
            except ValueError:
                parsed = None
            return Answer(response.status, parsed, {k.lower(): v for k, v in response.getheaders()}, ms)
        raise AssertionError("unreachable")  # pragma: no cover


@dataclass
class Tally:
    """What every client saw, under one lock."""

    latencies: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    statuses: dict[str, Counter[int]] = field(default_factory=lambda: defaultdict(Counter))
    busy_without_retry_after: int = 0
    failures: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, op: str, answer: Answer) -> None:
        with self.lock:
            self.latencies[op].append(answer.ms)
            self.statuses[op][answer.status] += 1
            if answer.status == 503 and "retry-after" not in answer.headers:
                self.busy_without_retry_after += 1
            if answer.status >= 500 and answer.status != 503 and len(self.failures) < 20:
                self.failures.append(f"{op} {answer.status} {json.dumps(answer.body)[:300]}")


def percentile(values: list[float], p: int) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    return ordered[min(len(ordered) - 1, max(0, round(p / 100 * len(ordered)) - 1))]


@dataclass
class World:
    """What the clients share: who holds which role, and the drafts each preparer may submit."""

    roles: dict[str, list[str]]
    drafts: dict[str, list[tuple[str, str]]] = field(default_factory=lambda: defaultdict(list))
    lock: threading.Lock = field(default_factory=threading.Lock)

    def someone(self, role: str | None, rng: random.Random) -> str:
        pool = self.roles[role] if role is not None else self.roles[rng.choice([r for r, _ in ROLES])]
        return rng.choice(pool)


def _draft_body(rng: random.Random) -> dict[str, Any]:
    amount = rng.randint(100, 50_000)
    return {
        "entity_id": ENTITY,
        "template_id": "sample_standard_journal",
        "accounting_date": PERIOD_DAY,
        "description": "Load test reclass",
        "lines": [
            {"account": "5020", "side": "DR", "amount_minor": amount},
            {"account": "2410", "side": "CR", "amount_minor": amount},
        ],
    }


def one(op: str, client: Client, world: World, tally: Tally, rng: random.Random) -> None:
    role = {o: r for o, _, r in MIX}[op]
    who = world.someone(role, rng)
    if op == "whoami":
        tally.add(op, client.call("GET", "/api/v1/whoami", who))
    elif op == "home_counts":
        tally.add(op, client.call("GET", "/api/v1/journal-counts", who, query={"mine": "true", "status": "draft"}))
        tally.add(op, client.call("GET", "/api/v1/journal-counts", who, query={"awaiting": "me"}))
    elif op == "journals":
        tally.add(op, client.call("GET", "/api/v1/journals", who, query={"entity_id": ENTITY, "limit": 50}))
    elif op == "approvals":
        tally.add(op, client.call("GET", "/api/v1/journals", who, query={"awaiting": "me", "limit": 50}))
    elif op == "notifications":
        tally.add(op, client.call("GET", "/api/v1/notifications", who))
    elif op == "periods":
        tally.add(op, client.call("GET", "/api/v1/periods", who, query={"entity_id": ENTITY}))
    elif op == "draft":
        made = client.call("POST", "/api/v1/journals", who, body=_draft_body(rng))
        tally.add(op, made)
        if made.status == 201 and isinstance(made.body, dict):
            with world.lock:
                world.drafts[who].append((made.body["journal_id"], made.body["etag"]))
    elif op == "submit":
        with world.lock:
            preparers = [p for p, drafts in world.drafts.items() if drafts]
            if not preparers:
                return
            who = rng.choice(preparers)
            journal_id, etag = world.drafts[who].pop()
        path = f"/api/v1/journals/{journal_id}:submit"
        tally.add(op, client.call("POST", path, who, headers={"If-Match": etag}))
    elif op == "approve":
        waiting = client.call("GET", "/api/v1/journals", who, query={"awaiting": "me", "limit": 5})
        tally.add("approvals", waiting)
        items = waiting.body.get("items", []) if isinstance(waiting.body, dict) else []
        if not items:
            return
        journal_id = rng.choice(items)["journal_id"]
        detail = client.call("GET", f"/api/v1/journals/{journal_id}", who)
        tally.add("journal", detail)
        if detail.status == 200 and isinstance(detail.body, dict):
            path = f"/api/v1/journals/{journal_id}:approve"
            tally.add(op, client.call("POST", path, who, headers={"If-Match": detail.body["etag"]}))


_SEED_GRANTS: Final = (
    "INSERT INTO role_assignments (assignment_id, user_id, role, scope, granted_by) "
    "SELECT gen_random_uuid(), u, r, %(scope)s, 'load-test' "
    "FROM unnest(%(users)s::text[], %(roles)s::text[]) AS g (u, r) "
    "ON CONFLICT (user_id, role, scope) WHERE revoked_at IS NULL DO NOTHING"
)
_SEED_PEOPLE: Final = (
    "INSERT INTO people (user_id, email, display_name) "
    "SELECT u, u || '@example.com', 'Load ' || u FROM unnest(%(users)s::text[]) AS p (u) "
    "ON CONFLICT (user_id) DO NOTHING"
)


def seed_sql(roles: dict[str, list[str]]) -> dict[str, int]:
    """Grant each person their role, and name them, in two statements as the migrator (the ``PG*`` environment)."""
    import psycopg  # the app's image has it; only this path needs it

    users = [who for people in roles.values() for who in people]
    held = [role for role, people in roles.items() for _ in people]
    with psycopg.connect() as conn:
        conn.execute("SET search_path = close")
        granted = conn.execute(_SEED_GRANTS, {"scope": ENTITY, "users": users, "roles": held}).rowcount
        named = conn.execute(_SEED_PEOPLE, {"users": users}).rowcount
    return {"granted": granted, "named": named}


def seed(base: str, roles: dict[str, list[str]], clients: int) -> dict[str, int]:
    """Grant each person their role, through the API as the platform administrator; a grant made before is a 409.
    The per-person write limit answers 429 with Retry-After: the grant is sent again after it."""
    grants = [(who, role) for role, people in roles.items() for who in people]
    outcome: Counter[int] = Counter()
    lock = threading.Lock()
    queue = list(grants)

    def work() -> None:
        client = Client(base)
        while True:
            with lock:
                if not queue:
                    return
                who, role = queue.pop()
            while True:
                answer = client.call(
                    "POST", "/api/v1/role-assignments", ADMIN, body={"user_id": who, "role": role, "scope": ENTITY}
                )
                if answer.status not in (429, 503):
                    break
                time.sleep(float(answer.headers.get("retry-after", "1")))
            with lock:
                outcome[answer.status] += 1

    threads = [threading.Thread(target=work) for _ in range(clients)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return {str(k): v for k, v in sorted(outcome.items())}


def drive(
    base: str, world: World, *, clients: int, seconds: float, seed_value: int, rate: float = 0.0
) -> tuple[Tally, float]:
    """Each client runs operations until ``seconds`` pass; with a ``rate``, it starts one every ``clients / rate``
    seconds on a fixed schedule (late operations don't push the next ones back), so the clients together keep the
    rate while the app keeps up."""
    tally, began = Tally(), time.monotonic()
    stop = began + seconds
    ops = [op for op, _, _ in MIX]
    weights = [w for _, w, _ in MIX]
    interval = clients / rate if rate > 0 else 0.0

    def work(n: int) -> None:
        rng, client = random.Random(seed_value * 1000 + n), Client(base)  # noqa: S311 (a workload, not a secret)
        due = began + rng.uniform(0, interval)  # spread the clients' first operations over one interval
        while time.monotonic() < stop:
            if interval:
                wait = due - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                due += interval
            try:
                one(rng.choices(ops, weights)[0], client, world, tally, rng)
            except (ConnectionError, http.client.HTTPException, TimeoutError) as exc:
                with tally.lock:
                    tally.statuses["transport"][0] += 1
                    if len(tally.failures) < 20:
                        tally.failures.append(f"transport {type(exc).__name__}: {exc}")

    started = time.monotonic()
    threads = [threading.Thread(target=work, args=(n,)) for n in range(clients)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return tally, time.monotonic() - started


def verify_chain(base: str) -> dict[str, Any]:
    """The whole audit chain, a slice at a time, as the platform administrator (an auditor at GLOBAL)."""
    client, after, prev, events = Client(base, timeout_s=300), 0, None, 0
    while True:
        query = {"after": after, **({"prev": prev} if prev else {})}
        part = client.call("GET", "/api/v1/audit-chain/verification", ADMIN, query=query)
        if part.status != 200 or not isinstance(part.body, dict):
            return {"ok": False, "status": part.status, "events": events}
        events += part.body["events"]
        if not part.body["ok"] or part.body["done"]:
            return {"ok": bool(part.body["ok"]), "events": events, "head_seq": part.body["head_seq"],
                    "first_bad_seq": part.body["first_bad_seq"]}  # fmt: skip
        after, prev = part.body["checked_to"], part.body["prev"]


def report(tally: Tally, elapsed: float, budget: dict[str, float]) -> dict[str, Any]:
    ops: dict[str, Any] = {}
    over = []
    for op in sorted(tally.latencies):
        values = tally.latencies[op]
        row: dict[str, Any] = {f"p{p}": round(percentile(values, p), 1) for p in PERCENTILES}
        row |= {"max": round(max(values), 1), "count": len(values)}
        row["statuses"] = {str(k): v for k, v in sorted(tally.statuses[op].items())}
        ops[op] = row
        if op in budget and row["p95"] > budget[op]:
            over.append(f"{op}: p95 {row['p95']} ms over its budget of {budget[op]} ms")
    total = sum(len(v) for v in tally.latencies.values())
    errors = sum(n for st in tally.statuses.values() for code, n in st.items() if code >= 500 and code != 503)
    busy = sum(st.get(503, 0) for st in tally.statuses.values())
    return {
        "requests": total,
        "seconds": round(elapsed, 1),
        "throughput_rps": round(total / elapsed, 1) if elapsed else 0.0,
        "server_errors": errors,
        "transport_errors": tally.statuses["transport"].get(0, 0) if "transport" in tally.statuses else 0,
        "busy": busy,
        "busy_without_retry_after": tally.busy_without_retry_after,
        "over_budget": over,
        "failures": tally.failures,
        "operations": ops,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="load_test.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="http://app:8000", help="the app itself, not the dev proxy")
    parser.add_argument("--people", type=int, default=10_000)
    parser.add_argument("--clients", type=int, default=48, help="concurrent clients")
    parser.add_argument("--seconds", type=float, default=180.0)
    parser.add_argument(
        "--rate", type=float, help="operations a second (default: one each two minutes per person; 0: unpaced)"
    )
    parser.add_argument("--seed", type=int, default=12, help="the random choices' seed")
    parser.add_argument("--budget", type=Path, help="a JSON object: each operation's p95 limit, in ms")
    parser.add_argument("--skip-seed", action="store_true", help="the people are granted already")
    args = parser.parse_args(argv)
    roles = roles_of(args.people)
    seeded: dict[str, int] = {}
    if not args.skip_seed:
        seeded = seed_sql(roles) if os.environ.get("PGUSER") else seed(args.base, roles, args.clients)
    print(f"seeded {args.people} people: {seeded or 'skipped'}", flush=True)
    rate = args.people / 120 if args.rate is None else args.rate
    tally, elapsed = drive(
        args.base, World(roles), clients=args.clients, seconds=args.seconds, seed_value=args.seed, rate=rate
    )
    budget = json.loads(args.budget.read_text()) if args.budget and args.budget.exists() else {}
    if args.budget and not budget:
        print(f"no budget at {args.budget}: this run is a baseline", flush=True)
    result = report(tally, elapsed, {k: float(v) for k, v in budget.items() if not k.startswith("_")})
    result |= {"people": args.people, "clients": args.clients, "rate": rate, "seeded": seeded}
    result["chain"] = verify_chain(args.base)
    for op, row in result["operations"].items():
        print(f"{op:14s} n={row['count']:6d} p50={row['p50']:8.1f} p95={row['p95']:8.1f} p99={row['p99']:8.1f} "
              f"max={row['max']:8.1f} {row['statuses']}", flush=True)  # fmt: skip
    print("LOAD_RESULT " + json.dumps(result, sort_keys=True), flush=True)
    ok = (
        result["server_errors"] == 0
        and result["busy_without_retry_after"] == 0
        and not result["over_budget"]
        and result["chain"]["ok"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
