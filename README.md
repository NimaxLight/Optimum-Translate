<p align="center">
  <img src="backend/web/logo.svg" alt="Optimum Translate" width="144" />
</p>

# Optimum Translate — 0.6.0 Extensibility Update

A self-hosted web application and HTTP API for translation, translator comparison, dictionary lookup, and contextual examples.

[Русский обзор](#русский-обзор)

**Current release:** [0.6.0 — Extensibility Update](https://github.com/NimaxLight/Optimum-Translate/releases/tag/v0.6.0), published December 5, 2026. Final regression, source distribution checks, migration and rollback of the release candidate, and stable production upgrade and acceptance have been completed.

## Features

- **Local translation:** OPUS-MT, NLLB-200, and Hunyuan MT.
- **Online translation:** Google, Yandex, DuckDuckGo, Reverso, and MyMemory via Mozhi; optional official DeepL Free/Pro API integration with a user-supplied key and explicit confirmation for every quota-consuming operation.
- **Local dictionaries:** WikDict and the Mueller dictionary.
- **Extensible registry:** A unified TOML registry defines languages, engines, supported translation directions, compatible models, and dictionaries. The UI is driven by the API catalog. Compatible resources can be added without modifying Python or JavaScript; new adapter or runtime types require implementation.
- **Configuration profiles:** Standard and Extended provide different language and resource sets.
- **Resource management:** Local requests are serialized. OPUS terminates its worker after each request; NLLB and Hunyuan are loaded on demand and unloaded after 60 seconds of inactivity.
- **Optional network transport:** Explicit HTTP CONNECT proxy for DeepL with opt-in, pre-request direct fallback. Direct connection is the default. Local engines never automatically fall back to online providers.
- **Technology stack:** FastAPI, HTML/CSS/JavaScript, and Docker Compose.

### Configuration profiles

| Capability | Standard | Extended |
|---|---:|---:|
| Languages | English, Russian | English, Russian, German |
| Registered translation engines | 9 | 9 |
| Configured engines without a DeepL key | 8 | 8 |
| Dictionary sources | 2 | 3 |
| Declared engine/direction combinations | 18 | 29 |

Standard supports EN↔RU. Extended adds EN↔DE for compatible engines, a third OPUS model (EN→DE), and German WikDict resources. Not every engine supports every language pair.

## Getting started

See the [installation guide](docs/INSTALLATION.md) and [configuration guide](docs/CONFIGURATION.md).

The target environment is Linux amd64 with Docker Engine and Docker Compose v2. The application has been tested on Arch Linux and Ubuntu 24.04 / WSL2. The source distribution does not include models, dictionaries, or Docker images. Prepared resources are required; complete resource preparation from scratch has not yet been validated. A DeepL key is not required for the other features.

Once the services are running:

| Service | Address |
|---|---|
| Web interface | http://127.0.0.1:8100/ui/ |
| OpenAPI documentation | http://127.0.0.1:8100/docs |
| Health endpoint | http://127.0.0.1:8100/api/v1/health |

**Security:** Do not expose the API directly to the internet. It has no built-in authentication or TLS. Online translation sends text to external providers. For access from another computer, use a trusted SSH tunnel or a separately configured secure reverse proxy.

## Documentation

The detailed technical documentation is currently written in Russian.

- [Architecture and API](docs/ARCHITECTURE.md)
- [Installation](docs/INSTALLATION.md) and [configuration profiles](docs/CONFIGURATION.md)
- [DeepL integration](docs/DEEPL.md) and [network transport](docs/TRANSPORT.md)
- [Models and data](docs/MODELS.md) and [dependencies and checksums](docs/DEPENDENCIES.md)
- [Maintenance](docs/MAINTENANCE.md) and [recovery and migration](docs/RESTORE.md)
- [Release acceptance checklist](docs/RELEASE-CHECKLIST.md)
- [Changelog](docs/CHANGELOG.md) and [roadmap](docs/ROADMAP.md)
- [Architecture decisions and test reports](docs/EXTENSIBILITY.md)
- [Third-party components and terms](docs/THIRD_PARTY.md)

## Testing

Python 3.12 is the target backend environment. From the repository root, in a separate test environment:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt pytest httpx playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python -m unittest discover -s tests -v
cd backend
../.venv/bin/python -m pytest -q
../.venv/bin/python tests/smoke_browser.py
```

A minimal Ubuntu installation may require python3.12-venv, libatomic1, and Chromium system dependencies (Playwright install --with-deps chromium). OPTIMUM_CHROMIUM_PATH can select a separate Chromium installation; Playwright's installed Chromium is used by default. Automated tests require neither model files nor real API keys. Benchmarks are separate exploratory scripts and may contact external providers.

## Validation

| Validation stage | Results |
|---|---|
| Release candidate (`5feb8d9`) | 150/150 Python tests, 4/4 browser smoke groups, 21/21 primary real translations including DeepL Free, 7/7 dictionary requests, 16/16 manual UI checks, 4/4 heavy-model state transitions, 49/49 resource checksums |
| Production acceptance (Arch Linux amd64) | Migration, rollback, and redeployment verified; 49/49 resource checksums, 11/11 local translations, 5/5 ordinary online translations, 11/11 UI checks, 4/4 model state transitions, 7/7 rollback checks, 10/10 DeepL Free checks |
| Stable version (`9293377`) | 150/150 Python tests, 4/4 browser smoke groups, successful backend build, Health and OpenAPI version 0.6.0, 4/4 real translations, 6/6 manual UI checks |
| Stable production upgrade (`v0.6.0`) | Verified image and source transfer, 11/11 source files updated, 3/3 local configuration checksums unchanged, 8/8 non-backend containers unchanged, Health and OpenAPI 0.6.0, 8/8 API translations, 11/11 manual UI checks including a successful live DeepL Free translation |

Standard and Extended were tested in separate environments during release candidate acceptance. Stable regression used Extended. No blocking defects were found in the tested scenarios. Live DeepL quota consumption was not repeated during stable WSL2 regression, but a successful live DeepL Free translation was confirmed during stable production acceptance. The stable-to-RC rollback was prepared but not executed; the earlier RC-to-0.5.0 rollback was tested.

Complete restoration from backup archives, preparation of all resources from scratch, and independently reproducible builds have not been validated. DeepL Pro has not been tested with a real paid account. See [the full test reports and limitations](docs/EXTENSIBILITY.md).

## License

The project's own code and documentation are licensed under [MIT](LICENSE). Third-party components, models, dictionaries, and services retain their own terms; the MIT license does not grant rights to them. In particular, the original NLLB-200 is distributed under a non-commercial restriction. See [THIRD_PARTY.md](docs/THIRD_PARTY.md). Models, dictionary databases, Docker images, and API keys are not included in the public source distribution.

---

## Русский обзор

**Optimum Translate** — самостоятельно развёртываемое веб-приложение и HTTP API для локального и онлайн-перевода, сравнения переводчиков, словарного поиска и контекстных примеров.

Обновление **0.6.0 — Extensibility Update** вводит единый реестр языков, движков и ресурсов, динамический интерфейс, профили Standard и Extended с поддержкой немецкого языка, опциональный DeepL Free/Pro с подтверждением квоты и универсальное построение обратных словарных индексов.

Релиз [0.6.0](https://github.com/NimaxLight/Optimum-Translate/releases/tag/v0.6.0) опубликован 05.12.2026. Приёмка релиз-кандидата, фактический откат к 0.5.0, финальная регрессия и обновление целевой установки до стабильной версии завершены. Поставка содержит исходный код и документацию, без моделей, словарных баз, образов и ключей. Собственный код и документация распространяются под MIT; сторонние ресурсы сохраняют собственные условия.

- [Установка и подготовка ресурсов](docs/INSTALLATION.md)
- [Конфигурации](docs/CONFIGURATION.md)
- [Миграция и восстановление](docs/RESTORE.md)
- [История разработки](docs/CHANGELOG.md)
- [Результаты испытаний и ограничения](docs/EXTENSIBILITY.md)
- [Дорожная карта](docs/ROADMAP.md)
