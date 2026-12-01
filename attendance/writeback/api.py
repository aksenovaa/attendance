"""POST clockin/clockout в Workly: проверка существования, ledger после каждой вставки."""

from __future__ import annotations

from zoneinfo import ZoneInfo

import requests

from ..config import Settings
from ..ingest.workly_api import WorklyClient
from .ledger import append_writeback_entry
from .models import Insert

TZ = ZoneInfo("Europe/Moscow")
POST_TIMEOUT = 90
LOCATION_DEFAULT = 29384


def _event_exists(client: WorklyClient, ins: Insert) -> bool:
    day = ins.event_time.strftime("%Y-%m-%d")
    stamp = ins.event_time.strftime("%Y-%m-%d %H:%M:%S")
    items = client.get_all(
        "reports/inouts", start_date=day, end_date=day, ids=[ins.employee_id]
    )
    return any(
        it.get("event_full_date") == stamp and int(it.get("event_code", -1)) == ins.code
        for it in items
    )


def apply(inserts: list[Insert], settings: Settings, run_id: str) -> None:
    """Отправляет вставки; уже существующие в Workly события пропускает и пишет в ledger."""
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
