"""Offline tests for official DeepL integration and explicit quota consent."""
import io
import json
from urllib.error import HTTPError, URLError

import pytest

from common.configuration import ConfigurationError
from test_api import api
from test_registry_api import configure
import main
import credentials
import deepl


def add_deepl(raw, plan='free'):
    raw['languages']['en']['codes'].update(deepl_source='EN', deepl_target='EN-US')
    raw['languages']['ru']['codes'].update(deepl_source='RU', deepl_target='RU')
    raw['engines']['deepl'] = {
        'name': 'DeepL', 'adapter': 'deepl', 'directions': ['en-ru', 'ru-en'],
        'settings': {'plan': plan, 'credential': 'deepl'}
    }


def request(api, **extra):
    return api.post('/api/v1/translate', json={
        'engine': 'deepl', 'source': 'en', 'target': 'ru', 'text': 'Hello', **extra
    })


def catalog(api):
    return next(e for e in api.get('/api/v1/engines').json()['translators'] if e['id'] == 'deepl')


def forbid(*args, **kwargs):
    pytest.fail('Unexpected provider request')


def test_missing_key_and_passive_catalog(api, monkeypatch):
    configure(monkeypatch, add_deepl)
    monkeypatch.delenv('OPTIMUM_API_KEY_DEEPL', raising=False)
    monkeypatch.setattr(deepl, 'translate', forbid)
    e = catalog(api)
    assert e['mode'] == 'online' and e['enabled'] and not e['configured']
    assert e['requires_confirmation'] and not e['comparison_default']
    assert 'settings' not in e
    r = request(api, quota_confirmed=True)
    assert r.status_code == 503 and r.json()['detail']['code'] == 'engine_not_configured'
    monkeypatch.setenv('OPTIMUM_API_KEY_DEEPL', 'dummy:fx')
    assert catalog(api)['configured']
    assert 'dummy:fx' not in api.get('/api/v1/engines').text


def test_quota_confirmation_required(api, monkeypatch):
    configure(monkeypatch, add_deepl)
    monkeypatch.setenv('OPTIMUM_API_KEY_DEEPL', 'dummy:fx')
    monkeypatch.setattr(deepl, 'translate', forbid)
    for extra in ({}, {'quota_confirmed': False}):
        r = request(api, **extra)
        assert r.status_code == 422 and r.json()['detail']['code'] == 'quota_confirmation_required'
    assert request(api, quota_confirmed='true').status_code == 422
    assert request(api, quota_confirmed=1).status_code == 422


@pytest.mark.parametrize('plan', ['free', 'pro'])
def test_success(api, monkeypatch, plan):
    configure(monkeypatch, lambda raw: add_deepl(raw, plan))
    monkeypatch.setenv('OPTIMUM_API_KEY_DEEPL', 'dummy:fx')
    calls = []
    def fake(*args):
        calls.append(args)
        return {'translation': 'Привет', 'examples': [], 'details': {'billed_characters': 5}}
    monkeypatch.setattr(deepl, 'translate', fake)
    monkeypatch.setattr(main.mozhi, 'translate', forbid)
    r = request(api, quota_confirmed=True)
    assert r.status_code == 200 and r.json()['details']['billed_characters'] == 5
    assert r.json()['engine'] == 'deepl' and r.json()['mode'] == 'online'
    assert calls == [(plan, 'dummy:fx', 'EN', 'RU', 'Hello')]
    r = request(api, source='ru', target='en', quota_confirmed=True)
    assert r.status_code == 200 and calls[-1][2:4] == ('RU', 'EN-US')
    assert 'dummy:fx' not in r.text


def test_disabled_and_unsupported(api, monkeypatch):
    def change(raw):
        add_deepl(raw)
        raw['engines']['deepl']['directions'] = ['en-ru']
    configure(monkeypatch, change)
    monkeypatch.setenv('OPTIMUM_API_KEY_DEEPL', 'dummy:fx')
    monkeypatch.setattr(deepl, 'translate', forbid)
    r = request(api, source='ru', target='en', quota_confirmed=True)
    assert r.status_code == 422 and r.json()['detail']['code'] == 'unsupported_direction'
    def disabled(raw):
        add_deepl(raw)
        raw['engines']['deepl']['enabled'] = False
    configure(monkeypatch, disabled)
    r = request(api, quota_confirmed=True)
    assert r.status_code == 503 and r.json()['detail']['code'] == 'engine_disabled'


