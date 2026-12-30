"""Бланки: 6 колонок без Метки, пустые времена, имена не съедаются, порядок и заголовок матрицы."""

from datetime import date
from pathlib import Path

from attendance.report.blanks import BlankOptions, generate, month_days
from attendance.store.db import connect


def test_month_days():
    days = month_days("2027-01")
    assert len(days) == 31
    assert days[0][1] == "01.01.2027"
    assert (
        days[0][2]
        == ["пон", "втор", "сред", "чет", "пят", "суб", "вос"][
            date(2027, 1, 1).weekday()
        ]
    )


def test_generate_empty_cells(tmp_path):
    con = connect(Path(tmp_path) / "t.sqlite")
    con.execute(
        "INSERT INTO employees (employee_id, full_name, shop, exclude_from_timesheet)"
        " VALUES (1,'Тест Офсет','offset',0),(2,'Тест ШФ','wide',0)"
    )
    con.commit()
    paths = generate(
        con, BlankOptions(month="2027-01", formats=("xlsx",), out_dir=str(tmp_path))
    )
    assert len(paths) == 2
    assert all("Бланк" in p.name and p.name.startswith("2027-01.") for p in paths)

    from openpyxl import load_workbook

    ws = load_workbook(paths[0]).active
    assert [c.value for c in ws[1]][:6] == [
        "Сотрудник / Итого",
        "Дата",
        "Неделя",
        "Приход",
        "Уход",
        "Отработано",
    ]
    assert ws.cell(row=1, column=7).value is None
    for row in ws.iter_rows(min_row=3, max_row=33, min_col=4, max_col=6):
        assert all(c.value in (None, "") for c in row)

    m = load_workbook(paths[1]).active
    assert m.cell(row=2, column=2).value == 1  # шапка дней на строке 2 (1 = заголовок)
    assert m.cell(row=2, column=32).value == 31
    names = [m.cell(row=r, column=1).value for r in range(4, m.max_row + 1)]
    assert names[0] == "Тест Офсет"  # матрица только офсет
    assert "Тест ШФ" not in names
    assert m.max_row == 3 + 1 + 5  # заголовок+дни+неделя + 1 офсет + 5 резерв


def test_matrix_order_and_title(tmp_path):
    from openpyxl import load_workbook

    con = connect(Path(tmp_path) / "m.sqlite")
    con.execute(
        "INSERT INTO employees (employee_id, full_name, shop, exclude_from_timesheet)"
        " VALUES (1,'Альфредо','offset',0),(2,'Таланцева Наталья','offset',0)"
    )
    con.commit()
    paths = generate(
        con,
        BlankOptions(
            month="2027-01",
            kind="matrix",
            shop="offset",
            formats=("xlsx",),
            out_dir=str(tmp_path),
        ),
    )
    ws = load_workbook(paths[0]).active
    assert "Январь 2027" in str(ws.cell(row=1, column=1).value)
    assert ws.cell(row=4, column=1).value == "Таланцева Наталья"  # порядок как на листе
    assert ws.cell(row=5, column=1).value == "Альфредо"
