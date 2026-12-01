"""Арбитраж бумага↔Workly по правилам Андрея 01.12.2026.

conflict |Δ| <= paper_keep_workly_max_min -> keep Workly (без правки);
workly_only -> keep Workly (без правки);
paper_only / часы поверх Выходного -> генерация смены по бумаге (cin профильный);
|Δ| > порога или часы поверх Отпуска -> очередь Андрея (без правки).
Источник правок: paper_adj (отдельный source, не затирает decision/scan/synth).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from attendance.config import load_settings
from attendance.store.db import connect
from attendance.timeutil import hm_to_min, min_to_hm

ALIAS = {
    "Таланцева Н.": "Таланцева Наталья",
    "Коняхина О.": "Коняхина Ольга",
    "Малькова Ю.": "Малькова Юлия",
    "Симакова С.": "Симакова Светлана",
    "Аринаркина О.": "Аринаркина Ольга",
    "Тараненко А.": "Тараненко Алик",
    "Живорыкин И.": "Живорыкин Илья",
    "Карулин В.": "Карулин Владимир",
    "Григорьев В.": "Григорьев Владимир",
    "Юсов И.": "Юсов Игорь",
    "Эктор П.": "Пердмо Эктор",
    "Ковбас П.": "Ковбас Павел",
    "Герман Ш.": "Шумиков Герман",
    "Ковалева Т.": "Ковалева Татьяна",
    "Альфредо": "Альфредо",
}
GENERATE_MISSING = {
    "Таланцева Наталья",
    "Коняхина Ольга",
    "Малькова Юлия",
    "Симакова Светлана",
    "Аринаркина Ольга",
    "Живорыкин Илья",
    "Григорьев Владимир",
    "Пердмо Эктор",
    "Ковбас Павел",
    "Шумиков Герман",
    "Ковалева Татьяна",
}
DAY_MIN = 24 * 60


def paper_min(hours: str) -> int:
    hours = hours.strip()
    if "," in hours:
        whole, frac = hours.split(",")
        return int(whole) * 60 + (30 if frac == "5" else int(frac))
    return int(hours) * 60


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", required=True)
    ap.add_argument("--paper", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cin", default="08:00")
    args = ap.parse_args()

    keep_max = int(
        yaml.safe_load(Path("config/rules.yaml").read_text(encoding="utf-8"))[
            "paper_keep_workly_max_min"
        ]
    )
    settings = load_settings()
    con = connect(settings.db_path)
    names = {
        " ".join(r["full_name"].split()): r["employee_id"]
        for r in con.execute("SELECT employee_id, full_name FROM employees")
    }
    run = con.execute(
        "SELECT run_id FROM shifts_final WHERE day LIKE ? ORDER BY rowid DESC LIMIT 1",
        (f"{args.month}%",),
    ).fetchone()[0]
    paper = json.loads(Path(args.paper).read_text(encoding="utf-8"))

    lines = ["employee;day;cin;cout;hours;action;confidence;source;note"]
    queue: list[str] = []
    kept = generated = 0
    cin = hm_to_min(args.cin)
    for cell in paper["cells"]:
        if cell["confidence"] == "low":
            continue
        full = ALIAS.get(cell["employee_raw"], cell["employee_raw"])
        eid = names.get(" ".join(full.split()))
        if eid is None:
            continue
        day = f"{args.month}-{cell['day']:02d}"
        row = con.execute(
            "SELECT worked_min, state FROM shifts_final WHERE run_id=? AND employee_id=? AND day=?",
            (run, eid, day),
        ).fetchone()
        pmin = paper_min(cell["hours"])
        worked = row["worked_min"] if row else None
        state = row["state"] if row else ""
        if state == "Отпуск":
            queue.append(f"{full} д{cell['day']}: часы поверх Отпуска")
            continue
        if worked:
            if abs(pmin - worked) <= keep_max:
                kept += 1
            else:
                queue.append(
                    f"{full} д{cell['day']}: бумага {min_to_hm(pmin)} vs workly {min_to_hm(worked)} (> {keep_max} мин)"
                )
            continue
        if full in GENERATE_MISSING:
            cout = (cin + pmin) % DAY_MIN
            lines.append(
                f"{full};{cell['day']};{min_to_hm(cin)};{min_to_hm(cout)};{min_to_hm(pmin)};"
                f"set;high;paper_adj;арбитраж 01.12: день из бумаги (Workly пусто/Выходной)"
            )
            generated += 1
        else:
            queue.append(f"{full} д{cell['day']}: paper_only вне списка генерации")
    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"keep Workly: {kept}; сгенерировано: {generated}; очередь: {len(queue)}")
    for q in queue:
        print("  QUEUE:", q)


if __name__ == "__main__":
    main()
