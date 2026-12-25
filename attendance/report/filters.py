"""Фильтры для report: сотрудники, диапазон дат, цех, пресеты."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Moscow")


@dataclass
class ExtractMeta:
    name_stem: str  # для имени файла (Полный табель / Выписка_...)
    employees_count: int = 0
    days_range: str = ""  # "01..30" или "15..24"
    dropped_employees: int = 0
    dropped_days: int = 0


def _today() -> date:
    return datetime.now(TZ).date()


def _parse_iso(s: str) -> date:
    return date.fromisoformat(s)


def prev_month(month: str) -> str:
    y, m = (int(x) for x in month.split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def resolve_date_range(
    month: str, preset: str | None, from_date: str | None, to_date: str | None
) -> tuple[date, date]:
    y, m = (int(x) for x in month.split("-"))
    month_start = date(y, m, 1)
    if m == 12:
        month_end = date(y, m, 31)  # упрощённо; ниже уточним
    else:
        month_end = date(y, m + 1, 1)
    # точный последний день месяца
    if m == 12:
        month_end = date(y + 1, 1, 1)
    else:
        month_end = date(y, m + 1, 1)
    # используем calendar.monthrange для точности
    import calendar

    last_day = calendar.monthrange(y, m)[1]
    month_end = date(y, m, last_day)

    today = _today()
    if preset == "current":
        return month_start, min(today, month_end)
    if preset == "last":
        # предыдущий месяц целиком
        if m == 1:
            py, pm = y - 1, 12
        else:
            py, pm = y, m - 1
        pl = calendar.monthrange(py, pm)[1]
        return date(py, pm, 1), date(py, pm, pl)
    if preset in ("7d", "14d", "30d"):
        n = int(preset[:-1])
        frm = today - __import__("datetime").timedelta(days=n - 1)
        return max(frm, month_start), min(today, month_end)
    if preset == "custom" or from_date or to_date:
        if not from_date or not to_date:
            raise SystemExit("--preset custom требует --from-date и --to-date")
        return _parse_iso(from_date), _parse_iso(to_date)
    # по умолчанию — весь месяц
    return month_start, month_end


def resolve_employees(
    con, names: dict[int, str], employees_arg: str | None, shop: str | None
) -> tuple[set[int], int]:
    """Возвращает (set ids, dropped_count)."""
    all_ids = set(names.keys())
    if shop and shop != "all":
        rows = con.execute(
            "SELECT employee_id FROM employees WHERE shop=?", (shop,)
        ).fetchall()
        all_ids &= {int(r["employee_id"]) for r in rows}

    if not employees_arg:
        return all_ids, 0

    tokens = [t.strip() for t in employees_arg.split(",") if t.strip()]
    selected: set[int] = set()
    for tok in tokens:
        if tok.isdigit():
            eid = int(tok)
            if eid in all_ids:
                selected.add(eid)
                continue
        norm = " ".join(tok.split()).lower()
        for eid, name in names.items():
            if eid in all_ids and norm in name.lower():
                selected.add(eid)
    dropped = len(all_ids) - len(selected)
    return selected, dropped


def apply_report_filters(
    con,
    rows,
    names: dict[int, str],
    month: str,
    employees_arg: str | None,
    from_date: str | None,
    to_date: str | None,
    preset: str | None,
    shop: str | None,
) -> tuple[list, dict[int, str], dict]:
    emp_set, dropped_emp = resolve_employees(con, names, employees_arg, shop)
    d_from, d_to = resolve_date_range(month, preset, from_date, to_date)
    y, m = (int(x) for x in month.split("-"))

    def _row_date(row) -> date:
        d = row.day
        if isinstance(d, int):
            return date(y, m, d)  # FinalRow.day — номер дня
        return date.fromisoformat(str(d)[:10])

    filtered_rows = []
    for r in rows:
        if r.employee_id not in emp_set:
            continue
        rd = _row_date(r)
        if rd < d_from or rd > d_to:
            continue
        filtered_rows.append(r)

    if not emp_set or not filtered_rows:
        raise SystemExit(
            f"фильтр пуст: сотрудников выбрано {len(emp_set)}, строк {len(filtered_rows)}; "
            f"диапазон {d_from}..{d_to}; dropped_emp={dropped_emp}"
        )

    filtered_names = {eid: names[eid] for eid in emp_set if eid in names}
    is_full_month = preset is None and employees_arg is None and shop is None
    if is_full_month:
        stem = "Полный табель"
    else:
        y, m = (int(x) for x in month.split("-"))
        import calendar

        last = calendar.monthrange(y, m)[1]
        if d_from.day == 1 and d_to.day == last:
            rng = ""
        else:
            rng = f"{d_from.day:02d}-{d_to.day:02d}."
        if len(filtered_names) <= 3:
            who = "+".join(n.split()[0] for n in filtered_names.values())
        else:
            who = f"{len(filtered_names)}сотр"
        stem = f"{rng}Выписка_{who}"

    meta = {
        "name_stem": stem,
        "employees_count": len(filtered_names),
        "days_range": f"{d_from.day:02d}..{d_to.day:02d}",
        "dropped_employees": dropped_emp,
        "dropped_days": 0,
    }
    return filtered_rows, filtered_names, meta
