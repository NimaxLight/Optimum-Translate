import os
import sqlite3
import time
import threading
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

import dictionaries
import mozhi
import opus
import heavy

ROOT = Path(os.environ.get('DICTIONARY_DIR', '/dictionaries'))
MOZHI = os.environ.get('MOZHI_URL', 'http://127.0.0.1:8099')
OPUS_SOCKET = os.environ.get('OPUS_SOCKET', '/run/optimum-opus/opus.sock')
VERSION = '0.5.0'
LOCAL_ENGINES = ('opus-mt', 'nllb-200', 'hunyuan-mt')
LOCAL_LOCK = threading.Lock()
Language = Literal['en', 'ru']
DictionarySource = Literal['wikdict', 'mueller']
TranslationEngine = Literal['google', 'yandex', 'duckduckgo', 'reverso', 'mymemory', 'opus-mt', 'nllb-200', 'hunyuan-mt']

app = FastAPI(title='Optimum Translate', version=VERSION)


@app.middleware('http')
async def no_cache(request: Request, call_next):
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    return response


class Direction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source: Language
    target: Language

    @model_validator(mode='after')
    def different_languages(self):
        if self.source == self.target:
            raise ValueError('Source and target must differ.')
        return self


class DictionaryRequest(Direction):
    word: str = Field(min_length=1, max_length=128)
    sources: list[DictionarySource] | None = Field(default=None, min_length=1, max_length=2)
    reverse: Literal['off', 'fallback', 'always'] = 'fallback'


class TranslateRequest(Direction):
    text: str = Field(min_length=1, max_length=1500)
    engine: TranslationEngine


def elapsed(start):
    return round((time.perf_counter() - start) * 1000, 3)


def fail(status, code, message):
    raise HTTPException(status_code=status, detail={'code': code, 'message': message})


@app.get('/api/v1/health')
def health():
    return {'status': 'ok', 'version': VERSION, 'scope': 'backend_liveness'}


@app.get('/api/v1/engines')
def engines():
    pairs = ['en-ru', 'ru-en']
    return {'dictionaries': [
        {'id': 'wikdict', 'mode': 'offline', 'directions': pairs,
         'files_present': {d: (ROOT / f'{d}.sqlite3').is_file() for d in pairs},
         'reverse_indexes_present': {d: (ROOT / f'{d}.reverse.sqlite3').is_file() for d in pairs}},
        {'id': 'mueller', 'mode': 'offline', 'directions': ['en-ru'],
         'files_present': {'en-ru': (ROOT / 'mueller.sqlite3').is_file()}}
    ], 'translators': [
        {'id': e, 'mode': 'online', 'directions': pairs, 'configured': True,
         'availability': 'not_checked', 'context_examples': e == 'reverso'} for e in mozhi.ENGINES
    ] + [{'id': e, 'mode': 'offline', 'directions': pairs, 'configured': True,
          'availability': 'not_checked', 'context_examples': False} for e in LOCAL_ENGINES]}


@app.post('/api/v1/dictionary')
def dictionary(req: DictionaryRequest):
    word = req.word.strip()
    if not word:
        fail(422, 'empty_word', 'Word must not be blank.')
    sources = req.sources if req.sources is not None else (['wikdict', 'mueller'] if req.source == 'en' else ['wikdict'])
    start = time.perf_counter()
    results = []
    for source in dict.fromkeys(sources):
        tick = time.perf_counter()
        try:
            if source == 'wikdict':
                result = dictionaries.wikdict(ROOT, word, req.source, req.target, req.reverse)
            elif req.source != 'en':
                result = {'source': source, 'status': 'unsupported'}
            else:
                result = dictionaries.mueller(ROOT, word)
        except (sqlite3.Error, OSError):
            result = {'source': source, 'status': 'unavailable', 'error': 'dictionary_unavailable'}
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
        for engine in heavy.ENGINES:
            try:
                models.append(heavy.status(engine))
            except opus.EngineError:
                models.append({'engine':engine,'mode':'unknown','state':'unavailable'})
        return {'busy': False, 'models': models}
    finally:
        LOCAL_LOCK.release()


@app.post('/api/v1/local-models/{engine}/unload')
def unload_model(engine: Literal['nllb-200','hunyuan-mt']):
    if not LOCAL_LOCK.acquire(blocking=False):
        fail(503, 'engine_busy', 'Another local operation is in progress.')
    try:
        return heavy.unload(engine)
    except opus.EngineError as error:
        fail(error.status,error.code,error.message)
    finally:
        LOCAL_LOCK.release()


@app.post('/api/v1/translate')
def translate(req: TranslateRequest):
    if not req.text.strip():
        fail(422, 'empty_text', 'Text must not be blank.')
    start = time.perf_counter()
    try:
        if req.engine in LOCAL_ENGINES:
            if not LOCAL_LOCK.acquire(blocking=False):
                fail(503, 'engine_busy', 'Another local translation is in progress.')
            try:
                if req.engine == 'opus-mt':
                    result = opus.translate(OPUS_SOCKET, req.source, req.target, req.text)
                else:
                    result = heavy.translate(req.engine, req.source, req.target, req.text)
            finally:
                LOCAL_LOCK.release()
        else:
            result = mozhi.translate(MOZHI, req.engine, req.source, req.target, req.text)
    except (mozhi.EngineError, opus.EngineError) as error:
        fail(error.status, error.code, error.message)
    return {'engine': req.engine, 'source': req.source, 'target': req.target,
            'mode': 'offline' if req.engine in LOCAL_ENGINES else 'online',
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
