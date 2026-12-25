"""Inbox: read-only очередь решений + черновики правок (запись только через CLI)."""

from __future__ import annotations

import csv
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Moscow")

DRAFT_HEADER = [
    "employee",
    "day",
    "cin",
    "cout",
    "hours",
    "action",
    "confidence",
    "source",
    "note",
]


def last_run(con: sqlite3.Connection, month: str) -> str:
    r = con.execute(
        "SELECT run_id FROM shifts_final WHERE day LIKE ? ORDER BY rowid DESC LIMIT 1",
        (f"{month}%",),
    ).fetchone()
    return r["run_id"] if r else ""


def inbox_rows(con: sqlite3.Connection, month: str) -> dict[str, list]:
    run = last_run(con, month)
    today = datetime.now(TZ).date().isoformat()
    r2 = [
        dict(r)
        for r in con.execute(
            "SELECT employee_id, day, cin FROM shifts_final WHERE run_id=? AND day LIKE ?"
            " AND state='' AND COALESCE(cin,'')!='' AND COALESCE(cout,'')='' AND day < ?",
            (run, f"{month}%", today),
        )
    ]
    live = [
        dict(r)
        for r in con.execute(
            "SELECT employee_id, day, cin FROM shifts_final WHERE run_id=? AND day LIKE ?"
            " AND state='' AND COALESCE(cin,'')!='' AND COALESCE(cout,'')='' AND day = ?",
            (run, f"{month}%", today),
        )
    ]
    mp = [
        dict(r)
        for r in con.execute(
            "SELECT employee_id, day, pairs, worked_min FROM shifts_final"
            " WHERE run_id=? AND day LIKE ? AND pairs>1",
            (run, f"{month}%"),
        )
    ]
    low = [
        dict(r)
        for r in con.execute(
            "SELECT id, employee_id, day, action, source, note FROM corrections"
            " WHERE month=? AND accepted=0",
            (month,),
        )
    ]
    return {"r2": r2, "live": live, "multipairs": mp, "low": low}


def draft_path(month: str) -> Path:
    return Path(f"data/ui_drafts/{month}.csv")


def read_draft(month: str) -> list[dict]:
    p = draft_path(month)
    if not p.exists():
        return []
    with p.open(encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh, delimiter=";"))


def append_draft(month: str, row: dict) -> None:
    p = draft_path(month)
    p.parent.mkdir(parents=True, exist_ok=True)
    new = not p.exists()
    with p.open("a", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=DRAFT_HEADER, delimiter=";")
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in DRAFT_HEADER})


def clear_draft(month: str) -> None:
    p = draft_path(month)
    if p.exists():
        p.unlink()


def default_source() -> str:
    return f"decision:{datetime.now(ZoneInfo('Europe/Moscow')).date().isoformat()}"
