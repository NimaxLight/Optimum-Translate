# Конфигурации Optimum Translate 0.6.0

Один активный реестр: config/registry.toml. Пример config/examples/registry.extended.toml — полноценная альтернативная конфигурация, не автоматический overlay. Backend и supervisors загружают реестр при старте. Оба профиля содержат DeepL Free, но ключ и сетевые параметры отсутствуют в исходниках.

| Характеристика | Standard | Extended |
|---|---:|---:|
| Языки | 2 | 3 |
| Декларации движков | 9 | 9 |
| Без ключа DeepL (при доступных ресурсах) | 8 | 8 |
| Уникальные направления перевода | 2 | 4 |
| Объявленные комбинации движок/направление | 18 | 29 |
| Комбинации без DeepL | 16 | 25 |
| OPUS модели | 2 | 3 |
| Словарные источники | 2 | 3 |
| Обратные индексы | 2 | 4 |

Standard совместим с прежними ресурсами EN↔RU. Extended добавляет EN↔DE для Google, Yandex, NLLB, Hunyuan и DeepL; OPUS только EN→DE. RU↔DE не объявлено. WikDict EN↔DE использует отдельный каталог dictionaries/wikdict-de и обратный поиск в обе стороны. Требуются дополнительные веса models/opus-mt/en-de-int8 и четыре SQLite-файла (две исходные базы и два индекса). Подготовка и контрольные суммы в EXTENSIBILITY.md и DEPENDENCIES.md.

Перед сменой профиля сохраните локальный registry.toml вне рабочего дерева; не перезаписывайте .env. Подготовьте ресурсы и проверьте контрольные суммы, затем скопируйте выбранный профиль в config/registry.toml. Для Extended: `cp config/examples/registry.extended.toml config/registry.toml`. Проверка без запуска:

```bash
python3 - <<'PY'
from common.configuration import load_registry
r = load_registry("config/registry.toml")
print(len(r.languages), len(r.engines), len(r.dictionaries))
PY
python3 build-dictionary-index.py --dry-run
```

Перезапустите OPUS, оба heavy-сервиса и backend согласованно после изменений реестра (проверка revision учитывает языковые коды). После изменения только .env пересоздайте backend, не просто restart. Обновите страницу. Подключение DeepL описано в DEEPL.md. Не добавляйте ключи и локальные адреса в реестр или Git. Для локальных настроек используйте .env с правами 0600. Не публикуйте полный docker compose config или docker inspect контейнера с секретами.

Для обновления Git при наличии локальных правок registry.toml сначала сохраните отдельную копию, затем осознанно согласуйте её с новой версией; не выполняйте принудительное обновление поверх пользовательской конфигурации. Базовые ресурсы не нужно перестраивать при смене профиля, если их контрольные суммы совпадают.
