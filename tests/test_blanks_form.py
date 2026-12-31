"""Контракт печатной формы бланков (решение Андрея 30.12.2026).

Регрессия формы должна падать в pytest, а не находиться глазами на Диске:
sha256证明了 верность копии, но не актуальность формы (кейс 31.12: копии OK, форма старая).
"""

from pathlib import Path

from openpyxl import load_workbook

from attendance.report.blanks import BlankOptions, generate, month_title
from attendance.store.db import connect

WEEKEND_COLS = (
    3,
    4,
    10,
    11,
    17,
    18,
    24,
    25,
    31,
    32,
)  # 2,3,9,10,16,17,23,24,30,31 января 2027


def _con(tmp_path):
    con = connect(Path(tmp_path) / "form.sqlite")
    con.execute(
        "INSERT INTO employees (employee_id, full_name, shop, exclude_from_timesheet)"
        " VALUES (1,'Альфредо','offset',0),(2,'Таланцева Наталья','offset',0)"
    )
    con.commit()
    return con


def test_matrix_form_contract(tmp_path):
    paths = generate(
        _con(tmp_path),
        BlankOptions(
            month="2027-01",
            kind="matrix",
            shop="offset",
            formats=("xlsx", "pdf"),
            out_dir=str(tmp_path),
        ),
    )
    xlsx = next(p for p in paths if p.suffix == ".xlsx")
    pdf = next(p for p in paths if p.suffix == ".pdf")
    assert pdf.stat().st_size > 0
    ws = load_workbook(xlsx).active
    assert month_title("2027-01") in str(
        ws.cell(row=1, column=1).value
    )  # крупный месяц
    assert ws.cell(row=2, column=2).value == 1
    assert ws.cell(row=2, column=32).value == 31
    assert ws.cell(row=2, column=33).value == "Итого"
    assert ws.cell(row=3, column=1).value == "Неделя"
    assert ws.cell(row=4, column=1).value == "Таланцева Наталья"  # порядок с листа
    assert ws.cell(row=5, column=1).value == "Альфредо"
    assert ws.max_row == 3 + 2 + 5  # 3 шапки + 2 сотр + 5 резерв
    for col in WEEKEND_COLS:
        assert str(ws.cell(row=4, column=col).fill.fgColor.rgb).endswith("EFEFEF")
    assert not str(ws.cell(row=4, column=5).fill.fgColor.rgb).endswith(
        "EFEFEF"
    )  # 04.01 — пон
    assert ws.cell(row=4, column=2).alignment.horizontal == "center"
    assert not any("В клетках" in str(r[0].value) for r in ws.iter_rows(max_col=1))


def test_person_form_contract(tmp_path):
    paths = generate(
        _con(tmp_path),
        BlankOptions(
            month="2027-01",
            kind="person",
            shop="offset",
            formats=("xlsx", "pdf"),
            out_dir=str(tmp_path),
        ),
    )
    xlsx = next(p for p in paths if p.suffix == ".xlsx")
    assert next(p for p in paths if p.suffix == ".pdf").stat().st_size > 0
    wb = load_workbook(xlsx)
    assert set(wb.sheetnames) == {"Альфредо", "Таланцева Наталья"}
    for ws in wb.worksheets:
        assert [c.value for c in ws[1]][:6] == [
            "Сотрудник / Итого",
            "Дата",
            "Неделя",
            "Приход",
            "Уход",
            "Отработано",
        ]
        assert ws.cell(row=1, column=7).value is None  # «Метки» нет
        assert ws.max_row == 36  # 34 таблица + пустая + футер
        assert ws.cell(row=34, column=1).value == "Итого"
        for row in ws.iter_rows(min_row=3, max_row=33, min_col=4, max_col=6):
            assert all(c.value in (None, "") for c in row)
        col_a = [str(r[0].value) for r in ws.iter_rows(max_col=1)]
        assert not any("Заполняйте только" in v for v in col_a)  # примечаний нет
        assert any("Форма B1 v1" in v for v in col_a)  # футер-id для OCR
