"""CLI: probe / roster-sync / pull."""

from __future__ import annotations

import argparse
import calendar
import csv
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import load_settings
from .ingest.workly_api import WorklyClient
from .intake import load_csv, load_json, save
from .merge import build_final, check3
from .reconcile import reconcile, write_report
from .reconcile_events import reconcile_events
from .report.csv_ import write as write_csv
from .report.filters import apply_report_filters, prev_month
from .report.paths import report_path
from .store.db import connect


def _month_bounds(month: str) -> tuple[str, str]:
    year, mon = (int(x) for x in month.split("-"))
    last = calendar.monthrange(year, mon)[1]
    return f"{year:04d}-{mon:02d}-01", f"{year:04d}-{mon:02d}-{last:02d}"


def _save_raw(data_dir: Path, month: str, name: str, payload: Any) -> None:
    path = data_dir / "raw" / month
    path.mkdir(parents=True, exist_ok=True)
    (path / f"api_{name}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def cmd_probe(_: argparse.Namespace) -> None:
    settings = load_settings()
    client = WorklyClient(settings)
    account = client.get("accounts")
    print("company:", account.get("company_name"))
    print("tz:", account["settings"]["time_zone"])
    print("employees:", len(client.get_all("employees")))


def cmd_roster_sync(_: argparse.Namespace) -> None:
    settings = load_settings()
    client = WorklyClient(settings)
    con = connect(settings.db_path)
    for row in client.get_all("departments"):
        con.execute(
            "INSERT OR REPLACE INTO departments (department_id, title, pid)"
            " VALUES (?,?,?)",
            (row.get("id"), row.get("title"), _scalar(row.get("pid"))),
        )
    for row in client.get_all("locations"):
        con.execute(
            "INSERT OR REPLACE INTO locations (location_id, title) VALUES (?,?)",
            (row.get("id"), row.get("title")),
        )
    for row in client.get_all("schedules"):
        con.execute(
            "INSERT OR REPLACE INTO schedules (schedule_id, title, type)"
            " VALUES (?,?,?)",
            (row.get("id"), row.get("title"), _scalar(row.get("type"))),
        )
    con.commit()
    print("departments:")
    for r in con.execute("SELECT department_id, title FROM departments"):
        print("  ", r["department_id"], r["title"])
    print("schedules:")
    for r in con.execute("SELECT schedule_id, title, type FROM schedules"):
        print("  ", r["schedule_id"], r["title"], r["type"])
    employees = client.get_all("employees")
    for emp in employees:
        con.execute(
            "INSERT OR REPLACE INTO employees (employee_id, tab_number, pin_code,"
            " full_name, department_id, position_title, schedule_id, start_date)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (
                emp["id"],
                emp.get("tab_number"),
                emp.get("pin_code"),
                emp.get("full_name"),
                (emp.get("department") or {}).get("id"),
                (emp.get("positions") or [{}])[0].get("title"),
                (emp.get("schedule") or {}).get("id"),
                emp.get("start_date"),
            ),
        )
    con.commit()
    settings.out_dir.mkdir(parents=True, exist_ok=True)
    out = settings.out_dir / "roster_to_map.csv"
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter=";")
        writer.writerow(
            [
                "employee_id",
                "tab_number",
                "full_name",
                "department_id",
                "position",
                "start_date",
                "shop",
                "exclude",
            ]
        )
        for row in con.execute("SELECT * FROM employees ORDER BY full_name"):
            writer.writerow(
                [
                    row["employee_id"],
                    row["tab_number"],
                    row["full_name"],
                    row["department_id"],
                    row["position_title"],
                    row["start_date"],
                    row["shop"] or "",
                    row["exclude_from_timesheet"],
                ]
            )
    print(f"employees: {len(employees)} → {out}")
    print("Заполните shop (offset|wide) и exclude=1 для админа, затем roster-apply.")


