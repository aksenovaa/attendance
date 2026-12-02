# Тикет Workly: удаление/правка отметок времени через публичный API v1

Компания: Арт Полиграфия. Дата проверки: 02.12.2026. Роль токена: администратор.

## Проблема
Публичный API v1 позволяет только ДОБАВЛЯТЬ отметки (POST /v1/times/clockin|clockout).
Удалить или исправить ошибочную отметку (в т.ч. созданную через API, mode=manual)
через публичный API невозможно; веб-кабинет это умеет (внутренние эндпоинты).
Из-за этого откат write-back выполняется вручную в UI, что не масштабируется.

## Сводная таблица проб (тело: employee_id=163167, event_time="2026-12-01 08:00:00")
| Метод | Путь | Ответ |
|---|---|---|
| DELETE | /v1/times/clockin | 404 code 3000 |
| DELETE | /v1/times/clockout | 404 code 3000 |
| POST | /v1/times/delete | 404 code 3000 |
| POST | /v1/times/clockin/delete | 404 code 3000 |
| POST | /v1/times/remove | 404 code 3000 |
| DELETE | /v1/times | 405 (method not allowed) |
| DELETE | /v1/reports/inouts | 404 code 3000 |
| PUT | /v1/times/clockin | 404 code 3000 |
Контроль: POST /v1/times/clockin с датой в прошлом = 200 (событие создано и осталось).

## Дамп контракта (ключи GET /v1/reports/inouts, событие mode=manual)
department_id, department_title, employee_id, event_code, event_date, event_full_date,
event_name, event_time, first_name, full_name, last_name, location_id, location_title,
mode, patronymic, photos, pin_code, position_id, position_title, serial_number, tab_number.
Поля id события НЕТ -> адресовать удаление нечем.

## Просьба
1) Публичный DELETE /v1/times/{id} (или POST /v1/times/delete) для mode=manual,
   с правами администратора и скоупом v1:delete:times.
2) Возвращать id события в GET /v1/reports/inouts.
3) Документировать ограничение/возможность в API Reference.
Приложение: ledger writeback.jsonl (наши вставки) и дамп inouts по запросу.
