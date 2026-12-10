"""The edges of ``frees_at``: what it waits for, and when it looks.

The ordinary answers are pinned in ``tests/test_frees_at.py``. What is here is
what surrounds them. Every filter is read once, at ``max(job.at, shift.start)``:
the location and the load as the caller states them, the cooldown as the board
has it at that one moment. So a lift that lands exactly on a shift's end comes
too late, a lock that only begins later is not seen, and a courier whose
capacity is used up is never waited for.
"""

from __future__ import annotations

from datetime import timedelta, timezone

from shift_planner import (
    Cooldown,
    CooldownBoard,
    Dispatcher,
    EarliestStart,
    Job,
    Roster,
    Shift,
)

NORTH = "depot-north"
SOUTH = "depot-south"
FOUR_HOURS = timedelta(hours=4)
TWENTY = Cooldown(timedelta(minutes=20))


def test_a_shift_under_way_frees_at_the_job_not_at_its_own_start(noon):
    roster = Roster(
        [Shift("anna", NORTH, noon - timedelta(hours=1), FOUR_HOURS, capacity=5)]
    )

    assert Dispatcher(roster).frees_at(Job(NORTH, noon)) == noon


def test_a_lift_that_lands_on_the_shift_end_comes_too_late(noon):
    shift = Shift("anna", NORTH, noon, timedelta(hours=1), capacity=5)
    refused_at = noon + timedelta(minutes=40)
    dispatcher = Dispatcher(
        Roster([shift]), cooldowns=CooldownBoard(cooldown=TWENTY)
    ).refuse("anna", refused_at)

    assert dispatcher.cooldowns.lifts_at("anna", refused_at) == shift.end
    assert dispatcher.frees_at(Job(NORTH, refused_at)) is None


def test_a_microsecond_of_duty_left_is_enough(noon):
    shift = Shift("anna", NORTH, noon, timedelta(hours=1), capacity=5)
    refused_at = noon + timedelta(minutes=40) - timedelta(microseconds=1)
    dispatcher = Dispatcher(
        Roster([shift]), cooldowns=CooldownBoard(cooldown=TWENTY)
    ).refuse("anna", refused_at)
    job = Job(NORTH, refused_at)

    assert dispatcher.assign(job) is None
    freed = dispatcher.frees_at(job)
    assert freed == shift.end - timedelta(microseconds=1)
    assert dispatcher.assign(Job(NORTH, freed)).worker == "anna"


def test_a_second_refusal_is_read_at_the_moment_of_the_job(noon):
    roster = Roster([Shift("anna", NORTH, noon, FOUR_HOURS, capacity=5)])
    first = Dispatcher(roster, cooldowns=CooldownBoard(cooldown=TWENTY)).refuse(
        "anna", noon
    )
    ten_past = noon + timedelta(minutes=10)

    assert first.frees_at(Job(NORTH, noon)) == noon + timedelta(minutes=20)

    again = first.refuse("anna", ten_past)
    assert again.cooldowns.lifts_at("anna", ten_past) == noon + timedelta(minutes=30)
    # The pushed-out lock begins at the second refusal, so a job that predates
    # it is free: anna really can take that one at noon.
    assert again.assign(Job(NORTH, noon)).worker == "anna"
    assert again.frees_at(Job(NORTH, noon)) == noon
    assert again.frees_at(Job(NORTH, ten_past)) == noon + timedelta(minutes=30)


def test_a_used_up_courier_is_not_waited_for_on_their_next_shift(noon):
    roster = Roster(
        [
            Shift("anna", NORTH, noon, timedelta(hours=1), capacity=2),
            Shift("anna", NORTH, noon + timedelta(hours=2), FOUR_HOURS, capacity=2),
        ]
    )
    dispatcher = Dispatcher(roster)
    job = Job(NORTH, noon)

    assert dispatcher.frees_at(job, {"anna": 2}) is None
    assert dispatcher.frees_at(job, {"anna": 5}) is None
    assert dispatcher.frees_at(job, {"anna": 1}) == noon


