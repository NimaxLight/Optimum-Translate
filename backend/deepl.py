"""Official DeepL text API; one explicit request, never retry or redirect."""
import json

from mozhi import EngineError
import transport

ENDPOINTS = {'free': 'https://api-free.deepl.com/v2/translate',
             'pro': 'https://api.deepl.com/v2/translate'}
MAX_RESPONSE = 1024 * 1024
TIMEOUT = 25
ERRORS = {
    400: (422, 'engine_request_rejected', 'DeepL rejected the request.'),
    401: (503, 'engine_auth_failed', 'DeepL rejected the API credentials.'),
    403: (503, 'engine_auth_failed', 'DeepL rejected the API credentials or access.'),
    413: (422, 'engine_input_too_long', 'DeepL request is too large.'),
    414: (422, 'engine_input_too_long', 'DeepL request is too large.'),
    429: (429, 'engine_rate_limited', 'DeepL rate limit reached.'),
    451: (451, 'engine_region_restricted', 'DeepL is unavailable in this region.'),
    456: (429, 'engine_quota_exceeded', 'DeepL character or cost-control limit reached.'),
    504: (504, 'engine_timeout', 'DeepL request timed out; usage may have been counted.'),
}


def translate(plan, key, source, target, text, *, transport_name=None):
    body = json.dumps({'text': [text], 'source_lang': source, 'target_lang': target,
                       'show_billed_characters': True}, ensure_ascii=False).encode('utf-8')
    if len(body) > 128 * 1024:
        raise EngineError(422, 'engine_input_too_long', 'DeepL request is too large.')
    headers = {
        'Authorization': 'DeepL-Auth-Key ' + key, 'Content-Type': 'application/json',
        'Accept': 'application/json', 'User-Agent': 'OptimumTranslate/0.6'}
    try:
        route = transport.configuration(transport_name)
        status, raw, details = transport.https_request(
            ENDPOINTS[plan], 'POST', body, headers, route=route, timeout=TIMEOUT,
            max_response=MAX_RESPONSE)
    except transport.TransportError as error:
        raise EngineError(error.status, error.code, error.message) from None
    if status != 200:
        raise EngineError(*ERRORS.get(status, (502, 'engine_unavailable', 'DeepL request failed.')))
    try:
        if len(raw) > MAX_RESPONSE:
            raise ValueError()
        entries = json.loads(raw)['translations']
        if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
            raise ValueError()
        item = entries[0]
        translated = item['text']
        if not isinstance(translated, str) or not translated.strip():
            raise ValueError()
        details = dict(details)
        billed = item.get('billed_characters')
        if type(billed) is int and billed >= 0:
            details['billed_characters'] = billed
        return {'translation': translated, 'examples': [], 'details': details}
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise EngineError(502, 'invalid_engine_response', 'Invalid DeepL response.') from None
