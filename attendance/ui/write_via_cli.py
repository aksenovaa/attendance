"""UI-обёртки записи: только через CLI-subprocess (правило одного писателя)."""

from __future__ import annotations

import csv
import re
import subprocess
import tempfile
from pathlib import Path


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["attendance", *args], capture_output=True, text=True, check=False
    )


def _ok(r: subprocess.CompletedProcess) -> None:
    if r.returncode != 0:
        raise SystemExit(r.stdout + r.stderr)


def add_one(con, month: str, corr) -> int:
    name = con.execute(
        "SELECT full_name FROM employees WHERE employee_id=?", (corr.employee_id,)
    ).fetchone()
    with tempfile.NamedTemporaryFile(
        "w", suffix=".csv", delete=False, encoding="utf-8", newline=""
    ) as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(
            [
                "employee",
                "day",
                "cin",
                "cout",
                "hours",
                "action",
                "confidence",
                "source",
                "note",
            ]
        )
        w.writerow(
            [
                name["full_name"] if name else corr.employee_id,
                corr.day,
                corr.cin or "",
                corr.cout or "",
                corr.worked or "",
                corr.action,
                corr.confidence,
                corr.source,
                corr.note or "",
            ]
        )
        path = fh.name
    r = _run(["corrections-add", "--month", month, "--file", path])
    Path(path).unlink(missing_ok=True)
    _ok(r)
    row = con.execute(
        "SELECT MAX(id) m FROM corrections WHERE month=? AND source=?",
        (month, corr.source),
    ).fetchone()
    return int(row["m"])


def remove_correction(con, cid: int) -> int:
    _ok(_run(["corrections-del", "--id", str(cid)]))
    return cid


def correction_undo() -> int:
    r = _run(["corrections-undo"])
    _ok(r)
    m = re.search(r"id=(\d+)", r.stdout)
    return int(m.group(1)) if m else 0


def vac_add(con, eid: int, start: str, end: str, reason: str, source: str) -> int:
    _ok(
        _run(
            [
                "vacation-add",
                "--employee-id",
                str(eid),
                "--start",
                start,
                "--end",
                end,
                "--reason",
                reason,
                "--source",
                source,
            ]
        )
    )
    row = con.execute("SELECT MAX(id) m FROM vacations").fetchone()
    return int(row["m"])


def vac_del(con, vid: int) -> None:
    _ok(_run(["vacation-del", "--id", str(vid)]))
