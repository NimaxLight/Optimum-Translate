# Архитектура

## Компоненты

```text
Браузер ── локальный доступ / reverse proxy (опционально)
                                      │ 127.0.0.1:8100
                                  FastAPI + UI
             ┌───────────┬────────────┼───────────────┐
          SQLite        Mozhi       OPUS socket      Heavy sockets
         read-only    :8099         supervisor      NLLB / Hunyuan
                        │              │                │
                  внешние API       child          child + flock
```

| Compose-файл | Имя контейнера | CPU | RAM, предел | Сеть |
|---|---|---:|---:|---|
| compose.backend.yaml | optimum-translate-backend | 1 | 256 МиБ | host, слушает 127.0.0.1:8100 |
| compose.mozhi.yaml | optimum-translate-mozhi | 0.5 | 256 МиБ | bridge, 127.0.0.1:8099 → 3000 |
| compose.opus.yaml | optimum-translate-opus | 1.5 | 1024 МиБ | none |
| compose.heavy.yaml | optimum-translate-nllb-managed | 1.5 | 2500 МиБ | none |
| compose.heavy.yaml | optimum-translate-hunyuan-managed | 1.5 | 2500 МиБ | none |

Backend и OPUS/Hunyuan используют UID/GID 10001, NLLB — пользователя `user` образа с дополнительной группой 10001. Backend и supervisors не имеют Docker Socket, работают с read-only rootfs и сброшенными capabilities. Словари и веса доступны только для чтения. Mozhi имеет внешний IP-доступ. Backend использует host networking и не является полностью сетево изолированным.

## Реестр и маршрутизация

config/registry.toml (schema_version=1) содержит языки и коды провайдеров, движки, направления, модели и словари. common/configuration.py валидирует декларации, common/registry.py представляет неизменяемый снимок, common/runtime.py формирует revision для проверки совместимости локальных запросов. Backend и supervisors загружают конфигурацию при старте. dispatcher.py выбирает адаптер; UI строится по каталогу /api/v1/engines без пробных переводов. Подробнее: [CONFIGURATION.md](CONFIGURATION.md), [EXTENSIBILITY.md](EXTENSIBILITY.md).

Встроенные адаптеры: mozhi, deepl, opus, heavy (профили nllb-api и hunyuan-llama); словари wikdict и mueller. Декларации не исполняют произвольные команды. Совместимые модели и языки можно расширять через реестр, новый runtime может требовать кода и дополнительного Compose-сервиса. DeepL обращается из backend к фиксированному HTTPS endpoint, ключ берётся из окружения, quota_confirmed требует явного согласия. transport.py поддерживает прямой HTTPS и опциональный HTTP CONNECT; fallback разрешён только при предусмотренной сетевой ошибке до отправки запроса. См. [DEEPL.md](DEEPL.md), [TRANSPORT.md](TRANSPORT.md).

## Локальные модели

OPUS: новый дочерний процесс для каждого запроса, загрузка нужной языковой модели, завершение после ответа. NLLB и Hunyuan: supervisor запускает дочерний HTTP-сервер внутри собственной сетевой namespace; Unix-сокеты связывают supervisor и backend. Модель полностью выгружается через 60 секунд после последнего завершённого запроса. Backend сериализует локальные операции (при занятости — 503, а не неограниченная очередь). При смене тяжёлого движка сначала выгружается другой. `runtime/heavy/model.lock` — общий flock на протяжении жизни тяжёлого процесса. Не заменять inode при работе. OPUS может работать при одной загруженной тяжёлой модели; одновременные запросы через backend не разрешены.

Сокеты: `/run/optimum-opus/opus.sock`, `/run/optimum-heavy/nllb-200.sock`, `/run/optimum-heavy/hunyuan-mt.sock`. На хосте соответствуют `runtime/opus` и `runtime/heavy`. NLLB работает с внешним именованным томом в offline-режиме. Hunyuan использует Q4_K_M; встроенный sleep не нужен. Унаследованный healthcheck llama.cpp отключён, так как дочерний HTTP-сервер закономерно отсутствует в состоянии покоя.

## API v1

| Метод и путь | Назначение |
|---|---|
| GET /api/v1/health | Liveness backend; не проверяет все движки |
| GET /api/v1/engines | Каталог и наличие файлов словарей; availability не проверяется |
| POST /api/v1/dictionary | word (1–128), source, target, необязательные sources, reverse |
| POST /api/v1/translate | text (1–1500), source, target, engine, необязательный quota_confirmed (для DeepL обязателен true) |
| GET /api/v1/local-models | Состояния тяжёлых моделей; не загружает их; busy при локальной операции |
| POST /api/v1/local-models/{engine}/unload | Выгрузка зарегистрированного managed-движка |

Языки должны различаться и быть зарегистрированы; направления движков и словарей определяет реестр. Standard: en/ru, Extended: дополнительно de (не все пары). reverse: off, fallback (по умолчанию), always. Мюллер только EN→RU. DeepL без ключа configured=false, каталог пассивен и не раскрывает settings или ключ. Ответ перевода содержит engine, source, target, mode, elapsed_ms, translation, examples; движки могут добавлять details (включая lifecycle, транспорт и billed_characters). Ошибки содержат `detail.code` и `detail.message`; ошибки валидации FastAPI имеют собственный формат.

```bash
curl -fsS http://127.0.0.1:8100/api/v1/translate \
  -H 'Content-Type: application/json' \
  -d '{"text":"Hello world","source":"en","target":"ru","engine":"opus-mt"}'
```

## Ограничения и безопасность

Нет встроенной авторизации и TLS; backend слушает только loopback. Для удалённого доступа требуется отдельно настроенный защищённый транспорт. Не публиковать в интернет. IP-фильтр не заменяет авторизацию. Нет автоматического онлайн-fallback, истории переводов и постоянно сохраняемых пользовательских режимов. Текст онлайн отправляется через Mozhi внешнему провайдеру (GET между backend и Mozhi) либо через официальный HTTPS POST DeepL. Локальные запросы не переключаются на онлайн автоматически. Внешние неофициальные интеграции могут ломаться. Офлайн-контейнеры не имеют внешней IP-сети. Ответы моделей и словарные данные могут содержать ошибки. Стратегия локального перевода whole_text; автоматическая сегментация пока отсутствует. Ограничения по токенам могут отличаться от лимита символов. Схемы ответов API пока не полностью формализованы. Health backend не свидетельствует о доступности всех словарей/провайдеров.
