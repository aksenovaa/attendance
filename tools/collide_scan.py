"""Сверка сканов с Workly по категориям REVIEW_BRIEF (match/conflict/no_out/glitch/paper_only)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from attendance.config import load_settings
from attendance.store.db import connect
from attendance.timeutil import hm_to_min, min_to_hm

TOL = 30  # допуск бумаги, мин (R7)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", required=True)
    ap.add_argument("--scans", required=True)
    args = ap.parse_args()

    settings = load_settings()
    con = connect(settings.db_path)
    run = con.execute(
        "SELECT run_id FROM shifts_final WHERE day LIKE ? ORDER BY rowid DESC LIMIT 1",
        (f"{args.month}%",),
    ).fetchone()[0]
    names = {
        " ".join(r["full_name"].split()): r["employee_id"]
        for r in con.execute("SELECT employee_id, full_name FROM employees")
    }
    scans = json.loads(Path(args.scans).read_text(encoding="utf-8"))

    print(f"run_id={run}")
    for e in scans["entries"]:
        emp = " ".join(e["employee_raw"].split())
        eid = names.get(emp)
        if eid is None:
            print(f"  {emp} д{e['day']}: paper_only (нет в ростере)")
            continue
        day_iso = f"{args.month}-{e['day']:02d}"
        row = con.execute(
            "SELECT cin, cout, worked_min, span_min, pairs, state"
            " FROM shifts_final WHERE run_id=? AND employee_id=? AND day=?",
            (run, eid, day_iso),
        ).fetchone()
        if row is None:
            print(f"  {emp} д{e['day']}: paper_only (нет строки в shifts_final)")
            continue
        if row["state"]:
            print(
                f"  {emp} д{e['day']}: conflict (в Workly state={row['state']}, на бумаге времена)"
            )
            continue
        if row["cout"] is None:
            kind = "no_out" if e.get("cout") else "no_out(без правки на скане)"
            print(
                f"  {emp} д{e['day']}: {kind}; Workly cin={min_to_hm(row['cin'])}; бумага cout={e.get('cout')}"
            )
            continue
        if row["cin"] == row["cout"] or row["worked_min"] == 0:
            print(
                f"  {emp} д{e['day']}: glitch; Workly {min_to_hm(row['cin'])}->{min_to_hm(row['cout'])}"
                f" worked={min_to_hm(row['worked_min'] or 0)}; бумага: {e.get('note')}"
            )
            continue
        msgs = []
        if e.get("cout") and hm_to_min(e["cout"]) != row["cout"]:
            msgs.append(f"cout бумага={e['cout']} workly={min_to_hm(row['cout'])}")
        if (
            e.get("hours")
            and abs(hm_to_min(e["hours"]) - (row["worked_min"] or 0)) > TOL
        ):
            msgs.append(
                f"hours бумага={e['hours']} workly={min_to_hm(row['worked_min'] or 0)}"
            )
        if (
            e.get("hours")
            and row["span_min"] is not None
            and hm_to_min(e["hours"]) > row["span_min"]
        ):
            msgs.append(
                f"hours больше окна Workly span={min_to_hm(row['span_min'])} — времена на бумаге иные"
            )
        if msgs:
            print(f"  {emp} д{e['day']}: conflict; " + "; ".join(msgs))
        else:
            print(f"  {emp} д{e['day']}: match")


if __name__ == "__main__":
    main()
