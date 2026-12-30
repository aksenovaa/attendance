"""Вариант B: минимальная вставка допустима, если пара регистра близка к утверждённой."""

from pathlib import Path
from types import SimpleNamespace

from attendance.store.db import connect
from attendance.writeback.planner import _insert_tolerance, plan


def _row(cin, cout, worked, day):
    return SimpleNamespace(
        employee_id=1,
        day=day,
        state="",
        source="paper_adj",
        cin=cin,
        cout=cout,
        worked=worked,
        pairs=1,
    )


def _seed(con, events):
    con.execute(
        "INSERT INTO employees (employee_id, full_name, shop, exclude_from_timesheet)"
        " VALUES (1,'Тест','offset',0)"
    )
    for stamp, code in events:
        con.execute(
            "INSERT INTO events_raw (event_key, employee_id, event_full_date,"
            " event_code, mode, source, pulled_at, run_id) VALUES (?,?,?,?,?,?,?,?)",
            (f"1|{stamp}|{code}", 1, stamp, code, "auto", "api", "", "t"),
        )
    con.commit()


def test_tolerance_from_config():
    assert _insert_tolerance() == 30


def test_stray_in_blocks_out_insert(tmp_path):
    """Саркисян 10.12: in 20:53 (ошибка типа) + наш out 20:53 → пара 0 мин."""
    con = connect(Path(tmp_path) / "a.sqlite")
    _seed(con, [("2026-12-10 20:53:00", 0)])
    p = plan(con, "2026-12", [_row(500, 1253, 753, 10)])
    assert p.inserts == []
    assert len(p.not_pushable) == 1 and "min-out" in p.not_pushable[0][2]


def test_stray_out_blocks_in_insert(tmp_path):
    """Альфредо 14.12: бродячий out 08:02 + наш in 08:00 → пара 2 мин вместо 12 ч."""
    con = connect(Path(tmp_path) / "b.sqlite")
    _seed(con, [("2026-12-14 08:02:00", 1)])
    p = plan(con, "2026-12", [_row(480, 1200, 720, 14)])
    assert p.inserts == []
    assert len(p.not_pushable) == 1 and "min-in" in p.not_pushable[0][2]


def test_close_out_allows_in_insert(tmp_path):
    """Живорыкин 15.12: out 20:02 vs утверждённый 20:00 → Δ2 мин, вставка разрешена."""
    con = connect(Path(tmp_path) / "c.sqlite")
    _seed(con, [("2026-12-15 20:02:00", 1)])
    p = plan(con, "2026-12", [_row(480, 1200, 720, 15)])
    assert len(p.inserts) == 1 and p.inserts[0].code == 0
    assert p.not_pushable == []


def test_empty_day_still_pair(tmp_path):
    con = connect(Path(tmp_path) / "d.sqlite")
    _seed(con, [])
    p = plan(con, "2026-12", [_row(480, 1200, 720, 20)])
    assert len(p.inserts) == 2
