"""Заморозка golden-наборов месяца (raw + final). Dry-run по умолчанию."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from attendance.report.paths import report_path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", required=True)
    ap.add_argument("--confirm", action="store_true")
    a = ap.parse_args()
    y, m = a.month.split("-")
    ours = report_path("out", a.month, "Полный табель", "csv")
    raw = Path(f"data/raw/{a.month}")
    gf = Path(f"data/golden/{int(m):02d}.{y}.Полный табель.csv")
    gr = Path(f"data/golden/raw-{a.month}")
    if not ours.exists() or not raw.exists():
        raise SystemExit("нет отчёта или raw — сначала pull/build/report")
    if not a.confirm:
        print(f"dry-run: {ours} -> {gf}; {raw} -> {gr}")
        return
    gf.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ours, gf)
    if gr.exists():
        shutil.rmtree(gr)
    shutil.copytree(raw, gr)
    print(f"заморожено: {gf} и {gr}")


if __name__ == "__main__":
    main()
