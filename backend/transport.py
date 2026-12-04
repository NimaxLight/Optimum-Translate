"""Explicit HTTPS transport; fallback is allowed only before sending a request."""
import errno
import http.client
import os
import re
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urlsplit


class TransportError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


@dataclass(frozen=True)
class Route:
    proxy: tuple[str, int] | None = None
    fallback: bool = False


def configuration(name=None):
    if name is None:
        return Route()
    if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', name):
        raise invalid()
    suffix = name.upper()
    raw = os.environ.get('OPTIMUM_PROXY_' + suffix, '')
    fallback = os.environ.get('OPTIMUM_PROXY_FALLBACK_' + suffix, 'false') or 'false'
    if fallback not in ('true', 'false'):
        raise invalid()
    if not raw:
        return Route()
    try:
        if any(not 33 <= ord(c) <= 126 for c in raw):
            raise ValueError()
        p = urlsplit(raw)
        if (p.scheme != 'http' or not p.hostname or p.username is not None or p.password is not None
                or p.path not in ('', '/') or p.query or p.fragment or '?' in raw or '#' in raw
                or '\\' in raw or '%' in raw or p.port is None or not 1 <= p.port <= 65535):
            raise ValueError()
        if not re.fullmatch(r'[A-Za-z0-9.:-]+', p.hostname):
            raise ValueError()
        return Route((p.hostname, p.port), fallback == 'true')
    except ValueError:
        raise invalid() from None


def invalid():
    return TransportError(503, 'engine_transport_invalid', 'Invalid network transport configuration.')


def configured(name=None):
    try:
        configuration(name)
        return True
    except TransportError:
        return False


CONNECT_ERRORS = {errno.ECONNREFUSED, errno.ECONNRESET, errno.ECONNABORTED, errno.EPIPE,
                  errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN, errno.ETIMEDOUT}


def retryable_connect(error):
    # TLS failures and explicit CONNECT refusals (OSError without errno) fail closed.
    return not isinstance(error, ssl.SSLError) and (
        isinstance(error, (ConnectionError, TimeoutError, socket.gaierror))
        or isinstance(error, OSError) and error.errno in CONNECT_ERRORS)


def connection(host, proxy, timeout):
    conn = http.client.HTTPSConnection(*(proxy or (host, 443)), timeout=timeout,
                                       context=ssl.create_default_context())
    if proxy:
        conn.set_tunnel(host, 443)
    return conn


def https_request(url, method, body, headers, *, route=Route(), timeout=25,
                  connect_timeout=5, max_response=1024 * 1024):
    p = urlsplit(url)
    if p.scheme != 'https' or not p.hostname or p.username is not None or p.password is not None or p.port not in (None, 443) or p.fragment:
        raise invalid()
    host = p.hostname
    path = (p.path or '/') + ('?' + p.query if p.query else '')
    proxy = route.proxy
    fallback = False
    conn = None
    try:
        while True:
            conn = connection(host, proxy, connect_timeout)
            try:
                # TCP + CONNECT (if applicable) + verified TLS. No API payload yet.
                conn.connect()
            except (OSError, http.client.HTTPException) as error:
                conn.close()
                if proxy and route.fallback and retryable_connect(error):
                    proxy = None
                    fallback = True
                    continue
                if isinstance(error, ssl.SSLError):
                    raise TransportError(502, 'engine_tls_failed', 'TLS connection failed.') from None
                if proxy:
                    raise TransportError(502, 'engine_proxy_unavailable', 'Proxy connection failed.') from None
                if isinstance(error, TimeoutError):
                    raise TransportError(504, 'engine_timeout', 'Connection timed out before sending the request.') from None
                raise TransportError(502, 'engine_unavailable', 'Unable to establish HTTPS connection.') from None
            break
        conn.sock.settimeout(timeout)
        conn.auto_open = 0
        # No retry or route switch from this point, even when sending raises.
        conn.request(method, path, body=body, headers=headers)
        with conn.getresponse() as response:
            status = response.status
            raw = response.read(max_response + 1) if status == 200 else b''
        return status, raw, {'transport': 'proxy' if proxy else 'direct', 'proxy_fallback': fallback}
    except TransportError:
        raise
    except TimeoutError:
        raise TransportError(504, 'engine_timeout', 'Request timed out; usage may have been counted.') from None
    except (OSError, http.client.HTTPException):
        raise TransportError(502, 'engine_unavailable', 'HTTPS request failed; usage may have been counted.') from None
    finally:
        if conn is not None:
            conn.close()
