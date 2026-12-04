# Восстановление Optimum Translate

Ниже приведён порядок восстановления из резервной копии, содержащей исходники приложения, рабочие данные, точные Docker-образы и отдельный архив тома NLLB. Исходная реализация резервирования — Infrastructure Backup 3.0. Формат архивов не является обязательной частью приложения. Не извлекать архивы поверх работающей установки; сверить права доступа и числовые UID/GID.

## 1. Проверка архивов

```bash
cd /path/to/NI-Server-Backup-YYYY-MM-DD_HH-MM-SS
# INCOMPLETE означает незавершённую копию: не использовать как проверенную.
test ! -e INCOMPLETE && sha256sum -c SHA256SUMS
```

Проверить `inventory/archive-contents.txt`, `inventory/nllb-cache-contents.txt`, `inventory/docker-image-map.txt`. После проверки восстановить обычные файлы с исходными числовыми владельцами, правами, ACL и xattrs. Восстановление системных файлов требует отдельной проверки конфликтов и секретов.

## 2. Образы и NLLB

```bash
# B = абсолютный путь к проверенной копии
sudo docker load -i "$B/docker-images.tar.gz"
```

Восстановить теги по docker-image-map.txt: каждая строка — container, original tag, image ID. Например `sudo docker tag <проверенный-image-ID> optimum/translate-backend:0.5.0`. Не перетегировать работающие образы без проверки. Не использовать --pull always.

Том NLLB создаётся отдельно: Compose считает его внешним. На чистом хосте, пока нет использующих том контейнеров:

```bash
sudo docker volume create optimum-translate-nllb-cache
VOLUME_PATH=$(sudo docker volume inspect -f '{{.Mountpoint}}' optimum-translate-nllb-cache)
# Убедиться, что это правильный пустой локальный том.
sudo ls -la "$VOLUME_PATH"
# Только если пустой и не используется:
sudo tar --acls --xattrs --numeric-owner --same-owner --same-permissions \
    -xzf "$B/nllb-cache.tar.gz" -C "$VOLUME_PATH"
```

Сохранение symlink и blobs критично для Hugging Face. Не извлекать поверх существующего тома. Сверить владельцев UID/GID с пользователем `user` точного образа.

## 3. Runtime

Выполнить до старта контейнеров. Только на остановленном окружении и при отсутствии прежнего lock:

```bash
cd ~/optimum-translate
sudo install -d -o root -g root -m 0755 runtime
sudo install -d -o 10001 -g 10001 -m 0750 runtime/opus
sudo install -d -o root -g 10001 -m 2770 runtime/heavy
if ! sudo test -e runtime/heavy/model.lock; then
    sudo install -o root -g 10001 -m 0660 /dev/null runtime/heavy/model.lock
fi
```

Сокеты создадут supervisors. Не копировать socket-файлы из старой установки и не заменять lock при работе.

## 4. Запуск и интеграция

```bash
cd ~/optimum-translate
for component in mozhi opus heavy backend; do
    sudo docker compose -f "compose.${component}.yaml" \
        -p "optimum-translate-${component}" config --quiet || break
done
# Если все проверки прошли:
for component in mozhi opus heavy backend; do
    sudo docker compose -f "compose.${component}.yaml" \
        -p "optimum-translate-${component}" up -d --pull never --no-build || break
done
```

При необходимости настройте отдельно reverse proxy или SSH-туннель к loopback backend. Не открывайте сервис без авторизации в интернет.

## 5. Приёмка восстановления

Проверить backend health/version, engines (наличие словарей), local-models (unloaded), оба направления каждого локального движка, один онлайн-перевод каждого провайдера, Reverso context, прямой/обратный словарь, переключение NLLB→Hunyuan и выгрузку после 60 секунд; проверить браузер и перезагрузку. Убедиться, что старые модели не стартовали. Сверить `docker stats` и наличие всех исходных данных. Только после этого считать восстановление подтверждённым. На момент составления документа такое испытание ещё не проводилось.

## 6. Миграция 0.5.0 → 0.6.0 и откат (план приёмки)

Не требуется новая полная копия, если уже есть проверенная пригодная копия 0.5.0 с ресурсами, исходниками, образами и NLLB. До переключения проверьте архивы, сохраните старый каталог и образы. Подготовьте 0.6.0 в отдельном каталоге: Standard совместим с прежними ресурсами; Extended требует дополнительные ресурсы. Скопируйте или подключите только доверенные данные; активный реестр и приватный .env храните отдельно от публичного Git, с ограниченными правами. Не переносите runtime-сокеты и lock. NLLB-том допускается использовать без изменения как read-only в рабочем сервисе. Проверьте конфигурации, доступность точных образов и контрольные суммы, соберите backend. При восстановлении через docker load наличие RepoDigest не гарантировано: проверьте разрешение закреплённых ссылок через docker image inspect; при отсутствии получите точный образ по digest либо подготовьте отдельно проверенную локальную конфигурацию с восстановленным образом. Не заменяйте его случайным latest.

Контейнеры имеют фиксированные имена, порты и Compose project names, поэтому не запускайте два окружения одновременно. Остановите старое окружение перед переключением, не удаляя его ресурсы или тома. Запустите новое в порядке INSTALLATION.md, проверьте health, каталог, реальные локальные и словарные запросы, жизненный цикл, UI и работу без DeepL. Для отката остановите новую установку, запустите прежние Compose-файлы из сохранённого каталога с проверенными образами 0.5.0, проверьте health/version и реальные переводы. Не используйте down -v и глобальный prune. Полное испытание миграции и отката на NI Server ещё предстоит на этапе 9.6.