def cmd_pull(args: argparse.Namespace) -> None:
    settings = load_settings()
    client = WorklyClient(settings)
    con = connect(settings.db_path)
    start, end = _month_bounds(args.month)
    run_id = uuid.uuid4().hex[:12]
    now = datetime.now(UTC).isoformat(timespec="seconds")
    con.execute(
        "INSERT INTO runs (run_id, month, started_at, status) VALUES (?,?,?,?)",
        (run_id, args.month, now, "running"),
    )
    events = client.get_all("reports/inouts", start_date=start, end_date=end)
    con.execute(
        "DELETE FROM events_raw WHERE event_full_date LIKE ?", (f"{args.month}%",)
    )
    _save_raw(settings.data_dir, args.month, "inouts", events)
    for ev in events:
        key = f"{ev['employee_id']}|{ev['event_full_date']}|{ev['event_code']}"
        con.execute(
            "INSERT OR REPLACE INTO events_raw (event_key, employee_id,"
            " event_full_date, event_code, mode, location_id, serial_number,"
            " source, pulled_at, run_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                key,
                ev["employee_id"],
                ev["event_full_date"],
                ev["event_code"],
                ev.get("mode"),
                ev.get("location_id"),
                ev.get("serial_number"),
                "api",
                now,
                run_id,
            ),
        )
    t12 = client.get_all("reports/t12", start_date=start, end_date=end)
    _save_raw(settings.data_dir, args.month, "t12", t12)
    days = 0
    for item in t12:
        for day in (item.get("report") or {}).get("days", []):
            days += 1
            con.execute(
                "INSERT OR REPLACE INTO day_frame (employee_id, day, is_work_day,"
                " is_holiday, work_time, absence_title, source, run_id)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (
                    item["employee_id"],
                    day["report_date"],
                    int(bool(day.get("is_work_day"))),
                    int(bool(day.get("is_holiday"))),
                    day.get("work_time"),
                    day.get("absence_cause_title"),
                    "api",
                    run_id,
                ),
            )
    con.execute(
        "UPDATE runs SET finished_at=?, status='ok' WHERE run_id=?", (now, run_id)
    )
    con.commit()
    print(f"{args.month}: events={len(events)}, t12 employees={len(t12)}, days={days}")
    print(f"run_id={run_id}, raw → data/raw/{args.month}/")


def cmd_roster_apply(args: argparse.Namespace) -> None:
    settings = load_settings()
    con = connect(settings.db_path)
    with Path(args.file).open(encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh, delimiter=";"))
    if not rows:
        raise SystemExit("guard: пустой маппинг (0 строк) — применение запрещено")
    bad = [
        r
        for r in rows
        if not (r.get("shop") or "").strip() and int(r.get("exclude") or 0) == 0
    ]
    if bad and not getattr(args, "allow_empty_shop", False):
        raise SystemExit(
            f"guard: пустой shop у {len(bad)} активных строк — запрещено (--allow-empty-shop для обхода)"
        )
    updated = 0
    for row in rows:
        con.execute(
            "UPDATE employees SET shop=?, exclude_from_timesheet=? WHERE employee_id=?",
            (
                (row.get("shop") or "").strip() or None,
                int(row.get("exclude") or 0),
                int(row["employee_id"]),
            ),
        )
        updated += 1
    con.commit()
    print(f"roster обновлён: {updated} строк")


