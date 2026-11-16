"""The pieces a plan is built from, and the edges where a plan stops speaking.

``Horizon`` and ``Holidays`` draw the days, ``ShiftPattern`` the hours; what is
pinned here is where those spans end and what they refuse. The plan-level cases
at the bottom are the ones a happy path never reaches: a plan with nothing to
draw, a plan whose zone moves a shift to another day, and a plan whose rest rule
is stricter than that of the roster it is applied to.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

import pytest

from shift_planner import (
    ActivityWindow,
    Holidays,
    Horizon,
    InsufficientRestError,
    Plan,
    Roster,
    Shift,
    ShiftPattern,
)

UTC = timezone.utc
EAST = timezone(timedelta(hours=3))
EIGHT = timedelta(hours=8)

# Monday 2026-05-04 through Sunday 2026-05-10.
MONDAY = date(2026, 5, 4)
HORIZON = Horizon(MONDAY, days=7)
ANNA = ShiftPattern("anna", "depot-north", time(8), EIGHT, {0, 1, 2, 3, 4})

ZOE_NIGHT = Shift("zoe", "depot-south", datetime(2026, 5, 4, 16, tzinfo=UTC), EIGHT)
ZOE_MORNING = Shift(
    "zoe", "depot-south", datetime(2026, 5, 5, 8, tzinfo=UTC), timedelta(hours=4)
)
ZOE_EARLY = Shift(
    "zoe", "depot-south", datetime(2026, 5, 5, 7, tzinfo=UTC), timedelta(hours=4)
)


def make_pattern(
    worker="anna", location="depot-north", at=time(8), length=EIGHT, **kwargs
) -> ShiftPattern:
    return ShiftPattern(worker, location, at, length, **kwargs)


def test_a_horizon_is_half_open():
    assert HORIZON.end == date(2026, 5, 11)
    assert HORIZON.covers(MONDAY)
    assert HORIZON.covers(date(2026, 5, 10))
    assert not HORIZON.covers(HORIZON.end)
    assert not HORIZON.covers(MONDAY - timedelta(days=1))
    assert len(HORIZON) == 7
    assert list(HORIZON)[0] == MONDAY
    assert list(HORIZON)[-1] == date(2026, 5, 10)


def test_a_one_day_horizon_holds_exactly_that_day():
    one = Horizon(MONDAY, days=1)
    assert list(one) == [MONDAY]
    assert one.end == date(2026, 5, 5)
    assert not one.covers(one.end)


def test_a_horizon_walks_over_a_month_boundary():
    assert list(Horizon(date(2026, 4, 29), days=4)) == [
        date(2026, 4, 29),
        date(2026, 4, 30),
        date(2026, 5, 1),
        date(2026, 5, 2),
    ]


@pytest.mark.parametrize("days", [0, -1])
def test_a_horizon_shorter_than_a_day_is_refused(days):
    with pytest.raises(ValueError):
        Horizon(MONDAY, days=days)


def test_holidays_drop_duplicates_and_iterate_in_order():
    holidays = Holidays([date(2026, 5, 6), date(2026, 5, 4), date(2026, 5, 6)])

    assert len(holidays) == 2
    assert list(holidays) == [date(2026, 5, 4), date(2026, 5, 6)]
    assert date(2026, 5, 6) in holidays
    assert date(2026, 5, 5) not in holidays


def test_a_plan_keeps_every_day_by_default():
    assert len(Holidays()) == 0
    assert MONDAY not in Holidays()


def test_a_pattern_defaults_to_the_working_week():
    pattern = make_pattern()

    assert pattern.weekdays == frozenset({0, 1, 2, 3, 4})
    assert pattern.occurs_on(MONDAY)
    assert not pattern.occurs_on(date(2026, 5, 9))
    assert not pattern.occurs_on(date(2026, 5, 10))


def test_weekdays_are_normalised_to_a_set():
    pattern = make_pattern(weekdays=[6, 6, 0])

    assert pattern.weekdays == frozenset({0, 6})
    assert pattern.occurs_on(date(2026, 5, 10))


def test_a_pattern_reads_its_hour_in_the_zone_it_is_given():
    pattern = make_pattern(weekdays={0}, capacity=12)

    in_utc = pattern.shift_on(MONDAY)
    in_east = pattern.shift_on(MONDAY, EAST)

    assert in_utc.start == datetime(2026, 5, 4, 8, tzinfo=UTC)
    assert in_east.start == datetime(2026, 5, 4, 8, tzinfo=EAST)
    assert in_east.start.astimezone(UTC) == datetime(2026, 5, 4, 5, tzinfo=UTC)
    assert in_utc.capacity == in_east.capacity == 12
    assert in_utc.length == in_east.length == EIGHT


def test_a_pattern_hands_its_window_to_the_shift_it_draws():
    window = ActivityWindow(
        early_tolerance=timedelta(minutes=30), late_cutoff=timedelta(hours=2)
    )
    shift = make_pattern(weekdays={0}, window=window).shift_on(MONDAY)

    assert shift.window == window
    assert shift.opens_at == datetime(2026, 5, 4, 7, 30, tzinfo=UTC)
    assert shift.closes_at == datetime(2026, 5, 4, 10, tzinfo=UTC)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"worker": "  "},
        {"location": ""},
        {"at": time(8, tzinfo=UTC)},
        {"weekdays": set()},
        {"weekdays": {7}},
        {"weekdays": {-1}},
        {"length": timedelta(0)},
        {"length": timedelta(hours=-1)},
        {"capacity": 0},
    ],
)
def test_pattern_rejects_nonsense(kwargs):
    with pytest.raises(ValueError):
        make_pattern(**kwargs)


def test_a_plan_without_patterns_speaks_for_nothing():
    plan = Plan(horizon=HORIZON)
    roster = Roster(
        [Shift("anna", "depot-north", datetime(2026, 5, 5, 8, tzinfo=UTC), EIGHT)]
    )

    assert plan.workers == frozenset()
    assert plan.shifts() == ()
    assert len(plan.roster()) == 0
    assert not plan.claims(roster.shifts[0])
    assert plan.applied_to(roster) == roster


def test_a_plan_that_draws_nothing_still_clears_what_it_claims():
    plan = Plan(horizon=HORIZON, patterns=[ANNA], holidays=Holidays(HORIZON))
    stale = Shift("anna", "depot-north", datetime(2026, 5, 5, 8, tzinfo=UTC), EIGHT)
    foreign = Shift("zoe", "depot-south", datetime(2026, 5, 5, 9, tzinfo=UTC), EIGHT)

    assert len(plan.roster()) == 0
    assert plan.applied_to(Roster([stale, foreign])).shifts == (foreign,)


def test_a_worker_the_plan_never_names_is_left_alone():
    plan = Plan(horizon=HORIZON, patterns=[ANNA])
    zoe = Shift("zoe", "depot-north", datetime(2026, 5, 5, 8, tzinfo=UTC), EIGHT)

    assert not plan.claims(zoe)


def test_the_zone_decides_which_day_a_shift_falls_on():
    late_sunday = Shift(
        "anna", "depot-north", datetime(2026, 5, 10, 23, tzinfo=UTC), timedelta(hours=1)
    )
    early_monday = Shift(
        "anna", "depot-north", datetime(2026, 5, 3, 22, tzinfo=UTC), timedelta(hours=1)
    )

    in_utc = Plan(horizon=HORIZON, patterns=[ANNA])
    in_east = Plan(horizon=HORIZON, patterns=[ANNA], zone=EAST)

    assert in_utc.claims(late_sunday)
    assert not in_east.claims(late_sunday)
    assert not in_utc.claims(early_monday)
    assert in_east.claims(early_monday)


def test_a_holiday_outside_the_horizon_changes_nothing():
    plain = Plan(horizon=HORIZON, patterns=[ANNA])
    far = Plan(
        horizon=HORIZON, patterns=[ANNA], holidays=Holidays([date(2026, 6, 1)])
    )

    assert far.roster() == plain.roster()


def test_applying_a_plan_keeps_the_stricter_rest_rule():
    plan = Plan(horizon=HORIZON, patterns=[ANNA])

    redrawn = plan.applied_to(Roster([ZOE_NIGHT, ZOE_MORNING], rest=EIGHT))

    assert redrawn.rest == EIGHT
    assert len(redrawn.for_worker("anna")) == 5
    assert len(redrawn.for_worker("zoe")) == 2


def test_applying_a_plan_can_tighten_a_roster_into_a_rest_clash():
    plan = Plan(horizon=HORIZON, patterns=[ANNA], rest=EIGHT)
    loose = Roster([ZOE_NIGHT, ZOE_EARLY])

    assert len(loose) == 2
    with pytest.raises(InsufficientRestError):
        plan.applied_to(loose)


def test_a_plan_rejects_a_negative_rest():
    with pytest.raises(ValueError):
        Plan(horizon=HORIZON, patterns=[ANNA], rest=timedelta(hours=-1))