@pytest.mark.parametrize('change', [
    lambda r: r['engines']['deepl']['settings'].update(plan='other'),
    lambda r: r['engines']['deepl']['settings'].update(credential='../key'),
    lambda r: r['engines']['deepl']['settings'].update(url='https://example.com'),
    lambda r: r['engines']['deepl']['settings'].update(api_key='dummy'),
    lambda r: r['engines']['deepl'].update(comparison_default=True),
    lambda r: r['engines']['deepl'].update(context_examples=True),
    lambda r: r['languages']['ru']['codes'].pop('deepl_target'),
])
def test_bad_registry(monkeypatch, change):
    def invalid(raw):
        add_deepl(raw)
        change(raw)
    with pytest.raises(ConfigurationError):
        configure(monkeypatch, invalid)


@pytest.mark.parametrize('value', ['', 'bad key', 'bad\nkey', 'ключ', 'x'*2049])
def test_bad_credentials(monkeypatch, value):
    monkeypatch.setenv('OPTIMUM_API_KEY_DEEPL', value)
    assert credentials.api_key('deepl') is None
    assert credentials.api_key('../deepl') is None


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []
    def open(self, request, timeout):
        self.calls.append((request, timeout))
        if self.error is not None:
            raise self.error
        return io.BytesIO(self.response)


@pytest.mark.parametrize('plan', ['free', 'pro'])
def test_http_request(monkeypatch, plan):
    op = FakeOpener(json.dumps({'translations': [{'text': 'Привет', 'billed_characters': 5}]}).encode())
    monkeypatch.setattr(deepl.urllib.request, 'build_opener', lambda *args: op)
    assert deepl.translate(plan, 'dummy:fx', 'EN', 'RU', 'Hello')['details']['billed_characters'] == 5
    assert len(op.calls) == 1
    req, timeout = op.calls[0]
    assert req.full_url == deepl.ENDPOINTS[plan] and timeout == deepl.TIMEOUT
    assert req.get_method() == 'POST'
    assert req.get_header('Authorization') == 'DeepL-Auth-Key dummy:fx'
    assert json.loads(req.data) == {'text': ['Hello'], 'source_lang': 'EN', 'target_lang': 'RU', 'show_billed_characters': True}


@pytest.mark.parametrize('upstream,status,code', [
    (400, 422, 'engine_request_rejected'), (403, 503, 'engine_auth_failed'),
    (413, 422, 'engine_input_too_long'), (429, 429, 'engine_rate_limited'),
    (451, 451, 'engine_region_restricted'),
    (456, 429, 'engine_quota_exceeded'), (302, 502, 'engine_unavailable'),
    (500, 502, 'engine_unavailable'), (504, 504, 'engine_timeout'),
])
def test_upstream_errors(api, monkeypatch, upstream, status, code):
    configure(monkeypatch, add_deepl)
    monkeypatch.setenv('OPTIMUM_API_KEY_DEEPL', 'dummy:fx')
    op = FakeOpener(error=HTTPError('https://api.deepl.com', upstream, 'dummy:fx', {}, io.BytesIO(b'dummy:fx')))
    monkeypatch.setattr(deepl.urllib.request, 'build_opener', lambda *args: op)
    r = request(api, quota_confirmed=True)
    assert r.status_code == status and r.json()['detail']['code'] == code
    assert 'dummy:fx' not in r.text and len(op.calls) == 1


@pytest.mark.parametrize('raw', [b'not-json', b'{}', b'{"translations":[]}',
                                 b'{"translations":[{"text":" "}]}', b'x'*(deepl.MAX_RESPONSE+1)])
def test_bad_response(monkeypatch, raw):
    op = FakeOpener(raw)
    monkeypatch.setattr(deepl.urllib.request, 'build_opener', lambda *args: op)
    with pytest.raises(deepl.EngineError) as err:
        deepl.translate('free', 'dummy:fx', 'EN', 'RU', 'Hello')
    assert err.value.code == 'invalid_engine_response' and len(op.calls) == 1


@pytest.mark.parametrize('error,code', [
    (TimeoutError(), 'engine_timeout'), (URLError(TimeoutError()), 'engine_timeout'),
    (URLError('secret dummy:fx'), 'engine_unavailable')
])
def test_network_failure(monkeypatch, error, code):
    op = FakeOpener(error=error)
    monkeypatch.setattr(deepl.urllib.request, 'build_opener', lambda *args: op)
    with pytest.raises(deepl.EngineError) as err:
        deepl.translate('free', 'dummy:fx', 'EN', 'RU', 'Hello')
    assert err.value.code == code and 'dummy:fx' not in str(err.value)
    assert len(op.calls) == 1


def test_redirect_policy():
    assert deepl.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://example.com') is None
