## Что реализовано

- создание, список и получение заявки
- approve, reject и cancel с необратимым финальным статусом
- строгая изоляция данных по workspace
- локальная auth-заглушка с проверкой действий
- обязательная идемпотентность всех изменяющих запросов
- аудит каждого успешного изменения
- transactional outbox для будущей интеграции через события
- /health, /ready и OpenAPI/Swagger
- SQLite для простого локального запуска и PostgreSQL в Docker Compose
- Alembic-миграция и автоматические тесты

## Быстрый запуск для локального теста с sqlite

нужен python 3.10+ и poetry 2.4.1
```bash
poetry install
poetry run alembic upgrade head
poetry run uvicorn app.main:app --reload
```

Сервис будет доступен на http://127.0.0.1:8000, Swagger UI – на
http://127.0.0.1:8000/docs


- pyproject.toml описывает допустимые диапазоны зависимостей
- poetry.lock фиксирует точные версии для воспроизводимой установки

## Запуск через docker
```bash
docker compose up --build
```

compose поднимает postgreSQL 16, дожидается его готовности, применяет миграции и
запускает api на http://localhost:8000

остановка с сохранением данных:
```bash
docker compose down
```

остановка с удалением локального postgreSQL volume:
```bash
docker compose down -v
```

## Auth-заглушка
каждый бизнес-запрос должен содержать три заголовка:
```text
X-Workspace-Id: ws_1
X-User-Id: usr_1
X-Actions: approval:read,approval:create,approval:decide,approval:cancel
```

путь запроса и X-Workspace-Id должны совпадать

| действие        | для чего нужно         |
|-----------------|------------------------|
| approval:read   | список и чтение заявок |
| approval:create | создание               |
| approval:decide | approve/reject         |
| approval:cancel | cancel                 |

дополнительные предметные правила:
- approve/reject доступен только пользователю из reviewerUserIds
- cancel доступен только создателю заявки
- чужой request_id внутри корректно аутентифицированного workspace возвращает
  404, не раскрывая существование объекта в другом workspace

## Идемпотентность

для каждого POST обязателен заголовок:
```text
Idempotency-Key: client-generated-unique-key
```

ключ уникален в пределах workspace. повтор от того же пользователя, с тем же
endpoint и телом возвращает сохранённый ответ и заголовок
Idempotent-Replayed: true, не создавая заявку, аудит или событие повторно.
использование того же ключа другим пользователем, с другим endpoint или телом
возвращает 409 Conflict

## Примеры

Создать заявку:
```bash
curl -i -X POST \
http://localhost:8000/api/v1/workspaces/ws_1/approval-requests \
-H 'Content-Type: application/json' \
-H 'X-Workspace-Id: ws_1' \
-H 'X-User-Id: usr_1' \
-H 'X-Actions: approval:create' \
-H 'Idempotency-Key: 3fe78751-create-request' \
-d '{
"sourceType": "publication",
  "sourceId": "pub_123",
  "title": "Instagram reel draft",
  "description": "Needs final approval",
  "reviewerUserIds": ["usr_1", "usr_2"]
}'
```

Получить список:
```bash
curl \
'http://localhost:8000/api/v1/workspaces/ws_1/approval-requests?status=pending&limit=50&offset=0' \
-H 'X-Workspace-Id: ws_1' \
-H 'X-User-Id: usr_1' \
-H 'X-Actions: approval:read'
```

Согласовать:
```bash
curl -X POST \
http://localhost:8000/api/v1/workspaces/ws_1/approval-requests/REQUEST_ID/approve \
-H 'Content-Type: application/json' \
-H 'X-Workspace-Id: ws_1' \
-H 'X-User-Id: usr_2' \
-H 'X-Actions: approval:decide' \
-H 'Idempotency-Key: 4613959b-approve-request' \
-d '{"comment": "Approved"}'
```

Отклонить:
```bash
curl -X POST \
http://localhost:8000/api/v1/workspaces/ws_1/approval-requests/REQUEST_ID/reject \
-H 'Content-Type: application/json' \
-H 'X-Workspace-Id: ws_1' \
-H 'X-User-Id: usr_2' \
-H 'X-Actions: approval:decide' \
-H 'Idempotency-Key: 42c4095b-reject-request' \
-d '{"reason": "Brand tone is wrong"}'
```

Отменить:
```bash
curl -X POST \
http://localhost:8000/api/v1/workspaces/ws_1/approval-requests/REQUEST_ID/cancel \
-H 'Content-Type: application/json' \
-H 'X-Workspace-Id: ws_1' \
-H 'X-User-Id: usr_1' \
-H 'X-Actions: approval:cancel' \
-H 'Idempotency-Key: 7af52eaa-cancel-request' \
-d '{"reason": "Draft was removed"}'
```

## API
```text
GET  /health
GET  /ready

POST /api/v1/workspaces/{workspace_id}/approval-requests
GET  /api/v1/workspaces/{workspace_id}/approval-requests
GET  /api/v1/workspaces/{workspace_id}/approval-requests/{request_id}

POST /api/v1/workspaces/{workspace_id}/approval-requests/{request_id}/approve
POST /api/v1/workspaces/{workspace_id}/approval-requests/{request_id}/reject
POST /api/v1/workspaces/{workspace_id}/approval-requests/{request_id}/cancel
```

список поддерживает status, limit (1–100) и offset

/health проверяет, что процесс жив. /ready дополнительно выполняет запрос к
бд. Эти два endpoint намеренно не требуют auth

## Конфигурация

настройки читаются из переменных окружения с префиксом APPROVAL_ или из .env

| переменная            | значение по умолчанию   |
|-----------------------|-------------------------|
| APPROVAL_DATABASE_URL | sqlite:///./approval.db |
| APPROVAL_ENVIRONMENT  | local                   |
| APPROVAL_SQL_ECHO     | false                   |


## Миграции

```bash
poetry run alembic upgrade head
```

откатить последнюю:
```bash
poetry run alembic downgrade -1
```

проверить соответствие metadata и схемы:
```bash
poetry run alembic check
```

## Тесты

```bash
poetry run pytest
```

тесты используют отдельную временную базу SQLite и не затрагивают локальные
данные. покрыты happy path, tenant isolation, permissions, валидация,
идемпотентность, необратимость финального решения, аудит и безопасный outbox

подробности архитектуры и компромиссы описаны в DESIGN.md