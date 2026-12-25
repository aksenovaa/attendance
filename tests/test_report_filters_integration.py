"""#3: фильтры на реальном build_final (контракт FinalRow.day=int)."""

from pathlib import Path

from attendance.intake import Correction, save
from attendance.merge import build_final
from attendance.report.filters import apply_report_filters
from attendance.store.db import connect


def test_filters_on_real_build(tmp_path):
    con = connect(Path(tmp_path) / "t.sqlite")
    con.execute(
        "INSERT INTO employees (employee_id, full_name, shop, exclude_from_timesheet)"
        " VALUES (1, 'Тест', 'offset', 0)"
    )
    for stamp, code in (("2026-10-01 08:00:00", 0), ("2026-10-01 18:00:00", 1)):
        con.execute(
            "INSERT INTO events_raw (event_key, employee_id, event_full_date,"
            " event_code, mode, source, pulled_at, run_id) VALUES (?,?,?,?,?,?,?,?)",
            (f"1|{stamp}|{code}", 1, stamp, code, "auto", "api", "", "t"),
        )
    con.commit()
    save(
        con,
        "2026-10",
        [Correction(1, 2, "add", "08:00", "20:00", None, "manual:t", "high", "")],
        "manual:t",
    )
    rows = build_final(con, "2026-10", "run1")
    names = {1: "Тест"}
    fr, _, meta = apply_report_filters(
        con, rows, names, "2026-10", "Тест", "2026-10-01", "2026-10-02", None, None
    )
    assert len(fr) == 2
    assert "Выписка" in meta["name_stem"] and "01-02" in meta["name_stem"]
    _, _, meta2 = apply_report_filters(
        con, rows, names, "2026-10", None, None, None, None, None
    )
    assert meta2["name_stem"] == "Полный табель"
