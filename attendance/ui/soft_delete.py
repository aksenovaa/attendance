"""Soft-delete/undo поверх CLI + tombstone-ledger (этап 3, кросс-процессно)."""

from __future__ import annotations

import sqlite3

from attendance import corrections_ops as ops
from attendance.ui import write_via_cli as w


def remove_correction(con: sqlite3.Connection, cid: int) -> int:
    return w.remove_correction(con, cid)


def remove_vacation(con: sqlite3.Connection, vid: int) -> int:
    row = con.execute("SELECT * FROM vacations WHERE id=?", (vid,)).fetchone()
    if row is None:
        return 0
    ops.append({"action": "delete", "kind": "vacation", "row": dict(row)})
    w.vac_del(con, vid)
    return vid


def last_tombstone() -> dict | None:
    return ops.last_tombstone()


def undo_last(con: sqlite3.Connection) -> str:
    tb = ops.last_tombstone()
    if not tb:
        return "нет tombstone"
    if tb["kind"] == "correction":
        return f"правка восстановлена id={w.correction_undo()}"
    r = tb["row"]
    vid = w.vac_add(
        con, r["employee_id"], r["start_date"], r["end_date"], r["reason"], r["source"]
    )
    ops.append({"action": "undo", "kind": "vacation", "id": vid})
    return f"отпуск восстановлен id={vid}"