def main() -> None:
    parser = argparse.ArgumentParser(prog="attendance")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # S1 команды
    sub.add_parser("probe").set_defaults(func=cmd_probe)
    sub.add_parser("roster-sync").set_defaults(func=cmd_roster_sync)

    p_pull = sub.add_parser("pull")
    p_pull.add_argument("--month", required=True)
    p_pull.set_defaults(func=cmd_pull)

    p_apply = sub.add_parser("roster-apply")
    p_apply.add_argument("--allow-empty-shop", action="store_true")
    p_apply.add_argument("--file", required=True)
    p_apply.set_defaults(func=cmd_roster_apply)

    p_re = sub.add_parser("reconcile-events")
    p_re.add_argument("--month", required=True)
    p_re.set_defaults(func=cmd_reconcile_events)

    p_rec = sub.add_parser("reconcile")
    p_rec.add_argument("--month", required=True)
    p_rec.set_defaults(func=cmd_reconcile)

    # S2 команды — ПЕРЕД parse_args()
    p_ca = sub.add_parser("corrections-add")
    p_ca.add_argument("--month", required=True)
    p_ca.add_argument("--file", required=True)
    p_ca.set_defaults(func=cmd_corrections_add)

    p_cr = sub.add_parser("corrections-review")
    p_cr.add_argument("--month", required=True)
    p_cr.set_defaults(func=cmd_corrections_review)

    p_cc = sub.add_parser("corrections-accept")
    p_cc.add_argument("--id", type=int, action="append", required=True)
    p_cc.set_defaults(func=cmd_corrections_accept)

    p_b = sub.add_parser("build")
    p_b.add_argument("--month", required=True)
    p_b.set_defaults(func=cmd_build)

    p_rp = sub.add_parser("report")
    p_rp.add_argument("--exclude-zero", action="store_true")
    p_rp.add_argument("--month", required=True)
    p_rp.add_argument(
        "--format",
        action="append",
        choices=["csv", "xlsx", "pdf"],
        default=None,
        help="формат вывода (можно несколько); по умолчанию csv",
    )
    p_rp.add_argument("--employees", help="id или ФИО через запятую (partial match)")
    p_rp.add_argument(
        "--from-date", dest="from_date", help="Начало диапазона YYYY-MM-DD"
    )
    p_rp.add_argument("--to-date", dest="to_date", help="Конец диапазона YYYY-MM-DD")
    p_rp.add_argument(
        "--preset", choices=["current", "last", "7d", "14d", "30d", "custom"]
    )
    p_rp.add_argument("--shop", choices=["wide", "offset", "all"])
    p_rp.set_defaults(func=cmd_report)
    p_cd = sub.add_parser("corrections-del")
    p_cd.add_argument("--id", type=int, required=True)
    p_cd.set_defaults(func=cmd_corrections_del)
    p_cu = sub.add_parser("corrections-undo")
    p_cu.set_defaults(func=cmd_corrections_undo)
    p_so = sub.add_parser("scan-ocr")
    p_so.add_argument("--month", required=True)
    p_so.add_argument("--file", required=True)
    p_so.add_argument("--kind", choices=["paper", "scan"], default="paper")
    p_so.add_argument("--out")
    p_so.set_defaults(func=cmd_scan_ocr)
    p_dd = sub.add_parser("corrections-dedup")
    p_dd.add_argument("--month", required=True)
    p_dd.add_argument("--source")
    p_dd.add_argument("--confirm", action="store_true")
    p_dd.set_defaults(func=cmd_corrections_dedup)
    p_bl = sub.add_parser("blanks")
    p_bl.add_argument("--month")
    p_bl.add_argument("--kind", choices=["person", "matrix", "both"], default="both")
    p_bl.add_argument("--shop", choices=["wide", "offset", "all"], default="all")
    p_bl.add_argument("--employees")
    p_bl.add_argument("--formats", nargs="+", choices=["pdf", "xlsx"], default=["pdf"])
    p_bl.add_argument("--spare-rows", type=int, default=5)
    p_bl.add_argument("--out", default="out")
    p_bl.set_defaults(func=cmd_blanks)

    p_wp = sub.add_parser("writeback-plan")
    p_wp.add_argument("--month", required=True)
    p_wp.set_defaults(func=cmd_writeback_plan)

    p_wa = sub.add_parser("writeback-apply")
    p_wa.add_argument("--month", required=True)
    p_wa.add_argument("--confirm", action="store_true")
    p_wa.set_defaults(func=cmd_writeback_apply)
    p_wa.add_argument(
        "--limit", type=int, default=0, help="батч-лимит вставок (0 = все)"
    )

    p_va = sub.add_parser("vacation-add")
    p_va.add_argument("--employee")
    p_va.add_argument("--employee-id", type=int)
    p_va.add_argument("--start", required=True)
    p_va.add_argument("--end", required=True)
    p_va.add_argument("--reason", default="Отпуск")
    p_va.add_argument("--source", default="manual")
    p_va.set_defaults(func=cmd_vacation_add)

    p_vl = sub.add_parser("vacation-list")
    p_vl.add_argument("--month")
    p_vl.set_defaults(func=cmd_vacation_list)

    p_vd = sub.add_parser("vacation-del")
    p_vd.add_argument("--id", type=int, required=True)
    p_vd.set_defaults(func=cmd_vacation_del)

    p_cf = sub.add_parser("check-format")
    p_cf.add_argument("--month", required=True)
    p_cf.set_defaults(func=cmd_check_format)

    p_ec = sub.add_parser("employees-create")
    p_ec.add_argument(
        "--confirm", action="store_true", help="реальная отправка в Workly"
    )
    p_ec.add_argument(
        "--employee",
        help="создать только этого сотрудника (ключ: taranenko | karulin | yusov)",
    )
    p_ec.set_defaults(func=cmd_employees_create)

    p_sm = sub.add_parser("synth-matrix")
    p_sm.add_argument("--month", required=True)
    p_sm.add_argument(
        "--file",
        required=True,
        help="paper.json: {employee, month, days:[{day, hours}]}",
    )
    p_sm.add_argument(
        "--profile-in", default="08:00", help="профильный приход (офсет 08:00)"
    )
    p_sm.set_defaults(func=cmd_synth_matrix)

    p_bk = sub.add_parser("backup")
    p_bk.set_defaults(func=cmd_backup)

    p_am = sub.add_parser("analyze-month")
    p_am.add_argument("--month", required=True)
    p_am.add_argument("--today", help="дата отсечки (YYYY-MM-DD)")
    p_am.set_defaults(func=cmd_analyze_month)

    args = parser.parse_args()
    args.func(args)


