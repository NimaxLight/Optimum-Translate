# Подготовка окружения 0.6.0

Это инструкция запуска с подготовленными ресурсами, а не полный установщик с нуля. Независимое развёртывание в Ubuntu 24.04 / WSL2 проверено 03–04.12.2026; самостоятельная подготовка NLLB описана ниже. Целевое окружение — Linux, Docker Engine и Docker Compose v2, обычное соответствие UID/GID хоста и контейнеров. Порты 8100 и 8099 на loopback должны быть свободны. Исходники можно разместить в произвольном каталоге; ниже команды выполняются из корня проекта.

## Профиль и необходимые данные

По умолчанию используется Standard. Для Extended подготовьте дополнительные OPUS EN→DE и WikDict EN↔DE по [CONFIGURATION.md](CONFIGURATION.md) и [EXTENSIBILITY.md](EXTENSIBILITY.md), затем скопируйте пример в config/registry.toml. Python 3.11+ нужен для TOML-утилит (целевой Python 3.12). DeepL уже объявлен в обоих реестрах; без ключа не активируется. При необходимости создайте приватный .env по .env.example ([DEEPL.md](DEEPL.md)).

Создайте `models/` и `dictionaries/`. Источники указаны в [MODELS.md](MODELS.md).

- `models/HY-MT1.5-1.8B-Q4_K_M.gguf` — [точный файл Tencent](https://huggingface.co/tencent/HY-MT1.5-1.8B-GGUF/blob/0d49e6cb9e01f6c0896186fc3c6f261cac94f9dd/HY-MT1.5-1.8B-Q4_K_M.gguf); SHA-256 совпадает с RESOURCE-SHA256SUMS.
- `models/opus-mt/en-ru-int8/` и `models/opus-mt/ru-en-int8/` — CTranslate2 INT8, включая `model.bin`, конфигурацию, словарь модели, `source.spm`, `target.spm`, `generation_config.json`. Сохранён Dockerfile конвертера, но точная команда и ревизии исходных весов ещё требуют фиксации.
- `dictionaries/en-ru.sqlite3`, `dictionaries/ru-en.sqlite3`, соответствующие `.reverse.sqlite3` и `mueller.sqlite3`. После получения оригинальных баз WikDict проверьте план через `python3 build-dictionary-index.py --dry-run`, затем при необходимости запустите `python3 build-dictionary-index.py` из корня. Для Мюллера извлеките Debian-пакет `mueller7-dict` в `dictionaries/mueller/` и выполните `python3 build-mueller.py`.
- Внешний Docker-том `optimum-translate-nllb-cache` с полным HF-кэшем NLLB. Создайте и заполните том по разделу [Самостоятельная подготовка NLLB](#самостоятельная-подготовка-nllb) либо из доверенной копии (см. [RESTORE.md](RESTORE.md)); пустого тома недостаточно, модель запускается в offline-режиме.

Доступ на чтение к данным должен быть у пользователей соответствующих контейнеров. Не включайте секреты и полученные данные в Git.

## Образы

Восстановите точные версии из проверенной резервной копии либо отдельно получите совместимые образы. Mozhi, NLLB и llama.cpp закреплены по проверенным digest (для 0.6.0). Проверенные digest приведены в [DEPENDENCIES.md](DEPENDENCIES.md). Полная фиксация зависимостей остаётся открытой задачей. Для локальной сборки:

```bash
sudo docker build -t optimum/opus-runtime:1.0 ./opus-runtime
sudo docker compose -f compose.backend.yaml -p optimum-translate-backend build
```

Сборка требует доступа к реестру и зависимостям. Конвертер не нужен при обычном запуске. Для получения внешних образов (если они не восстановлены из копии):

```bash
sudo docker compose -f compose.mozhi.yaml -p optimum-translate-mozhi pull
sudo docker compose -f compose.heavy.yaml -p optimum-translate-heavy pull
```

Сверьте полученные digest с документацией. При недоступности закреплённого образа не подменяйте его изменяемым тегом без повторных испытаний.

## Runtime и запуск

Перед стартом проверьте реестр и ресурсы: `python3 build-dictionary-index.py --dry-run`. При наличии эталонной копии используйте манифесты в DEPENDENCIES.md. Не перестраивайте индексы без необходимости. При миграции с 0.5.0 см. [RESTORE.md](RESTORE.md).

На остановленном новом окружении:

```bash
sudo install -d -o root -g root -m 0755 runtime
sudo install -d -o 10001 -g 10001 -m 0750 runtime/opus
sudo install -d -o root -g 10001 -m 2770 runtime/heavy
if ! sudo test -e runtime/heavy/model.lock; then
    sudo install -o root -g 10001 -m 0660 /dev/null runtime/heavy/model.lock
fi
```

Не заменяйте lock при запущенных supervisors. Когда все данные и образы готовы:

```bash
for component in mozhi opus heavy backend; do
    sudo docker compose -f "compose.${component}.yaml" \
        -p "optimum-translate-${component}" config --quiet || exit 1
done
for component in mozhi opus heavy backend; do
    sudo docker compose -f "compose.${component}.yaml" \
        -p "optimum-translate-${component}" up -d --pull never --no-build || exit 1
done
curl -fsS http://127.0.0.1:8100/api/v1/health
```

Команды `exit 1` предназначены для отдельного shell/скрипта; при интерактивном запуске можно заменить их на `break` и не продолжать после ошибки. Откройте `http://127.0.0.1:8100/` локально либо через SSH-туннель. Проверьте `/api/v1/local-models`, словари и каждый движок. Health не подтверждает наличие всех данных или работоспособность внешних сервисов.

## Что ещё нужно для установки с нуля

Исходные ревизии OPUS EN↔RU, команды подготовки этих моделей, проверка доступности остальных эталонных registry digest, фиксация базовых образов и транзитивных зависимостей, проверка лицензий и испытание на чистом Linux-хосте. Эти сведения нельзя достоверно восстановить только из текущего архива исходников.

Эталонные ID образов и SHA-256 полученных данных зафиксированы в [DEPENDENCIES.md](DEPENDENCIES.md) и `RESOURCE-SHA256SUMS`. Ревизия рабочего NLLB подтверждена, восемь контрольных сумм — в `NLLB-SHA256SUMS`. Загрузка NLLB из Hugging Face и чтение кэша в offline-режиме проверены. Исходные ревизии OPUS EN↔RU и полная установка всех ресурсов с нуля ещё требуют проверки. Для EN→DE процедура конвертации описана в EXTENSIBILITY.md; SHA-256 Hunyuan совпадает с опубликованным SHA-256 точной ревизии Tencent.

## Самостоятельная подготовка NLLB

Процедура проверена 03–04.12.2026 на новом томе в Ubuntu 24.04 / WSL2. Выполнять из корня проекта до запуска NLLB, не изменяя кэш работающих контейнеров. Используется образ NLLB, указанный в Compose; проверенный digest — в DEPENDENCIES.md. Команды загрузки требуют сети, рабочий сервис — нет.

```bash
sudo docker compose -f compose.heavy.yaml \
  -p optimum-translate-heavy pull nllb

sudo docker image inspect pbusenius/nllb-api@sha256:f70a2deca5b1bfa02b6e63af006fa13d26079ec0cca87a68efa0296502441e36 \
  --format '{{.Id}} {{json .RepoDigests}}'

sudo docker volume create optimum-translate-nllb-cache

sudo docker run --rm \
  --pull never \
  --network none \
  --user 0:0 \
  -v optimum-translate-nllb-cache:/home/user/.cache/huggingface \
  --entrypoint /bin/sh \
  pbusenius/nllb-api@sha256:f70a2deca5b1bfa02b6e63af006fa13d26079ec0cca87a68efa0296502441e36 \
  -c 'chown "$(id -u user):$(id -g user)" /home/user/.cache/huggingface'
```

Сверьте digest образа перед его использованием. Загрузите фиксированную ревизию и создайте `refs/main`, чтобы поиск модели по имени репозитория в offline-режиме обращался к нужному snapshot:

```bash
sudo docker run --rm -i \
  --pull never \
  --user user \
  -e HF_HOME=/home/user/.cache/huggingface \
  -e HF_HUB_OFFLINE=0 \
  -e TRANSFORMERS_OFFLINE=0 \
  -e HF_HUB_DISABLE_TELEMETRY=1 \
  -e HF_HUB_DISABLE_IMPLICIT_TOKEN=1 \
  -v optimum-translate-nllb-cache:/home/user/.cache/huggingface \
  --entrypoint /home/user/.venv/bin/python \
  pbusenius/nllb-api@sha256:f70a2deca5b1bfa02b6e63af006fa13d26079ec0cca87a68efa0296502441e36 - <<'PY'
from pathlib import Path
from huggingface_hub import snapshot_download

repo = "Adom4600/nllb-200-distilled-600M-ct2-int8"
revision = "45fca03263f41d49e258f2092fef27009a6705fe"

path = Path(snapshot_download(
    repo_id=repo,
    revision=revision,
    cache_dir="/home/user/.cache/huggingface/hub"
))

refs = path.parent.parent / "refs"
refs.mkdir(parents=True, exist_ok=True)
(refs / "main").write_text(revision)

print("Model downloaded:", path)
print("Revision:", revision)
PY
```

Проверка контрольных сумм без сети, от имени пользователя рабочего сервиса и с томом только для чтения:

```bash
sudo docker run --rm \
  --pull never \
  --network none \
  --user user \
  -v optimum-translate-nllb-cache:/home/user/.cache/huggingface:ro \
  -v "$PWD/docs/NLLB-SHA256SUMS:/checksums:ro" \
  --entrypoint /bin/sh \
  pbusenius/nllb-api@sha256:f70a2deca5b1bfa02b6e63af006fa13d26079ec0cca87a68efa0296502441e36 \
  -c 'cd /home/user/.cache/huggingface && sha256sum -c /checksums'
```

Все восемь файлов должны пройти проверку SHA-256. При ошибке не продолжайте запуск до выяснения причины. После проверки вернитесь к разделу «Runtime и запуск».
