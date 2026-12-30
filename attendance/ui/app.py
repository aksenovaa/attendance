"""Streamlit UI: тонкий слой над модулями attendance.* (без бизнес-логики).

Сетка табеля read-only: изменения только через форму правки → corrections.
Запуск: streamlit run attendance/ui/app.py
"""

from __future__ import annotations

import calendar
import json
import re
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from attendance.config import load_settings
from attendance.intake import Correction
from attendance.merge import build_final
from attendance.report.filters import prev_month
from attendance.report.paths import report_path
from attendance.store.db import connect
from attendance.timeutil import is_hm
from attendance.ui import soft_delete
from attendance.ui.write_via_cli import add_one, vac_add
from attendance.vacations import listing as vac_list
from attendance.writeback.planner import plan as wb_plan

TZ = ZoneInfo("Europe/Moscow")
ACTIONS = [
    "set",
    "add",
    "recon_logout",
    "recon_login",
    "glitch",
    "dayoff",
    "vacation",
    "keep",
]
PAGES = [
    "Inbox",
    "Обзор",
    "Табель",
    "Правки",
    "Отпуска",
    "Ростер",
    "Бумага",
    "Write-back",
    "Выписка",
    "Закрытие",
    "Журнал",
    "Статус",
    "Бланки",
    "Действия",
]


PAGE_LABELS = {
    "Обзор": "Сводка месяца",
    "Табель": "Табель (сетка дней)",
    "Правки": "Правки дней",
    "Отпуска": "Отпуска и отсутствия",
    "Ростер": "Сотрудники и цеха",
    "Проверка": "Проверка бумаги (манифест)",
    "Бумага": "Бумага офсета (сканы)",
    "Write-back": "Запись в Workly",
    "Выписка": "Выписка по сотрудникам",
    "Закрытие": "Закрытие месяца",
    "Статус": "Статус системы",
    "Журнал": "Журнал операций",
    "Действия": "Пересборка отчётов",
}

ACTION_LABELS = {
    "set": (
        "Задать смену",
        "Заменить приход/уход дня целиком, когда известны верные времена.",
    ),
    "add": ("Добавить пару", "Добавить вторую пару приход-уход к дню (мультипара)."),
    "recon_logout": (
        "Восстановить уход",
        "Приход верен, уход потерян — задать только уход.",
    ),
    "recon_login": (
        "Восстановить приход",
        "Уход верен, приход потерян — задать только приход.",
    ),
    "glitch": (
        "Глюк (сбой отметок)",
        "Обнулить день: отметки ошибочны, часы не начисляются.",
    ),
    "dayoff": ("Выходной", "Пометить день выходным, часы обнулить."),
    "vacation": (
        "Отпуск (день)",
        "Пометить день отпуском; для периода используйте раздел Отпуска.",
    ),
    "keep": (
        "Оставить как в Workly",
        "Подтвердить данные Workly без изменений (решение по расхождению).",
    ),
}

HELP_PAGES = {
    "Обзор": "Счётчики: сотрудников, событий, правок, очередь, отпуска. Только чтение.",
    "Табель": "Сетка дней только для чтения. Быстрая правка дня — в экспандере ниже: "
    "префилл из сетки, чекбокс подтверждения, запись через правки (source ui:<hex>).",
    "Правки": "Форма правки дня: сотрудник, день, действие (с пояснением), времена HH:MM, "
    "основание. Показывает «было» и существующие правки дня. После добавления — пересборка в «Действия».",
    "Отпуска": "Периоды отпусков/отсутствий (локально, в Workly не пишутся). Пресеты: весь месяц, "
    "до конца месяца, бессрочно (13 мес), вручную. Влияют на состояние дней в табеле.",
    "Ростер": "Сотрудники: цех (wide/offset) и исключение из табеля. Guard: пустой маппинг и пустой "
    "цех у активных запрещены. Применение — через roster-apply, влияет на итоги цехов.",
    "Проверка": "Манифест verify-before-push: без него write-back бумажных источников заблокирован. "
    "Dry-run сверка и --confirm после утверждения списка генерируемых дней.",
    "Бумага": "Скан → архив в data/scans; JSON по PAPER_PROMPT вставляем сюда; сверка compare_paper; "
    "арбитраж (dry-run → подтверждение списка → применение); редактор confidence ячеек.",
    "Write-back": "План вставок в Workly таблицей, батч-лимит, подтверждение, apply через CLI с гейтом; "
    "хвост ledger для аудита и возобновления.",
    "Выписка": "Отчёт по подмножеству сотрудников и дат (пресеты: текущий/прошлый месяц, 7/14/30 дней, "
    "произвольный). Производная от build_final, конвейер не меняет.",
    "Закрытие": "Чек-лист закрытия месяца: П3/П4/П5, очередь пуста, бумага сверена, план=0, манифест, "
    "отчёты, свежесть. Заморозка golden только при всех зелёных + слово ПРИНЯТЬ.",
    "Статус": "Коммит, last_run, возраст raw, ledger, манифест; бэкап БД и экспорт контекста кнопками.",
    "Журнал": "Правки из БД и ledger (writeback, employees_create) — только чтение, для аудита.",
    "Действия": "Пересборка табеля (build + report CSV). pull остаётся в CLI — сетевая операция.",
}


def _employees(con: sqlite3.Connection) -> dict[int, str]:
    query = (
        "SELECT employee_id, full_name FROM employees"
        " WHERE exclude_from_timesheet=0"
        " ORDER BY CASE shop WHEN 'wide' THEN 0 ELSE 1 END,"
        " COALESCE(sort_order, 999), employee_id"
    )
    return {
        int(r["employee_id"]): " ".join((r["full_name"] or "").split())
        for r in con.execute(query)
    }


def _csv_path(settings: object, month: str) -> Path:
    return report_path(settings.out_dir, month, "Полный табель", "csv")  # type: ignore[attr-defined]


def _block(df: pd.DataFrame, name: str) -> pd.DataFrame:
    first = df.index[df.iloc[:, 0] == name].tolist()
    if not first:
        return df.iloc[0:0]
    start = first[0]
    col = df.iloc[:, 0]
    mask = (df.index > start) & (col != "") & (~col.str.startswith("Итого"))
    after = df.index[mask].tolist()
    stop = after[0] if after else len(df)
    return df.loc[start : stop - 1]


