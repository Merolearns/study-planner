"""Tests for the study-planner CLI argument handling."""

import pytest

import db
import planner
from planner import build_parser


def test_quality_out_of_range_rejected():
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["review", "done", "1", "--quality", "7"])
    with pytest.raises(SystemExit):
        parser.parse_args(["review", "done", "1", "--quality", "0"])


def test_quality_in_range_accepted():
    parser = build_parser()
    for q in ("1", "3", "5"):
        args = parser.parse_args(["review", "done", "1", "--quality", q])
        assert args.quality == int(q)


def _conn(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDY_PLANNER_HOME", str(tmp_path))
    return db.connect()


def test_course_add_rejects_non_positive_hours(tmp_path, monkeypatch):
    conn = _conn(tmp_path, monkeypatch)
    parser = build_parser()
    for hours in ("0", "-3", "nan", "inf"):
        args = parser.parse_args(["course", "add", "Math", "--hours", hours])
        with pytest.raises(SystemExit, match="more than 0"):
            planner.cmd_course_add(conn, args)
    # and a positive value still works
    args = parser.parse_args(["course", "add", "Math", "--hours", "4"])
    planner.cmd_course_add(conn, args)
    assert conn.execute(
        "SELECT hours_per_week FROM courses WHERE name = 'Math'"
    ).fetchone()[0] == 4.0
    conn.close()


def test_course_add_duplicate_still_reported(tmp_path, monkeypatch):
    conn = _conn(tmp_path, monkeypatch)
    parser = build_parser()
    args = parser.parse_args(["course", "add", "Math"])
    planner.cmd_course_add(conn, args)
    with pytest.raises(SystemExit, match="already exists"):
        planner.cmd_course_add(conn, args)
    conn.close()


def test_course_add_case_variant_is_a_duplicate(tmp_path, monkeypatch):
    # UNIQUE is case-sensitive but find_course is not, so "math" used
    # to insert next to "Math" and stay unreachable by name
    conn = _conn(tmp_path, monkeypatch)
    parser = build_parser()
    planner.cmd_course_add(conn, parser.parse_args(["course", "add", "Math"]))
    for variant in ("math", "MATH"):
        with pytest.raises(SystemExit, match="already exists"):
            planner.cmd_course_add(
                conn, parser.parse_args(["course", "add", variant])
            )
    assert conn.execute("SELECT COUNT(*) FROM courses").fetchone()[0] == 1
    conn.close()


def test_course_add_db_failure_is_not_reported_as_duplicate():
    import sqlite3

    class FailingConn:
        def execute(self, *args, **kwargs):
            raise sqlite3.OperationalError("disk I/O error")

        def commit(self):
            pass

    parser = build_parser()
    args = parser.parse_args(["course", "add", "Math"])
    # a real DB failure must surface, not be misreported as "already exists"
    with pytest.raises(sqlite3.OperationalError):
        planner.cmd_course_add(FailingConn(), args)


def test_deadline_add_stores_canonical_date(tmp_path, monkeypatch):
    conn = _conn(tmp_path, monkeypatch)
    parser = build_parser()
    args = parser.parse_args(["course", "add", "Math"])
    planner.cmd_course_add(conn, args)
    # compact ISO form is accepted by fromisoformat on 3.11+ but must be
    # stored as YYYY-MM-DD, or the SQL date('now') comparison and
    # schedule.days_until both break on the stored value
    args = parser.parse_args(["deadline", "add", "Math", "exam", "20261201"])
    planner.cmd_deadline_add(conn, args)
    stored = conn.execute("SELECT due_date FROM deadlines").fetchone()[0]
    assert stored == "2026-12-01"
    conn.close()


def test_plan_rejects_non_positive_hours(tmp_path, monkeypatch):
    conn = _conn(tmp_path, monkeypatch)
    parser = build_parser()
    args = parser.parse_args(["course", "add", "Math"])
    planner.cmd_course_add(conn, args)
    for hours in ("0", "-2", "nan", "inf"):
        args = parser.parse_args(["plan", "--hours", hours])
        with pytest.raises(SystemExit, match="more than 0"):
            planner.cmd_plan(conn, args)
    conn.close()


def test_plan_gives_overdue_course_the_most_time(tmp_path, monkeypatch):
    # course_weights pins past-due deadlines at the max weight, but
    # cmd_plan filtered nearest_due to due_date >= date('now'), so a
    # course whose only deadline was already late got baseline minutes
    # -- less than a course due next week.
    from datetime import date, timedelta

    conn = _conn(tmp_path, monkeypatch)
    parser = build_parser()
    today = date.today()
    for name, offset in (("Overdue", -2), ("Future", 7)):
        args = parser.parse_args(["course", "add", name])
        planner.cmd_course_add(conn, args)
        args = parser.parse_args([
            "deadline", "add", name, "work",
            (today + timedelta(days=offset)).isoformat(),
        ])
        planner.cmd_deadline_add(conn, args)
    args = parser.parse_args(["plan", "--hours", "2"])
    planner.cmd_plan(conn, args)
    day0 = {
        row["name"]: row["minutes"]
        for row in conn.execute(
            "SELECT c.name AS name, s.minutes AS minutes FROM schedule_items s "
            "JOIN courses c ON c.id = s.course_id "
            "WHERE s.day = (SELECT MIN(day) FROM schedule_items)"
        )
    }
    assert day0["Overdue"] > day0["Future"]
    conn.close()


def test_course_add_rejects_blank_and_strips_padding(tmp_path, monkeypatch):
    # the CLI stored the name raw: a blank course, or " Math " padded,
    # which find_course's exact match could never find again -- the web
    # form already strips and rejects blanks
    conn = _conn(tmp_path, monkeypatch)
    parser = build_parser()
    with pytest.raises(SystemExit, match="can't be empty"):
        planner.cmd_course_add(conn, parser.parse_args(["course", "add", "   "]))
    planner.cmd_course_add(conn, parser.parse_args(["course", "add", "  Math  "]))
    assert conn.execute("SELECT name FROM courses").fetchone()[0] == "Math"
    assert planner.find_course(conn, "Math")["name"] == "Math"
    conn.close()
