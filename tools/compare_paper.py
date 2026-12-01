"""Сверка бумажной матрицы офсета с shifts_final (REVIEW_BRIEF, допуск R7 ±30 мин)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from attendance.config import load_settings
from attendance.store.db import connect

TOL = 30  # минут, допуск бумаги (R7)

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
    args = ap.parse_args()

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

    by_emp: dict[str, dict[int, tuple[int, str]]] = {}
    for cell in paper["cells"]:
        if cell["confidence"] == "low":
            continue  # П2: low не входит в итог
        by_emp.setdefault(cell["employee_raw"], {})[cell["day"]] = (
            paper_min(cell["hours"]),
            cell["confidence"],
        )

    total_conflicts = 0
    for raw, days in by_emp.items():
        full = ALIAS.get(raw, raw)
        eid = names.get(" ".join(full.split()))
        if eid is None:
            print(f"{raw}: paper_only (нет в ростере)")
            continue
        rows = {
            int(r["day"][8:10]): (r["worked_min"], r["state"], r["source"])
            for r in con.execute(
                "SELECT day, worked_min, state, source FROM shifts_final"
                " WHERE run_id=? AND employee_id=? AND day LIKE ?",
                (run, eid, f"{args.month}%"),
            )
        }
        p_sum = sum(v[0] for v in days.values())
        w_sum = sum(w or 0 for w, _, _ in rows.values())
        conflicts = []
        for day, (pmin, _) in sorted(days.items()):
            worked, state, _src = rows.get(day, (None, "", ""))
            if state in ("Выходной", "Отпуск") and pmin:
                conflicts.append((day, pmin, worked, f"state={state}"))
            elif (worked is None or worked == 0) and pmin:
                conflicts.append((day, pmin, worked, "paper_only"))
            elif abs(pmin - (worked or 0)) > TOL:
                conflicts.append((day, pmin, worked, "conflict"))
        for day, (worked, state, _src) in sorted(rows.items()):
            if day not in days and (worked or 0) > 0 and state == "":
                conflicts.append((day, None, worked, "workly_only"))
        total_conflicts += len(conflicts)
        ph, pm = divmod(p_sum, 60)
        wh, wm = divmod(w_sum, 60)
        print(
            f"\n=== {full} === бумага {ph}:{pm:02d} | workly {wh}:{wm:02d} | расхождений: {len(conflicts)}"
        )
        for day, pmin, worked, kind in conflicts:
            pstr = f"{pmin // 60}:{pmin % 60:02d}" if pmin is not None else "-"
            wstr = f"{worked // 60}:{worked % 60:02d}" if worked else "-"
            print(f"  д{day:02d}: бумага={pstr} workly={wstr} [{kind}]")
    print(
        f"\nИТОГО расхождений: {total_conflicts} (допуск ±{TOL} мин, low-ячейки исключены)"
    )


if __name__ == "__main__":
    main()