def page_overview(con: sqlite3.Connection, month: str) -> None:
    st.header(f"Обзор — {month}")
    emp = con.execute(
        "SELECT COUNT(*) FROM employees WHERE exclude_from_timesheet=0"
    ).fetchone()[0]
    events = con.execute(
        "SELECT COUNT(*) FROM events_raw WHERE event_full_date LIKE ?", (f"{month}%",)
    ).fetchone()[0]
    corr = con.execute(
        "SELECT COUNT(*) FROM corrections WHERE month=?", (month,)
    ).fetchone()[0]
    pending = con.execute(
        "SELECT COUNT(*) FROM corrections WHERE month=? AND accepted=0", (month,)
    ).fetchone()[0]
    vac = len(vac_list(con, month))
    cols = st.columns(5)
    for col, label, value in zip(
        cols,
        ["Сотрудников", "Событий", "Правок", "В очереди", "Отпусков"],
        [emp, events, corr, pending, vac],
        strict=True,
    ):
        col.metric(label, value)
    st.caption("Часы считает Python из events_raw. t12 — только календарь.")


def page_table(
    con: sqlite3.Connection, settings: object, month: str, names: dict[int, str]
) -> None:
    st.header(f"Табель — {month}")
    path = _csv_path(settings, month)
    if not path.exists():
        st.warning("Файл не найден. Пересоберите в разделе «Действия».")
        return
    df = pd.read_csv(path, sep=";", dtype=str, keep_default_na=False)
    who = st.selectbox("Сотрудник", ["все", *names.values()])
    view = df if who == "все" else _block(df, who)
    st.dataframe(view, width="stretch", hide_index=True)
    st.download_button(
        "Скачать CSV", path.read_bytes(), file_name=path.name, mime="text/csv"
    )
    st.caption(
        "Сетка только для чтения. Быстрая правка дня — ниже (префилл → confirm)."
    )
    with st.expander("Быстрая правка дня (префилл из сетки)"):
        who2 = st.selectbox("Сотрудник", list(names.values()), key="grid_who")
        day2 = st.number_input(
            "День", min_value=1, max_value=31, value=1, key="grid_day"
        )
        eid = next(k for k, v in names.items() if v == who2)
        day_iso = f"{month}-{int(day2):02d}"
        cur = con.execute(
            "SELECT cin, cout, worked, state, source, tag FROM shifts_final"
            " WHERE employee_id=? AND day=? ORDER BY rowid DESC LIMIT 1",
            (eid, day_iso),
        ).fetchone()
        st.write(dict(cur) if cur else "строки нет (день вне сборки)")
        with st.form("grid_correction", clear_on_submit=True):
            action = st.selectbox(
                "Действие",
                ACTIONS,
                format_func=lambda a: ACTION_LABELS[a][0],
                help="Пояснение действия — в экспандере «Что означают действия»",
                key="grid_action",
            )
            cin = st.text_input("Приход (HH:MM)", (cur["cin"] or "") if cur else "")
            cout = st.text_input("Уход (HH:MM)", (cur["cout"] or "") if cur else "")
            hours = st.text_input("Отработано (HH:MM), для реконструкции", "")
            note = st.text_input("Основание / примечание", "")
            source = st.text_input(
                "Источник",
                "ui",
                help="Уникальный source; bucket с тем же source заменяется целиком",
            )
            ok = st.checkbox("Подтверждаю: сверил «было» и основание")
            if st.form_submit_button("Добавить правку"):
                bad = [
                    f"{lab}: {val!r}"
                    for lab, val in (("приход", cin), ("уход", cout), ("часы", hours))
                    if val and not is_hm(val)
                ]
                if bad:
                    st.error("Не формат HH:MM — " + "; ".join(bad))
                elif not ok:
                    st.error("Отметьте подтверждение перед записью.")
                else:
                    cid = add_one(
                        con,
                        month,
                        Correction(
                            employee_id=eid,
                            day=int(day2),
                            action=action,
                            cin=cin or None,
                            cout=cout or None,
                            worked=hours or None,
                            source=f"{source}:{uuid.uuid4().hex[:6]}",
                            confidence="high",
                            note=note,
                        ),
                    )
                    st.success(f"Правка id={cid} добавлена. Пересоберите табель.")


def page_corrections(
    con: sqlite3.Connection, month: str, names: dict[int, str]
) -> None:
    st.header(f"Правки дней — {month}")
    with st.expander("Что означают действия"):
        for code, (label, desc) in ACTION_LABELS.items():
            st.markdown(f"**{label}** (`{code}`) — {desc}")
    who = st.selectbox("Сотрудник", list(names.values()), key="corr_who")
    day = st.number_input("День", min_value=1, max_value=31, value=1, key="corr_day")
    eid = next(k for k, v in names.items() if v == who)
    day_iso = f"{month}-{int(day):02d}"
    cur = con.execute(
        "SELECT cin, cout, worked, state, source, tag FROM shifts_final"
        " WHERE employee_id=? AND day=? ORDER BY rowid DESC LIMIT 1",
        (eid, day_iso),
    ).fetchone()
    with st.expander(
        "Было: текущее состояние дня и существующие правки", expanded=True
    ):
        st.write(dict(cur) if cur else "строки нет (день вне сборки)")
        existing = list(
            con.execute(
                "SELECT id, action, cin, cout, worked, source, accepted FROM corrections"
                " WHERE month=? AND employee_id=? AND day=? ORDER BY id",
                (month, eid, int(day)),
            )
        )
        if existing:
            st.dataframe(pd.DataFrame([dict(r) for r in existing]), hide_index=True)
        else:
            st.caption("Правок по этому дню нет.")
    with st.form("add_correction", clear_on_submit=True):
        action = st.selectbox(
            "Действие",
            ACTIONS,
            format_func=lambda a: ACTION_LABELS[a][0],
            help="Пояснение действия — в экспандере «Что означают действия»",
        )
        cin = st.text_input("Приход (HH:MM)", "")
        cout = st.text_input("Уход (HH:MM)", "")
        hours = st.text_input("Отработано (HH:MM), для реконструкции", "")
        note = st.text_input("Основание / примечание", "")
        source = st.text_input("Источник", "ui")
        ok = st.checkbox("Подтверждаю: сверил «было» и основание")
        if st.form_submit_button("Добавить правку"):
            bad = [
                f"{label}: {val!r}"
                for label, val in (("приход", cin), ("уход", cout), ("часы", hours))
                if val and not is_hm(val)
            ]
            if bad:
                st.error("Не формат HH:MM — " + "; ".join(bad))
            elif not ok:
                st.error("Отметьте подтверждение перед записью.")
            else:
                item = Correction(
                    employee_id=eid,
                    day=int(day),
                    action=action,
                    cin=cin or None,
                    cout=cout or None,
                    worked=hours or None,
                    source=f"{source}:{uuid.uuid4().hex[:6]}",
                    confidence="high",
                    note=note,
                )
                cid = add_one(con, month, item)
                st.success(f"Правка id={cid} добавлена. Пересоберите табель.")

    rows = list(
        con.execute(
            "SELECT id, employee_id, day, action, cin, cout, worked, source,"
            " confidence, note, accepted FROM corrections WHERE month=?"
            " ORDER BY employee_id, day, id",
            (month,),
        )
    )
    if not rows:
        st.info("Правок за месяц нет.")
        return
    table = pd.DataFrame(
        [
            {
                "id": r["id"],
                "Сотрудник": names.get(r["employee_id"], str(r["employee_id"])),
                "День": r["day"],
                "Действие": r["action"],
                "Приход": r["cin"] or "",
                "Уход": r["cout"] or "",
                "Часы": r["worked"] or "",
                "Принято": bool(r["accepted"]),
                "Источник": r["source"],
                "Примечание": r["note"],
            }
            for r in rows
        ]
    )
    st.dataframe(table, width="stretch", hide_index=True)
    cid = st.number_input("id правки", min_value=1, value=1, key="corr_id")
    left, right = st.columns(2)
    if left.button("Принять (accepted=1)"):
        con.execute("UPDATE corrections SET accepted=1 WHERE id=?", (int(cid),))
        con.commit()
        st.success("Принято.")
    if right.button("Удалить правку"):
        st.success(f"Удалено: {soft_delete.remove_correction(con, int(cid))}")


