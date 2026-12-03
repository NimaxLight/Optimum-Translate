"""Private supervisor transport. No TCP or online fallback."""
import errno
import http.client
import json
from pathlib import Path

from opus import UnixConnection, EngineError

ENGINES = ('nllb-200','hunyuan-mt')
ROOT = Path('/run/optimum-heavy')
MAX_RESPONSE = 128 * 1024
ERRORS = {
    'engine_disabled': (503,'Local model is disabled.'),
    'engine_busy': (503,'Another heavy model is loaded.'),
    'engine_unavailable': (503,'Local model is not ready.'),
    'engine_timeout': (504,'Local model request timed out.'),
    'engine_input_rejected': (422,'Local model rejected the input.'),
    'invalid_request': (422,'Invalid local model request.'),
    'engine_failure': (502,'Local model server returned an error.'),
    'model_failure': (502,'Local model process failed.'),
    'invalid_engine_response': (502,'Invalid local model response.'),
    'output_token_limit': (502,'Local model output may be truncated.'),
}


def request(engine, path, payload=None, timeout=8, missing_ok=False):
    if engine not in ENGINES:
        raise ValueError('Unknown engine')
    conn = UnixConnection(ROOT / f'{engine}.sock', timeout=timeout)
    try:
        if payload is None:
            conn.request('GET','/status')
        else:
            conn.request('POST',path,body=json.dumps(payload,ensure_ascii=False).encode(),
                         headers={'Content-Type':'application/json'})
        response = conn.getresponse()
        raw = response.read(MAX_RESPONSE+1)
        if len(raw)>MAX_RESPONSE: raise ValueError()
        data = json.loads(raw)
        if not isinstance(data,dict): raise ValueError()
        if response.status != 200:
            code = data.get('error')
            if isinstance(code,str) and code in ERRORS and ERRORS[code][0]==response.status:
                raise EngineError(response.status,code,ERRORS[code][1])
            raise ValueError()
        return data
    except TimeoutError:
        raise EngineError(504,'engine_timeout','Local model supervisor timed out.') from None
    except OSError as exc:
        if missing_ok and exc.errno in (errno.ENOENT,errno.ECONNREFUSED):
            return None
        raise EngineError(503,'engine_unavailable','Local model supervisor is not available.') from None
    except (ValueError,UnicodeError,http.client.HTTPException):
        raise EngineError(502,'invalid_engine_response','Invalid local supervisor response.') from None
    finally:
        conn.close()


def status(engine):
    result = request(engine,'/status',missing_ok=True,timeout=2)
    if result is None:
        return {'engine':engine,'mode':'unknown','state':'unavailable'}
    if result.get('engine') != engine or result.get('state') not in ('loaded','unloaded','disabled','loading'):
        raise EngineError(502,'invalid_engine_response','Invalid local supervisor status.')
    return result


def unload(engine):
    result = request(engine,'/unload',{},timeout=15,missing_ok=True)
    if result is None:
        return {'engine':engine,'mode':'unknown','state':'unavailable'}
    if result.get('engine')!=engine or result.get('state') not in ('unloaded','disabled'):
        raise EngineError(502,'invalid_engine_response','Model unload not confirmed.')
    return result


def translate(engine, source, target, text):
    # Global backend lock surrounds this call. The supervisors also share a
    # lifetime flock, so a failed unload cannot allow two heavy children.
    for other in ENGINES:
        if other != engine:
            unload(other)
    result = request(engine,'/translate',{'source':source,'target':target,'text':text},timeout=180)
    if not isinstance(result.get('translation'),str) or not result['translation'].strip() or not isinstance(result.get('details'),dict):
        raise EngineError(502,'invalid_engine_response','Invalid local model result.')
    return {'translation':result['translation'].strip(),'examples':[],'details':result['details']}
