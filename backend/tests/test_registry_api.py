"""Integration of the registry with the existing API; no real providers or models."""
import shutil
import tomllib
from pathlib import Path

from common.configuration import parse_registry
from test_api import api, opus_service, managed_models, local_upstream
import main

CONFIG = Path(__file__).resolve().parents[2] / 'config' / 'registry.toml'


def configure(monkeypatch, change):
    with CONFIG.open('rb') as stream:
        raw = tomllib.load(stream)
    change(raw)
    monkeypatch.setattr(main, 'REGISTRY', parse_registry(raw))


def post(api, engine, source='en', target='ru'):
    return api.post('/api/v1/translate', json={'engine': engine, 'source': source, 'target': target, 'text': 'Hello'})


def test_catalog_is_passive(api, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('catalog must not call engines')
    for module, name in ((main.mozhi, 'translate'), (main.heavy, 'status'), (main.opus, 'translate')):
        monkeypatch.setattr(module, name, forbidden)
    data = api.get('/api/v1/engines').json()
    assert [l['id'] for l in data['languages']] == ['en', 'ru']
    assert len(data['translators']) == 9
    assert sum(e['configured'] for e in data['translators']) == 8
    assert all(e['directions'] == e['declared_directions'] for e in data['translators'])
    deepl = next(e for e in data['translators'] if e['id'] == 'deepl')
    assert deepl['enabled'] and not deepl['configured']
    assert deepl['requires_confirmation'] and not deepl['comparison_default']
    assert all('settings' not in e and 'models' not in e for e in data['translators'])
    assert all('codes' not in l for l in data['languages'])
    assert all('settings' not in d for d in data['dictionaries'])


def test_online_extension_and_provider_mapping(api, monkeypatch):
    def change(raw):
        raw['languages']['de'] = {'name': 'German', 'native_name': 'Deutsch', 'codes': {'mozhi': 'de', 'mozhi_google_target': 'de-DE'}}
        raw['engines']['google-alt'] = {'name': 'Google alternative', 'adapter': 'mozhi', 'directions': ['en-de'], 'settings': {'provider': 'google'}}
    configure(monkeypatch, change)
    calls = []
    def fake(*args):
        calls.append(args)
        return {'translation': 'Hallo', 'examples': [{'source': 'Hello', 'target': 'Hallo'}]}
    monkeypatch.setattr(main.mozhi, 'translate', fake)
    r = post(api, 'google-alt', target='de')
    assert r.status_code == 200 and r.json()['engine'] == 'google-alt' and r.json()['target'] == 'de'
    assert r.json()['examples'] == []
    assert calls == [(main.MOZHI, 'google', 'en', 'de-DE', 'Hello')]
    r = post(api, 'google-alt', source='de', target='en')
    assert r.status_code == 422 and r.json()['detail']['code'] == 'unsupported_direction'
    assert len(calls) == 1


def test_disabled_engine(api, monkeypatch):
    configure(monkeypatch, lambda raw: raw['engines']['google'].update(enabled=False))
    monkeypatch.setattr(main.mozhi, 'translate', lambda *args: (_ for _ in ()).throw(AssertionError('disabled engine called')))
    r = post(api, 'google')
    assert r.status_code == 503 and r.json()['detail']['code'] == 'engine_disabled'
    entry = next(e for e in api.get('/api/v1/engines').json()['translators'] if e['id'] == 'google')
    assert not entry['enabled'] and not entry['configured']


def test_dictionary_extension_and_disable(api, monkeypatch):
    (main.ROOT / 'extra').mkdir()
    shutil.copyfile(main.ROOT / 'en-ru.sqlite3', main.ROOT / 'extra/en-ru.sqlite3')
    def change(raw):
        raw['dictionaries']['mueller']['enabled'] = False
        raw['dictionaries']['extra'] = {'name': 'Additional WikDict', 'adapter': 'wikdict', 'directions': ['en-ru'], 'settings': {'directory': 'extra'}}
    configure(monkeypatch, change)
    payload = {'word': 'mare', 'source': 'en', 'target': 'ru', 'reverse': 'always'}
    results = api.post('/api/v1/dictionary', json=payload).json()['results']
    assert [d['source'] for d in results] == ['wikdict', 'extra']
    assert results[1]['direct'][0]['translations'] == ['кобы́ла'] and results[1]['reverse_status'] == 'not_requested'
    r = api.post('/api/v1/dictionary', json={**payload, 'sources': ['mueller']}).json()['results'][0]
    assert r['status'] == 'unavailable' and r['error'] == 'dictionary_disabled'
    r = api.post('/api/v1/dictionary', json={**payload, 'sources': ['extra'], 'source': 'ru', 'target': 'en'}).json()['results'][0]
    assert r['status'] == 'unsupported'


def test_dictionary_symlink_escape(api, tmp_path):
    import tempfile
    with tempfile.TemporaryDirectory() as outside:
        external = Path(outside) / 'outside.sqlite3'
        shutil.copyfile(main.ROOT / 'mueller.sqlite3', external)
        (main.ROOT / 'mueller.sqlite3').unlink()
        (main.ROOT / 'mueller.sqlite3').symlink_to(external)
        payload = {'word': 'mare', 'source': 'en', 'target': 'ru', 'sources': ['mueller']}
        r = api.post('/api/v1/dictionary', json=payload).json()['results'][0]
        assert r['status'] == 'unavailable'
        entry = next(d for d in api.get('/api/v1/engines').json()['dictionaries'] if d['id'] == 'mueller')
        assert entry['files_present'] == {'en-ru': False}


def add_german(raw):
    raw['languages']['de'] = {'name': 'German', 'native_name': 'Deutsch',
                              'codes': {'nllb': 'deu_Latn', 'hunyuan': 'German'}}


def test_opus_runtime_extension(api, monkeypatch, request):
    def change(raw):
        add_german(raw)
        engine = raw['engines']['opus-mt']
        engine['directions'].append('en-de')
        engine['models']['en-de'] = 'custom-german'
        engine['settings']['socket'] = 'custom.sock'
    configure(monkeypatch, change)
    request.getfixturevalue('opus_service')
    r = post(api, 'opus-mt', target='de')
    assert r.status_code == 200 and r.json()['details']['model'] == 'custom-german'
    assert post(api, 'opus-mt', source='de', target='en').status_code == 422
    e = next(e for e in api.get('/api/v1/engines').json()['translators'] if e['id'] == 'opus-mt')
    assert 'en-de' in e['directions'] and e['configured']


def test_opus_runtime_mismatch(api, opus_service, monkeypatch):
    configure(monkeypatch, lambda raw: raw['engines']['opus-mt']['models'].update({'en-ru': 'changed'}))
    r = post(api, 'opus-mt')
    assert r.status_code == 503 and r.json()['detail']['code'] == 'runtime_config_mismatch'


def custom_heavy(raw):
    add_german(raw)
    nllb = raw['engines'].pop('nllb-200')
    nllb['directions'].append('en-de')
    nllb['settings']['socket'] = 'custom-heavy.sock'
    raw['engines']['nllb-custom'] = nllb
    raw['engines']['hunyuan-mt']['directions'].append('en-de')


def test_heavy_runtime_extension(api, monkeypatch, request):
    configure(monkeypatch, custom_heavy)
    models = request.getfixturevalue('managed_models')
    r = post(api, 'nllb-custom', target='de')
    assert r.status_code == 200 and models['nllb-custom'].child is not None
    r = post(api, 'hunyuan-mt', target='de')
    assert r.status_code == 200 and models['nllb-custom'].child is None
    assert models['hunyuan-mt'].child is not None
    r = api.post('/api/v1/local-models/hunyuan-mt/unload')
    assert r.status_code == 200 and models['hunyuan-mt'].child is None


def test_heavy_profile_language_mapping(api, local_upstream, monkeypatch):
    configure(monkeypatch, custom_heavy)
    assert post(api, 'nllb-custom', target='de').status_code == 200
    assert local_upstream[-1][1]['target'] == 'deu_Latn'
    assert post(api, 'hunyuan-mt', target='de').status_code == 200
    assert 'into German,' in local_upstream[-1][1]['messages'][0]['content']


def test_heavy_runtime_mismatch(api, managed_models, monkeypatch):
    configure(monkeypatch, lambda raw: raw['engines']['nllb-200']['settings'].update(repository='example/changed'))
    r = post(api, 'nllb-200')
    assert r.status_code == 503 and r.json()['detail']['code'] == 'runtime_config_mismatch'
    assert all(m.child is None for m in managed_models.values())
    status = {m['engine']: m['state'] for m in api.get('/api/v1/local-models').json()['models']}
    assert status['nllb-200'] == 'unavailable'
    # A mismatched peer cannot be silently ignored during switching.
    r = post(api, 'hunyuan-mt')
    assert r.status_code == 503 and r.json()['detail']['code'] == 'runtime_config_mismatch'
    assert all(m.child is None for m in managed_models.values())
