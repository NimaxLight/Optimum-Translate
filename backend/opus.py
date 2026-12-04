"""Backend adapter for a private Unix socket, never an internet request."""
import http.client
import json
import socket
import threading

from common.runtime import REVISION_HEADER

MAX_RESPONSE = 65536
LOCK = threading.Lock()


class EngineError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout=35):
        super().__init__('localhost', timeout=timeout)
        self.path = str(path)

    def connect(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        try:
            sock.connect(self.path)
        except BaseException:
            sock.close()
            raise
        self.sock = sock


def translate(path, source, target, text, revision):
    if not LOCK.acquire(blocking=False):
        raise EngineError(503, 'engine_busy', 'OPUS-MT is processing another request.')
    conn = UnixConnection(path)
    try:
        payload = json.dumps({'source': source, 'target': target, 'text': text, 'revision': revision}, ensure_ascii=False).encode()
        conn.request('POST', '/translate', body=payload, headers={'Content-Type':'application/json', REVISION_HEADER: revision})
        response = conn.getresponse()
        if response.getheader(REVISION_HEADER) != revision:
            raise EngineError(503, 'runtime_config_mismatch', 'Local runtime configuration differs; restart services.')
        raw = response.read(MAX_RESPONSE+1)
        if len(raw) > MAX_RESPONSE:
            raise ValueError()
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError()
        if response.status != 200:
            code = data.get('error')
            errors = {
                'runtime_config_mismatch': (503,'Local runtime configuration differs; restart services.'),
                'engine_disabled': (503,'Local model is disabled.'),
                'unsupported_direction': (422,'Unsupported language direction.'),
                'invalid_request': (422,'Invalid local model request.'),
                'input_token_limit': (422,'OPUS-MT input exceeds 512 tokens.'),
                'output_token_limit': (502,'OPUS-MT output may be truncated.'),
                'empty_translation': (502,'OPUS-MT returned empty translation.'),
                'model_unavailable': (503,'OPUS-MT model is missing.'),
                'model_failure': (502,'OPUS-MT process failed.'),
                'engine_timeout': (504,'OPUS-MT process timed out.'),
            }
            if isinstance(code,str) and code in errors and errors[code][0] == response.status:
                status,message = errors[code]
                raise EngineError(status,code,message)
            raise ValueError()
        result = data.get('translation')
        if not isinstance(result,str) or not result.strip():
            raise ValueError()
        return {'translation':result.strip(), 'examples':[], 'details':data.get('details',{})}
    except TimeoutError:
        raise EngineError(504,'engine_timeout','OPUS-MT request timed out.') from None
    except OSError:
        raise EngineError(503,'engine_unavailable','OPUS-MT service is not available.') from None
    except (ValueError, UnicodeError, http.client.HTTPException):
        raise EngineError(502,'invalid_engine_response','Invalid OPUS-MT service response.') from None
    finally:
        conn.close()
        LOCK.release()
