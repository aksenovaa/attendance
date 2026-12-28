"""reconcile-gate для бумаги: сверка + список генерируемых дней ДО write-back.

Без --confirm — dry-run (таблица). С --confirm — манифест data/verified/<month>.json,
который требует writeback apply для источников paper_adj / synth_paper:* / synth_r9.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def generated_days_from_corrections(con, month: str) -> list[str]:
    """Список ГЕНЕРИРУЕМЫХ ДНЕЙ месяца: уникальные (сотрудник, день) из реестра правок.

    CSV от apply_paper_adjudication пуст, если генерации уже применены локально,
    поэтому источник истины — corrections. Считаем ДНИ, а не строки правок:
    дубли строк в реестре не должны раздувать манифест.
    """
    rows = con.execute(
        "SELECT c.employee_id, c.day, MIN(c.action) AS action,"
        " GROUP_CONCAT(DISTINCT c.source) AS sources, MAX(e.full_name) AS full_name"
        " FROM corrections c LEFT JOIN employees e ON e.employee_id = c.employee_id"
        " WHERE c.month=? AND c.accepted=1"
        " AND (c.source='paper_adj' OR c.source LIKE 'synth_paper:%' OR c.source='synth_r9')"
        " GROUP BY c.employee_id, c.day ORDER BY full_name, c.day",
        (month,),
    ).fetchall()
    return [
        f"{(r['full_name'] or r['employee_id'])};{r['day']};{r['action']};{r['sources']}"
        for r in rows
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", required=True)
    ap.add_argument("--paper", required=True)
    ap.add_argument("--confirm", action="store_true")
    a = ap.parse_args()

    out = Path(f"out/verify_{a.month}_paper_adj.csv")
    r = subprocess.run(
        [
            sys.executable,
            "tools/apply_paper_adjudication.py",
            "--month",
            a.month,
            "--paper",
            a.paper,
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    print(r.stdout)
    c = subprocess.run(
        [
            sys.executable,
            "tools/compare_paper.py",
            "--month",
            a.month,
            "--paper",
            a.paper,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    print(c.stdout[-800:])
    from attendance.config import load_settings
    from attendance.store.db import connect

    con = connect(load_settings().db_path)
    lines = generated_days_from_corrections(con, a.month)
    print(f"дней к генерации: {len(lines)}")
    for l in lines:
        print("  ", l)
    if not a.confirm:
        print(
            "dry-run: манифест НЕ записан; --confirm только после проверки списка Андреем"
        )
        return
    man = {
        "month": a.month,
        "confirmed_at": datetime.now(ZoneInfo("Europe/Moscow")).isoformat(
            timespec="seconds"
        ),
        "sources": ["paper_adj", "synth_paper:*", "synth_r9"],
        "generated_days": len(lines),
        "days": lines,
        "list_source": "corrections (paper_adj / synth_paper:* / synth_r9)",
        "paper": a.paper,
    }
    p = Path(f"data/verified/{a.month}.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"манифест записан: {p}")


if __name__ == "__main__":
    main()
