"""Inbox: read-only очередь + черновики (append/read/clear)."""

from pathlib import Path

from attendance.store.db import connect
from attendance.ui import inbox_logic as il


def test_inbox_counts_and_draft(tmp_path):
    con = connect(Path(tmp_path) / "t.sqlite")
    con.execute(
        "INSERT INTO employees (employee_id, full_name, shop, exclude_from_timesheet)"
        " VALUES (1,'Тест','offset',0)"
    )
    con.execute(
        "INSERT INTO events_raw (event_key, employee_id, event_full_date, event_code,"
        " mode, source, pulled_at, run_id) VALUES ('1|a|0',1,'2026-10-01 08:00:00',0,'auto','api','','t')"
    )
    con.commit()
    from attendance.merge import build_final

    build_final(con, "2026-10", "r1")
    rows = il.inbox_rows(con, "2026-10")
    assert len(rows["r2"]) == 1
    assert il.read_draft("2026-10") == []
    il.append_draft(
        "2026-10",
        {
            "employee": "Тест",
            "day": "1",
            "cout": "20:00",
            "action": "set",
            "confidence": "high",
            "source": il.default_source(),
            "note": "t",
        },
    )
    assert len(il.read_draft("2026-10")) == 1
    il.clear_draft("2026-10")
    assert il.read_draft("2026-10") == []
