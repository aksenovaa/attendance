"""workly_first: хронология пар, глюк-пары, снятие только по allowlist."""

import importlib.util
from pathlib import Path

from attendance.store.db import connect

_SPEC = importlib.util.spec_from_file_location(
    "workly_first", Path(__file__).resolve().parents[1] / "tools" / "workly_first.py"
)
assert _SPEC and _SPEC.loader
_wf = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_wf)


def _seed(con, pairs):
    con.execute(
        "INSERT INTO employees (employee_id, full_name, shop, exclude_from_timesheet)"
        " VALUES (1,'Тест','wide',0)"
    )
    for stamp, code in pairs:
        con.execute(
            "INSERT INTO events_raw (event_key, employee_id, event_full_date,"
            " event_code, mode, source, pulled_at, run_id) VALUES (?,?,?,?,?,?,?,?)",
            (f"1|{stamp}|{code}", 1, stamp, code, "auto", "api", "", "t"),
        )
    con.commit()


def test_stray_out_from_previous_shift(tmp_path):
    con = connect(Path(tmp_path) / "s.sqlite")
    _seed(con, [("2026-12-26 00:41:00", 1), ("2026-12-26 07:57:00", 0)])
    assert _wf.workly_pair(con, 1, "2026-12", 26) is None


def test_glitch_equal_times(tmp_path):
    con = connect(Path(tmp_path) / "g.sqlite")
    _seed(con, [("2026-12-04 05:02:00", 0), ("2026-12-04 05:02:30", 1)])
    w = _wf.workly_pair(con, 1, "2026-12", 4)
    assert w[0] == "glitch" and w[3] == 0
    assert _wf.classify(1440, w) == ("workly_glitch", 0)


def test_glitch_short_pair(tmp_path):
    con = connect(Path(tmp_path) / "h.sqlite")
    _seed(con, [("2026-12-15 20:02:00", 0), ("2026-12-15 20:03:00", 1)])
    assert _wf.workly_pair(con, 1, "2026-12", 15)[0] == "glitch"


def test_valid_pair(tmp_path):
    con = connect(Path(tmp_path) / "v.sqlite")
    _seed(con, [("2026-12-04 08:00:00", 0), ("2026-12-04 20:00:00", 1)])
    w = _wf.workly_pair(con, 1, "2026-12", 4)
    assert w[0] == "pair" and w[3] == 720


def test_drop_only_allowlisted(tmp_path):
    con = connect(Path(tmp_path) / "a.sqlite")
    _seed(con, [("2026-12-04 08:00:00", 0), ("2026-12-04 20:00:00", 1)])
    f = tmp_path / "c.csv"
    f.write_text(
        "employee;day;cin;cout;hours;action;confidence;source;note\n"
        "Тест;4;08:00;20:00;12:00;set;high;paper_adj;x\n",
        encoding="utf-8",
    )
    rows = _wf.sweep(con, "2026-12", [str(f)], set())
    assert rows[0]["cat"] == "keep_workly" and rows[0]["drop"] is False
    assert _wf.sweep(con, "2026-12", [str(f)], {"Тест"})[0]["drop"] is True
