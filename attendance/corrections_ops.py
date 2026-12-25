"""Tombstone-ledger удаления правок + кросс-процессный undo (этап 3)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Moscow")
LEDGER = Path("data/ledger/corrections_delete.jsonl")


def append(entry: dict) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    entry = {**entry, "ts": datetime.now(TZ).isoformat()}
    with LEDGER.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def last_tombstone() -> dict | None:
    if not LEDGER.exists():
        return None
    lines = [ln for ln in LEDGER.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return None
    last = json.loads(lines[-1])
    return last if last.get("action") == "delete" else None


def delete_correction(con: sqlite3.Connection, cid: int) -> dict | None:
    row = con.execute("SELECT * FROM corrections WHERE id=?", (cid,)).fetchone()
    if row is None:
        return None
    append({"action": "delete", "kind": "correction", "row": dict(row)})
    con.execute("DELETE FROM corrections WHERE id=?", (cid,))
    con.commit()
    return dict(row)


def undo_correction(con: sqlite3.Connection) -> int | None:
    tb = last_tombstone()
    if not tb or tb.get("kind") != "correction":
        return None
    r = tb["row"]
    cur = con.execute(
        "INSERT INTO corrections(month,employee_id,day,action,cin,cout,worked,source,"
        "confidence,note,accepted) VALUES(?,?,?,?,?,?,?,?,?,?,1)",
        (
            r["month"],
            r["employee_id"],
            r["day"],
            r["action"],
            r["cin"],
            r["cout"],
            r["worked"],
            r["source"],
            r["confidence"],
            r["note"],
        ),
    )
    con.commit()
    append({"action": "undo", "kind": "correction", "id": cur.lastrowid})
    return cur.lastrowid