def _scalar(value: object) -> object:
    """SQLite принимает только скаляры: вложенные dict/list отбрасываем."""
    if isinstance(value, dict | list):
        return None
    return value


def _title_of(value: object) -> str | None:
    if isinstance(value, list) and value:
        first = value[0]
        if isinstance(first, dict):
            title = first.get("title")
            return str(title) if title is not None else None
    return None


def cmd_reconcile(args: argparse.Namespace) -> None:
    settings = load_settings()
    con = connect(settings.db_path)
    raw = settings.data_dir / "raw" / args.month
    paths = sorted(p for p in raw.glob("*.xlsx") if "ПриходУход" not in p.name)
    if not paths:
        raise SystemExit(f"Нет сводных xlsx в {raw}")
    diffs, common = reconcile(con, args.month, paths)
    out = settings.out_dir / f"reconcile_{args.month}.csv"
    write_report(diffs, out)
    print(f"{args.month}: общих дней={common}, расхождений={len(diffs)} → {out}")
    for diff in diffs[:20]:
        print(
            f"  {diff.employee} {diff.day:02d} {diff.field}: {diff.api} / {diff.xlsx}"
        )


def cmd_reconcile_events(args: argparse.Namespace) -> None:
    settings = load_settings()
    con = connect(settings.db_path)
    raw = settings.data_dir / "raw" / args.month
    paths = sorted(p for p in raw.glob("*.xlsx") if "ПриходУход" not in p.name)
    if not paths:
        raise SystemExit(f"Нет сводных xlsx в {raw}")
    diffs, common = reconcile_events(con, args.month, paths)
    out = settings.out_dir / f"reconcile_events_{args.month}.csv"
    write_report(diffs, out)
    print(f"{args.month}: общих дней={common}, расхождений={len(diffs)} → {out}")
    for diff in diffs[:25]:
        print(
            f"  {diff.employee} {diff.day:02d} {diff.field}: {diff.api} / {diff.xlsx}"
        )


def cmd_corrections_add(args: argparse.Namespace) -> None:
    settings = load_settings()
    con = connect(settings.db_path)
    path = Path(args.file)
    items = (
        load_csv(path, con, args.month)
        if path.suffix.lower() == ".csv"
        else load_json(path, con, args.month)
    )
    source = items[0].source if items else path.stem
    count, pending = save(con, args.month, items, source)
    print(f"{args.month}: принято {count}, в очередь подтверждения {pending}")


def cmd_corrections_dedup(args: argparse.Namespace) -> None:
    """Дубли правок: одна строка на (employee_id, day, source). Dry-run по умолчанию."""
    settings = load_settings()
    con = connect(settings.db_path)
    from attendance import corrections_ops as ops

    groups = ops.find_duplicates(con, args.month, args.source)
    extra = sum(g["n"] - 1 for g in groups)
    print(f"{args.month}: групп с дублями {len(groups)}, лишних строк {extra}")
    for g in groups:
        print(
            f"  emp={g['employee_id']} д{g['day']:02d} {g['source']}:"
            f" {g['n']} -> 1 (keep id={g['keep_id']})"
        )
    if not args.confirm:
        print("dry-run: ничего не удалено; --confirm для чистки (tombstone в ledger)")
        return
    removed = ops.dedup(con, args.month, args.source, confirm=True)
    print(f"удалено дублей: {removed} (tombstone в ledger)")


