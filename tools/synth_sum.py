"""Синтез R9 v2: распределить заявленную сумму по графику сотрудника-референса."""

from __future__ import annotations

import argparse
from pathlib import Path

from attendance.config import load_settings
from attendance.store.db import connect
from attendance.timeutil import hm_to_min, min_to_hm

DAY_MIN = 24 * 60


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", required=True)
    ap.add_argument("--employee", required=True)
    ap.add_argument("--target", required=True, help="целевая сумма ЧЧ:ММ")
    ap.add_argument("--ref", required=True, help="сотрудник-референс (график)")
    ap.add_argument("--cin", default="09:00", help="профильный приход")
    ap.add_argument(
        "--jitter", type=int, default=0, help="разброс прихода ±мин (шаг 5)"
    )
    ap.add_argument("--seed", type=int, default=7, help="зёрнышко разброса")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    settings = load_settings()
    con = connect(settings.db_path)
    names = {
        r["full_name"].strip(): r["employee_id"]
        for r in con.execute("SELECT employee_id, full_name FROM employees")
    }
    if args.employee not in names:
        raise SystemExit(f"сотрудник не найден: {args.employee}")
    rid = names[args.ref]
    run = con.execute(
        "SELECT run_id FROM shifts_final WHERE day LIKE ? ORDER BY rowid DESC LIMIT 1",
        (f"{args.month}%",),
    ).fetchone()[0]
    rows = con.execute(
        "SELECT day FROM shifts_final"
        " WHERE run_id=? AND employee_id=? AND state='' AND (cin IS NOT NULL OR cout IS NOT NULL)"
        " ORDER BY day",
        (run, rid),
    ).fetchall()
    days = [int(r["day"][8:10]) for r in rows]

    import random

    total = hm_to_min(args.target)
    base, rem = divmod(total, len(days))
    cin_base = hm_to_min(args.cin)
    step = max(1, args.jitter // 5)

    lines = ["employee;day;cin;cout;hours;action;confidence;source;note"]
    for i, d in enumerate(days):
        w = base + (1 if i < rem else 0)
        off = (
            5 * random.Random(f"{args.seed}-{d}").randint(-step, step)
            if args.jitter
            else 0
        )
        cin = min(DAY_MIN - 1, max(0, cin_base + off))
        cout = (cin + w) % DAY_MIN
        lines.append(
            f"{args.employee};{d};{min_to_hm(cin)};{min_to_hm(cout)};{min_to_hm(w)};"
            f"set;high;synth_r9;синтез v2 {args.target} по графику {args.ref}"
        )
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"дней={len(days)} база={min_to_hm(base)} остаток+1мин={rem} -> {args.out}")


if __name__ == "__main__":
    main()
