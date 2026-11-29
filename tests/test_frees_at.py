"""When a job that found nobody could be taken after all.

``explain`` names the filter each shift fell out on; ``frees_at`` says which of
those filters lift by themselves and when. Every moment here is derived from
the ``noon`` fixture, so nothing depends on when the suite runs.
"""

from __future__ import annotations

from datetime import timedelta

from shift_planner import Cooldown, CooldownBoard, Dispatcher, Job, Roster, Shift

FOUR_HOURS = timedelta(hours=4)
TWENTY = Cooldown(timedelta(minutes=20))


def test_a_job_that_finds_a_courier_frees_at_its_own_moment(noon):
    roster = Roster([Shift("anna", "depot-north", noon, FOUR_HOURS, capacity=5)])
    dispatcher = Dispatcher(roster)
    job = Job("depot-north", noon)

    assert dispatcher.assign(job).worker == "anna"
    assert dispatcher.frees_at(job) == noon


def test_a_shift_that_has_not_begun_frees_at_its_start(noon):
    roster = Roster(
        [Shift("anna", "depot-north", noon + timedelta(hours=1), FOUR_HOURS, capacity=5)]
    )
    dispatcher = Dispatcher(roster)
    job = Job("depot-north", noon)

    assert dispatcher.assign(job) is None
    assert dispatcher.frees_at(job) == noon + timedelta(hours=1)


def test_a_cooling_down_courier_frees_when_the_lock_lifts(noon):
    roster = Roster([Shift("anna", "depot-north", noon, FOUR_HOURS, capacity=5)])
    dispatcher = Dispatcher(roster, cooldowns=CooldownBoard(cooldown=TWENTY)).refuse(
        "anna", noon
    )
    job = Job("depot-north", noon)

    assert dispatcher.assign(job) is None
    assert dispatcher.frees_at(job) == noon + timedelta(minutes=20)


def test_the_soonest_of_several_shifts_wins(noon):
    roster = Roster(
        [
            Shift("anna", "depot-north", noon, FOUR_HOURS, capacity=5),
            Shift(
                "boris",
                "depot-north",
                noon + timedelta(hours=1),
                FOUR_HOURS,
                capacity=5,
            ),
            Shift(
                "clara",
                "depot-north",
                noon + timedelta(minutes=30),
                FOUR_HOURS,
                capacity=5,
            ),
        ]
    )
    dispatcher = Dispatcher(roster, cooldowns=CooldownBoard(cooldown=TWENTY)).refuse(
        "anna", noon
    )
    job = Job("depot-north", noon)

    assert dispatcher.assign(job) is None
    assert dispatcher.frees_at(job) == noon + timedelta(minutes=20)


def test_a_lock_outliving_the_shift_frees_nothing(noon):
    roster = Roster(
        [Shift("anna", "depot-north", noon, timedelta(hours=1), capacity=5)]
    )
    refused_at = noon + timedelta(minutes=50)
    dispatcher = Dispatcher(roster, cooldowns=CooldownBoard(cooldown=TWENTY)).refuse(
        "anna", refused_at
    )

    assert dispatcher.frees_at(Job("depot-north", refused_at)) is None


def test_a_later_shift_of_the_same_worker_picks_the_job_up(noon):
    roster = Roster(
        [
            Shift("anna", "depot-north", noon, timedelta(hours=1), capacity=5),
            Shift(
                "anna",
                "depot-north",
                noon + timedelta(hours=2),
                FOUR_HOURS,
                capacity=5,
            ),
        ]
    )
    board = CooldownBoard(cooldown=Cooldown(timedelta(hours=2)))
    refused_at = noon + timedelta(minutes=30)
    dispatcher = Dispatcher(roster, cooldowns=board).refuse("anna", refused_at)
    job = Job("depot-north", refused_at)

    assert dispatcher.assign(job) is None
    assert dispatcher.frees_at(job) == noon + timedelta(hours=2, minutes=30)


def test_the_wrong_depot_and_a_used_up_shift_never_free(noon):
    roster = Roster(
        [
            Shift("anna", "depot-south", noon, FOUR_HOURS, capacity=5),
            Shift("boris", "depot-north", noon, FOUR_HOURS, capacity=2),
        ]
    )
    dispatcher = Dispatcher(roster)
    job = Job("depot-north", noon)

    assert dispatcher.frees_at(job, {"boris": 2}) is None
    assert dispatcher.frees_at(job, {"boris": 1}) == noon


def test_a_shift_that_already_ended_is_not_waited_for(noon):
    roster = Roster(
        [Shift("anna", "depot-north", noon, timedelta(hours=1), capacity=5)]
    )
    dispatcher = Dispatcher(roster)

    assert dispatcher.frees_at(Job("depot-north", noon + timedelta(hours=2))) is None


def test_an_empty_roster_frees_nothing(noon):
    assert Dispatcher(Roster()).frees_at(Job("depot-north", noon)) is None


def test_a_lock_that_starts_after_the_job_leaves_it_free(noon):
    roster = Roster([Shift("anna", "depot-north", noon, FOUR_HOURS, capacity=5)])
    dispatcher = Dispatcher(roster, cooldowns=CooldownBoard(cooldown=TWENTY)).refuse(
        "anna", noon + timedelta(hours=1)
    )
    job = Job("depot-north", noon)

    assert dispatcher.assign(job).worker == "anna"
    assert dispatcher.frees_at(job) == noon
