"""Пустые бланки для самозаполнения: B1 персональный, B2 матрица офсета.

Календарь считает Python; приход/уход/часы остаются пустыми — вписывает человек.
Возврат: B1 -> SCAN_PROMPT, B2 -> PAPER_PROMPT, далее compare -> арбитраж -> corrections.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

WEEK = ["пон", "втор", "сред", "чет", "пят", "суб", "вос"]
HEADER = ["Сотрудник / Итого", "Дата", "Неделя", "Приход", "Уход", "Отработано"]
NOTE_B1 = (
    "Заполняйте только неучтённые или ошибочные дни. Пишите фактические приход/уход (ЧЧ:ММ). "
    "Неверное зачёркивайте одной чертой и подписывайте рядом. Часы не считайте — считает программа. "
    "Пустые дни оставляйте пустыми. Сдайте лист в табельный учёт для сканирования и сверки."
)
NOTE_B2 = (
    "В клетках — фактически отработанные часы (12 / 10,5). Пустые клетки не заполняйте. "
    "Новых сотрудников вписывайте в пустые строки снизу (ФИО полностью). Итоги не считайте."
)
_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
)


@dataclass
class BlankOptions:
    month: str
    kind: str = "both"
    shop: str = "all"
    employees: tuple[str, ...] = ()
    formats: tuple[str, ...] = ("pdf",)
    spare_rows: int = 5
    out_dir: str = "out"


MONTH_RU = {
    1: "Январь",
    2: "Февраль",
    3: "Март",
    4: "Апрель",
    5: "Май",
    6: "Июнь",
    7: "Июль",
    8: "Август",
    9: "Сентябрь",
    10: "Октябрь",
    11: "Ноябрь",
    12: "Декабрь",
}
# Порядок фамилий как на бумажном листе офсета (образец декабря 2026)
MATRIX_ORDER = [
    "Таланцева",
    "Коняхина",
    "Малькова",
    "Симакова",
    "Аринаркина",
    "Тараненко",
    "Живорыкин",
    "Карулин",
    "Григорьев",
    "Юсов",
    "Пердмо",
    "Ковбас",
    "Шумиков",
    "Ковалева",
    "Альфредо",
    "Руфия",
    "Углова",
]


def matrix_order(people: list[dict]) -> list[dict]:
    def key(p: dict) -> tuple[int, str]:
        for i, surname in enumerate(MATRIX_ORDER):
            if surname in p["name"]:
                return (i, p["name"])
        return (len(MATRIX_ORDER), p["name"])

    return sorted(people, key=key)


def month_title(month: str) -> str:
    y, m = month.split("-")
    return f"{MONTH_RU[int(m)]} {y}"


# Порядок фамилий как на бумажном листе офсета (образец декабря 2026)


def next_month() -> str:
    t = datetime.now(ZoneInfo("Europe/Moscow"))
    y, m = (t.year + 1, 1) if t.month == 12 else (t.year, t.month + 1)
    return f"{y:04d}-{m:02d}"


def month_days(month: str) -> list[tuple[int, str, str]]:
    y, m = (int(x) for x in month.split("-"))
    n = calendar.monthrange(y, m)[1]
    return [
        (d, date(y, m, d).strftime("%d.%m.%Y"), WEEK[date(y, m, d).weekday()])
        for d in range(1, n + 1)
    ]


def roster(con, shop: str, employees: tuple[str, ...]) -> list[dict]:
    q = (
        "SELECT employee_id, TRIM(full_name) AS name, shop FROM employees"
        " WHERE exclude_from_timesheet=0"
    )
    params: list = []
    if shop != "all":
        q += " AND shop=?"
        params.append(shop)
    cols = {r[1] for r in con.execute("PRAGMA table_info(employees)")}
    q += (
        " ORDER BY CASE shop WHEN 'wide' THEN 0 ELSE 1 END, COALESCE(sort_order, 999), name"
        if "sort_order" in cols
        else " ORDER BY CASE shop WHEN 'wide' THEN 0 ELSE 1 END, name"
    )
    rows = [dict(r) for r in con.execute(q, params)]
    if employees:
        want = {e.strip() for e in employees}
        rows = [r for r in rows if r["name"] in want]
    return rows


def with_ext(base: Path, ext: str) -> Path:
    """Имя содержит точки (2027-01.Бланки_...) — with_suffix съел бы компонент."""
    return base.with_name(base.name + ext)


def _font() -> str:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFError, TTFont

    for p in _FONTS:
        try:
            pdfmetrics.registerFont(TTFont("DejaVuSans", p))
            return "DejaVuSans"
        except (OSError, TTFError):
            continue
    raise SystemExit(
        "бланки: нет DejaVuSans (sudo apt-get install -y fonts-dejavu-core)"
    )


def _person_table(month: str, person: dict) -> list[list[str]]:
    data = [HEADER, [person["name"], "", "", "", "", ""]]
    for _d, ds, wd in month_days(month):
        data.append(["", ds, wd, "", "", ""])
    data.append(["Итого", "", "", "", "", ""])
    return data


def person_pdf(path: Path, month: str, people: list[dict]) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    font = _font()
    big = ParagraphStyle("b", fontName=font, fontSize=10, leading=13)
    small = ParagraphStyle("s", fontName=font, fontSize=7.5, leading=10)
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )
    story: list = []
    for i, p in enumerate(people):
        if i:
            story.append(PageBreak())
        story.append(
            Paragraph(f"Бланк учёта рабочего времени — {p['name']} — {month}", big)
        )
        story.append(Spacer(1, 3 * mm))
        data = _person_table(month, p)
        t = Table(
            data,
            colWidths=[46 * mm, 26 * mm, 18 * mm, 28 * mm, 28 * mm, 40 * mm],
            rowHeights=[8 * mm] + [6 * mm] * (len(data) - 1),
            repeatRows=1,
        )
        t.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (-1, -1), font),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        story.append(t)
        story.append(Spacer(1, 2 * mm))
        story.append(
            Paragraph(
                f"Подпись ______________  Дата ____________   "
                f"Форма B1 v1 · {month} · id={p['employee_id']}",
                small,
            )
        )
    doc.build(story)


def matrix_pdf(path: Path, month: str, people: list[dict], spare: int) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    font = _font()
    title = ParagraphStyle(
        "t", fontName=font, fontSize=20, leading=24, alignment=1, spaceAfter=4
    )
    days = month_days(month)
    people = matrix_order(people)
    data = [
        ["Сотрудник"] + [str(d) for d, _ds, _w in days] + ["Итого"],
        ["Неделя"] + [w for _d, _ds, w in days] + [""],
    ]
    data += [[p["name"]] + [""] * len(days) + [""] for p in people]
    data += [[""] + [""] * len(days) + [""] for _ in range(spare)]
    doc = SimpleDocTemplate(
        str(path),
        pagesize=landscape(A4),
        leftMargin=8 * mm,
        rightMargin=8 * mm,
        topMargin=10 * mm,
        bottomMargin=8 * mm,
    )
    t = Table(
        data,
        colWidths=[46 * mm] + [7 * mm] * len(days) + [14 * mm],
        rowHeights=[6 * mm] * len(data),
        repeatRows=2,
        hAlign="CENTER",
    )
    style = [
        ("FONTNAME", (0, 0), (-1, -1), font),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("BACKGROUND", (0, 0), (-1, 1), colors.whitesmoke),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    for i, (_d, _ds, w) in enumerate(days):
        if w in ("суб", "вос"):
            style.append(
                ("BACKGROUND", (i + 1, 2), (i + 1, -1), colors.HexColor("#EFEFEF"))
            )
    t.setStyle(TableStyle(style))
    doc.build([Paragraph(month_title(month), title), Spacer(1, 3 * mm), t])


def _xlsx_style(ws, ncols: int) -> None:
    from openpyxl.styles import Alignment, Border, Font, Side

    thin = Side(style="thin", color="999999")
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=ncols):
        for c in row:
            c.border = Border(left=thin, right=thin, top=thin, bottom=thin)
            c.alignment = Alignment(horizontal="center", vertical="center")
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "B3"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def person_xlsx(path: Path, month: str, people: list[dict]) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for p in people:
        ws = wb.create_sheet(title=p["name"][:31])
        for row in _person_table(month, p):
            ws.append(row)
        for col, w in zip("ABCDEF", (26, 13, 9, 12, 12, 14), strict=True):
            ws.column_dimensions[col].width = w
        ws.append([])
        ws.append([f"Форма B1 v1 · {month} · id={p['employee_id']}"])
        _xlsx_style(ws, 6)
    wb.save(path)


def matrix_xlsx(path: Path, month: str, people: list[dict], spare: int) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    days = month_days(month)
    people = matrix_order(people)
    wb = Workbook()
    ws = wb.active
    ws.title = "Матрица"
    ncols = len(days) + 2
    ws.append([month_title(month)])
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    ws.cell(row=1, column=1).font = Font(bold=True, size=18)
    ws.cell(row=1, column=1).alignment = Alignment(horizontal="center")
    ws.append(["Сотрудник"] + [d for d, _ds, _w in days] + ["Итого"])
    ws.append(["Неделя"] + [w for _d, _ds, w in days] + [""])
    for p in people:
        ws.append([p["name"]] + [""] * len(days) + [""])
    for _ in range(spare):
        ws.append([""] + [""] * len(days) + [""])
    ws.column_dimensions["A"].width = 26
    _xlsx_style(ws, ncols)
    fill = PatternFill("solid", fgColor="EFEFEF")
    for i, (_d, _ds, w) in enumerate(days):
        if w in ("суб", "вос"):
            for row in range(4, ws.max_row + 1):
                ws.cell(row=row, column=i + 2).fill = fill
    for c in ws[2]:
        c.font = Font(bold=True)
    ws.freeze_panes = "B4"
    ws.page_setup.orientation = "landscape"
    wb.save(path)


def generate(con, o: BlankOptions) -> list[Path]:
    people = roster(con, o.shop, o.employees)
    if not people:
        raise SystemExit("бланки: пустой выбор сотрудников")
    label = {"wide": "ШФ", "offset": "Офсет", "all": "Все"}[o.shop]
    stem = (
        "+".join(p["name"].split()[0] for p in people)
        if len(people) <= 3
        else f"{len(people)}сотр"
    )
    out = Path(o.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    if o.kind in ("person", "both"):
        base = out / f"{o.month}.Бланки_{label}_{stem}"
        if "pdf" in o.formats:
            p = with_ext(base, ".pdf")
            person_pdf(p, o.month, people)
            paths.append(p)
        if "xlsx" in o.formats:
            p = with_ext(base, ".xlsx")
            person_xlsx(p, o.month, people)
            paths.append(p)
    if o.kind in ("matrix", "both") and o.shop != "wide":
        offset_people = [p for p in people if p["shop"] == "offset"] or people
        base = out / f"{o.month}.Бланк_матрица_Офсет"
        if "pdf" in o.formats:
            p = with_ext(base, ".pdf")
            matrix_pdf(p, o.month, offset_people, o.spare_rows)
            paths.append(p)
        if "xlsx" in o.formats:
            p = with_ext(base, ".xlsx")
            matrix_xlsx(p, o.month, offset_people, o.spare_rows)
            paths.append(p)
    return paths
