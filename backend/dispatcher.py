"""Registry-driven backend dispatch; legacy local-runtime bridge until stage 3."""
import sqlite3
from pathlib import Path

from common.configuration import ConfigurationError, resource_path
import dictionaries
import heavy
import mozhi
import opus

# Temporary compatibility boundary: the 0.5.0 supervisors cannot yet read TOML.
LEGACY_PAIRS = ('en-ru', 'ru-en')
LEGACY_HEAVY = {
    'nllb-200': {'profile': 'nllb-api', 'socket': 'nllb-200.sock',
                 'repository': 'Adom4600/nllb-200-distilled-600M-ct2-int8'},
    'hunyuan-mt': {'profile': 'hunyuan-llama', 'socket': 'hunyuan-mt.sock',
                   'model': 'HY-MT1.5-1.8B-Q4_K_M.gguf'},
}


def runtime_directions(registry, engine):
    if engine.adapter == 'mozhi':
        return engine.directions
    if engine.adapter == 'opus':
        if engine.id != 'opus-mt' or engine.settings['socket'] != 'opus.sock':
            return ()
        return tuple(p for p in engine.directions
                     if p in LEGACY_PAIRS and engine.models[p] == p + '-int8')
    if engine.settings != LEGACY_HEAVY.get(engine.id):
        return ()
    code, expected = (('nllb', {'en': 'eng_Latn', 'ru': 'rus_Cyrl'})
                      if engine.id == 'nllb-200' else ('hunyuan', {'en': 'English', 'ru': 'Russian'}))
    return tuple(p for p in engine.directions if p in LEGACY_PAIRS and
                 all(registry.languages[l].codes.get(code) == expected[l] for l in p.split('-')))


def present(root, relative):
    try:
        return resource_path(root, relative).is_file()
    except (ConfigurationError, OSError, RuntimeError):
        return False


def catalog(registry, root):
    translators = []
    for e in registry.engines.values():
        pairs = runtime_directions(registry, e)
        translators.append({'id': e.id, 'name': e.name, 'mode': e.mode,
                            'directions': list(pairs), 'declared_directions': list(e.directions),
                            'enabled': e.enabled, 'configured': e.enabled and bool(pairs),
                            'availability': 'not_checked', 'context_examples': e.context_examples,
                            'comparison_default': e.comparison_default, 'managed': e.managed})
    sources = []
    for d in registry.dictionaries.values():
        item = {'id': d.id, 'name': d.name, 'mode': 'offline', 'directions': list(d.directions),
                'enabled': d.enabled, 'configured': d.enabled, 'reverse_lookup': d.reverse_lookup}
        if d.adapter == 'wikdict':
            prefix = Path(d.settings['directory'])
            item['files_present'] = {p: present(root, str(prefix / f'{p}.sqlite3')) for p in d.directions}
            if d.reverse_lookup:
                item['reverse_indexes_present'] = {p: present(root, str(prefix / f'{p}.reverse.sqlite3')) for p in d.directions}
        else:
            item['files_present'] = {p: present(root, d.settings['file']) for p in d.directions}
        sources.append(item)
    return {'languages': [{'id': l.id, 'name': l.name, 'native_name': l.native_name}
                          for l in registry.languages.values()], 'translators': translators, 'dictionaries': sources}


def translate(registry, engine, source, target, text, mozhi_url, opus_socket, lock):
    if not engine.enabled:
        raise opus.EngineError(503, 'engine_disabled', 'Translation engine is disabled.')
    pair = f'{source}-{target}'
    if not engine.supports(source, target):
        raise opus.EngineError(422, 'unsupported_direction', 'Engine does not support this direction.')
    if pair not in runtime_directions(registry, engine):
        raise opus.EngineError(503, 'engine_unavailable', 'Direction requires the updated local runtime.')
    if engine.adapter == 'mozhi':
        provider = engine.settings['provider']
        result = mozhi.translate(mozhi_url, provider, registry.languages[source].mozhi_code(provider, 'source'),
                                 registry.languages[target].mozhi_code(provider, 'target'), text)
        if not engine.context_examples:
            result = {**result, 'examples': []}
        return result
    if not lock.acquire(blocking=False):
        raise opus.EngineError(503, 'engine_busy', 'Another local translation is in progress.')
    try:
        if engine.adapter == 'opus':
            return opus.translate(opus_socket, source, target, text)
        return heavy.translate(engine.id, source, target, text)
    finally:
        lock.release()


def lookup(root, source, word, src, tgt, reverse):
    if not source.enabled:
        return {'source': source.id, 'status': 'unavailable', 'error': 'dictionary_disabled'}
    if not source.supports(src, tgt):
        return {'source': source.id, 'status': 'unsupported'}
    try:
        if source.adapter == 'wikdict':
            # Keep validation anchored to the configured resource root, including individual DB symlinks.
            result = dictionaries.wikdict(root, word, src, tgt, reverse if source.reverse_lookup else 'off',
                                          directory=source.settings['directory'])
        else:
            result = dictionaries.mueller(root, word, filename=source.settings['file'])
        return {**result, 'source': source.id}
    except (sqlite3.Error, OSError, ConfigurationError, RuntimeError):
        return {'source': source.id, 'status': 'unavailable', 'error': 'dictionary_unavailable'}


def managed_engines(registry):
    return tuple(e for e in registry.engines.values() if e.managed and runtime_directions(registry, e))
