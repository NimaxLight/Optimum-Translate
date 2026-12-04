"""Registry-driven backend dispatch."""
import sqlite3
from pathlib import Path

from common.configuration import ConfigurationError, resource_path
from common.runtime import revision
import credentials
import transport
import deepl
import dictionaries
import heavy
import mozhi
import opus

def present(root, relative):
    try:
        return resource_path(root, relative).is_file()
    except (ConfigurationError, OSError, RuntimeError):
        return False


def catalog(registry, root):
    translators = []
    for e in registry.engines.values():
        pairs = e.directions
        configured = e.enabled and bool(pairs) and (e.adapter != 'deepl' or (
            credentials.api_key(e.settings['credential']) is not None and
            transport.configured(e.settings.get('transport'))))
        translators.append({'id': e.id, 'name': e.name, 'mode': e.mode,
                            'directions': list(pairs), 'declared_directions': list(e.directions),
                            'enabled': e.enabled, 'configured': configured,
                            'requires_confirmation': e.requires_confirmation,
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


def translate(registry, engine, source, target, text, mozhi_url, opus_root, lock, *, quota_confirmed=False):
    if not engine.enabled:
        raise opus.EngineError(503, 'engine_disabled', 'Translation engine is disabled.')
    if not engine.supports(source, target):
        raise opus.EngineError(422, 'unsupported_direction', 'Engine does not support this direction.')
    if engine.adapter == 'deepl':
        key = credentials.api_key(engine.settings['credential'])
        if key is None:
            raise mozhi.EngineError(503, 'engine_not_configured', 'DeepL API key is missing or invalid.')
        if quota_confirmed is not True:
            raise mozhi.EngineError(422, 'quota_confirmation_required', 'Explicit quota confirmation is required.')
        return deepl.translate(engine.settings['plan'], key, registry.languages[source].codes['deepl_source'],
                               registry.languages[target].codes['deepl_target'], text, transport_name=engine.settings.get('transport'))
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
            return opus.translate(Path(opus_root) / engine.settings['socket'], source, target, text, revision(registry, engine))
        return heavy.translate(registry, engine, source, target, text)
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
    return tuple(e for e in registry.engines.values() if e.managed)
