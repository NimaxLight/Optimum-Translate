import os
import time
import threading
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

import dispatcher
from common.configuration import load_registry
import common
import mozhi
import opus
import heavy

ROOT = Path(os.environ.get('DICTIONARY_DIR', '/dictionaries'))
MOZHI = os.environ.get('MOZHI_URL', 'http://127.0.0.1:8099')
OPUS_ROOT = Path(os.environ.get('OPUS_ROOT', '/run/optimum-opus'))
VERSION = '0.6.0-rc.1'
LOCAL_LOCK = threading.Lock()
REGISTRY = load_registry(os.environ.get('REGISTRY_PATH', str(Path(common.__file__).resolve().parents[1] / 'config' / 'registry.toml')))

app = FastAPI(title='Optimum Translate', version=VERSION)


@app.middleware('http')
async def no_cache(request: Request, call_next):
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    return response


class Direction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source: str = Field(max_length=64)
    target: str = Field(max_length=64)

    @model_validator(mode='after')
    def different_languages(self):
        if self.source not in REGISTRY.languages or self.target not in REGISTRY.languages:
            raise ValueError('Unknown language.')
        if self.source == self.target:
            raise ValueError('Source and target must differ.')
        return self


class DictionaryRequest(Direction):
    word: str = Field(min_length=1, max_length=128)
    sources: list[str] | None = Field(default=None, min_length=1)
    reverse: Literal['off', 'fallback', 'always'] = 'fallback'

    @model_validator(mode='after')
    def known_sources(self):
        if self.sources is not None and (len(self.sources) > len(REGISTRY.dictionaries) or
                any(s not in REGISTRY.dictionaries for s in self.sources)):
            raise ValueError('Unknown or too many dictionary sources.')
        return self


class TranslateRequest(Direction):
    text: str = Field(min_length=1, max_length=1500)
    engine: str = Field(max_length=64)
    quota_confirmed: StrictBool = False

    @model_validator(mode='after')
    def known_engine(self):
        if self.engine not in REGISTRY.engines:
            raise ValueError('Unknown engine.')
        return self


def elapsed(start):
    return round((time.perf_counter() - start) * 1000, 3)


def fail(status, code, message):
    raise HTTPException(status_code=status, detail={'code': code, 'message': message})


@app.get('/api/v1/health')
def health():
    return {'status': 'ok', 'version': VERSION, 'scope': 'backend_liveness'}


@app.get('/api/v1/engines')
def engines():
    return dispatcher.catalog(REGISTRY, ROOT)


@app.post('/api/v1/dictionary')
def dictionary(req: DictionaryRequest):
    word = req.word.strip()
    if not word:
        fail(422, 'empty_word', 'Word must not be blank.')
    sources = req.sources if req.sources is not None else [d.id for d in REGISTRY.dictionaries_for(req.source, req.target)]
    start = time.perf_counter()
    results = []
    for source in dict.fromkeys(sources):
        tick = time.perf_counter()
        result = dispatcher.lookup(ROOT, REGISTRY.dictionaries[source], word, req.source, req.target, req.reverse)
        result['elapsed_ms'] = elapsed(tick)
        results.append(result)
    return {'word': word, 'source': req.source, 'target': req.target,
            'mode': 'offline', 'results': results, 'elapsed_ms': elapsed(start)}


@app.get('/api/v1/local-models')
def local_models():
    # Never trigger loading. Avoid waiting on a busy supervisor.
    if not LOCAL_LOCK.acquire(blocking=False):
        return {'busy': True, 'models': []}
    try:
        models = []
        for engine in dispatcher.managed_engines(REGISTRY):
            try:
                models.append(heavy.status(REGISTRY, engine))
            except opus.EngineError:
                models.append({'engine':engine.id,'mode':'unknown','state':'unavailable'})
        return {'busy': False, 'models': models}
    finally:
        LOCAL_LOCK.release()


@app.post('/api/v1/local-models/{engine}/unload')
def unload_model(engine: str):
    if engine not in {e.id for e in dispatcher.managed_engines(REGISTRY)}:
        fail(422, 'unknown_engine', 'Unknown managed model.')
    if not LOCAL_LOCK.acquire(blocking=False):
        fail(503, 'engine_busy', 'Another local operation is in progress.')
    try:
        return heavy.unload(REGISTRY, REGISTRY.engines[engine])
    except opus.EngineError as error:
        fail(error.status,error.code,error.message)
    finally:
        LOCAL_LOCK.release()


@app.post('/api/v1/translate')
def translate(req: TranslateRequest):
    if not req.text.strip():
        fail(422, 'empty_text', 'Text must not be blank.')
    start = time.perf_counter()
    engine = REGISTRY.engines[req.engine]
    try:
        result = dispatcher.translate(REGISTRY, engine, req.source, req.target, req.text, MOZHI, OPUS_ROOT, LOCAL_LOCK, quota_confirmed=req.quota_confirmed)
    except (mozhi.EngineError, opus.EngineError) as error:
        fail(error.status, error.code, error.message)
    return {'engine': req.engine, 'source': req.source, 'target': req.target,
            'mode': engine.mode,
            'elapsed_ms': elapsed(start), **result}


# Serve only the frontend directory, never model or dictionary files.
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

@app.get('/', include_in_schema=False)
def frontend():
    return RedirectResponse('/ui/', status_code=307)

@app.middleware('http')
async def frontend_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith('/ui/'):
        response.headers['Content-Security-Policy'] = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
    return response

app.mount('/ui', StaticFiles(directory=Path(__file__).parent / 'web', html=True), name='frontend')
