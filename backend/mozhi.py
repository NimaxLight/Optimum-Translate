import json
import http.client
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

ENGINES = ('google', 'yandex', 'duckduckgo', 'reverso', 'mymemory')
MAX_ENCODED_QUERY = 3000
MAX_RESPONSE = 1024 * 1024


class EngineError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
    def handle_data(self, data):
        self.parts.append(data)


def plain(value):
    parser = PlainText()
    parser.feed(value)
    parser.close()
    return ''.join(parser.parts)


def examples(data):
    result = []
    groups = data.get('word_choices')
    if not isinstance(groups, list):
        return result
    for group in groups:
        if not isinstance(group, dict):
            continue
        source = group.get('examples_source')
        target = group.get('examples_target')
        if not isinstance(source, list) or not isinstance(target, list):
            continue
        for a, b in zip(source, target):
            if isinstance(a, str) and isinstance(b, str):
                result.append({'source': plain(a), 'target': plain(b)})
            if len(result) >= 20:
                return result
    return result


def translate(base, engine, source, target, text):
    params = urllib.parse.urlencode({'engine': engine, 'from': source, 'to': target, 'text': text})
    if len(params.encode('ascii')) > MAX_ENCODED_QUERY:
        raise EngineError(422, 'online_query_too_long', 'Encoded Mozhi query exceeds 3000 bytes.')
    if engine == 'mymemory' and len(text.encode('utf-8')) > 500:
        raise EngineError(422, 'engine_input_too_long', 'MyMemory input is limited to 500 UTF-8 bytes in this version.')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(base.rstrip('/') + '/api/translate?' + params, timeout=25) as response:
            raw = response.read(MAX_RESPONSE + 1)
    except urllib.error.HTTPError as error:
        with error:
            body = error.read(2048).decode('utf-8', errors='replace').lower()
        if error.code == 429 or re.search(r'status code:\s*429\b|rate limited', body):
            raise EngineError(429, 'engine_rate_limited', 'Translation provider rate limited the request.') from None
        if error.code == 451 or re.search(r'status code:\s*451\b', body):
            raise EngineError(502, 'engine_restricted', 'Translation provider returned HTTP 451.') from None
        raise EngineError(502, 'engine_http_error', 'Mozhi returned an HTTP error.') from None
    except (TimeoutError, socket.timeout):
        raise EngineError(504, 'engine_timeout', 'Mozhi request timed out.') from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
        if isinstance(getattr(error, 'reason', None), TimeoutError):
            raise EngineError(504, 'engine_timeout', 'Mozhi request timed out.') from None
        raise EngineError(503, 'engine_unavailable', 'Mozhi connection failed.') from None
    if len(raw) > MAX_RESPONSE:
        raise EngineError(502, 'invalid_engine_response', 'Mozhi response exceeds size limit.')
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError()
    except (ValueError, UnicodeError):
        raise EngineError(502, 'invalid_engine_response', 'Mozhi did not return valid JSON.') from None
    translated = data.get('translated-text')
    if not isinstance(translated, str) or not translated.strip() or data.get('engine') != engine:
        raise EngineError(502, 'invalid_engine_response', 'Missing translation or mismatched engine.')
    if data.get('source_language') != source or data.get('target_language') != target:
        raise EngineError(502, 'invalid_engine_response', 'Mismatched language direction.')
    if 'using an older version of deepl' in translated.lower():
        raise EngineError(502, 'engine_client_outdated', 'Provider client is outdated.')
    return {'translation': translated.strip(), 'examples': examples(data) if engine == 'reverso' else []}
