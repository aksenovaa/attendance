"""C-bundle: печатная выписка с полем для заметок сотрудника + meta-sidecar."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def build_bundle(csv_path: Path) -> tuple[Path, Path]:
    with csv_path.open(encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh, delimiter=";"))
    html = csv_path.with_name(csv_path.stem + ".bundle.html")
    meta = csv_path.with_name(csv_path.stem + ".meta.json")
    head = rows[0] if rows else []
    body = rows[1:] if len(rows) > 1 else []
    th = (
        "".join(f"<th>{h}</th>" for h in head)
        + "<th class='note'>Заметки сотрудника</th>"
    )
    trs = []
    for r in body:
        tds = "".join(f"<td>{c}</td>" for c in r) + "<td class='note'></td>"
        trs.append(f"<tr>{tds}</tr>")
    html.write_text(
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<style>@page{size:A4;margin:12mm}table{border-collapse:collapse;width:100%}"
        "td,th{border:1px solid #999;padding:2px 4px;font:10px sans-serif}"
        "th.note,td.note{width:60mm;background:#fffbe6}</style></head><body>"
        f"<h3>{csv_path.name}</h3><table><tr>{th}</tr>{''.join(trs)}</table>"
        "</body></html>",
        encoding="utf-8",
    )
    meta.write_text(
        json.dumps(
            {
                "source_csv": csv_path.name,
                "generated_at": datetime.now(ZoneInfo("Europe/Moscow")).isoformat(),
                "rows": len(body),
                "purpose": "review bundle: поле заметок для сотрудника; возврат через SCAN_PROMPT",
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    return html, meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    a = ap.parse_args()
    h, m = build_bundle(Path(a.csv))
    print(f"bundle: {h}\nmeta: {m}")


if __name__ == "__main__":
    main()