def page_vacations(con: sqlite3.Connection, month: str, names: dict[int, str]) -> None:
    st.header(f"Отпуска и отсутствия — {month}")
    with st.expander("Как пользоваться"):
        st.markdown(
            "Период задаётся пресетом или вручную; запись локальная (в Workly не пишется). "
            "Дни периода получают состояние Отпуск в табеле; правка дня сильнее отпуска."
        )
    with st.form("add_vacation", clear_on_submit=True):
        who = st.selectbox("Сотрудник", list(names.values()), key="vac_who")
        preset = st.selectbox(
            "Период", ["весь месяц", "до конца месяца", "бессрочно (13 мес)", "вручную"]
        )
        start = st.text_input("Начало (YYYY-MM-DD)", f"{month}-01")
        end = st.text_input("Окончание (YYYY-MM-DD)", "")
        reason = st.text_input("Причина", "Отпуск")
        source = st.text_input("Источник", "ui")
        if st.form_submit_button("Добавить период"):
            y, m = (int(x) for x in month.split("-"))
            last = calendar.monthrange(y, m)[1]
            if preset == "весь месяц":
                start, end = f"{month}-01", f"{month}-{last:02d}"
            elif preset == "до конца месяца":
                start, end = (
                    datetime.now(TZ).strftime("%Y-%m-%d"),
                    f"{month}-{last:02d}",
                )
            elif preset.startswith("бессрочно"):
                start, end = f"{month}-01", f"{y + 1}-{m:02d}-{last:02d}"
            if not start or not end:
                st.error("Укажите начало и окончание или выберите пресет.")
                return
            eid = next(k for k, v in names.items() if v == who)
            try:
                vid = vac_add(con, eid, start, end, reason, source)
                st.success(f"Отпуск id={vid} добавлен. Пересоберите табель.")
            except ValueError as exc:
                st.error(str(exc))
    rows = vac_list(con, month)
    if not rows:
        st.info("Отпусков нет.")
        return
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "id": v.id,
                    "Сотрудник": names.get(v.employee_id, str(v.employee_id)),
                    "Начало": v.start_date,
                    "Окончание": v.end_date,
                    "Причина": v.reason,
                    "Источник": v.source,
                }
                for v in rows
            ]
        ),
        width="stretch",
        hide_index=True,
    )
    vid = st.number_input("id отпуска", min_value=1, value=1, key="vac_id")
    if st.button("Удалить период"):
        st.success(f"Удалено: {soft_delete.remove_vacation(con, int(vid))}")


def page_actions(con: sqlite3.Connection, settings: object, month: str) -> None:
    st.header("Пересборка отчётов")
    st.caption(
        "build + report через CLI (правило одного писателя). pull остаётся в CLI."
    )
    fmts = st.multiselect("Форматы", ["csv", "xlsx", "pdf"], default=["csv"])
    if st.button("Пересобрать (build + report)"):
        with st.status("Пересборка…"):
            b = subprocess.run(
                ["attendance", "build", "--month", month],
                capture_output=True,
                text=True,
                check=False,
            )
            st.code(b.stdout + b.stderr)
            args = ["attendance", "report", "--month", month]
            for f in fmts:
                args += ["--format", f]
            r = subprocess.run(args, capture_output=True, text=True, check=False)
            st.code(r.stdout + r.stderr)
        if b.returncode == 0 and r.returncode == 0:
            st.success("Готово")
        else:
            st.error("Ошибка — см. лог выше")


def page_roster(con: sqlite3.Connection, settings: object, month: str) -> None:
    st.header("Ростер / цеха")
    rows = list(
        con.execute(
            "SELECT employee_id, full_name, shop, exclude_from_timesheet"
            " FROM employees ORDER BY employee_id"
        )
    )
    df = pd.DataFrame(
        [
            {
                "employee_id": r["employee_id"],
                "ФИО": " ".join((r["full_name"] or "").split()),
                "shop": r["shop"] or "",
                "exclude": r["exclude_from_timesheet"],
            }
            for r in rows
        ]
    )
    edited = st.data_editor(
        df, hide_index=True, disabled=["employee_id", "ФИО"], key="roster_edit"
    )
    changed = edited[
        (edited["shop"] != df["shop"]) | (edited["exclude"] != df["exclude"])
    ]
    st.caption(f"Изменено строк: {len(changed)}")
    if len(changed):
        st.dataframe(changed, hide_index=True)
    empty_shop = changed[
        (changed["shop"].str.strip() == "") & (changed["exclude"] == 0)
    ]
    if len(empty_shop):
        st.error(
            f"Guard: пустой shop у {len(empty_shop)} активных строк — применение запрещено."
        )
    if st.button("Применить (roster-apply)"):
        if not len(changed):
            st.error("Guard: нет изменений — применение запрещено.")
        elif len(empty_shop):
            st.error("Guard: пустой shop.")
        else:
            out = Path(settings.out_dir) / "roster_ui_apply.csv"  # type: ignore[attr-defined]
            edited.to_csv(out, sep=";", index=False, encoding="utf-8-sig")
            r = subprocess.run(
                ["attendance", "roster-apply", "--file", str(out)],
                capture_output=True,
                text=True,
                check=False,
            )
            st.code(r.stdout + r.stderr)


