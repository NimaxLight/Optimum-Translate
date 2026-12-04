# Сторонние компоненты и условия использования

MIT в корне репозитория относится к собственному коду и документации Optimum Translate, а не к сторонним ресурсам. Этот перечень — навигация по источникам, не исчерпывающий лицензионный аудит всех транзитивных зависимостей. Проверяйте условия точных версий перед использованием и распространением. Модели, словари, Docker-образы и ключи не поставляются в репозитории или релизном архиве.

| Компонент | Источник и условия |
|---|---|
| OPUS EN→RU | [Helsinki-NLP](https://huggingface.co/Helsinki-NLP/opus-mt-en-ru); карточка Apache-2.0, ревизия исходной локальной конвертации неизвестна |
| OPUS RU→EN | [Helsinki-NLP](https://huggingface.co/Helsinki-NLP/opus-mt-ru-en); карточка CC BY 4.0, ревизия исходной локальной конвертации неизвестна |
| OPUS EN→DE | [Helsinki-NLP, точная ревизия](https://huggingface.co/Helsinki-NLP/opus-mt-en-de/blob/c95076622ddb2378f0bbbcd48d80cb65af803099/README.md), CC BY 4.0; локально преобразована в CTranslate2 INT8 |
| NLLB | [Meta, исходная модель](https://huggingface.co/facebook/nllb-200-distilled-600M), CC BY-NC 4.0; [конвертированный snapshot](https://huggingface.co/Adom4600/nllb-200-distilled-600M-ct2-int8/tree/45fca03263f41d49e258f2092fef27009a6705fe). Не считать коммерчески разрешённой вследствие конвертации |
| Hunyuan | [Tencent, точный файл](https://huggingface.co/tencent/HY-MT1.5-1.8B-GGUF/blob/0d49e6cb9e01f6c0896186fc3c6f261cac94f9dd/HY-MT1.5-1.8B-Q4_K_M.gguf); собственные условия Tencent HY, не MIT/Apache по умолчанию; проверить текст условий |
| WikDict | [WikDict](https://www.wikdict.com/page/download), данные Wiktionary/DBnary; CC BY-SA согласно ранее зафиксированному источнику, соблюдать атрибуцию и условия конкретной версии, в том числе для производных индексов |
| Мюллер | [Debian mueller7-dict](https://packages.debian.org/trixie/mueller7-dict), GPL-2.0-or-later по copyright пакета 2002.02.27-16; S. Starostin (1996), E.S.Cymbalyuk (1999–2000) |
| Mozhi | [Исходники](https://codeberg.org/aryak/mozhi); условия проекта и внешних поставщиков; закреплённый образ |
| llama.cpp | [Исходники](https://github.com/ggml-org/llama.cpp); условия проекта и состав образа |
| NLLB API | [Образ](https://hub.docker.com/r/pbusenius/nllb-api); проверить исходники, лицензию и зависимости точной сборки |
| Python, FastAPI, Uvicorn, Pydantic, CTranslate2, SentencePiece, PyTorch, Transformers, Sacremoses | Условия соответствующих пакетов и базовых образов; версии и сборки в DEPENDENCIES.md и Dockerfile/requirements.txt |
| DeepL | [Условия](https://www.deepl.com/en/terms-of-use), [API](https://developers.deepl.com/docs); пользовательский ключ, тариф, лимиты и региональная доступность |
| Google, Yandex, DuckDuckGo, Reverso, MyMemory | Внешние сервисы через Mozhi, действуют собственные условия и ограничения; доступность и разрешение использования не гарантируются |

Сохраняйте оригинальные лицензионные уведомления и сведения об авторстве при распространении сторонних ресурсов. Не включайте сторонние бинарные данные в релиз под MIT. Контрольные суммы, источники и ограничения проверки описаны в DEPENDENCIES.md, MODELS.md и EXTENSIBILITY.md.
