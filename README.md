# Payment Processing Service

Асинхронный сервис обработки платежей: HTTP API принимает платёж, отдельные процессы через outbox и RabbitMQ эмулируют платёжный шлюз и уведомляют клиента webhook-ом.

Стек: Python 3.13, FastAPI, PostgreSQL (SQLAlchemy async, Alembic), RabbitMQ (FastStream), uv.

Исходное задание: [docs/assignment.pdf](docs/assignment.pdf).

## Быстрый старт

Нужен Docker (проект проверялся на OrbStack) и [uv](https://docs.astral.sh/uv/) для разработки.

```bash
make up      # собирает образ и поднимает postgres, rabbitmq, migrate, api, relay, consumer и wiremock
             # то же без make: docker compose up -d --build --wait
```

API: `http://localhost:8000`, ключ по умолчанию `dev-secret`. RabbitMQ Management: `http://localhost:15672` (`guest` / `guest`). Swagger UI: `http://localhost:8000/docs`, спецификация: `http://localhost:8000/openapi.json`. Swagger UI и спецификация открыты без ключа намеренно: это документация; оба эндпоинта API требуют `X-API-Key`.

Стек (в том числе обычный `docker compose up`) поднимает и WireMock как приёмник webhook (`http://localhost:18080`, из контейнеров — `http://wiremock:8080`): `/hooks/ok` отвечает 200, `/hooks/flaky` — двумя сбоями и успехом, `/hooks/down` — всегда 500 (маппинги в `e2e/wiremock`). Полученные webhook видны в `curl -s localhost:18080/__admin/requests`.

### Создать платёж

```bash
curl -sS -i -X POST http://localhost:8000/api/v1/payments \
  -H 'X-API-Key: dev-secret' \
  -H 'Idempotency-Key: order-1001' \
  -H 'Content-Type: application/json' \
  -d '{"amount": "100.50", "currency": "RUB", "description": "Order #1001", "metadata": {"order_id": "1001"}, "webhook_url": "http://wiremock:8080/hooks/ok"}'
```

```
HTTP/1.1 202 Accepted
...
{"payment_id":"3f433fc9-8045-43bf-8d9b-fb394e06fd65","status":"pending","created_at":"2026-11-26T15:31:15.649750Z"}
```

Тот же запрос с тем же `Idempotency-Key` вернёт `202` с тем же `payment_id` и текущим статусом (в том числе при `"amount": "100.5"`). Другое тело с этим ключом:

```
HTTP/1.1 409 Conflict
...
{"detail":"idempotency key was used with a different request body"}
```

### Получить платёж

Подставьте `payment_id` из ответа:

```bash
curl -sS http://localhost:8000/api/v1/payments/<payment_id> -H 'X-API-Key: dev-secret'
```

Через несколько секунд (задержка шлюза 2–5 с) статус станет финальным:

```json
{"payment_id":"3f433fc9-8045-43bf-8d9b-fb394e06fd65","amount":"100.50","currency":"RUB","description":"Order #1001","metadata":{"order_id":"1001"},"status":"succeeded","webhook_url":"http://wiremock:8080/hooks/ok","created_at":"2026-11-26T15:31:15.649750Z","processed_at":"2026-11-26T15:31:20.192075Z"}
```

WireMock при этом получит webhook (тело запроса в `__admin/requests`):

```json
{"payment_id": "3f433fc9-8045-43bf-8d9b-fb394e06fd65", "status": "succeeded", "amount": "100.50", "currency": "RUB", "processed_at": "2026-11-26T15:31:20.192075Z"}
```

### Ошибки

| Код   | Когда                                                                                              |
| ----- | -------------------------------------------------------------------------------------------------- |
| `401` | нет или неверный `X-API-Key`: `{"detail": "Invalid API key"}`                                      |
| `404` | неизвестный платёж: `{"detail": "payment <id> not found"}`                                         |
| `409` | `Idempotency-Key` уже использован с другим телом                                                   |
| `422` | ошибка валидации: стандартное тело FastAPI (`detail` — список) |

Сумма в запросе — строка или число, строго больше нуля, не более двух знаков после точки; иначе (`"0"`, `"1.234"`, `-1`, `"abc"`) — `422` со стандартным телом валидации. JSON-число точно до ~15 значащих цифр, для точных больших сумм передавайте строку. В ответе сумма — строка. Допустимые валюты: `RUB`, `USD`, `EUR`. Статусы: `pending`, `succeeded`, `failed`.

### Недоступный webhook и DLQ

Платёж с `webhook_url`, который всегда отвечает ошибкой (`http://wiremock:8080/hooks/down`), получит финальный статус, а сообщение через ~10 секунд окажется в `payments.dlq`:

```bash
curl -sS -X POST http://localhost:8000/api/v1/payments -H 'X-API-Key: dev-secret' -H "Idempotency-Key: $(uuidgen)" -H 'Content-Type: application/json' \
  -d '{"amount": "10.00", "currency": "RUB", "description": "DLQ demo", "webhook_url": "http://wiremock:8080/hooks/down"}'
sleep 15
docker compose exec rabbitmq rabbitmqctl list_queues -q name messages
```

```
name	messages
payments.dlq	1
payments.new	0
payments.retry.1	0
payments.retry.2	0
```

`localhost` в `webhook_url` — это сам контейнер consumer; чтобы принимать webhook на хосте, используйте `http://host.docker.internal:<порт>`.

### Остановка

```bash
make down    # удаляет контейнеры (включая wiremock) и тома, то есть данные Postgres и RabbitMQ
             # то же без make: docker compose down -v
```

## Архитектура

```mermaid
flowchart TD
    E["<b>entrypoints</b><br/>api | relay | consumer<br/>сборка зависимостей, единственное место,<br/>где всё связывается"]
    subgraph L ["не импортируют друг друга"]
        direction LR
        A["<b>api</b><br/>FastAPI: generated/ из openapi.yaml<br/>+ handlers, auth, app"]
        I["<b>infrastructure</b><br/>SQLAlchemy, FastStream,<br/>httpx, Settings"]
    end
    P["<b>application</b><br/>use cases и порты:<br/>CreatePayment, GetPayment, ProcessPayment"]
    D["<b>domain</b><br/>Payment, Money, статусы<br/>(только stdlib)"]
    E --> L
    L --> P
    P --> D
```

Направление зависимостей проверяет `import-linter` (`make lint`). `domain` и `application` не знают про Settings и фреймворки.

Три процесса (общий образ, разные команды) плюс одноразовая миграция:

| Сервис     | Команда                                          | Роль                                              |
| ---------- | ------------------------------------------------ | ------------------------------------------------- |
| `api`      | `uvicorn payments.entrypoints.api:app --factory` | приём и чтение платежей                           |
| `relay`    | `python -m payments.entrypoints.relay`           | outbox → RabbitMQ                                 |
| `consumer` | `python -m payments.entrypoints.consumer`        | шлюз, итоговый статус, webhook, retry и DLQ       |
| `migrate`  | `alembic upgrade head`                           | схема БД, выполняется до запуска остальных        |

Relay вынесен в отдельный процесс, чтобы масштабироваться и отказывать независимо от API и consumer.

Защита от SSRF и подпись webhook (HMAC) намеренно вне рамок этого задания.

## Поток обработки

```mermaid
sequenceDiagram
    participant C as Клиент
    participant A as api
    participant DB as Postgres
    participant R as relay
    participant MQ as RabbitMQ
    participant W as consumer
    C->>A: POST /api/v1/payments (Idempotency-Key)
    A->>DB: payment + outbox одним SQL-запросом
    A-->>C: 202 {payment_id, status: pending}
    R->>DB: SELECT ... FOR UPDATE SKIP LOCKED
    R->>MQ: payments.new, ждёт publisher confirm
    R->>DB: published_at = now()
    MQ->>W: {"payment_id": ...}
    W->>W: шлюз 2-5 с, 90% succeeded
    W->>DB: pending → succeeded | failed
    W->>C: POST webhook_url
```

Отказ шлюза (10% `failed`) — бизнес-результат, а не ошибка: статус фиксируется и уходит в webhook. Повторяются только исключения (webhook недоступен, ошибка БД и т.п.).

### Retry и DLQ

Прямой exchange `payments`, все очереди durable. Всего `MAX_ATTEMPTS=3` попытки, между ними задержки 1 с и 2 с (`RETRY_BASE_DELAY * 2^(n-1)`), далее `payments.dlq`:

```mermaid
flowchart LR
    R[relay] --> N["payments.new"]
    N --> C["consumer<br/>исключение на попытке n<br/>(x-attempt = n+1, в DLQ n)"]
    C -- "n=1" --> R1["payments.retry.1<br/>(TTL 1 с)"]
    C -- "n=2" --> R2["payments.retry.2<br/>(TTL 2 с)"]
    C -- "n=3" --> DLQ["payments.dlq"]
    R1 -- "по истечении TTL<br/>dead-letter" --> N
    R2 -- "по истечении TTL<br/>dead-letter" --> N
    N -. "reject консьюмером<br/>(страховка: DLX очереди)" .-> DLQ
```

Ошибки, повтор которых бессмыслен (`PaymentNotFoundError` и ответы webhook 4xx, кроме 408 и 429), попадают в `payments.dlq` сразу, без повторных попыток. Некорректный `webhook_url` отклоняется с 422, а любой проскочивший (ошибка `httpx.InvalidURL`) уходит в `payments.dlq` сразу.

Сбои соединения с БД не расходуют попытки и повторяются, пока БД не вернётся, а любая другая ошибка идёт по правилу `MAX_ATTEMPTS` попыток и DLQ. Повторный вызов шлюза для того же `payment_id` получает прежний итог шлюза (эмулятор — в течение 60 с после первого вызова и в том же процессе, настоящий шлюз — по ключу идемпотентности). Сообщения из `payments.dlq` можно вернуть в работу, прочитав тело из DLQ и опубликовав его в `payments.new` (`docker compose exec rabbitmq rabbitmqadmin get messages --queue payments.dlq`, `get` удаляет сообщение из DLQ, поэтому сохраните тело, затем `docker compose exec rabbitmq rabbitmqadmin publish message --routing-key payments.new --payload '<тело>'`), счётчик попыток при этом начинается заново.

## Гарантии

- **Идемпотентность создания.** `Idempotency-Key` уникален в БД, вставка `INSERT ... ON CONFLICT DO NOTHING`. Тот же ключ и то же тело — тот же платёж, `202` с прежним `payment_id`. Тот же ключ и другое тело — `409`. Тело сравнивается по отпечатку (sha256 канонического JSON), поэтому `"100"` и `"100.00"` или другой порядок ключей в `metadata` — это повтор, а не конфликт. Ключ и отпечаток — забота приложения: они хранятся в той же строке `payments` ради атомарности, а домен о них не знает.
- **Атомарность outbox.** Платёж и строка outbox `payment.created` пишутся одним SQL-запросом (`INSERT` платежа в CTE, из него `INSERT` в outbox). Платёж без события и событие без платежа невозможны.
- **Relay.** `FOR UPDATE SKIP LOCKED` позволяет запускать несколько relay параллельно. Строка помечается `published_at` только после подтверждения брокера, так что при падении между публикацией и коммитом сообщение уйдёт повторно. Пачка публикуется разом, подтверждения ждутся вместе; `published_at` получают только подтверждённые строки, остальные уйдут в следующем цикле.
- **Хранение outbox.** Опубликованные строки relay удаляет после `OUTBOX_RETENTION` (по умолчанию 7 дней), раз в час и при старте, под advisory-локком Postgres, чтобы чистил один экземпляр.
- **Порядок публикации.** Relay не сохраняет порядок публикации: пачка уходит конкурентно, а неподтверждённые строки попадают в одну из следующих пачек.
- **At-least-once.** Публикация в очередь и webhook доставляются минимум один раз, возможны дубликаты. Получатель webhook обязан дедуплицировать по `payment_id`.
- **Идемпотентность consumer.** Шлюз вызывается только для платежа в статусе `pending`, итог пишется условным `UPDATE ... WHERE status = 'pending'`. При повторной доставке сообщения платёж с финальным статусом не списывается заново, статус не меняется, webhook отправляется ещё раз.
- **Сбой между шлюзом и коммитом.** Если процесс падает после вызова шлюза, но до коммита статуса, повторная доставка вызовет шлюз снова; то же при параллельной обработке дубликата сообщения (`CONSUMER_PREFETCH` > 1): оба видят `pending` и оба вызывают шлюз. `payment_id` — ключ идемпотентности для шлюза, он обязан дедуплицировать по нему. Эмулятор живёт в процессе consumer и дедуплицирует по `payment_id` только вызовы внутри него; после падения процесса или в другой реплике он спишет снова, настоящий шлюз хранит ключ у себя.
- **Недоступный webhook.** Статус платежа остаётся финальным; после ровно `MAX_ATTEMPTS` попыток сообщение попадает в `payments.dlq`.

Webhook — `POST webhook_url` с телом `{"payment_id", "status", "amount", "currency", "processed_at"}`; успехом считается ответ `2xx` за `WEBHOOK_TIMEOUT`.

## Конфигурация

Переменные окружения читает единственный класс `Settings`; необязательный `.env` переопределяет значения по умолчанию. Умолчания рассчитаны на локальный стенд (`make up`, `make infra`), в production их переопределяют через окружение. В Docker Compose заданы только адреса внутри сети; `LOG_LEVEL`, `API_KEY`, `RETRY_BASE_DELAY` и `ORDERING_KEY_POINTER` пробрасываются из окружения или `.env` рядом с compose-файлом.

| Переменная              | По умолчанию | Описание                                                  |
| ----------------------- | ------------ | --------------------------------------------------------- |
| `LOG_LEVEL`             | `INFO`       | уровень логов api, relay и consumer (`DEBUG`…`CRITICAL`)  |
| `DATABASE_URL`          | `postgresql+asyncpg://payments:payments@localhost:55432/payments` | строка подключения к Postgres |
| `RABBITMQ_URL`          | `amqp://guest:guest@localhost:5672/` | строка подключения к RabbitMQ |
| `API_KEY`               | `dev-secret` | значение заголовка `X-API-Key`                            |
| `OUTBOX_POLL_INTERVAL`  | `0.5`        | пауза relay при пустом outbox, с                          |
| `OUTBOX_BATCH_SIZE`     | `100`        | строк outbox за один проход relay                         |
| `OUTBOX_PUBLISH_TIMEOUT` | `5.0`       | таймаут подтверждения публикации relay, с                 |
| `OUTBOX_RETENTION`      | `P7D`        | сколько хранить опубликованные строки outbox (ISO 8601 или секунды) |
| `MAX_ATTEMPTS`          | `3`          | всего попыток обработки, затем `payments.dlq` (минимум 1) |
| `RETRY_BASE_DELAY`      | `1.0`        | задержка `payments.retry.n` = `base * 2^(n-1)`, с         |
| `CONSUMER_PREFETCH`     | `10`         | сколько сообщений consumer обрабатывает одновременно (минимум 1) |
| `GATEWAY_MIN_DELAY`     | `2.0`        | нижняя граница задержки эмулятора шлюза, с                |
| `GATEWAY_MAX_DELAY`     | `5.0`        | верхняя граница, с                                        |
| `GATEWAY_SUCCESS_RATE`  | `0.9`        | доля успешных платежей, от 0 до 1                         |
| `WEBHOOK_TIMEOUT`       | `5.0`        | таймаут запроса webhook, с                                |
| `ORDERING_KEY_POINTER`  | не задана    | JSON Pointer (RFC 6901) к ключу порядка в `metadata`, например `/account_id`; без значения фича выключена |

Задержки retry заданы в аргументах очередей (`x-message-ttl`): после смены `RETRY_BASE_DELAY` удалите очереди `payments.retry.*` (`docker compose exec rabbitmq rabbitmqctl delete_queue payments.retry.1`, затем `payments.retry.2`) и перезапустите relay и consumer, иначе RabbitMQ откажет в повторном объявлении очередей (406); делайте это, когда эти очереди пусты (проверьте `rabbitmqctl list_queues`), иначе ожидающие в них сообщения пропадут; `make down` стёр бы заодно все данные.

Порты на хосте (переопределяются переменными окружения): `API_PORT=8000`, `POSTGRES_PORT=55432`, `RABBITMQ_PORT=5672`, `RABBITMQ_MGMT_PORT=15672`, `WIREMOCK_PORT=18080`.

## Разработка

```bash
make install     # uv sync
make fmt         # ruff: исправления и форматирование
make lint        # ruff, mypy --strict, import-linter
make test        # unit-тесты, инфраструктура не нужна
make infra       # только postgres и rabbitmq с опубликованными портами
make test-int    # применяет миграции и запускает интеграционные тесты
make e2e         # весь стек с WireMock и newman
```

Перед `make test-int` остановите стек (`make down`) и поднимите только инфраструктуру (`make infra`): тесты очищают таблицы `payments`, `outbox` и `ordering_sequences` в общей локальной БД, а работающие relay и consumer доставляли бы тестовые платежи.

`make migrate` и `make test-int` берут подключение из `Settings` (по умолчанию локальный стенд `make infra`); `make test-int` перед тестами применяет миграции.

`make e2e` поднимает стек с уменьшенной задержкой шлюза (0.1–0.3 с) и WireMock в роли webhook-получателя, затем прогоняет коллекцию newman: `401`, `422`, `404`, идемпотентный повтор и `409`, webhook с одной успешной доставкой, webhook с двумя сбоями и успехом на третьей попытке, постоянно недоступный webhook (ровно `MAX_ATTEMPTS` попыток и сообщение в `payments.dlq`). Коллекцию можно импортировать в Postman и запускать против стека, который оставляет поднятым `make e2e`: переменные по умолчанию указывают на localhost. После прогона `make down` останавливает всё.

## Spec-first

Контракт — `src/payments/api/openapi.yaml`, роуты и модели в `src/payments/api/generated` генерируются, руками не правятся.

1. Измените `src/payments/api/openapi.yaml`.
2. `make gen` — перегенерирует код (fastapi-codegen, шаблоны в `codegen/`).
3. Реализуйте изменения в `src/payments/api/handlers.py`.
4. `make check-gen` заново генерирует код и падает, если появился diff в `src/payments/api/generated`: закоммитьте результат `make gen`.

## Опционально: порядок обработки по ключу

Фича не требуется заданием: по умолчанию выключена, включается `ORDERING_KEY_POINTER`, e2e её включает. Сервис не упорядочивает платежи, а передаёт процессору данные для упорядочивания: указатель задаёт скаляр в `metadata` (строка или целое) — ключ, и для платежа с ключом выдаётся `seq`; пара `{key, seq}` идёт в `payments.new`. API, `openapi.yaml` и webhook не меняются. Без настройки или без значения по указателю сообщение прежнее: `{"payment_id": "…"}`.

```
POST /api/v1/payments
{"amount": "100.00", "currency": "RUB", "description": "Заказ 17",
 "metadata": {"account_id": "acc-42"}, "webhook_url": "http://..."}

payments.new  →  {"payment_id": "…", "ordering": {"key": "acc-42", "seq": 7}}
```

**Обеспечиваем мы:**

- внутри ключа `seq` начинается с 1, растёт на 1 и совпадает с порядком коммитов создания;
- `seq` выдаётся тем же SQL-запросом, что пишет платёж и строку outbox, поэтому откат не оставляет пропуска;
- повтор запроса с тем же `Idempotency-Key` номер не тратит;
- `{key, seq}` сохраняется при всех ретраях и в DLQ.

**Обеспечивает процессор:** переупорядочивание (at-least-once: дубли и обгоны из-за ретраев и нескольких relay), ожидание пропущенного `seq`, дедупликацию по `(key, seq)` и политику на пропуск после DLQ: пропуск закрывает оператор повтором из DLQ.

Цена: создания платежей с одним ключом сериализуются на время короткой транзакции. Смена указателя безопасна: старые сообщения доходят со старыми ключами, новые нумеруются по своим ключам. Эмулятор шлюза принимает `ordering` и только логирует его.
