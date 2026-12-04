"""Integration of the registry with the existing API; no real providers or models."""
import shutil
import tomllib
from pathlib import Path

from common.configuration import parse_registry
from test_api import api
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
    assert len(data['translators']) == 8
    assert all(e['configured'] and e['directions'] == e['declared_directions'] for e in data['translators'])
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


def test_local_runtime_boundary(api, monkeypatch):
    def change(raw):
        raw['languages']['de'] = {'name': 'German', 'native_name': 'Deutsch', 'codes': {'nllb': 'deu_Latn'}}
        raw['engines']['opus-mt']['directions'].append('en-de')
        raw['engines']['opus-mt']['models']['en-de'] = 'en-de-int8'
        raw['engines']['nllb-200']['directions'].append('en-de')
        raw['engines']['hunyuan-mt']['settings']['model'] = 'another.gguf'
    configure(monkeypatch, change)
    def forbidden(*args):
        raise AssertionError('incompatible runtime called')
    for module in (main.mozhi, main.opus, main.heavy):
        monkeypatch.setattr(module, 'translate', forbidden)
    for engine, target in (('opus-mt', 'de'), ('nllb-200', 'de'), ('hunyuan-mt', 'ru')):
        r = post(api, engine, target=target)
        assert r.status_code == 503 and r.json()['detail']['code'] == 'engine_unavailable'
    entries = {e['id']: e for e in api.get('/api/v1/engines').json()['translators']}
    assert entries['opus-mt']['directions'] == ['en-ru', 'ru-en']
    assert entries['opus-mt']['declared_directions'][-1] == 'en-de'
    assert not entries['hunyuan-mt']['configured']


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