def test_a_lock_that_lapses_before_the_shift_begins_delays_nothing(noon):
    shift = Shift("anna", NORTH, noon + timedelta(hours=1), FOUR_HOURS, capacity=5)
    dispatcher = Dispatcher(
        Roster([shift]), cooldowns=CooldownBoard(cooldown=TWENTY)
    ).refuse("anna", noon)

    assert dispatcher.cooldowns.locked("anna", noon)
    assert not dispatcher.cooldowns.locked("anna", shift.start)
    assert dispatcher.frees_at(Job(NORTH, noon)) == shift.start


def test_a_lock_still_holding_at_the_start_pushes_the_moment_past_it(noon):
    shift = Shift("anna", NORTH, noon + timedelta(hours=1), FOUR_HOURS, capacity=5)
    board = CooldownBoard(cooldown=Cooldown(timedelta(hours=2)))
    dispatcher = Dispatcher(Roster([shift]), cooldowns=board).refuse("anna", noon)

    assert dispatcher.frees_at(Job(NORTH, noon)) == noon + timedelta(hours=2)


def test_the_wrong_depot_does_not_win_the_race(noon):
    roster = Roster(
        [
            Shift("anna", SOUTH, noon, FOUR_HOURS, capacity=5),
            Shift("boris", NORTH, noon + timedelta(hours=3), FOUR_HOURS, capacity=5),
        ]
    )
    dispatcher = Dispatcher(roster)

    assert dispatcher.frees_at(Job(NORTH, noon)) == noon + timedelta(hours=3)
    assert dispatcher.frees_at(Job(SOUTH, noon)) == noon


def test_two_shifts_freeing_together_answer_with_that_moment(noon):
    start = noon + timedelta(hours=1)
    roster = Roster(
        [
            Shift("anna", NORTH, start, FOUR_HOURS, capacity=5),
            Shift("boris", NORTH, start, FOUR_HOURS, capacity=5),
        ]
    )

    assert Dispatcher(roster).frees_at(Job(NORTH, noon)) == start


def test_the_policy_does_not_move_the_moment(noon):
    roster = Roster(
        [
            Shift("anna", NORTH, noon + timedelta(hours=2), FOUR_HOURS, capacity=5),
            Shift("boris", NORTH, noon + timedelta(hours=1), FOUR_HOURS, capacity=5),
        ]
    )
    board = CooldownBoard(cooldown=TWENTY)
    job = Job(NORTH, noon)

    by_load = Dispatcher(roster, cooldowns=board)
    by_start = Dispatcher(roster, EarliestStart(), board)

    assert by_load.frees_at(job) == noon + timedelta(hours=1)
    assert by_start.frees_at(job) == by_load.frees_at(job)


def test_a_refusal_leaves_the_answer_of_the_old_dispatcher_alone(noon):
    roster = Roster([Shift("anna", NORTH, noon, FOUR_HOURS, capacity=5)])
    dispatcher = Dispatcher(roster, cooldowns=CooldownBoard(cooldown=TWENTY))
    job = Job(NORTH, noon)

    after = dispatcher.refuse("anna", noon)

    assert dispatcher.frees_at(job) == noon
    assert after.frees_at(job) == noon + timedelta(minutes=20)


def test_the_answer_is_a_moment_at_which_someone_takes_the_job(noon):
    roster = Roster(
        [
            Shift("anna", NORTH, noon, FOUR_HOURS, capacity=5),
            Shift("boris", NORTH, noon + timedelta(hours=2), FOUR_HOURS, capacity=5),
        ]
    )
    dispatcher = Dispatcher(roster, cooldowns=CooldownBoard(cooldown=TWENTY)).refuse(
        "anna", noon
    )
    job = Job(NORTH, noon)

    assert dispatcher.assign(job) is None
    freed = dispatcher.frees_at(job)
    assert freed == noon + timedelta(minutes=20)
    assert dispatcher.assign(Job(NORTH, freed)).worker == "anna"
    assert dispatcher.frees_at(Job(NORTH, freed)) == freed


def test_the_zone_the_job_is_written_in_changes_nothing(noon):
    east = timezone(timedelta(hours=3))
    shift = Shift("anna", NORTH, noon + timedelta(hours=1), FOUR_HOURS, capacity=5)
    dispatcher = Dispatcher(Roster([shift]))

    local = Job(NORTH, noon.astimezone(east))
    assert local.at != noon.replace(tzinfo=east)
    assert dispatcher.frees_at(local) == shift.start
    assert dispatcher.frees_at(local) == dispatcher.frees_at(Job(NORTH, noon))
