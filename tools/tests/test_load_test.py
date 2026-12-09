"""The load test's own arithmetic (Stage 12a): who holds which role, the percentiles, and what fails a run."""

from __future__ import annotations

from tools.load_test import ROLES, Answer, Tally, percentile, report, roles_of


def test_every_person_holds_one_role_in_the_shares_asked_for() -> None:
    roles = roles_of(10_000)
    everyone = [p for people in roles.values() for p in people]
    assert len(everyone) == len(set(everyone)) == 10_000
    assert {r: len(p) for r, p in roles.items()} == {
        "journal_preparer": 8_000,
        "journal_approver_l1": 1_200,
        "journal_approver_l2": 500,
        "auditor": 300,
    }
    assert [r for r, _ in ROLES] == list(roles)
    assert sum(len(p) for p in roles_of(7).values()) == 7  # small runs too, the last role taking the rest


def test_percentiles_are_the_nearest_rank() -> None:
    values = [float(v) for v in range(1, 101)]
    assert (percentile(values, 50), percentile(values, 95), percentile(values, 99)) == (50.0, 95.0, 99.0)
    assert percentile([], 95) == 0.0
    assert percentile([7.0], 99) == 7.0


def test_a_run_fails_on_a_500_a_bare_503_or_an_operation_over_its_budget() -> None:
    tally = Tally()
    for ms in (10.0, 20.0, 30.0):
        tally.add("whoami", Answer(200, {}, {}, ms))
    tally.add("draft", Answer(503, {}, {"retry-after": "2"}, 5.0))  # busy, and says when to come back: fine
    tally.add("draft", Answer(503, {}, {}, 5.0))  # busy, and silent: a failure
    tally.add("submit", Answer(500, {"title": "boom"}, {}, 5.0))
    result = report(tally, 2.0, {"whoami": 25.0})
    assert (result["requests"], result["throughput_rps"]) == (6, 3.0)
    assert (result["server_errors"], result["busy"], result["busy_without_retry_after"]) == (1, 2, 1)
    assert result["over_budget"] == ["whoami: p95 30.0 ms over its budget of 25.0 ms"]
    assert result["operations"]["draft"]["statuses"] == {"503": 2}
    assert result["failures"] == ['submit 500 {"title": "boom"}']
