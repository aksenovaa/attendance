"""Сверка бумажной матрицы офсета с shifts_final (REVIEW_BRIEF + арбитраж 01.12)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from attendance.config import load_settings
from attendance.store.db import connect

TOL = 30  # допуск бумаги R7, мин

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
    paper["cells"] = [
        c
        for c in paper.get("cells", [])
        if str(c.get("hours", "")).strip() not in ("", "-", "—", "–", "−")
    ]

    by_emp: dict[str, dict[int, int]] = {}
    for cell in paper["cells"]:
        if cell["confidence"] == "low":
            continue
        by_emp.setdefault(cell["employee_raw"], {})[cell["day"]] = paper_min(
            cell["hours"]
        )

    total_bad = total_kept = total_info = 0
    for raw, days in by_emp.items():
        full = ALIAS.get(raw, raw)
        eid = names.get(" ".join(full.split()))
        if eid is None:
            print(f"{raw}: paper_only (нет в ростере)")
            continue
        rows = {
            int(r["day"][8:10]): (r["worked_min"], r["state"])
            for r in con.execute(
                "SELECT day, worked_min, state FROM shifts_final"
                " WHERE run_id=? AND employee_id=? AND day LIKE ?",
                (run, eid, f"{args.month}%"),
            )
        }
        p_sum = sum(days.values())
        w_sum = sum(w or 0 for w, _ in rows.values())
        bad: list[str] = []
        kept = info = 0
        for day, pmin in sorted(days.items()):
            worked, state = rows.get(day, (None, ""))
            if state == "Отпуск" and pmin:
                bad.append(f"д{day:02d}: часы поверх Отпуска")
            elif (worked is None or worked == 0) and pmin:
                bad.append(
                    f"д{day:02d}: paper_only (бумага {pmin // 60}:{pmin % 60:02d})"
                )
            elif abs(pmin - (worked or 0)) > TOL:
                if abs(pmin - (worked or 0)) <= keep_max:
                    kept += 1
                else:
                    bad.append(f"д{day:02d}: conflict > {keep_max} мин")
        for day, (worked, state) in sorted(rows.items()):
            if day not in days and (worked or 0) > 0 and state == "":
                info += 1
        total_bad += len(bad)
        total_kept += kept
        total_info += info
        ph, pm = divmod(p_sum, 60)
        wh, wm = divmod(w_sum, 60)
        print(
            f"\n=== {full} === бумага {ph}:{pm:02d} | workly {wh}:{wm:02d}"
            f" | расхождений: {len(bad)} | keep_workly: {kept} | workly_only: {info}"
        )
        for b in bad:
            print("  BAD:", b)
    print(
        f"\nИТОГО расхождений: {total_bad}; keep_workly(≤{keep_max} мин): {total_kept};"
        f" workly_only(инфо): {total_info}; low-ячейки исключены"
    )


if __name__ == "__main__":
    main()
