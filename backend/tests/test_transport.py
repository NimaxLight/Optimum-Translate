import errno
import http.client
import ssl
from contextlib import contextmanager

import pytest
import transport


URL = 'https://example.com/v2/test'
PROXY = ('127.0.0.1', 10818)
BODY = b'payload'
HEADERS = {'Authorization': 'test-secret'}


class FakeConnection:
    def __init__(self, events, proxy, connect_error=None, send_error=None, response_error=None, status=200):
        self.events = events
        self.proxy = proxy
        self.connect_error = connect_error
        self.send_error = send_error
        self.response_error = response_error
        self.status = status
        self.sock = self
        self.auto_open = 1

    def connect(self):
        self.events.append(('connect', self.proxy))
        if self.connect_error:
            raise self.connect_error

    def settimeout(self, timeout):
        self.events.append(('timeout', timeout))

    def request(self, method, path, body, headers):
        assert self.auto_open == 0
        self.events.append(('send', self.proxy, method, path, body, headers))
        if self.send_error:
            raise self.send_error

    @contextmanager
    def getresponse(self):
        self.events.append(('response', self.proxy))
        if self.response_error:
            raise self.response_error
        yield self

    def read(self, n):
        self.events.append(('read', n))
        return b'answer'

    def close(self):
        self.events.append(('close', self.proxy))


def install(monkeypatch, **options):
    events = []
    def connect(host, proxy, timeout):
        assert host == 'example.com' and timeout == 5
        return FakeConnection(events, proxy, **(options.get('proxy', {}) if proxy else options.get('direct', {})))
    monkeypatch.setattr(transport, 'connection', connect)
    return events


def send(route=transport.Route()):
    return transport.https_request(URL, 'POST', BODY, HEADERS, route=route)


@pytest.mark.parametrize('route,expected', [(transport.Route(), 'direct'), (transport.Route(PROXY), 'proxy')])
def test_success(monkeypatch, route, expected):
    events = install(monkeypatch)
    assert send(route) == (200, b'answer', {'transport': expected, 'proxy_fallback': False})
    assert [e[0] for e in events] == ['connect', 'timeout', 'send', 'response', 'read', 'close']
    assert events[2][2:] == ('POST', '/v2/test', BODY, HEADERS)


@pytest.mark.parametrize('error', [ConnectionRefusedError(), TimeoutError(), OSError(errno.ENETUNREACH, 'network'), http.client.RemoteDisconnected()])
def test_pre_send_fallback(monkeypatch, error):
    events = install(monkeypatch, proxy={'connect_error': error})
    status, _, info = send(transport.Route(PROXY, True))
    assert status == 200 and info == {'transport': 'direct', 'proxy_fallback': True}
    assert [e for e in events if e[0] == 'connect'] == [('connect', PROXY), ('connect', None)]
    assert [e[1] for e in events if e[0] == 'send'] == [None]


@pytest.mark.parametrize('error,code', [(ConnectionRefusedError(), 'engine_proxy_unavailable'), (ssl.SSLCertVerificationError('secret'), 'engine_tls_failed'), (OSError('Tunnel connection failed: 407 Proxy Authentication Required'), 'engine_proxy_unavailable')])
def test_no_fallback(monkeypatch, error, code):
    events = install(monkeypatch, proxy={'connect_error': error})
    with pytest.raises(transport.TransportError) as err:
        send(transport.Route(PROXY, not isinstance(error, ConnectionRefusedError)))
    assert err.value.code == code and 'secret' not in str(err.value)
    assert [e for e in events if e[0] == 'connect'] == [('connect', PROXY)]
    assert not any(e[0] == 'send' for e in events)


@pytest.mark.parametrize('stage', ['send_error', 'response_error'])
@pytest.mark.parametrize('error', [TimeoutError(), ConnectionResetError(), http.client.RemoteDisconnected()])
def test_never_retry_after_send(monkeypatch, stage, error):
    events = install(monkeypatch, proxy={stage: error})
    with pytest.raises(transport.TransportError):
        send(transport.Route(PROXY, True))
    assert [e[1] for e in events if e[0] == 'connect'] == [PROXY]
    assert [e[1] for e in events if e[0] == 'send'] == [PROXY]


@pytest.mark.parametrize('status', [302, 403, 429, 451, 456, 500])
def test_http_status_no_fallback(monkeypatch, status):
    events = install(monkeypatch, proxy={'status': status})
    assert send(transport.Route(PROXY, True)) == (status, b'', {'transport': 'proxy', 'proxy_fallback': False})
    assert [e[1] for e in events if e[0] == 'connect'] == [PROXY]
    assert not any(e[0] == 'read' for e in events)


@pytest.mark.parametrize('raw', ['https://localhost:10818', 'socks5://localhost:10818', 'http://user:pass@localhost:10818', 'http://localhost', 'http://localhost:0', 'http://localhost:65536', 'http://localhost:10818/path', 'http://localhost:10818?x', 'http://localhost:10818#x', 'http://localhost:10818\n'])
def test_invalid_proxy(monkeypatch, raw):
    monkeypatch.setenv('OPTIMUM_PROXY_TEST', raw)
    monkeypatch.delenv('OPTIMUM_PROXY_FALLBACK_TEST', raising=False)
    assert not transport.configured('test')
    with pytest.raises(transport.TransportError) as err:
        transport.configuration('test')
    assert err.value.code == 'engine_transport_invalid' and raw not in str(err.value)


def test_configuration(monkeypatch):
    monkeypatch.setenv('HTTPS_PROXY', 'http://elsewhere:8080')
    monkeypatch.setenv('NO_PROXY', '*')
    monkeypatch.setenv('OPTIMUM_PROXY_TEST', 'http://127.0.0.1:10818')
    monkeypatch.delenv('OPTIMUM_PROXY_FALLBACK_TEST', raising=False)
    assert transport.configuration() == transport.Route()
    assert transport.configuration('test') == transport.Route(PROXY)
    monkeypatch.setenv('OPTIMUM_PROXY_FALLBACK_TEST', 'true')
    assert transport.configuration('test') == transport.Route(PROXY, True)
    monkeypatch.setenv('OPTIMUM_PROXY_FALLBACK_TEST', 'yes')
    assert not transport.configured('test')
    monkeypatch.setenv('OPTIMUM_PROXY_FALLBACK_TEST', 'false')
    monkeypatch.delenv('OPTIMUM_PROXY_TEST')
    assert transport.configuration('test') == transport.Route()
