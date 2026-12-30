"""Планировщик минимальных вставок (спека 02_API_DATA, v2.1 01.12.2026).

API умеет только добавление. Правила:
- Workly пусто + утверждённая пара -> in+out;
- Workly только in + утверждённый out -> out;
- Workly только out + утверждённый cin -> in;
- события есть, но утверждённые времена не совпадают -> not_pushable
  (документируемое расхождение; правка только в UI Workly вручную);
- мультипары, дни без утверждённых часов и source='api' -> не трогаем.
Уход ночной смены (cout < cin) ищется на следующих сутки (out_day).
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..merge import FinalRow
from .models import Insert, InsertPlan

TZ = ZoneInfo("Europe/Moscow")
LOCAL_ONLY_ID_MIN = 990_000  # локальные сотрудники без Workly: не пушим никогда


def _hm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _events(con: sqlite3.Connection, eid: int, day: str, code: int) -> list[str]:
    return [
        r["event_full_date"][11:16]
        for r in con.execute(
            "SELECT event_full_date FROM events_raw"
            " WHERE employee_id=? AND event_full_date LIKE ? AND event_code=?",
            (eid, f"{day}%", code),
        )
    ]


def _at(base: datetime, hm: str, next_day: bool = False) -> datetime:
    h, m = (int(x) for x in hm.split(":"))
    d = base.replace(hour=h, minute=m)
    return d + timedelta(days=1) if next_day else d


def _minutes(hm: str) -> int:
    h, m = (int(x) for x in hm.split(":"))
    return h * 60 + m


def _pair_minutes(ins: list[str], outs: list[str], cross: bool) -> int | None:
    """Симуляция однопарного дня после вставки: last-in-wins → первый уход после прихода.

    None — валидную пару построить нельзя (бродячий out раньше прихода в тех же сутках).
    """
    if not ins or not outs:
        return None
    start = max(_minutes(x) for x in ins)
    vals = [_minutes(x) for x in outs]
    if cross:
        return min(vals) + 1440 - start
    later = [v for v in vals if v >= start]
    return min(later) - start if later else None


def _insert_tolerance() -> int:
    """Допуск минимальных вставок из config/rules.yaml (вариант B, 30.12.2026)."""
    from pathlib import Path

    import yaml

    path = Path(__file__).resolve().parents[2] / "config" / "rules.yaml"
    rules = yaml.safe_load(path.read_text(encoding="utf-8"))
    return int(rules["writeback"]["min_insert_tolerance_min"])


def plan(con: sqlite3.Connection, month: str, rows: list[FinalRow]) -> InsertPlan:
    run_id = uuid.uuid4().hex[:12]
    inserts: list[Insert] = []
    not_pushable: list[tuple[int, str, str]] = []
    year, mon = (int(x) for x in month.split("-"))
    tol = _insert_tolerance()

    for row in rows:
        if row.employee_id >= LOCAL_ONLY_ID_MIN:
            continue
        if row.state or row.source == "api":
            continue
        if not row.worked or row.worked <= 0 or row.cin is None or row.cout is None:
            continue
        day = f"{year}-{mon:02d}-{row.day:02d}"
        if (row.pairs or 1) > 1:
            not_pushable.append((row.employee_id, day, "multi-pair"))
            continue
        base = datetime(year, mon, row.day, tzinfo=TZ)
        cross = row.cout < row.cin
        out_day = (base + timedelta(days=1)).strftime("%Y-%m-%d") if cross else day
        cin_hm, cout_hm = _hm(row.cin), _hm(row.cout)
        ins = _events(con, row.employee_id, day, 0)
        outs = _events(con, row.employee_id, out_day, 1)
        src = f"writeback:{run_id}"

        if not ins and not outs:
            inserts.append(
                Insert(row.employee_id, _at(base, cin_hm), 0, "synth_insert", src)
            )
            inserts.append(
                Insert(
                    row.employee_id, _at(base, cout_hm, cross), 1, "synth_insert", src
                )
            )
        elif ins and not outs:
            sim = _pair_minutes(ins, [cout_hm], cross)
            if sim is None or abs(sim - row.worked) > tol:
                not_pushable.append(
                    (row.employee_id, day, f"min-out: {sim} vs {row.worked}")
                )
                continue
            inserts.append(
                Insert(
                    row.employee_id, _at(base, cout_hm, cross), 1, "synth_insert", src
                )
            )
        elif outs and not ins:
            sim = _pair_minutes([cin_hm], outs, cross)
            if sim is None or abs(sim - row.worked) > tol:
                not_pushable.append(
                    (row.employee_id, day, f"min-in: {sim} vs {row.worked}")
                )
                continue
            inserts.append(
                Insert(row.employee_id, _at(base, cin_hm), 0, "synth_insert", src)
            )
        else:
            if cin_hm in ins and cout_hm in outs:
                continue
            not_pushable.append(
                (
                    row.employee_id,
                    day,
                    f"workly {min(ins)}-{max(outs)} vs утверждено {cin_hm}-{cout_hm}",
                )
            )
    return InsertPlan(
        run_id=run_id, month=month, inserts=inserts, not_pushable=not_pushable
    )
