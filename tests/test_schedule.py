"""Tests for the scheduling algorithm."""

from datetime import date, timedelta

from planner import parse_days_off
from schedule import build_schedule, course_weights, days_until, split_day


def courses_for_test():
    return [
        {"id": 1, "name": "CS 101", "nearest_due": None},
        {"id": 2, "name": "MATH 250", "nearest_due": None},
    ]


def test_closer_deadline_gets_more_time():
    today = date.today()
    soon = (today + timedelta(days=2)).isoformat()
    later = (today + timedelta(days=10)).isoformat()
    courses = [
        {"id": 1, "name": "urgent", "nearest_due": soon},
        {"id": 2, "name": "chill", "nearest_due": later},
    ]
    plan = build_schedule(courses, hours_per_day=2.0, start=today, days=1)
    by_course = {p["course_id"]: p["minutes"] for p in plan}
    assert by_course[1] > by_course[2]


def test_day_total_matches_available_hours():
    plan = build_schedule(courses_for_test(), hours_per_day=2.0, days=7)
    totals = {}
    for item in plan:
        totals[item["day"]] = totals.get(item["day"], 0) + item["minutes"]
    assert len(totals) == 7
    assert all(total == 120 for total in totals.values())


def test_course_without_deadlines_still_gets_something():
    # baseline weight should keep no-deadline courses from starving
    today = date.today()
    soon = (today + timedelta(days=1)).isoformat()
    courses = [
        {"id": 1, "name": "urgent", "nearest_due": soon},
        {"id": 2, "name": "no-deadline", "nearest_due": None},
    ]
    weights = course_weights(courses, today)
    assert weights[2] > 0
    assert weights[1] > weights[2]


def test_weights_fall_off_with_distance():
    today = date.today()
    c = lambda cid, d: {  # noqa: E731 - test helper
        "id": cid,
        "name": str(cid),
        "nearest_due": (today + timedelta(days=d)).isoformat(),
    }
    weights = course_weights([c(1, 2), c(2, 4), c(3, 8)], today)
    assert weights[1] > weights[2] > weights[3]


def test_split_day_rounding_keeps_total():
    alloc = split_day(120, {1: 1.0, 2: 1.0, 3: 1.0})
    assert sum(alloc.values()) == 120


def test_split_day_overshoot_keeps_every_course():
    # 20 minutes across 6 equal courses: each rounds up to a 5-minute
    # block (30 total), so the overshoot used to zero out the top course
    alloc = split_day(20, {i: 1.0 for i in range(1, 7)})
    assert sum(alloc.values()) == 20
    assert len(alloc) == 6
    assert all(mins > 0 for mins in alloc.values())


def test_split_day_overshoot_small_total():
    alloc = split_day(15, {1: 1.0, 2: 1.0, 3: 1.0, 4: 1.0})
    assert sum(alloc.values()) == 15
    assert len(alloc) == 4


def test_split_day_half_block_share_keeps_every_course():
    # 10 minutes across 4 equal courses is exactly half a 5-minute
    # block each; round() is half-to-even, so round(0.5) == 0 zeroed
    # every course and the leftover path gave the whole day to course 1
    alloc = split_day(10, {i: 1.0 for i in range(1, 5)})
    assert sum(alloc.values()) == 10
    assert len(alloc) == 4
    assert max(alloc.values()) - min(alloc.values()) <= 1


def test_split_day_non_block_total():
    # total that isn't a multiple of 5 still sums exactly
    alloc = split_day(23, {1: 1.0, 2: 1.0, 3: 1.0})
    assert sum(alloc.values()) == 23
    assert len(alloc) == 3


def test_schedule_spans_seven_days():
    plan = build_schedule(courses_for_test(), days=7)
    days = {item["day"] for item in plan}
    assert len(days) == 7


