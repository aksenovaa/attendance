"""Workly-first: сверка бумажных правок с регистром; снятие — только по allowlist.

R1/R4: пара с Δ≤5 мин (в т.ч. приход=уход) — глюк, НЕ эталон и НЕ суточная смена.
Категории: workly_empty / workly_glitch / keep_workly (Δ≤120) / conflict (>120).
В БД не пишет: с --confirm переписывает CSV источников (bucket целиком),
применение — через attendance corrections-add (правило одного писателя).
Ограничение: уход на следующих сутки в пару не попадает (LIKE по дню прихода).
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

from attendance.config import load_settings
from attendance.store.db import connect
from attendance.timeutil import hm_to_min, min_to_hm

GLITCH_MAX_MIN = 5
KEEP_MAX_MIN = 120


def workly_pair(con, eid: int, month: str, day: int) -> tuple | None:
    """Пара дня по хронологии: out должен быть НЕ РАНЬШЕ in.

    Out раньше прихода принадлежит предыдущей смене (бродячий) — эталоном не является.
    Ночной out на следующих сутки в выборку по дню не попадает (ограничение LIKE).
    """
    ev = list(
        con.execute(
            "SELECT event_full_date, event_code FROM events_raw"
            " WHERE employee_id=? AND event_full_date LIKE ? ORDER BY event_full_date",
            (eid, f"{month}-{day:02d}%"),
        )
    )
    ins = [e["event_full_date"][11:16] for e in ev if e["event_code"] == 0]
    outs = [e["event_full_date"][11:16] for e in ev if e["event_code"] == 1]
    if not ins or not outs:
        return None
    a = hm_to_min(ins[0])
    later = [hm_to_min(o) for o in outs if hm_to_min(o) >= a]
    if not later:
        return None
    b = later[-1]
    raw = b - a
    if raw <= GLITCH_MAX_MIN:  # R1/R4: глюк-пара, не эталон
        return ("glitch", ins[0], min_to_hm(b), raw)
    return ("pair", ins[0], min_to_hm(b), raw)


def paper_min(r: dict) -> int | None:
    if r.get("hours"):
        return hm_to_min(r["hours"])
    if r.get("cin") and r.get("cout"):
        raw = hm_to_min(r["cout"]) - hm_to_min(r["cin"])
        return raw if raw > 0 else raw + 1440
    return None


def classify(pm: int | None, w: tuple | None) -> tuple[str, int | None]:
    if w is None:
        return ("workly_empty", None)
    if w[0] == "glitch":
        return ("workly_glitch", w[3])
    if pm is None:
        return ("no_paper_hours", None)
    d = abs(pm - w[3])
    return ("keep_workly" if d <= KEEP_MAX_MIN else "conflict", d)


def sweep(con, month: str, files: list[str], allow: set[str]) -> list[dict]:
    names = {
        r["full_name"].strip(): r["employee_id"]
        for r in con.execute("SELECT employee_id, full_name FROM employees")
    }
    out = []
    for f in files:
        p = Path(f)
        if not p.exists():
            continue
        for r in csv.DictReader(p.open(encoding="utf-8-sig"), delimiter=";"):
            name = r["employee"].strip()
            eid = names.get(name)
            w = workly_pair(con, eid, month, int(r["day"])) if eid else None
            cat, d = classify(paper_min(r), w)
            out.append(
                {
                    "file": f,
                    "row": r,
                    "name": name,
                    "day": int(r["day"]),
                    "cat": cat,
                    "delta": d,
                    "w": w,
                    "drop": cat == "keep_workly" and name in allow,
                }
            )
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", required=True)
    ap.add_argument("--files", nargs="+", required=True)
    ap.add_argument(
        "--employees", default="", help="allowlist на снятие, через запятую"
    )
    ap.add_argument("--confirm", action="store_true")
    a = ap.parse_args()
    allow = {s.strip() for s in a.employees.split(",") if s.strip()}
    con = connect(load_settings().db_path)
    rows = sweep(con, a.month, a.files, allow)
    print(Counter(r["cat"] for r in rows))
    for r in rows:
        if r["cat"] in ("keep_workly", "conflict", "workly_glitch"):
            w = r["w"]
            mark = "  <- СНЯТЬ" if r["drop"] else ""
            print(
                f"  {r['cat']:14s} {r['name']:22s} д{r['day']:02d}"
                f" бумага={r['row'].get('hours') or r['row'].get('cin')}"
                f" | workly {w[1]}-{w[2]} ({min_to_hm(w[3])}) Δ={r['delta']}{mark}"
            )
    drops = [r for r in rows if r["drop"]]
    print(f"к снятию (allowlist): {len(drops)}")
    if not a.confirm:
        print("dry-run: CSV не изменены; --confirm переписывает bucket целиком")
        return
    for f in a.files:
        p = Path(f)
        if not p.exists():
            continue
        keys = {(r["name"], r["day"]) for r in drops if r["file"] == f}
        if not keys:
            continue
        lines = p.read_text(encoding="utf-8-sig").splitlines()
        head, body = lines[0], lines[1:]
        kept = [
            ln
            for ln in body
            if (ln.split(";")[0].strip(), int(ln.split(";")[1])) not in keys
        ]
        p.write_text("\n".join([head, *kept]) + "\n", encoding="utf-8")
        print(f"переписан {f}: {len(body)} -> {len(kept)}")
        print(f"  применить: attendance corrections-add --month {a.month} --file {f}")


if __name__ == "__main__":
    main()