def cmd_blanks(args: argparse.Namespace) -> None:
    """Пустые бланки на месяц: персональные (B1) и матрица офсета (B2)."""
    from attendance.report.blanks import BlankOptions, generate, next_month

    settings = load_settings()
    con = connect(settings.db_path)
    month = args.month or next_month()
    o = BlankOptions(
        month=month,
        kind=args.kind,
        shop=args.shop,
        employees=tuple(
            s.strip() for s in (args.employees or "").split(",") if s.strip()
        ),
        formats=tuple(args.formats),
        spare_rows=args.spare_rows,
        out_dir=args.out,
    )
    for path in generate(con, o):
        print("Записано:", path)


def cmd_corrections_review(args: argparse.Namespace) -> None:
    settings = load_settings()
    con = connect(settings.db_path)
    query = (
        "SELECT c.id, e.full_name, c.day, c.action, c.cin, c.cout, c.worked,"
        " c.source, c.note FROM corrections c JOIN employees e"
        " ON e.employee_id = c.employee_id"
        " WHERE c.month=? AND c.accepted=0 ORDER BY e.full_name, c.day"
    )
    rows = list(con.execute(query, (args.month,)))
    if not rows:
        print("Очередь пуста.")
        return
    for r in rows:
        print(
            f"[{r['id']}] {r['full_name']} д{r['day']:02d} {r['action']}"
            f" {r['cin'] or '-'}→{r['cout'] or '-'} ({r['worked'] or '-'})"
            f" | {r['source']} | {r['note']}"
        )
    print("\nПринять: attendance corrections-accept --id N [--id M ...]")


def cmd_corrections_accept(args: argparse.Namespace) -> None:
    settings = load_settings()
    con = connect(settings.db_path)
    for item in args.id:
        con.execute("UPDATE corrections SET accepted=1 WHERE id=?", (item,))
    con.commit()
    print(f"Принято правок: {len(args.id)}")


def cmd_build(args: argparse.Namespace) -> None:
    settings = load_settings()
    con = connect(settings.db_path)
    import time

    raw_dir = settings.data_dir / "raw" / args.month
    if raw_dir.exists():
        files = [f for f in raw_dir.iterdir() if f.is_file()]
        if files:
            age_days = (time.time() - max(f.stat().st_mtime for f in files)) / 86400
            if age_days > 3:
                print(
                    f"ВНИМАНИЕ: данные {args.month} старше {age_days:.1f} дн. — "
                    f"выполните attendance pull --month {args.month}"
                )
    run_id = uuid.uuid4().hex[:12]
    rows = build_final(con, args.month, run_id)
    report = check3(con, args.month, run_id, rows)
    bad = [r for r in report if not r.ok]

    from .checks_p4 import check4_edited, check4_rows

    p4_fail = check4_rows(rows)
    p4_warn = check4_edited(rows)

    (settings.data_dir / "last_run.txt").write_text(run_id, encoding="utf-8")
    print(
        f"{args.month}: строк {len(rows)}, run_id={run_id}, "
        f"П3 FAIL={len(bad)}, П4 FAIL={len(p4_fail)} (авто), WARN={len(p4_warn)} (правки)"
    )
    for r in bad:
        print(f"  П3 emp={r.employee_id}: {r.base}+{r.delta} != {r.final}")
    for issue in p4_fail[:20]:
        print(f"  П4 FAIL emp={issue.employee_id} {issue.day}: {issue.kind}")
    for issue in p4_warn[:10]:
        print(f"  П4 WARN emp={issue.employee_id} {issue.day}: {issue.kind}")


def cmd_corrections_del(args: argparse.Namespace) -> None:
    settings = load_settings()
    con = connect(settings.db_path)
    from attendance import corrections_ops as ops

    row = ops.delete_correction(con, args.id)
    print(f"удалено id={args.id}" if row else f"нет id={args.id}")


def cmd_corrections_undo(args: argparse.Namespace) -> None:
    settings = load_settings()
    con = connect(settings.db_path)
    from attendance import corrections_ops as ops

    nid = ops.undo_correction(con)
    print(f"восстановлено id={nid}" if nid else "нет tombstone")


