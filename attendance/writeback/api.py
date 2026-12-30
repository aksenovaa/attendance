"""POST clockin/clockout в Workly: проверка существования, ledger после каждой вставки."""

from __future__ import annotations

import json
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from ..config import Settings
from ..ingest.workly_api import WorklyClient
from .ledger import append_writeback_entry
from .models import Insert

TZ = ZoneInfo("Europe/Moscow")
POST_TIMEOUT = 90
PAPER_PREFIXES = ("paper_adj", "synth_paper", "synth_r9")


def _verified_sources(month: str) -> list[str]:
    p = Path(f"data/verified/{month}.json")
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8")).get("sources", [])


def _source_ok(src: str, allowed: list[str]) -> bool:
    return any(
        src == a or (a.endswith("*") and src.startswith(a[:-1])) for a in allowed
    )


def _verified_days(month: str) -> set[tuple[str, int]]:
    """Утверждённые манифестом дни: (ФИО, номер дня). Пусто, если манифеста/days нет."""
    p = Path(f"data/verified/{month}.json")
    if not p.exists():
        return set()
    out: set[tuple[str, int]] = set()
    for line in json.loads(p.read_text(encoding="utf-8")).get("days", []):
        parts = line.split(";")
        if len(parts) >= 2:
            out.add((parts[0].strip(), int(parts[1])))
    return out


_NAMES: dict[int, str] = {}


def _names() -> dict[int, str]:
    if not _NAMES:
        from attendance.config import load_settings
        from attendance.store.db import connect

        con = connect(load_settings().db_path)
        _NAMES.update(
            {
                r["employee_id"]: r["full_name"].strip()
                for r in con.execute("SELECT employee_id, full_name FROM employees")
            }
        )
    return _NAMES


def _insert_allowed(ins: Insert, month: str, allowed: list[str]) -> bool:
    """Манифест покрывает ДЕНЬ вставки (или день начала ночной смены), а не только источник."""
    days = _verified_days(month)
    if not days:
        return not ins.source.startswith(PAPER_PREFIXES) or _source_ok(
            ins.source, allowed
        )
    if ins.source == "api":
        return True
    name = _names().get(ins.employee_id, str(ins.employee_id))
    d = ins.event_time.day
    prev_ok = ins.code == 1 and (name, d - 1) in days  # ночной out за предыдущий день
    return (name, d) in days or prev_ok


LOCATION_DEFAULT = 29384


_CACHE: dict[str, list[dict]] = {}


def _day_events(client: WorklyClient, employee_id: int, day: str) -> list[dict]:
    import calendar

    key = day[:7]
    if key not in _CACHE:
        y, m = (int(x) for x in key.split("-"))
        last = calendar.monthrange(y, m)[1]
        _CACHE[key] = client.get_all(
            "reports/inouts", start_date=f"{key}-01", end_date=f"{key}-{last:02d}"
        )
    return [
        it
        for it in _CACHE[key]
        if int(it.get("employee_id", -1)) == employee_id
        and str(it.get("event_full_date", "")).startswith(day)
    ]


def _event_exists(client: WorklyClient, ins: Insert) -> bool:
    day = ins.event_time.strftime("%Y-%m-%d")
    hm = ins.event_time.strftime("%H:%M")
    return any(
        int(it.get("event_code", -1)) == ins.code
        and str(it.get("event_full_date", ""))[11:16] == hm
        for it in _day_events(client, ins.employee_id, day)
    )


def apply(inserts: list[Insert], settings: Settings, run_id: str, month: str) -> None:
    """Отправляет вставки; уже существующие в Workly события пропускает и пишет в ledger."""
    allowed = _verified_sources(month)
    blocked = [i for i in inserts if not _insert_allowed(i, month, allowed)]
    if blocked:
        print(f"СТОП: {len(blocked)} вставок из непроверенных бумажных источников.")
        print(
            f"Запустите: python tools/verify_paper.py --month {month} --paper <file> --confirm"
        )
        for i in blocked[:20]:
            print("  ", i.employee_id, i.event_time, i.source)
        raise SystemExit(1)
    client = WorklyClient(settings)
    ledger_path = settings.data_dir / "ledger" / "writeback.jsonl"
    sent = skipped = 0
    for ins in inserts:
        pre = _event_exists(client, ins)
        if not pre:
            endpoint = "times/clockin" if ins.code == 0 else "times/clockout"
            payload = {
                "employee_id": ins.employee_id,
                "location_id": LOCATION_DEFAULT,
                "event_time": ins.event_time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            try:
                client.post(endpoint, payload, timeout=POST_TIMEOUT)
            except requests.exceptions.RequestException as exc:
                print(f"СТОП на emp={ins.employee_id} {ins.event_time}: {exc}")
                print(
                    "повторите команду — отправленное пропустится проверкой существования"
                )
                raise SystemExit(1) from exc
        append_writeback_entry(
            ledger_path,
            run_id=run_id,
            employee_id=ins.employee_id,
            event_time=ins.event_time.isoformat(),
            code=ins.code,
            reason=ins.reason if not pre else f"{ins.reason}|preexisting",
            source=ins.source,
        )
        if pre:
            skipped += 1
        else:
            sent += 1
            kind = "in " if ins.code == 0 else "out"
            print(f"  {kind} emp={ins.employee_id} {ins.event_time}")
    print(f"writeback-apply: отправлено {sent}, уже в Workly {skipped}")
