"""Private runtime protocol and immutable per-engine configuration identity."""
import hashlib
import json
import os
from pathlib import Path

from .configuration import ConfigurationError, load_registry

REVISION_HEADER = 'X-Optimum-Runtime'


def load_runtime_registry():
    default = Path(__file__).resolve().parents[1] / 'config' / 'registry.toml'
    return load_registry(os.environ.get('REGISTRY_PATH', str(default)))


def select_engine(registry, engine_id, adapter):
    engine = registry.engines.get(engine_id)
    if engine is None or engine.adapter != adapter:
        raise ConfigurationError('runtime: unknown or incompatible engine')
    return engine


def revision(registry, engine):
    # Only execution-relevant values; display names and unrelated engines do not matter.
    languages = sorted({lang for pair in engine.directions for lang in pair.split('-')})
    value = {'protocol': 1, 'schema': registry.schema_version, 'id': engine.id,
             'adapter': engine.adapter, 'enabled': engine.enabled,
             'directions': sorted(engine.directions), 'settings': dict(engine.settings),
             'models': dict(engine.models),
             'codes': {lang: dict(registry.languages[lang].codes) for lang in languages}}
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def valid_translation(req, engine):
    return (isinstance(req, dict) and set(req) == {'source', 'target', 'text', 'revision'}
            and isinstance(req['source'], str) and isinstance(req['target'], str)
            and '-' not in req['source'] and '-' not in req['target']
            and engine.supports(req['source'], req['target'])
            and isinstance(req['text'], str) and bool(req['text'].strip()) and len(req['text']) <= 1500)
