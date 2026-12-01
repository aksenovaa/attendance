"""R2 офсета: приход из Workly + часы с бумаги → уход (считает Python)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from attendance.config import load_settings
from attendance.store.db import connect
from attendance.timeutil import hm_to_min, min_to_hm

DAY_MIN = 24 * 60


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", required=True)
    ap.add_argument("--paper", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    settings = load_settings()
    con = connect(settings.db_path)
    run = con.execute(
        "SELECT run_id FROM shifts_final WHERE day LIKE ? ORDER BY rowid DESC LIMIT 1",
        (f"{args.month}%",),
    ).fetchone()[0]
    names = {
        r["full_name"].strip(): r["employee_id"]
        for r in con.execute("SELECT employee_id, full_name FROM employees")
    }
    items = json.loads(Path(args.paper).read_text(encoding="utf-8"))

    lines = ["employee;day;cin;cout;hours;action;confidence;source;note"]
    for it in items:
        eid = names.get(it["employee"])
        if eid is None:
            print(f"  ПРОПУСК: {it['employee']} не в ростере")
            continue
        row = con.execute(
            "SELECT cin, cout FROM shifts_final WHERE run_id=? AND employee_id=? AND day=?",
            (run, eid, f"{args.month}-{it['day']:02d}"),
        ).fetchone()
        if row is None or row["cin"] is None:
            print(f"  ПРОПУСК: {it['employee']} д{it['day']} — нет прихода в Workly")
            continue
        if row["cout"] is not None:
            print(f"  ПРОПУСК: {it['employee']} д{it['day']} — уход уже есть")
            continue
        cout = (hm_to_min(row["cin"]) + hm_to_min(it["hours"])) % DAY_MIN
        lines.append(
            f"{it['employee']};{it['day']};{min_to_hm(row['cin'])};{min_to_hm(cout)};"
            f"{it['hours']};set;{it['confidence']};scan:2026-11_offset_matrix;"
            f"уход = приход Workly + часы матрицы"
        )
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"-> {args.out}: строк {len(lines) - 1}")


if __name__ == "__main__":
    main()