def page_verify(con: sqlite3.Connection, settings: object, month: str) -> None:
    st.header(f"Проверка бумаги (verify-before-push) — {month}")
    man = Path(f"data/verified/{month}.json")
    if man.exists():
        st.success("Манифест есть: " + man.read_text(encoding="utf-8"))
    else:
        st.warning("Манифеста нет: write-back бумажных источников заблокирован гейтом.")
    paper = st.text_input("Файл бумаги", f"data/paper/{month}_offset_matrix.json")
    if st.button("Сверить (dry-run)"):
        r = subprocess.run(
            [
                sys.executable,
                "tools/verify_paper.py",
                "--month",
                month,
                "--paper",
                paper,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        st.code(r.stdout + r.stderr)
    if st.button("Подтвердить манифест (--confirm)"):
        r = subprocess.run(
            [
                sys.executable,
                "tools/verify_paper.py",
                "--month",
                month,
                "--paper",
                paper,
                "--confirm",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        st.code(r.stdout + r.stderr)


HELP_SCANS = """
**Два типа сканов — два конвейера**
1. Матрица офсета (сотрудник × день, часы) → PAPER_PROMPT → `data/paper/<month>_offset_matrix.json`
   → Сверить → Арбитраж (dry-run) → подтверждение списка → Манифест → write-back на закрытии.
2. Распечатки/блокноты с правками (уходы, приходы, глюки) → SCAN_PROMPT → `data/scans/<month>_<name>.json`
   → collide_scan → proposed CSV → решения Андрея → ОДИН сводный decision-файл месяца → corrections-add.

**Порядок и правила**
- Загружать можно по одному или несколько (архив в data/scans), но обрабатывается каждый документ
  отдельно: свой JSON, свой source, свои low-ячейки. Матрицу и правки в один JSON не смешивать.
- Оцифровку JSON делает ассистент в чате по промпту; UI принимает готовый JSON и проводит гейты.
- Частичные матрицы: part1, part2…; арбитраж и манифест — только из КУМУЛЯТИВного файла
  (иначе bucket paper_adj затрёт дни предыдущих частей).
- low-ячейки не входят в итог до подтверждения Андрея (П2).
- Манифест verify-before-push — непосредственно перед write-back; write-back месяца — на закрытии.
"""


def page_paper(con: sqlite3.Connection, settings: object, month: str) -> None:
    st.header(f"Бумага — {month}")
    st.caption(
        "OCR снаружи по PAPER_PROMPT (04_PROMPTS). UI: приём JSON, сверка, арбитраж, манифест."
    )
    with st.expander("Как работать со сканами (памятка)"):
        st.markdown(HELP_SCANS)
    up = st.file_uploader(
        "Скан (архив в data/scans)", type=["png", "jpg", "jpeg", "pdf"]
    )
    if up is not None:
        d = Path("data/scans")
        d.mkdir(parents=True, exist_ok=True)
        sp = d / f"{month}_{up.name}"
        sp.write_bytes(up.getbuffer())
        st.success(f"Сохранён: {sp}")
    with st.expander("Локальное распознавание (Ollama, вариант A)"):
        scans = sorted(Path("data/scans").glob(f"{month}_*"))
        if scans:
            sel = st.selectbox("Скан", [s.name for s in scans], key="ocr_sel")
            kind = st.selectbox("Тип", ["paper", "scan"], key="ocr_kind")
            if st.button("Распознать локально"):
                r = subprocess.run(
                    [
                        "attendance",
                        "scan-ocr",
                        "--month",
                        month,
                        "--file",
                        str(Path("data/scans") / sel),
                        "--kind",
                        kind,
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                st.code(r.stdout + r.stderr)
                op = Path(f"data/paper/{month}_localocr_{kind}.json")
                if op.exists():
                    st.json(json.loads(op.read_text(encoding="utf-8")))
                    st.caption(
                        "Черновик local_ocr (cap medium). Сверьте и укажите файл в «Файл для сверки»."
                    )
        else:
            st.info("Нет сканов за месяц в data/scans.")
    txt = st.text_area("JSON по PAPER_PROMPT", height=200)
    name = st.text_input("Имя файла бумаги", f"{month}_offset_matrix.json")
    if st.button("Сохранить бумагу"):
        try:
            d = json.loads(txt)
        except json.JSONDecodeError as exc:
            st.error(f"JSON не распарсен: {exc}")
            return
        if not isinstance(d, dict) or not isinstance(d.get("cells"), list):
            st.error("JSON не по PAPER_PROMPT: нужен объект с полем cells (список)")
            return
        pp = Path("data/paper") / name
        pp.parent.mkdir(parents=True, exist_ok=True)
        pp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        st.success(f"Сохранено: {pp} (cells={len(d['cells'])})")
    pp = Path("data/paper") / name
    if pp.exists():
        doc = json.loads(pp.read_text(encoding="utf-8"))
        cells = doc.get("cells", [])
        if cells:
            st.subheader("Редактор ячеек (confidence; low вне итога)")
            ed = st.data_editor(
                pd.DataFrame(cells),
                column_config={
                    "confidence": st.column_config.SelectboxColumn(
                        "confidence", options=["high", "medium", "low"]
                    ),
                    "day": st.column_config.NumberColumn(
                        "day", min_value=1, max_value=31
                    ),
                },
                hide_index=True,
                key="paper_cells_editor",
            )
            if st.button("Сохранить ячейки"):
                recs = ed.fillna("").to_dict("records")
                clean = []
                for r in recs:
                    if not str(r.get("hours", "")).strip():
                        continue
                    r["day"] = int(r["day"])
                    if r.get("confidence") not in ("high", "medium", "low"):
                        r["confidence"] = "low"
                    clean.append(r)
                doc["cells"] = clean
                pp.write_text(
                    json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8"
                )
                st.success(f"Ячейки сохранены: {pp} ({len(clean)}); low вне итога.")
    paper = st.text_input("Файл для сверки", f"data/paper/{month}_offset_matrix.json")
    if st.button("Сверить (compare_paper)"):
        r = subprocess.run(
            [
                sys.executable,
                "tools/compare_paper.py",
                "--month",
                month,
                "--paper",
                paper,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        st.code(r.stdout + r.stderr)
    if st.button("Арбитраж (dry-run список)"):
        r = subprocess.run(
            [
                sys.executable,
                "tools/apply_paper_adjudication.py",
                "--month",
                month,
                "--paper",
                paper,
                "--out",
                f"out/verify_{month}_paper_adj.csv",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        st.code(r.stdout + r.stderr)
    ok = st.checkbox("Подтверждаю список генерируемых дней (сверил выше)")
    if st.button("Применить арбитраж (corrections-add)"):
        if not ok:
            st.error("Отметьте подтверждение.")
        else:
            r = subprocess.run(
                [
                    "attendance",
                    "corrections-add",
                    "--month",
                    month,
                    "--file",
                    f"out/verify_{month}_paper_adj.csv",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            st.code(r.stdout + r.stderr)
    if st.button("Манифест verify-before-push (--confirm)"):
        r = subprocess.run(
            [
                sys.executable,
                "tools/verify_paper.py",
                "--month",
                month,
                "--paper",
                paper,
                "--confirm",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        st.code(r.stdout + r.stderr)


def page_writeback(
    con: sqlite3.Connection, settings: object, month: str, names: dict[int, str]
) -> None:
    st.header(f"Write-back — {month}")
    man = Path(f"data/verified/{month}.json")
    if man.exists():
        st.success("Манифест verify-before-push: есть.")
    else:
        st.warning("Манифеста нет — бумажные источники заблокированы гейтом в apply.")
    run_file = Path(settings.data_dir) / "last_run.txt"  # type: ignore[attr-defined]
    if not run_file.exists():
        st.warning("Нет last_run.txt — пересоберите табель в «Действиях».")
        return
    rows = build_final(con, month, run_file.read_text(encoding="utf-8").strip())
    pl = wb_plan(con, month, rows)
    st.metric("Вставок в плане", len(pl))
    if pl.inserts:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "emp": i.employee_id,
                        "ФИО": names.get(i.employee_id, str(i.employee_id)),
                        "Время": i.event_time.strftime("%Y-%m-%d %H:%M"),
                        "Тип": "in" if i.code == 0 else "out",
                        "reason": i.reason,
                    }
                    for i in pl.inserts
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    if pl.not_pushable:
        st.caption(
            "not_pushable — документируемое расхождение; правка только в UI Workly:"
        )
        st.dataframe(
            pd.DataFrame(
                [
                    {"emp": e, "ФИО": names.get(e, str(e)), "День": d, "Причина": w}
                    for e, d, w in pl.not_pushable
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    limit = st.number_input("Батч-лимит", min_value=1, max_value=200, value=25)
    ok = st.checkbox("Подтверждаю план (сверил таблицу)")
    if st.button("Применить батч (writeback-apply)"):
        if not ok:
            st.error("Отметьте подтверждение.")
        else:
            r = subprocess.run(
                [
                    "attendance",
                    "writeback-apply",
                    "--month",
                    month,
                    "--confirm",
                    "--limit",
                    str(int(limit)),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            st.code(r.stdout + r.stderr)


def _run(cmd: list[str]) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return r.stdout + r.stderr


def page_close(con: sqlite3.Connection, settings: object, month: str) -> None:
    st.header(f"Закрытие месяца — {month}")
    st.caption("Гейт: все проверки зелёные + слово ПРИНЯТЬ → заморозка raw+final.")
    if st.button("Пересобрать перед проверкой (создаёт run)"):
        st.session_state["close_build_out"] = _run(
            ["attendance", "build", "--month", month]
        )
        st.cache_data.clear()
    st.caption("Чек-лист читает последнюю сборку; П3/П4 — из «Пересобрать».")
    if st.button("Запустить проверки"):
        res: list[dict] = []
        out = st.session_state.get("close_build_out", "")
        m3 = re.search(r"П3 FAIL=(\d+)", out)
        m4 = re.search(r"П4 FAIL=(\d+)", out)
        res.append(
            {
                "Проверка": "П3",
                "OK": bool(m3 and m3.group(1) == "0"),
                "Детали": m3.group(0) if m3 else out[-200:],
            }
        )
        res.append(
            {
                "Проверка": "П4 (авто)",
                "OK": bool(m4 and m4.group(1) == "0"),
                "Детали": m4.group(0) if m4 else "",
            }
        )
        out = _run(["attendance", "check-format", "--month", month])
        res.append(
            {
                "Проверка": "П5 формат",
                "OK": "формат корректен" in out,
                "Детали": out.strip()[-200:],
            }
        )
        run = con.execute(
            "SELECT run_id FROM shifts_final WHERE day LIKE ? ORDER BY rowid DESC LIMIT 1",
            (f"{month}%",),
        ).fetchone()
        rid = run["run_id"] if run else ""
        r2 = con.execute(
            "SELECT COUNT(*) FROM shifts_final WHERE run_id=? AND state=''"
            " AND COALESCE(cin,'')!='' AND COALESCE(cout,'')=''",
            (rid,),
        ).fetchone()[0]
        mp = con.execute(
            "SELECT COUNT(*) FROM shifts_final WHERE run_id=? AND pairs>1",
            (rid,),
        ).fetchone()[0]
        res.append({"Проверка": "R2 очередь", "OK": r2 == 0, "Детали": f"{r2} дней"})
        res.append({"Проверка": "Мультипары", "OK": mp == 0, "Детали": f"{mp} дней"})
        paper = Path(f"data/paper/{month}_offset_matrix.json")
        if paper.exists():
            out = _run(
                [
                    sys.executable,
                    "tools/compare_paper.py",
                    "--month",
                    month,
                    "--paper",
                    str(paper),
                ]
            )
            mc = re.search(r"ИТОГО расхождений:\s*(\d+)", out)
            res.append(
                {
                    "Проверка": "Бумага compare",
                    "OK": bool(mc and mc.group(1) == "0"),
                    "Детали": mc.group(0) if mc else out[-200:],
                }
            )
        else:
            res.append(
                {
                    "Проверка": "Бумага compare",
                    "OK": False,
                    "Детали": "нет файла бумаги",
                }
            )
        out = _run(["attendance", "writeback-plan", "--month", month])
        mw = re.search(r"вставок=(\d+)", out)
        res.append(
            {
                "Проверка": "План вставок=0",
                "OK": bool(mw and mw.group(1) == "0"),
                "Детали": mw.group(0) if mw else out[-200:],
            }
        )
        res.append(
            {
                "Проверка": "Манифест verify",
                "OK": Path(f"data/verified/{month}.json").exists(),
                "Детали": "",
            }
        )
        reps = [
            Path(settings.out_dir) / f"{month}.{stem}.{ext}"  # type: ignore[attr-defined]
            for stem in ("Полный табель", "Табель для бухгалтерии")
            for ext in ("csv", "xlsx", "pdf")
        ]
        missing = [p.name for p in reps if not p.exists()]
        res.append(
            {
                "Проверка": "Отчёты (6 файлов)",
                "OK": not missing,
                "Детали": ", ".join(missing),
            }
        )
        raws = list(Path(f"data/raw/{month}").glob("*.json"))
        fresh = (
            bool(raws)
            and (
                datetime.now(TZ)
                - datetime.fromtimestamp(max(p.stat().st_mtime for p in raws), TZ)
            ).days
            <= 3
        )
        res.append({"Проверка": "Свежесть raw ≤3 дн", "OK": fresh, "Детали": ""})
        y, m = month.split("-")
        if Path(f"data/golden/{int(m):02d}.{y}.Полный табель.csv").exists():
            out = _run([sys.executable, "tools/accept_golden.py", "--month", month])
            ma = re.search(r"Расхождений:\s*(\d+)", out)
            res.append(
                {
                    "Проверка": "accept_golden",
                    "OK": bool(ma and ma.group(1) == "0"),
                    "Детали": ma.group(0) if ma else out[-200:],
                }
            )
        st.session_state["close_res"] = res
    res = st.session_state.get("close_res")
    if res:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Проверка": r["Проверка"],
                        "Статус": "✅" if r["OK"] else "❌",
                        "Детали": r["Детали"],
                    }
                    for r in res
                ]
            ),
            hide_index=True,
            width="stretch",
        )
        all_ok = all(r["OK"] for r in res)
        st.caption(
            "Все зелёные — заморозка разрешена."
            if all_ok
            else "Есть красные — заморозка заблокирована."
        )
        word = st.text_input("Слово подтверждения", key="close_word")
        if st.button("Принять как golden (raw + final)"):
            if not all_ok:
                st.error("Чек-лист не зелёный.")
            elif word != "ПРИНЯТЬ":
                st.error("Введите ПРИНЯТЬ.")
            else:
                st.code(
                    _run(
                        [
                            sys.executable,
                            "tools/freeze_golden.py",
                            "--month",
                            month,
                            "--confirm",
                        ]
                    )
                )


def page_status(con: sqlite3.Connection, settings: object, month: str) -> None:
    st.header("Статус / контекст")
    st.code(_run(["git", "log", "-1", "--oneline"]))
    lr = Path(settings.data_dir) / "last_run.txt"  # type: ignore[attr-defined]
    st.write(
        f"last_run: {lr.read_text(encoding='utf-8').strip() if lr.exists() else 'нет'}"
    )
    raws = list(Path(f"data/raw/{month}").glob("*.json"))
    if raws:
        mt = datetime.fromtimestamp(max(p.stat().st_mtime for p in raws), TZ)
        st.write(
            f"raw {month}: {mt:%Y-%m-%d %H:%M} ({(datetime.now(TZ) - mt).days} дн назад)"
        )
    led = Path("data/ledger/writeback.jsonl")
    n = len(led.read_text(encoding="utf-8").strip().splitlines()) if led.exists() else 0
    st.write(f"ledger writeback: {n} записей")
    st.write(
        f"манифест {month}: {'есть' if Path(f'data/verified/{month}.json').exists() else 'нет'}"
    )
    if st.button("Экспорт контекста на Диск (make context-export)"):
        st.code(_run(["make", "context-export"]))
    if st.button("Бэкап БД (attendance backup)"):
        st.code(_run(["attendance", "backup"]))


def _ledger_table(path: Path) -> None:
    if not path.exists():
        st.info(f"{path} отсутствует.")
        return
    recs = [
        json.loads(ln)
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    st.caption(f"{len(recs)} записей")
    if recs:
        st.dataframe(pd.DataFrame(recs), hide_index=True, width="stretch")


def page_journal(
    con: sqlite3.Connection, settings: object, month: str, names: dict[int, str]
) -> None:
    st.header(f"Журнал — {month}")
    t1, t2, t3 = st.tabs(["Правки (БД)", "Write-back ledger", "Заведение сотрудников"])
    with t1:
        rows = list(
            con.execute(
                "SELECT id, employee_id, day, action, cin, cout, worked, source,"
                " confidence, accepted, note FROM corrections WHERE month=? ORDER BY id DESC",
                (month,),
            )
        )
        if rows:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "id": r["id"],
                            "ФИО": names.get(r["employee_id"], str(r["employee_id"])),
                            "День": r["day"],
                            "Действие": r["action"],
                            "Приход": r["cin"] or "",
                            "Уход": r["cout"] or "",
                            "Часы": r["worked"] or "",
                            "Источник": r["source"],
                            "conf": r["confidence"],
                            "Принято": bool(r["accepted"]),
                            "Примечание": r["note"],
                        }
                        for r in rows
                    ]
                ),
                hide_index=True,
                width="stretch",
            )
        else:
            st.info("Правок за месяц нет.")
    with t2:
        _ledger_table(Path("data/ledger/writeback.jsonl"))
    with t3:
        _ledger_table(Path("data/ledger/employees_create.jsonl"))


def page_extract(
    con: sqlite3.Connection, settings: object, month: str, names: dict[int, str]
) -> None:
    st.header(f"Выписка — {month}")
    st.caption(
        "Отчёт по подмножеству сотрудников и дат. Истина — build_final; фильтр post-hoc."
    )

    with st.form("extract_form"):
        col1, col2 = st.columns(2)
        with col1:
            preset = st.selectbox(
                "Диапазон",
                ["current", "last", "7d", "14d", "30d", "custom"],
                format_func=lambda v: {
                    "current": "текущий месяц (1..сегодня)",
                    "last": "прошлый месяц (весь)",
                    "7d": "последние 7 дней",
                    "14d": "последние 14 дней",
                    "30d": "последние 30 дней",
                    "custom": "произвольный",
                }[v],
            )
            from_d = st.text_input("С даты (YYYY-MM-DD)", f"{month}-01")
            to_d = st.text_input("По дату (YYYY-MM-DD)", f"{month}-31")
        with col2:
            shop = st.selectbox("Цех", ["all", "wide", "offset"])
            all_names = list(names.values())
            selected = st.multiselect("Сотрудники (пусто = все)", all_names)
            fmts = st.multiselect("Форматы", ["csv", "xlsx", "pdf"], default=["csv"])
            exclude_zero = st.checkbox(
                "Бухгалтерская версия (без нулевых)", value=False
            )
        ok = st.form_submit_button("Сформировать")

    if ok:
        args = ["attendance", "report", "--month", month, "--preset", preset]
        if preset == "custom":
            args += ["--from-date", from_d, "--to-date", to_d]
        if shop != "all":
            args += ["--shop", shop]
        if selected:
            args += ["--employees", ",".join(selected)]
        for f in fmts:
            args += ["--format", f]
        if exclude_zero:
            args += ["--exclude-zero"]
        r = subprocess.run(args, capture_output=True, text=True, check=False)
        st.code(r.stdout + r.stderr)
        if r.returncode == 0:
            st.success("Выписка сформирована")
            run = con.execute(
                "SELECT run_id FROM shifts_final WHERE day LIKE ? ORDER BY rowid DESC LIMIT 1",
                (f"{month}%",),
            ).fetchone()
            rid = run["run_id"] if run else ""
            ids = [k for k, v in names.items() if (not selected or v in selected)]
            tot, r2days = {}, []
            for eid in ids:
                rs = list(
                    con.execute(
                        "SELECT day, cin, cout, worked_min FROM shifts_final"
                        " WHERE run_id=? AND employee_id=? AND day LIKE ?",
                        (rid, eid, f"{month}%"),
                    )
                )
                s = sum(r["worked_min"] or 0 for r in rs)
                tot[names[eid]] = f"{s // 60}:{s % 60:02d}"
                r2days += [
                    f"{names[eid]} {r['day']}"
                    for r in rs
                    if (r["cin"] or "") and not (r["cout"] or "")
                ]
            st.subheader("Итоги (Python)")
            st.dataframe(
                pd.DataFrame([{"Сотрудник": k, "Часы": v} for k, v in tot.items()]),
                hide_index=True,
                width="stretch",
            )
            if r2days:
                st.warning("R2 (нет ухода): " + "; ".join(r2days))
            with st.expander("Заметки сотрудника (intake TSV)"):
                st.caption(
                    "Строки: день;приход;уход;часы;примечание. Часы пусто — посчитает Python."
                )
                who_n = st.selectbox(
                    "Сотрудник заметок", list(names.values()), key="intake_who"
                )
                txt = st.text_area("TSV", height=120, key="intake_txt")
                okn = st.checkbox("Подтверждаю заметки", key="intake_ok")
                if st.button("Внести заметки (corrections-add)"):
                    if not okn:
                        st.error("Отметьте подтверждение")
                    else:
                        eid_n = next(k for k, v in names.items() if v == who_n)
                        lines = [
                            "employee;day;cin;cout;hours;action;confidence;source;note"
                        ]
                        for ln in txt.splitlines():
                            pp = [x.strip() for x in ln.split(";")]
                            if len(pp) < 2 or not pp[0]:
                                continue
                            d, cin, cout, hrs, note = (pp + ["", "", "", ""])[:5]
                            lines.append(
                                f"{who_n};{d};{cin};{cout};{hrs};set;high;"
                                f"note:{eid_n}:{datetime.now(TZ).date().isoformat()};{note}"
                            )
                        fp = Path(settings.out_dir) / f"intake_{month}_{eid_n}.csv"  # type: ignore[attr-defined]
                        fp.write_text("\n".join(lines) + "\n", encoding="utf-8")
                        r2 = subprocess.run(
                            [
                                "attendance",
                                "corrections-add",
                                "--month",
                                month,
                                "--file",
                                str(fp),
                            ],
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                        st.code(r2.stdout + r2.stderr)
                        if r2.returncode == 0:
                            st.cache_data.clear()
                            st.success(
                                "Заметки внесены. Пересоберите в «Действия» и перегенерируйте выписку."
                            )

            for f in fmts:
                # ищем свежесозданный файл Выписка_*
                import glob

                matches = sorted(
                    glob.glob(
                        str(
                            Path(settings.out_dir)
                            / f"{(prev_month(month) if preset == 'last' else month)}.*Выписка*.{f}"
                        )
                    ),  # type: ignore[attr-defined]
                    key=lambda x: Path(x).stat().st_mtime,
                    reverse=True,
                )
                if matches:
                    p0 = matches[0]
                    with open(p0, "rb") as fh:
                        st.download_button(
                            f"Скачать {Path(p0).name}",
                            fh.read(),
                            file_name=Path(p0).name,
                        )


PAGE_LABELS["Бланки"] = "Пустые бланки"
HELP_PAGES["Бланки"] = (
    "Печать пустых форм на следующий месяц: персональные и матрица офсета."
)
PAGE_LABELS["Inbox"] = "Очередь решений"
HELP_PAGES["Inbox"] = (
    "Ежедневная работа: R2 (нет ухода), мультипары, low-правки. Строка → черновик → "
    "превью → подтверждение → corrections-add (CLI). После применения — пересборка в «Действия»."
)


def render_banner(con: sqlite3.Connection, settings: object, month: str) -> None:
    from attendance.ui.inbox_logic import last_run

    run = last_run(con, month)
    raws = list(Path(f"data/raw/{month}").glob("*.json"))
    age = (
        (
            datetime.now(TZ)
            - datetime.fromtimestamp(max(q.stat().st_mtime for q in raws), TZ)
        ).days
        if raws
        else -1
    )
    man = Path(f"data/verified/{month}.json").exists()
    q = _inbox_cached(month, run)
    c = st.columns(6)
    c[0].metric("Месяц", month)
    c[1].metric("run", run[:6] if run else "—")
    c[2].metric("raw, дн", age if age >= 0 else "нет")
    c[3].metric("Манифест", "есть" if man else "нет")
    c[4].metric("R2", len(q["r2"]))
    c[5].metric("low", len(q["low"]))


def page_inbox(
    con: sqlite3.Connection, settings: object, month: str, names: dict[int, str]
) -> None:
    from attendance.ui import inbox_logic as il

    st.header(f"Очередь решений — {month}")
    q = _inbox_cached(month, il.last_run(con, month))
    t1, t2, t3 = st.tabs(
        [
            f"R2 ({len(q['r2'])})",
            f"Мультипары ({len(q['multipairs'])})",
            f"low ({len(q['low'])})",
        ]
    )
    with t1:
        st.dataframe(pd.DataFrame(q["r2"]), hide_index=True, width="stretch")
    with t2:
        st.dataframe(pd.DataFrame(q["multipairs"]), hide_index=True, width="stretch")
    with t3:
        st.dataframe(pd.DataFrame(q["low"]), hide_index=True, width="stretch")
    st.subheader("Черновик правки")
    with st.form("inbox_draft", clear_on_submit=True):
        who = st.selectbox("Сотрудник", list(names.values()))
        day = st.number_input("День", 1, 31, 1)
        action = st.selectbox(
            "Действие",
            ACTIONS,
            format_func=lambda a: ACTION_LABELS[a][0],
            help="Пояснение действия — в экспандере «Что означают действия»",
        )
        cin = st.text_input("Приход", "")
        cout = st.text_input("Уход", "")
        hours = st.text_input("Часы", "")
        note = st.text_input("Основание", "")
        if st.form_submit_button("В черновик"):
            il.append_draft(
                month,
                {
                    "employee": who,
                    "day": str(int(day)),
                    "cin": cin,
                    "cout": cout,
                    "hours": hours,
                    "action": action,
                    "confidence": "high",
                    "source": il.default_source(),
                    "note": note,
                },
            )
            st.success("Добавлено в черновик")
    draft = il.read_draft(month)
    st.subheader(f"Черновики ({len(draft)})")
    if draft:
        st.dataframe(pd.DataFrame(draft), hide_index=True, width="stretch")
        ok = st.checkbox("Подтверждаю список черновиков")
        if st.button("Применить черновики (corrections-add)"):
            if not ok:
                st.error("Отметьте подтверждение")
            else:
                r = subprocess.run(
                    [
                        "attendance",
                        "corrections-add",
                        "--month",
                        month,
                        "--file",
                        str(il.draft_path(month)),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                st.code(r.stdout + r.stderr)
                if r.returncode == 0:
                    il.clear_draft(month)
                    st.cache_data.clear()
                    st.success("Применено. Пересоберите в «Действия».")
    else:
        st.info("Черновиков нет.")


@st.cache_data(ttl=30)
def _inbox_cached(month: str, run_id: str) -> dict:
    from attendance.ui.inbox_logic import inbox_rows

    con = connect(load_settings().db_path)
    return inbox_rows(con, month)


def page_blanks(con: sqlite3.Connection, settings: object, month: str) -> None:
    import subprocess
    from pathlib import Path as _P

    from attendance.report.blanks import next_month

    st.header("Бланки для самозаполнения")
    st.caption(
        "Пустые формы на месяц: персональные (B1) и матрица офсета (B2). БД не изменяется."
    )
    m = st.text_input("Месяц (YYYY-MM)", next_month(), key="bl_month")
    kind = st.selectbox(
        "Вид",
        ["both", "person", "matrix"],
        format_func=lambda v: {
            "both": "оба",
            "person": "персональные",
            "matrix": "матрица офсета",
        }[v],
        key="bl_kind",
    )
    shop = st.selectbox(
        "Цех",
        ["offset", "wide", "all"],
        format_func=lambda v: {"offset": "Офсет", "wide": "ШФ", "all": "Все"}[v],
        key="bl_shop",
    )
    fmts = st.multiselect("Форматы", ["pdf", "xlsx"], default=["pdf"], key="bl_fmt")
    spare = st.number_input("Пустых строк в матрице", 0, 20, 5, key="bl_spare")
    if st.button("Сгенерировать бланки"):
        cmd = [
            "attendance",
            "blanks",
            "--month",
            m,
            "--kind",
            kind,
            "--shop",
            shop,
            "--spare-rows",
            str(int(spare)),
            "--formats",
            *fmts,
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False)
        st.code(r.stdout + r.stderr)
        for line in r.stdout.splitlines():
            if line.startswith("Записано: "):
                path = _P(line.split(": ", 1)[1].strip())
                if path.exists():
                    st.download_button(
                        f"Скачать {path.name}",
                        path.read_bytes(),
                        file_name=path.name,
                        key=f"dl_{path.name}",
                    )


def main() -> None:
    st.set_page_config(page_title="Табель — Арт Полиграфия", layout="wide")
    settings = load_settings()
    con = connect(settings.db_path)
    names = _employees(con)
    st.sidebar.title("Табель")
    month = st.sidebar.text_input("Месяц (YYYY-MM)", datetime.now(TZ).strftime("%Y-%m"))
    page = st.sidebar.radio(
        "Раздел", PAGES, format_func=lambda pg: PAGE_LABELS.get(pg, pg)
    )
    render_banner(con, settings, month)
    if soft_delete.last_tombstone():
        with st.expander("Отменить последнее удаление"):
            st.json(soft_delete.last_tombstone())
            if st.button("Восстановить"):
                st.success(soft_delete.undo_last(con))
                st.cache_data.clear()
    with st.expander("Подсказка: что делает этот раздел"):
        st.markdown(HELP_PAGES.get(page, ""))
    if page == "Обзор":
        page_overview(con, month)
    elif page == "Табель":
        page_table(con, settings, month, names)
    elif page == "Правки":
        page_corrections(con, month, names)
    elif page == "Отпуска":
        page_vacations(con, month, names)
    elif page == "Ростер":
        page_roster(con, settings, month)
    elif page == "Бумага":
        page_paper(con, settings, month)
    elif page == "Write-back":
        page_writeback(con, settings, month, names)
    elif page == "Закрытие":
        page_close(con, settings, month)
    elif page == "Статус":
        page_status(con, settings, month)
    elif page == "Журнал":
        page_journal(con, settings, month, names)
    elif page == "Выписка":
        page_extract(con, settings, month, names)
    elif page == "Бланки":
        page_blanks(con, settings, month)
    elif page == "Inbox":
        page_inbox(con, settings, month, names)
    else:
        page_actions(con, settings, month)


main()
