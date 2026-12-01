"""Планировщик минимальных вставок (спека 02_API_DATA, v2 01.12.2026).

API умеет только добавление. Правила:
- Workly пусто + утверждённая пара -> in+out;
- Workly только in + утверждённый out -> out;
- Workly только out + утверждённый cin -> in;
- времена Workly расходятся с утверждёнными -> not_pushable (документируемое
  расхождение; исправить можно только удалением/правкой в UI Workly вручную);
- мультипары, дни без утверждённых часов и source='api' -> не трогаем.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..merge import FinalRow
from .models import Insert, InsertPlan

TZ = ZoneInfo("Europe/Moscow")


def plan(con: sqlite3.Connection, month: str, rows: list[FinalRow]) -> InsertPlan:
    run_id = uuid.uuid4().hex[:12]
    inserts: list[Insert] = []
    not_pushable: list[tuple[int, str, str]] = []
    year, mon = (int(x) for x in month.split("-"))

    for row in rows:
        if row.state or row.source == "api":
            continue
        if not row.worked or row.worked <= 0 or row.cin is None or row.cout is None:
            continue
        day = f"{year}-{mon:02d}-{row.day:02d}"
        if (row.pairs or 1) > 1:
            not_pushable.append((row.employee_id, day, "multi-pair"))
            continue
        ev = con.execute(
            "SELECT event_code, event_full_date FROM events_raw"
            " WHERE employee_id=? AND event_full_date LIKE ?",
            (row.employee_id, f"{day}%"),
        ).fetchall()
        ins = [e["event_full_date"][11:16] for e in ev if e["event_code"] == 0]
        outs = [e["event_full_date"][11:16] for e in ev if e["event_code"] == 1]
        cin_hm = f"{row.cin // 60:02d}:{row.cin % 60:02d}"
        cout_hm = f"{row.cout // 60:02d}:{row.cout % 60:02d}"

        def dt(hm: str, next_day: bool = False, _day: int = row.day) -> datetime:
            h, m = (int(x) for x in hm.split(":"))
            d = datetime(year, mon, _day, h, m, tzinfo=TZ)
            return d + timedelta(days=1) if next_day else d

        need_in = not ins
        need_out = not outs
        if ins and outs:
            if min(ins) == cin_hm and max(outs) == cout_hm:
                continue
            not_pushable.append(
                (
                    row.employee_id,
                    day,
                    f"workly {min(ins)}-{max(outs)} vs утверждено {cin_hm}-{cout_hm}",
                )
            )
            continue
        if need_in:
            inserts.append(
                Insert(
                    row.employee_id,
                    dt(cin_hm),
                    0,
                    "synth_insert",
                    f"writeback:{run_id}",
                )
            )
        if need_out:
            inserts.append(
                Insert(
                    row.employee_id,
                    dt(cout_hm, next_day=row.cout < row.cin),
                    1,
                    "synth_insert",
                    f"writeback:{run_id}",
                )
            )
    return InsertPlan(
        run_id=run_id, month=month, inserts=inserts, not_pushable=not_pushable
    )
