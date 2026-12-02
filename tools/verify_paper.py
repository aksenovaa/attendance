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
    lines = [l for l in out.read_text(encoding="utf-8").splitlines()[1:] if l.strip()]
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
        "paper": a.paper,
    }
    p = Path(f"data/verified/{a.month}.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"манифест записан: {p}")


if __name__ == "__main__":
    main()
