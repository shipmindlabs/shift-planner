"""The promises a plan keeps, pinned in plain UTC.

Nothing here crosses a daylight-saving transition, so the answers depend on the
plan alone: the zone rules are pinned in ``tests/test_dst.py``. What is checked
here is the contract itself — redrawing is a fixed point, shifts the plan does
not own survive it, a holiday and a limit bite in a stated place, and a pattern
handed in twice counts once.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

import pytest

from shift_planner import Holidays, Horizon, Plan, Roster, Shift, ShiftPattern

UTC = timezone.utc
# Monday 2026-05-04 through Sunday 2026-05-10, far from any transition.
HORIZON = Horizon(date(2026, 5, 4), days=7)
WORKDAYS = frozenset({0, 1, 2, 3, 4})
EIGHT = timedelta(hours=8)

ANNA = ShiftPattern("anna", "depot-north", time(8), EIGHT, WORKDAYS, capacity=12)
BORIS = ShiftPattern("boris", "depot-north", time(16), EIGHT, WORKDAYS)


def make_plan(**overrides) -> Plan:
    settings: dict = {"horizon": HORIZON, "patterns": (ANNA, BORIS)}
    settings.update(overrides)
    return Plan(**settings)


def dates_of(shifts) -> list[date]:
    return [shift.start.date() for shift in shifts]


def test_a_plan_draws_the_same_roster_every_time():
    plan = make_plan()
    assert plan.roster() == plan.roster()
    assert {shift.start.utcoffset() for shift in plan.roster()} == {timedelta(0)}


def test_applying_a_plan_twice_is_applying_it_once():
    plan = make_plan()

    once = plan.applied_to(Roster())
    assert once == plan.roster()
    assert plan.applied_to(once) == once
    assert plan.applied_to(plan.applied_to(once)) == once


def test_redrawing_replaces_only_what_the_plan_owns():
    plan = make_plan()
    foreign = Shift(
        "zoe", "depot-south", datetime(2026, 5, 5, 9, tzinfo=UTC), timedelta(hours=6)
    )
    beyond_horizon = Shift(
        "anna", "depot-north", datetime(2026, 5, 12, 8, tzinfo=UTC), EIGHT
    )
    stale = Shift(
        "anna", "depot-north", datetime(2026, 5, 5, 20, tzinfo=UTC), timedelta(hours=2)
    )

    redrawn = plan.applied_to(Roster([foreign, beyond_horizon, stale]))

    assert foreign in redrawn
    assert beyond_horizon in redrawn
    assert stale not in redrawn
    assert redrawn.for_worker("anna") == plan.roster().for_worker("anna") + (
        beyond_horizon,
    )
    assert plan.applied_to(redrawn) == redrawn


def test_a_holiday_removes_that_day_for_every_pattern():
    wednesday = date(2026, 5, 6)
    drawn = make_plan(holidays=Holidays([wednesday])).roster()

    assert len(make_plan().roster()) == 10
    assert len(drawn) == 8
    assert wednesday not in dates_of(drawn)
    assert wednesday not in dates_of(drawn.for_worker("anna"))
    assert wednesday not in dates_of(drawn.for_worker("boris"))


@pytest.mark.parametrize("limit", [3, timedelta(hours=24)])
def test_a_limit_cuts_the_tail_of_the_horizon_not_its_head(limit):
    drawn = make_plan(limits={"anna": limit}).roster()

    assert dates_of(drawn.for_worker("anna")) == [
        date(2026, 5, 4),
        date(2026, 5, 5),
        date(2026, 5, 6),
    ]
    assert len(drawn.for_worker("boris")) == 5


def test_a_pattern_handed_in_twice_counts_once():
    twin = ShiftPattern("anna", "depot-north", time(8), EIGHT, WORKDAYS, capacity=12)
    plan = Plan(horizon=HORIZON, patterns=(ANNA, twin, ANNA))

    assert twin == ANNA
    assert plan.patterns == (ANNA,)

    drawn = plan.roster()
    assert len(drawn) == 5
    assert drawn == make_plan(patterns=(ANNA,)).roster()
    assert plan.applied_to(drawn) == drawn
