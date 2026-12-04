"""Adapters for already configured local model servers. No proxy or redirects."""
import http.client
import json
import urllib.error
import urllib.request

from opus import EngineError

NLLB_URL = 'http://127.0.0.1:8097/api/translator'
HUNYUAN_URL = 'http://127.0.0.1:8096/v1/chat/completions'
MAX_RESPONSE = 128 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def post(url, payload, timeout):
    request = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with OPENER.open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise ValueError()
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError()
            return data
    except urllib.error.HTTPError as error:
        status = error.code
        error.close()
        if status == 503:
            raise EngineError(503, 'engine_unavailable', 'Local model is not ready.') from None
        if status in (400, 413, 422):
            raise EngineError(422, 'engine_input_rejected', 'Local model rejected the input.') from None
        raise EngineError(502, 'engine_failure', 'Local model server returned an error.') from None
    except TimeoutError:
        raise EngineError(504, 'engine_timeout', 'Local model request timed out.') from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise EngineError(504, 'engine_timeout', 'Local model request timed out.') from None
        raise EngineError(503, 'engine_unavailable', 'Local model service is not available.') from None
    except (ValueError, UnicodeError, http.client.HTTPException):
        raise EngineError(502, 'invalid_engine_response', 'Invalid local model response.') from None
    except OSError:
        raise EngineError(503, 'engine_unavailable', 'Local model service is not available.') from None


def nonempty(value):
    if not isinstance(value, str) or not value.strip():
        raise EngineError(502, 'invalid_engine_response', 'Local model returned no translation.')
    return value.strip()


def translate(registry, engine, source, target, text):
    profile = engine.settings['profile']
    if profile == 'nllb-api':
        data = post(NLLB_URL, {'text': text, 'source': registry.languages[source].codes['nllb'], 'target': registry.languages[target].codes['nllb']}, 35)
        translation = nonempty(data.get('result'))
    elif profile == 'hunyuan-llama':
        prompt = f"Translate the following segment into {registry.languages[target].codes['hunyuan']}, without additional explanation.\n\n{text}"
        data = post(HUNYUAN_URL, {'model': engine.id, 'messages': [{'role': 'user', 'content': prompt}],
                                  'max_tokens': 512, 'stream': False, 'seed': 42}, 120)
        try:
            choice = data['choices'][0]
            reason = choice['finish_reason']
            if reason == 'length':
                raise EngineError(502, 'output_token_limit', 'Hunyuan MT output may be truncated.')
            if reason != 'stop':
                raise ValueError()
            translation = nonempty(choice['message']['content'])
        except (KeyError, IndexError, TypeError, ValueError):
            raise EngineError(502, 'invalid_engine_response', 'Invalid Hunyuan MT response.') from None
    else:
        raise ValueError('Unknown local engine')
    return {'translation': translation, 'examples': [], 'details': {'strategy': 'whole_text'}}
