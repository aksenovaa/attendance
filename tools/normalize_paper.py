"""Нормализация paper/local_ocr: прочерки вон, разнопись имён к ростеру, вне-ростер опционально вон."""

import argparse
import json
from pathlib import Path

CONF = {"і": "и", "І": "И", "ї": "и", "Ї": "И", "є": "е", "Є": "Е", "ґ": "г", "Ґ": "Г"}
PLACE = {"", "-", "—", "–", "−"}


def norm_name(s: str) -> str:
    s = " ".join(str(s).split())
    return "".join(CONF.get(ch, ch) for ch in s)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--roster", help="paper-файл-эталон имён (part1); вне его — вон")
    a = ap.parse_args()
    d = json.loads(Path(a.src).read_text(encoding="utf-8"))
    cells = d.get("cells", [])
    roster = None
    if a.roster:
        r = json.loads(Path(a.roster).read_text(encoding="utf-8"))
        roster = {norm_name(c["employee_raw"]) for c in r.get("cells", [])}
    keep, dp, dn = [], 0, 0
    for c in cells:
        if str(c.get("hours", "")).strip() in PLACE:
            dp += 1
            continue
        c["employee_raw"] = norm_name(c["employee_raw"])
        if roster is not None and c["employee_raw"] not in roster:
            dn += 1
            continue
        keep.append(c)
    d["cells"] = keep
    Path(a.out).write_text(
        json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(
        f"normalize: было={len(cells)} стало={len(keep)} прочерки={dp} вне-ростер={dn}"
    )


if __name__ == "__main__":
    main()
