# Обслуживание

## Быстрая диагностика

```bash
cd ~/optimum-translate
sudo docker ps -a --format 'table {{.Names}}\t{{.Status}}'
curl -fsS http://127.0.0.1:8100/api/v1/health
curl -fsS http://127.0.0.1:8100/api/v1/local-models | python3 -m json.tool
curl -fsS http://127.0.0.1:8100/api/v1/engines | python3 -m json.tool
sudo docker stats --no-stream
```

При недоступности через браузер проверить loopback endpoint и отдельно reverse proxy или SSH-туннель, если они используются. Health — liveness, не сквозной тест модели. Не включать периодическую генерацию нейросетей в мониторинг.

При 503 проверить `local-models` (busy, unavailable, disabled) и журналы `sudo docker logs --tail 100 optimum-translate-nllb-managed` и Hunyuan/OPUS соответственно. Проверить права runtime, существование общего lock и тома. Hunyuan в `Up` без healthcheck — норма. Не заменять model.lock при работающих supervisors. При ошибках Mozhi проверить журнал, доступность внешнего провайдера; HTTP 200 не гарантирует качество результата, 429 — лимит. При работе с конфиденциальным текстом не включать отладочную запись запросов.

## Управление и обновление

Все команды выполнять из `~/optimum-translate` с явным `-f` и `-p`. Например, `sudo docker compose -f compose.heavy.yaml -p optimum-translate-heavy stop hunyuan` отключает Hunyuan до ручного запуска. `MODEL_MODE: disabled` в environment конкретного heavy service запрещает загрузку; `MODEL_IDLE_SECONDS` 1–3600 меняет время выгрузки. Пересоздать только изменённый сервис. OPUS отключается остановкой контейнера; режим always-loaded пока не реализован. Не запускать одновременно старые Compose-проекты моделей.

Перед изменением исходников проверить существующую пригодную резервную копию либо сделать копию `backend`, `heavy-service`, `opus-service`, рабочих compose-файлов; при обновлении словарей — также баз. Backend собирается из `backend/Dockerfile`, поэтому CSS меняется после `up -d --build --no-deps backend`. Heavy supervisors используют bind mounts backend и heavy-service; при изменении этих файлов следует остановить/пересоздать оба heavy сервиса и проверить API. Не выполнять `pull` автоматически. Старые zip-файлы — последовательные обновления, не самостоятельный полный установщик. После установки 0.5.0 на сервере исправлен CSS (фокус `.input-area:has(> #text:focus)` и `outline: none` у textarea), restart policies, Hunyuan healthcheck. Эти изменения включены в текущие исходники.

## Расположение файлов

- `common/`, `config/` — общий валидатор и активный реестр; Extended в config/examples/.
- `backend/` — API, `web/`, тесты, Dockerfile, requirements.
- `opus-service/`, `heavy-service/` — supervisors, адаптеры и worker.
- `models/`, `dictionaries/` — рабочие данные. NLLB отдельно в Docker volume.
- `runtime/` — временные сокеты и lock; не архивировать в резервную копию.
- `opus-runtime/`, `opus-converter/` — Dockerfile для воспроизведения.
- `build-dictionary-index.py`, `build-mueller.py`, `dictionary-detail.py` — подготовка словарных данных; сборщик использует тот же нормализатор, что backend; dictionary-detail.py остаётся отдельной диагностической утилитой EN↔RU.
- `benchmarks/` — ручные испытания OPUS и Mozhi; требуют соответствующих ресурсов.

## Резервирование

См. [RESTORE.md](RESTORE.md). Не удалять данные до проверки резервной копии. Не выполнять глобальный Docker prune.

## Построение обратных индексов (0.6.0)

Из корня проекта: `python3 build-dictionary-index.py --dry-run` показывает план без записи; `python3 build-dictionary-index.py` строит индексы для всех включённых WikDict с reverse_lookup=true. `--source wikdict-de` ограничивает работу конкретным источником. `--registry PATH` и `--dictionary-dir PATH` позволяют использовать отдельное окружение. Для направления A→B backend использует индекс базы B→A; такой исходный файл обязателен даже при односторонней декларации. При отсутствии файла предварительная проверка завершится ошибкой до записи. Существующие индексы заменяются атомарно по одному после SQLite quick_check, исходные базы только читаются. Пересборка всего набора не является единой транзакцией. Выполнять на остановленном окружении или отдельной рабочей копии; не запускать несколько сборщиков одновременно. По умолчанию сохраняется совместимость имён и схемы индексов 0.5.0. Новые файлы имеют режим 0644 для чтения backend; каталог должен быть доступен пользователю контейнера.

## Изменение реестра и DeepL

См. CONFIGURATION.md. Сохраните локальный registry.toml отдельно перед Git-обновлением; .env не публикуйте. После изменения языковых кодов или локальных движков согласованно перезапустите OPUS, оба heavy и backend, затем обновите UI. При изменении только .env пересоздайте backend, restart не обновляет окружение. Используйте config --quiet, не публикуйте docker inspect с environment. Не включайте автоматический pull: внешние образы закреплены. DeepL без ключа не отображается в UI; запросы с квотой требуют подтверждения. Сетевые ошибки и отсутствие ключа не должны нарушать локальные переводы. См. DEEPL.md и TRANSPORT.md.
