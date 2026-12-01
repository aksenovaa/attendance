# UX контура операций attendance (v1, 01.12.2026)

## 0. Принципы
1. UI — тонкая оболочка: чтения SQLite read-only (predefined queries по docs/SCHEMA.md);
   записи только через существующие CLI/функции (subprocess). Без дублирующей логики и raw-SQL.
2. Каждая запись = черновик -> превью diff -> подтверждение -> ledger. Кнопки без превью нет.
3. Источник виден везде (badge source/tag); коммит предупреждает о замене набора источника,
   явный выбор replace/append.
4. Тоталы считает Python; UI показывает значение + run_id.
5. Цвета: зелёный match/verified, жёлтый low/queue, красный conflict/FAIL, серый выходной/отпуск.
6. Деструктив: пустой маппинг запрещён; обнуление shop требует ввода слова-подтверждения.
7. Long-run (pull/write-back): прогресс, per-insert ledger, кнопка Продолжить, batch limit=10.
8. Клавиатура: Enter commit, Esc cancel, paste блока (tab/;/BOM tolerant); фильтры
   shop/employee/source/tag; липкая строка итогов.
9. Контекст: кнопка Экспорт = make context-export; страница Статус: commit/run_id/последний pull/freshness.
10. Закрытие месяца = чек-лист-гейт (П1-П5, compare=0, очередь пуста, решение write-back, отчёты).

## 1. Карта страниц (Streamlit multipage)
Существующие: 1 Дашборд (+чек-лист закрытия), 2 Матрица (+inline-редактор ячейки),
3 Карточка (+редактор дня, история source/tag/ledger), 4 Очередь (+действия арбитража),
5 Ростер (+редактор маппинга, diff-превью, empty-guard).
Новые: 6 Правки, 7 Бумага, 8 Синтез, 9 Write-back, 10 Журнал, 11 Статус/контекст.

## 2. Ключевые потоки
### 2.1 Правка дня (замена ручного CSV)
Матрица -> клик ячейки -> сайдбар cin/cout/hours/state + source dropdown + confidence + note
-> В черновик (data/ui_drafts/<month>.csv).
Правки -> таблица черновиков -> валидация П4-превью (worked<=span, пары) -> diff было/станет
-> предупреждение замены источника + replace/append -> Confirm -> CLI corrections-add -> тост+run_id.
Bulk: textarea paste -> tolerant-парсер -> resolver-preview нераспознанных имён.
### 2.2 Ростер
Таблица employees (shop/exclude editable) -> diff-превью (число изменённых) -> guard:
0 изменённых/пустой файл = disabled; обнуление shop = ввод RESET -> CLI roster-apply.
### 2.3 Бумага и арбитраж
Скан -> ссылка PAPER_PROMPT (OCR снаружи) -> вставка JSON -> редактор confidence
(low=жёлтый, вне итога) -> Сверить = tools/compare_paper -> таблица категорий ->
действия по строке: keep Workly / generate (черновик правки) / queue ->
Применить арбитраж = tools/apply_paper_adjudication (превью) -> confirm.
### 2.4 Write-back
План = writeback-plan -> таблица emp/day/in/out/reason/existence -> фильтры -> batch limit ->
Dry-run всегда первый -> Confirm (ввод числа вставок) -> прогресс + live ledger ->
при ошибке Продолжить (resume через existence-check) -> контрольный pull, план=0.
### 2.5 Закрытие месяца
Чек-лист: П1-П5 зелёные; compare расхождений=0; очередь арбитража пуста; решение write-back
зафиксировано; отчёты собраны; freshness OK -> Принять как golden = tools/accept_golden (2 набора).

## 3. Safety rails <-> прошлые сбои
затирание source -> предупреждение replace/append + badge;
пустой roster-apply -> empty-guard + typed confirm;
CSV ;/BOM -> единый tolerant-парсер intake;
ids->400 -> только proven CLI, без raw params;
timeout partial -> per-insert ledger + resume + batch limit;
преждевременное закрыто -> checklist gate;
mental arithmetic -> totals from Python + run_id;
low OCR -> жёлтый + вне итога + queue;
context rot -> экспорт-кнопка + статус commit.

## 4. Контракты данных
чтения: sqlite3 read-only URI, predefined queries;
черновики: data/ui_drafts/*.csv (gitignore);
записи: subprocess CLI, capture output -> expander, exit!=0 -> красный тост, без коммита;
ledger: data/ledger/*.jsonl -> страница Журнал;
состояние UI: только черновики + фильтры (data/ui_state.json).

## 5. Фазы
P1: Правки workspace + Ростер guard + inline-редактор матрицы (большинство прошлых ошибок).
P2: Бумага intake + арбитраж-действия.
P3: Write-back консоль + Журнал.
P4: чек-лист закрытия + Статус/контекст + backup UI.

## 6. Что НЕ делаем
NiceGUI/переписывание; raw-SQL редактор; мультиюзер/роли; мобильная вёрстка; LLM внутри UI.