def test_days_off_are_skipped():
    # start on a Monday so the window contains exactly one Sunday
    monday = date(2026, 10, 19)
    assert monday.weekday() == 0
    plan = build_schedule(courses_for_test(), start=monday, days=7,
                          days_off={6})
    days = {item["day"] for item in plan}
    assert len(days) == 6
    for day in days:
        assert date.fromisoformat(day).weekday() != 6


def test_days_off_keep_day_totals():
    monday = date(2026, 10, 19)
    plan = build_schedule(courses_for_test(), hours_per_day=2.0,
                          start=monday, days=7, days_off={5, 6})
    totals = {}
    for item in plan:
        totals[item["day"]] = totals.get(item["day"], 0) + item["minutes"]
    assert len(totals) == 5
    assert all(total == 120 for total in totals.values())


def test_carryover_lands_on_first_day_only():
    # 30 missed minutes for course 1 roll onto day 1, not every day
    monday = date(2026, 10, 19)
    plan = build_schedule(courses_for_test(), hours_per_day=2.0,
                          start=monday, days=2, carryover={1: 30})
    totals = {}
    for item in plan:
        totals[item["day"]] = totals.get(item["day"], 0) + item["minutes"]
    assert totals["2026-10-19"] == 150
    assert totals["2026-10-20"] == 120


def test_carryover_skips_days_off():
    # first day is off, so the missed minutes land on the next study day
    monday = date(2026, 10, 19)
    plan = build_schedule(courses_for_test(), hours_per_day=2.0,
                          start=monday, days=2, days_off={0},
                          carryover={1: 30})
    assert {item["day"] for item in plan} == {"2026-10-20"}
    by_course = {p["course_id"]: p["minutes"] for p in plan}
    assert by_course[1] == 60 + 30  # half the day (60) + carried 30


def test_carryover_reaches_course_with_no_split():
    # with a tiny daily budget the low-weight course rounds to zero minutes
    # and drops out of the split -- carried minutes still give it a slot
    today = date.today()
    courses = [
        {"id": 1, "name": "urgent",
         "nearest_due": (today + timedelta(days=1)).isoformat()},
        {"id": 2, "name": "background", "nearest_due": None},
    ]
    plan = build_schedule(courses, hours_per_day=1 / 12, days=1,
                          carryover={2: 20})
    by_course = {p["course_id"]: p["minutes"] for p in plan}
    assert by_course[2] == 20


def test_carryover_ignores_unknown_courses():
    plan = build_schedule(courses_for_test(), hours_per_day=2.0, days=1,
                          carryover={99: 45})
    assert {p["course_id"] for p in plan} == {1, 2}
    assert sum(p["minutes"] for p in plan) == 120


def test_parse_days_off_accepts_names_and_numbers():
    assert parse_days_off("sun") == {6}
    assert parse_days_off("sat,sun") == {5, 6}
    assert parse_days_off("Sunday") == {6}
    assert parse_days_off("0,2,4") == {0, 2, 4}


def test_parse_days_off_rejects_unknown_days():
    import pytest

    with pytest.raises(SystemExit):
        parse_days_off("funday")


def test_days_until_accepts_legacy_compact_dates():
    # deadlines stored before the Nov 24 canonical-date fix can still sit
    # in the DB as "20261201"; days_until split on "-" and crashed on them
    today = date(2026, 11, 30)
    assert days_until("20261201", today) == 1
    assert days_until("2026-12-01", today) == 1


def test_huge_hours_capped_at_a_full_day():
    # 1e308 is finite, so the callers' "more than 0" check passes it,
    # and hours * 60 overflowed to inf -- int() raised OverflowError
    plan = build_schedule(courses_for_test(), hours_per_day=1e308, days=1)
    assert sum(p["minutes"] for p in plan) == 24 * 60


def test_course_weights_accepts_legacy_compact_due():
    today = date(2026, 11, 30)
    weights = course_weights(
        [{"id": 1, "name": "Math", "nearest_due": "20261201"}], today)
    assert weights[1] > 0
