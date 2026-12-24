"""Handing out a job at its edges: bad input, empty rosters, odd loads.

The ordinary verdicts are pinned in ``tests/test_assignment.py``. What is here
is what surrounds them: the moment a filter is judged at, a load that outgrows
its capacity, a roster with nothing in it, and the immutability of a refusal.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from shift_planner import (
    AssignmentReason,
    AssignmentVerdict,
    Candidate,
    Cooldown,
    CooldownBoard,
    Dispatcher,
    EarliestStart,
    Job,
    Roster,
    Shift,
)

UTC = timezone.utc
NOON = datetime(2026, 5, 4, 12, tzinfo=UTC)
FOUR_HOURS = timedelta(hours=4)
TWENTY = Cooldown(timedelta(minutes=20))


class PreferWorker:
    """Sends the job to one named courier whenever they are eligible."""

    def __init__(self, favourite: str) -> None:
        self.favourite = favourite

    def sort_key(self, candidate: Candidate) -> tuple:
        return (candidate.worker != self.favourite, candidate.worker)


@pytest.mark.parametrize(
    "location, at",
    [
        ("", NOON),
        ("   ", NOON),
        ("depot-north", datetime(2026, 5, 4, 12)),
    ],
)
def test_job_rejects_nonsense(location, at):
    with pytest.raises(ValueError):
        Job(location, at)


def test_candidate_rejects_a_negative_load():
    with pytest.raises(ValueError):
        Candidate(Shift("anna", "depot-north", NOON, FOUR_HOURS), -1)


def test_a_load_past_capacity_floors_the_spare_at_zero():
    candidate = Candidate(
        Shift("anna", "depot-north", NOON, FOUR_HOURS, capacity=2), 5
    )

    assert candidate.worker == "anna"
    assert candidate.spare_capacity == 0
    assert Candidate(candidate.shift).spare_capacity == 2


def test_an_empty_roster_has_nothing_to_explain():
    dispatcher = Dispatcher(Roster())
    job = Job("depot-north", NOON)

    assert dispatcher.explain(job) == ()
    assert dispatcher.candidates(job) == ()
    assert dispatcher.assign(job) is None


def test_a_capacity_of_one_is_used_up_by_a_single_job():
    dispatcher = Dispatcher(Roster([Shift("anna", "depot-north", NOON, FOUR_HOURS)]))
    job = Job("depot-north", NOON)

    assert dispatcher.assign(job).worker == "anna"
    assert dispatcher.assign(job, {"anna": 1}) is None
    assert dispatcher.explain(job, {"anna": 99})[0].reason is (
        AssignmentReason.NO_CAPACITY
    )


def test_a_verdict_carries_the_load_it_was_judged_with():
    shift = Shift("anna", "depot-north", NOON, FOUR_HOURS, capacity=2)

    verdict = Dispatcher(Roster([shift])).explain(Job("depot-north", NOON), {"anna": 2})[0]

    assert verdict == AssignmentVerdict(Candidate(shift, 2), AssignmentReason.NO_CAPACITY)
    assert verdict.shift == shift
    assert verdict.worker == "anna"
    assert not verdict.eligible


def test_load_is_counted_per_worker_across_their_shifts():
    roster = Roster(
        [
            Shift("anna", "depot-north", NOON, FOUR_HOURS, capacity=3),
            Shift("anna", "depot-north", NOON + timedelta(hours=5), FOUR_HOURS, capacity=3),
        ]
    )

    verdicts = Dispatcher(roster).explain(Job("depot-north", NOON), {"anna": 3})
    reasons = {verdict.shift.start: verdict.reason for verdict in verdicts}

    assert reasons[NOON] is AssignmentReason.NO_CAPACITY
    assert reasons[NOON + timedelta(hours=5)] is AssignmentReason.OFF_DUTY
    assert all(verdict.candidate.taken == 3 for verdict in verdicts)


def test_duty_is_half_open_for_assignment_too():
    shift = Shift("anna", "depot-north", NOON, FOUR_HOURS, capacity=5)
    dispatcher = Dispatcher(Roster([shift]))

    assert dispatcher.assign(Job("depot-north", shift.start)).worker == "anna"
    assert dispatcher.assign(
        Job("depot-north", shift.end - timedelta(microseconds=1))
    ).worker == "anna"
    assert dispatcher.assign(Job("depot-north", shift.end)) is None
    assert dispatcher.explain(Job("depot-north", shift.end))[0].reason is (
        AssignmentReason.OFF_DUTY
    )


def test_a_cooldown_is_judged_at_the_moment_of_the_job():
    roster = Roster(
        [Shift("anna", "depot-north", NOON - timedelta(hours=2), FOUR_HOURS, capacity=5)]
    )
    dispatcher = Dispatcher(roster, cooldowns=CooldownBoard(cooldown=TWENTY)).refuse(
        "anna", NOON
    )

    def reason(at):
        return dispatcher.explain(Job("depot-north", at))[0].reason

    assert reason(NOON - timedelta(hours=1)) is AssignmentReason.ELIGIBLE
    assert reason(NOON) is AssignmentReason.COOLING_DOWN
    assert reason(NOON + timedelta(minutes=20) - timedelta(microseconds=1)) is (
        AssignmentReason.COOLING_DOWN
    )
    assert reason(NOON + timedelta(minutes=20)) is AssignmentReason.ELIGIBLE


def test_a_refusal_recorded_late_does_not_hand_the_job_back():
    roster = Roster(
        [
            Shift("anna", "depot-north", NOON, FOUR_HOURS, capacity=5),
            Shift("boris", "depot-north", NOON, FOUR_HOURS, capacity=5),
        ]
    )
    dispatcher = Dispatcher(roster, cooldowns=CooldownBoard(cooldown=TWENTY)).refuse(
        "anna", NOON
    )
    while_locked = Job("depot-north", NOON + timedelta(minutes=15))
    once_lifted = Job("depot-north", NOON + timedelta(minutes=20))

    late = dispatcher.refuse("anna", NOON - timedelta(minutes=10))

    assert dispatcher.assign(while_locked).worker == "boris"
    assert late.assign(while_locked).worker == "boris"
    assert late.assign(once_lifted).worker == "anna"


def test_refuse_returns_a_new_dispatcher_and_carries_policy_and_roster():
    roster = Roster(
        [
            Shift("anna", "depot-north", NOON, FOUR_HOURS, capacity=5),
            Shift("boris", "depot-north", NOON, FOUR_HOURS, capacity=5),
        ]
    )
    policy = EarliestStart()
    dispatcher = Dispatcher(roster, policy, CooldownBoard(cooldown=TWENTY))

    after = dispatcher.refuse("anna", NOON)

    assert after.roster is roster
    assert after.policy is policy
    assert len(dispatcher.cooldowns) == 0
    assert dispatcher.assign(Job("depot-north", NOON)).worker == "anna"
    assert after.assign(Job("depot-north", NOON)).worker == "boris"


def test_a_duck_typed_policy_decides_the_order():
    roster = Roster(
        [
            Shift("anna", "depot-north", NOON, FOUR_HOURS, capacity=5),
            Shift("boris", "depot-north", NOON, FOUR_HOURS, capacity=5),
            Shift("clara", "depot-south", NOON, FOUR_HOURS, capacity=5),
        ]
    )
    job = Job("depot-north", NOON)

    assert Dispatcher(roster).assign(job).worker == "anna"

    favouring = Dispatcher(roster, PreferWorker("boris"))
    assert [verdict.worker for verdict in favouring.explain(job)] == [
        "boris",
        "anna",
        "clara",
    ]
    assert favouring.assign(job).worker == "boris"