def cmd_scan_ocr(args: argparse.Namespace) -> None:
    import json as _json
    from pathlib import Path as _P

    from attendance.ocr.local_vlm import recognize

    d = recognize(_P(args.file), args.kind, args.month)
    out = (
        _P(args.out)
        if args.out
        else _P(f"data/paper/{args.month}_localocr_{args.kind}.json")
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    items = d.get("cells") or d.get("entries") or []
    low = sum(1 for i in items if i.get("confidence") == "low")
    print(
        f"local_ocr: {out} | записей={len(items)} low={low} model={d['source']['model']}"
    )


def cmd_report(args: argparse.Namespace) -> None:
    if getattr(args, "preset", None) == "last":
        args.month = prev_month(args.month)
        args.preset = None
    settings = load_settings()
    con = connect(settings.db_path)
    run_id = (settings.data_dir / "last_run.txt").read_text("utf-8").strip()
    rows = build_final(con, args.month, run_id)
    names = {
        r["employee_id"]: " ".join((r["full_name"] or "").split())
        for r in con.execute("SELECT employee_id, full_name FROM employees")
    }
    rows, names, extract_meta = apply_report_filters(
        con,
        rows,
        names,
        args.month,
        args.employees,
        getattr(args, "from_date", None),
        getattr(args, "to_date", None),
        getattr(args, "preset", None),
        getattr(args, "shop", None),
    )
    order: list[int] = []
    seen: set[int] = set()
    for r in rows:
        if r.employee_id not in seen:
            order.append(r.employee_id)
            seen.add(r.employee_id)
    shop = {
        int(r["employee_id"]): (r["shop"] or "")
        for r in con.execute("SELECT employee_id, shop FROM employees")
    }
    pos = {eid: i for i, eid in enumerate(order)}
    order.sort(key=lambda e: (0 if shop.get(e) == "wide" else 1, pos[e]))
    if getattr(args, "exclude_zero", False):
        tot: dict[int, int] = {}
        for r in rows:
            tot[r.employee_id] = tot.get(r.employee_id, 0) + (r.worked or 0)
        keep = {e for e in order if tot.get(e, 0) > 0}
        order = [e for e in order if e in keep]
        rows = [r for r in rows if r.employee_id in keep]
    stem = (
        "Табель для бухгалтерии"
        if getattr(args, "exclude_zero", False)
        else "Полный табель"
    )

    base = extract_meta["name_stem"]
    if getattr(args, "exclude_zero", False):
        stem = (
            "Табель для бухгалтерии"
            if base == "Полный табель"
            else f"{base}_бухгалтерия"
        )
    elif base != "Полный табель":
        stem = base
    for fmt in args.format or ["csv"]:
        if fmt == "csv":
            out = report_path(settings.out_dir, args.month, stem, "csv")
            write_csv(out, args.month, rows, names, order=order)
        elif fmt == "xlsx":
            from .report.xlsx_ import write_xlsx

            out = report_path(settings.out_dir, args.month, stem, "xlsx")
            write_xlsx(out, args.month, rows, names, order=order)
        else:
            from .report.pdf_ import write_pdf

            out = report_path(settings.out_dir, args.month, stem, "pdf")
            write_pdf(out, args.month, rows, names, order=order)
        print(f"Записано: {out}")


def cmd_vacation_add(args: argparse.Namespace) -> None:
    from .intake import name_to_id
    from .roster import resolve_name
    from .vacations import add as vac_add

    settings = load_settings()
    con = connect(settings.db_path)
    if args.employee_id is not None:
        eid = int(args.employee_id)
    elif args.employee:
        names = name_to_id(con)
        key = resolve_name(" ".join(args.employee.split()))
        if key not in names:
            raise SystemExit(f"Сотрудник не найден в ростере: {args.employee!r}")
        eid = names[key]
    else:
        raise SystemExit("Укажите --employee или --employee-id")
    vid = vac_add(con, eid, args.start, args.end, args.reason, args.source)
    print(f"Отпуск id={vid}: employee_id={eid}, {args.start} — {args.end}")


def cmd_vacation_list(args: argparse.Namespace) -> None:
    from .vacations import listing

    settings = load_settings()
    con = connect(settings.db_path)
    names = {
        r["employee_id"]: " ".join((r["full_name"] or "").split())
        for r in con.execute("SELECT employee_id, full_name FROM employees")
    }
    rows = listing(con, args.month)
    if not rows:
        print("Отпусков нет.")
        return
    for v in rows:
        who = names.get(v.employee_id, str(v.employee_id))
        print(f"[{v.id}] {who}: {v.start_date} — {v.end_date} ({v.reason}) {v.source}")


def cmd_vacation_del(args: argparse.Namespace) -> None:
    from .vacations import remove

    settings = load_settings()
    con = connect(settings.db_path)
    print(f"Удалено записей: {remove(con, args.id)}")


def cmd_check_format(args: argparse.Namespace) -> None:
    from .checks_p5 import check5

    settings = load_settings()
    path = report_path(settings.out_dir, args.month, "Полный табель", "csv")
    if not path.exists():
        raise SystemExit(f"нет файла {path}; сначала report")
    issues = check5(path)
    if issues:
        print(f"П5 FAIL: {len(issues)}")
        for item in issues[:30]:
            print(f"  {item}")
        raise SystemExit(1)
    print(f"П5: формат корректен → {path}")


def cmd_analyze_month(args: argparse.Namespace) -> None:
    import subprocess
    import sys

    cmd = [sys.executable, "tools/analyze_month.py", "--month", args.month]
    if args.today:
        cmd.extend(["--today", args.today])
    result = subprocess.run(cmd, cwd=".", capture_output=False, check=False)
    sys.exit(result.returncode)


def cmd_employees_create(args: argparse.Namespace) -> None:
    from .roster_create import create_all

    settings = load_settings()
    con = connect(settings.db_path)
    create_all(settings, con, confirm=args.confirm, only=args.employee)


def cmd_writeback_plan(args: argparse.Namespace) -> None:
    from .writeback.planner import plan

    settings = load_settings()
    con = connect(settings.db_path)
    run_id = (settings.data_dir / "last_run.txt").read_text("utf-8").strip()
    rows = build_final(con, args.month, run_id)
    plan_result = plan(con, args.month, rows)
    print(
        f"writeback-plan {args.month}: run_id={plan_result.run_id}, вставок={len(plan_result)}"
    )
    for eid, day, why in plan_result.not_pushable:
        print(f"  not_pushable emp={eid} {day}: {why}")
    print(f"not_pushable: {len(plan_result.not_pushable)}")
    for ins in plan_result:
        kind = "in " if ins.code == 0 else "out"
        print(
            f"  {kind} emp={ins.employee_id} "
            f"{ins.event_time.strftime('%Y-%m-%d %H:%M:%S')}  reason={ins.reason}"
        )


def cmd_writeback_apply(args: argparse.Namespace) -> None:
    from .writeback.api import apply
    from .writeback.planner import plan

    settings = load_settings()
    con = connect(settings.db_path)
    run_id = (settings.data_dir / "last_run.txt").read_text("utf-8").strip()
    rows = build_final(con, args.month, run_id)
    plan_result = plan(con, args.month, rows)
    if not plan_result:
        print(f"writeback-apply {args.month}: вставок нет, ничего не отправлено")
        return
    print(
        f"writeback-apply {args.month}: {len(plan_result)} вставок "
        f"(run_id={plan_result.run_id})"
    )
    if not args.confirm:
        print("dry-run: ничего не отправлено. Повторите с --confirm.")
        return
    inserts = plan_result.inserts
    if args.limit:
        inserts = inserts[: args.limit]
        print(f"батч-лимит: {len(inserts)} из {len(plan_result.inserts)}")
    apply(inserts, settings, plan_result.run_id, args.month)


def cmd_synth_matrix(args: argparse.Namespace) -> None:
    import json
    from pathlib import Path

    from .intake import name_to_id, save
    from .roster import resolve_name
    from .synth_matrix import MatrixDay, build_corrections
    from .timeutil import hm_to_min

    settings = load_settings()
    con = connect(settings.db_path)
    data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    names = name_to_id(con)
    key = resolve_name(" ".join(data["employee"].split()))
    if key not in names:
        raise SystemExit(f"Сотрудник не найден в ростере: {data['employee']!r}")
    eid = names[key]
    days = [MatrixDay(day=x["day"], hours=hm_to_min(x["hours"])) for x in data["days"]]
    profile_in = hm_to_min(args.profile_in)
    corrs = build_corrections(eid, args.month, days, profile_in=profile_in)
    save(con, args.month, corrs, source=f"synth_paper:{eid}")
    print(f"synth-matrix: {len(corrs)} правок для {key} ({args.month})")


def cmd_backup(args: argparse.Namespace) -> None:
    from .backup import backup_db

    settings = load_settings()
    dst = backup_db(settings)
    print(f"backup: {dst} ({dst.stat().st_size} байт)")


if __name__ == "__main__":
    main()
