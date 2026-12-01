
## Ретро S3 (01.12.2026) — критический разбор чата
1) Результат: ноябрь сведён (offset 3310:54 / wide 2573:29, R2=0), но write-back apply
   остался сломан (ids→400) и арбитраж бумаги (±2 ч / paper_only) не реализован;
   «закрыт» объявлялся преждевременно.
2) Процесс: код и SQL писались по памяти вместо схемы/грепа; боевой write без тестовой
   сущности и батч-лимита; ledger в конце батча; повторные «ожидания» при данных в чате.
3) Правила: schema-first; reuse proven call sites; write = тест→лимит→per-insert ledger;
   corrections source-семантика + сводные файлы; roster-apply empty-guard; закрытие месяца
   только после арбитража и accept_golden; предсказания считает Python; dedup контекста.
4) Практики: per-insert ledger + existence-check + resume; compare_paper с R7 и low-исключением;
   оцифровка с confidence; backup integrity_check; freshness-warning; source per employee.
