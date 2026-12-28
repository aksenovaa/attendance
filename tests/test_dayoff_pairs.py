"""A: dayoff/vacation обнуляют pairs — день не висит в очереди мультипар."""

from pathlib import Path

from attendance.intake import Correction, save
from attendance.merge import build_final
from attendance.store.db import connect


def _seed_two_pairs(con):
    con.execute(
        "INSERT INTO employees (employee_id, full_name, shop, exclude_from_timesheet)"
        " VALUES (1,'Тест','offset',0)"
    )
    for stamp, code in (
        ("2026-10-01 08:00:00", 0),
        ("2026-10-01 12:00:00", 1),
        ("2026-10-01 13:00:00", 0),
        ("2026-10-01 18:00:00", 1),
    ):
        con.execute(
            "INSERT INTO events_raw (event_key, employee_id, event_full_date,"
            " event_code, mode, source, pulled_at, run_id) VALUES (?,?,?,?,?,?,?,?)",
            (f"1|{stamp}|{code}", 1, stamp, code, "auto", "api", "", "t"),
        )
    con.commit()


def test_dayoff_resets_pairs(tmp_path):
    con = connect(Path(tmp_path) / "t.sqlite")
    _seed_two_pairs(con)
    base = {r.day: r for r in build_final(con, "2026-10", "r1")}
    assert base[1].pairs == 2
    save(
        con,
        "2026-10",
        [Correction(1, 1, "dayoff", None, None, None, "ui:t", "high", "")],
        "ui:t",
    )
    row = {r.day: r for r in build_final(con, "2026-10", "r2")}[1]
    assert row.pairs == 0
    assert row.state == "Выходной"
    assert row.worked is None
