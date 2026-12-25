"""Soft-delete правок/отпусков: tombstone в ledger + undo (этап 2)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from attendance.intake import Correction, add_one
from attendance.intake import remove_correction as _remove_raw
from attendance.vacations import add as _vac_add_raw
from attendance.vacations import remove as _vac_del_raw

TZ = ZoneInfo("Europe/Moscow")
LEDGER = Path("data/ledger/corrections_delete.jsonl")
LAST: dict | None = None


def _append(entry: dict) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    entry = {**entry, "ts": datetime.now(TZ).isoformat()}
    with LEDGER.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def remove_correction(con: sqlite3.Connection, cid: int) -> int:
    global LAST
    row = con.execute("SELECT * FROM corrections WHERE id=?", (cid,)).fetchone()
    if row is None:
        return 0
    LAST = {"kind": "correction", "row": dict(row)}
    _append({"action": "delete", **LAST})
    _remove_raw(con, cid)
    return cid


def remove_vacation(con: sqlite3.Connection, vid: int) -> int:
    global LAST
    row = con.execute("SELECT * FROM vacations WHERE id=?", (vid,)).fetchone()
    if row is None:
        return 0
    LAST = {"kind": "vacation", "row": dict(row)}
    _append({"action": "delete", **LAST})
    _vac_del_raw(con, vid)
    return vid


def undo_last(con: sqlite3.Connection) -> str:
    global LAST
    tb = LAST
    LAST = None
    if not tb:
        return "нет tombstone"
    row = tb["row"]
    if tb["kind"] == "correction":
        cid = add_one(
            con,
            row["month"],
            Correction(
                employee_id=row["employee_id"],
                day=row["day"],
                action=row["action"],
                cin=row["cin"],
                cout=row["cout"],
                worked=row["worked"],
                source=row["source"],
                confidence=row["confidence"],
                note=(row["note"] or "") + " [undo]",
            ),
        )
        _append({"action": "undo", "kind": "correction", "id": cid})
        return f"правка восстановлена id={cid}"
    vid = _vac_add_raw(
        con,
        row["employee_id"],
        row["start_date"],
        row["end_date"],
        row["reason"],
        row["source"],
    )
    _append({"action": "undo", "kind": "vacation", "id": vid})
    return f"отпуск восстановлен id={vid}"
