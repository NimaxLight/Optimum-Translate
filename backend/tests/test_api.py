import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from pathlib import Path
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main
import local_http
from common.runtime import revision

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'ROOT', tmp_path)
    # Never use real credentials or proxy settings in offline tests.
    for key in ('OPTIMUM_API_KEY_DEEPL', 'OPTIMUM_PROXY_DEEPL', 'OPTIMUM_PROXY_FALLBACK_DEEPL'):
        monkeypatch.delenv(key, raising=False)
    for direction in ('en-ru', 'ru-en'):
        with sqlite3.connect(tmp_path / f'{direction}.sqlite3') as c:
            c.execute('CREATE TABLE translation(lexentry,sense_num,sense,written_rep TEXT,trans_list,score,is_good,importance)')
            if direction == 'en-ru':
                c.execute('INSERT INTO translation VALUES (?,?,?,?,?,?,?,?)', ('eng/mare__Noun__1',None,'female horse','mare','кобыла | кобы́ла',141.1,1,1.6))
                c.execute('INSERT INTO translation VALUES (?,?,?,?,?,?,?,?)', ('eng/spell__Verb__2',None,'to compose a word','spell','[[писа́ть]] по [[буква|бу́квам]]',100,1,0.1))
            else:
                c.execute('INSERT INTO translation VALUES (?,?,?,?,?,?,?,?)', (None,None,None,'заклинание','invoke',12,0,0.1))
        with sqlite3.connect(tmp_path / f'{direction}.reverse.sqlite3') as c:
            c.execute('CREATE TABLE reverse_entry(target TEXT, written_rep TEXT, lexentry TEXT, sense TEXT, score REAL, importance REAL)')
            c.execute('CREATE INDEX idx_reverse_target ON reverse_entry(target)')
            if direction == 'en-ru':
                c.execute('INSERT INTO reverse_entry VALUES (?,?,?,?,?,?)', ('заклинание','spell','eng/spell__Noun__1','magical incantation',100,0.2))
    with sqlite3.connect(tmp_path / 'mueller.sqlite3') as c:
        c.execute('CREATE TABLE article(id INTEGER PRIMARY KEY, word TEXT, normalized TEXT, content TEXT)')
        c.execute('INSERT INTO article VALUES (1,?,?,?)', ('mare','mare','mare\n   [meɜ] _n. кобыла'))
    with TestClient(main.app) as client:
        yield client

@pytest.fixture
def upstream(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_GET(self):
            q = parse_qs(urlparse(self.path).query)
            text = q['text'][0]
            status = 200
            body = {'engine':q['engine'][0], 'source_language':q['from'][0], 'target_language':q['to'][0], 'translated-text':'Привет, мир', 'word_choices':[{'examples_source':['<em>Hello</em> world'], 'examples_target':['<em>Привет</em>, мир']}]}
            if text == 'rate': status, body = 500, 'request failed with status code: 429'
            if text == 'restricted': status, body = 500, 'request failed with status code: 451'
            if text == 'empty': body['translated-text'] = ''
            if text == 'old': body['translated-text'] = "You're using an older version of DeepL."
            if text == 'badjson': body = 'not json'
            if text == 'wrong': body['target_language'] = 'en'
            self.send_response(status); self.end_headers()
            self.wfile.write((json.dumps(body) if isinstance(body,dict) else body).encode())
    server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread = threading.Thread(target=server.serve_forever,daemon=True); thread.start()
    monkeypatch.setattr(main,'MOZHI',f'http://127.0.0.1:{server.server_port}')
    try: yield
    finally: server.shutdown(); server.server_close(); thread.join()


def test_health_engines(api):
    r=api.get('/api/v1/health'); assert r.status_code==200 and r.json()['scope']=='backend_liveness' and r.headers['Cache-Control']=='no-store'
    data=api.get('/api/v1/engines').json(); assert len(data['translators'])==9 and all(x['availability']=='not_checked' for x in data['translators'])


def test_direct_sources(api):
    r=api.post('/api/v1/dictionary',json={'word':'Mare','source':'en','target':'ru'}).json()
    a,b=r['results']; assert a['direct'][0]['translations']==['кобы́ла'] and b['articles'][0]['word']=='mare' and a['reverse_status']=='not_requested'


def test_markup(api):
    r=api.post('/api/v1/dictionary',json={'word':'spell','source':'en','target':'ru','sources':['wikdict']}).json()['results'][0]
    assert r['direct'][0]['translations']==['писа́ть по бу́квам']


def test_reverse(api):
    r=api.post('/api/v1/dictionary',json={'word':'заклина́ние','source':'ru','target':'en'}).json()['results'][0]
    assert r['reverse'][0]['translations']==['spell'] and r['reverse'][0]['sense_language']=='en'
    r=api.post('/api/v1/dictionary',json={'word':'заклинание','source':'ru','target':'en'}).json()['results'][0]
    assert r['weak_count']==1 and r['status']=='ok' and not r['direct']


def test_reverse_off(api):
    r=api.post('/api/v1/dictionary',json={'word':'заклинание','source':'ru','target':'en','reverse':'off'}).json()['results'][0]
    assert r['status']=='not_found' and r['weak_count']==1 and r['reverse_status']=='not_requested'


def test_missing(api):
    r=api.post('/api/v1/dictionary',json={'word':'qzxvbn','source':'en','target':'ru'}).json()
    assert [x['status'] for x in r['results']]==['not_found','not_found']


def test_isolation(api):
    (main.ROOT/'mueller.sqlite3').unlink()
    r=api.post('/api/v1/dictionary',json={'word':'mare','source':'en','target':'ru'}).json()
    assert [x['status'] for x in r['results']]==['ok','unavailable']


def test_missing_index(api):
    (main.ROOT/'en-ru.reverse.sqlite3').unlink()
    r=api.post('/api/v1/dictionary',json={'word':'заклинание','source':'ru','target':'en'}).json()['results'][0]
    assert r['status']=='unavailable' and r['reverse_status']=='unavailable'


def test_invalid(api):
    for payload in [{'word':'x','source':'en','target':'en'},{'word':' ','source':'en','target':'ru'},{'word':'x','source':'de','target':'ru'}]:
        assert api.post('/api/v1/dictionary',json=payload).status_code==422
    assert api.post('/api/v1/translate',json={'text':'x','source':'en','target':'ru','engine':'unknown-engine'}).status_code==422


def test_online(api,upstream):
    r=api.post('/api/v1/translate',json={'text':'Hello world','source':'en','target':'ru','engine':'reverso'}).json()
    assert r['translation']=='Привет, мир' and r['mode']=='online' and r['examples']==[{'source':'Hello world','target':'Привет, мир'}]

@pytest.mark.parametrize('text,status,code',[('rate',429,'engine_rate_limited'),('restricted',502,'engine_restricted'),('empty',502,'invalid_engine_response'),('old',502,'engine_client_outdated'),('badjson',502,'invalid_engine_response'),('wrong',502,'invalid_engine_response')])
def test_online_errors(api,upstream,text,status,code):
    r=api.post('/api/v1/translate',json={'text':text,'source':'en','target':'ru','engine':'google'})
    assert r.status_code==status and r.json()['detail']['code']==code


def test_limits(api):
    r=api.post('/api/v1/translate',json={'text':'я'*1000,'source':'ru','target':'en','engine':'google'})
    assert r.status_code==422 and r.json()['detail']['code']=='online_query_too_long'
    r=api.post('/api/v1/translate',json={'text':'a'*501,'source':'en','target':'ru','engine':'mymemory'})
    assert r.status_code==422 and r.json()['detail']['code']=='engine_input_too_long'


def test_opus_registration(api):
    entry = next(x for x in api.get('/api/v1/engines').json()['translators'] if x['id']=='opus-mt')
    assert entry['mode']=='offline' and entry['availability']=='not_checked'


def test_opus_unavailable(api, tmp_path, monkeypatch):
    monkeypatch.setattr(main, 'OPUS_ROOT', tmp_path)
    def no_online(*args):
        pytest.fail('Offline request called Mozhi')
    monkeypatch.setattr(main.mozhi,'translate',no_online)
    r=api.post('/api/v1/translate',json={'text':'Hello world','source':'en','target':'ru','engine':'opus-mt'})
    assert r.status_code==503 and r.json()['detail']['code']=='engine_unavailable'
    assert api.get('/api/v1/health').status_code==200


@pytest.fixture
def opus_service(tmp_path, monkeypatch):
    import importlib.util
    import os
    spec=importlib.util.spec_from_file_location('opus_service',Path(__file__).resolve().parents[2]/'opus-service/opus_service.py')
    service=importlib.util.module_from_spec(spec); spec.loader.exec_module(service)
    # AF_UNIX has a short path limit; use a short temporary directory.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='ot-') as td:
        path=Path(td)/main.REGISTRY.engines['opus-mt'].settings['socket']
        worker=Path(td)/'worker.py'
        worker.write_text('''import json,sys,os,time
r=json.load(sys.stdin)
if r['text']=='long': print(json.dumps({'error':'input_token_limit'}))
elif r['text']=='truncate': print(json.dumps({'error':'output_token_limit'}))
elif r['text']=='timeout': time.sleep(6)
elif r['text']=='crash': sys.exit(1)
else: print(json.dumps({'translation':'Привет' if r['target']=='ru' else 'Hello','details':{'pid':os.getpid(),'model':r['model']}}))
''')
        monkeypatch.setattr(service,'WORKER',worker)
        monkeypatch.setattr(service,'WORKER_TIMEOUT',3)
        monkeypatch.setattr(main,'OPUS_ROOT',path.parent)
        with service.Server(str(path),service.Handler) as server:
            server.engine = main.REGISTRY.engines['opus-mt']
            server.revision = revision(main.REGISTRY, server.engine)
            thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
            try: yield
            finally: server.shutdown(); thread.join()


def test_opus_success_and_process_exit(api, opus_service, monkeypatch):
    import os
    def no_online(*args): pytest.fail('Offline request called Mozhi')
    monkeypatch.setattr(main.mozhi,'translate',no_online)
    for source,target,result in [('en','ru','Привет'),('ru','en','Hello')]:
        response=api.post('/api/v1/translate',json={'text':'hello','source':source,'target':target,'engine':'opus-mt'})
        assert response.status_code==200
        r=response.json(); assert r['translation']==result and r['mode']=='offline' and r['examples']==[]
        with pytest.raises(ProcessLookupError): os.kill(r['details']['pid'],0)


@pytest.mark.parametrize('text,status,code',[('long',422,'input_token_limit'),('truncate',502,'output_token_limit'),('timeout',504,'engine_timeout'),('crash',502,'model_failure')])
def test_opus_errors(api,opus_service,text,status,code):
    r=api.post('/api/v1/translate',json={'text':text,'source':'en','target':'ru','engine':'opus-mt'})
    assert r.status_code==status and r.json()['detail']['code']==code


def test_opus_busy(api):
    assert main.opus.LOCK.acquire(blocking=False)
    try:
        r=api.post('/api/v1/translate',json={'text':'x','source':'en','target':'ru','engine':'opus-mt'})
        assert r.status_code==503 and r.json()['detail']['code']=='engine_busy'
    finally: main.opus.LOCK.release()

@pytest.fixture
def local_upstream(monkeypatch):
    calls=[]
    monkeypatch.setattr(main.heavy,'translate',local_http.translate)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_POST(self):
            payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            calls.append((self.path,payload))
            if self.path=='/nllb':
                text=payload['text']
                result={'result':'Привет' if payload['target']=='rus_Cyrl' else 'Hello'}
            else:
                text=payload['messages'][0]['content'].split('\n\n',1)[1]
                result={'choices':[{'finish_reason':'stop','message':{'content':'Привет' if 'into Russian' in payload['messages'][0]['content'] else 'Hello'}}]}
            status=200
            if text=='empty': result={}
            if text=='length': result={'choices':[{'finish_reason':'length','message':{'content':'partial'}}]}
            if text=='loading': status=503
            if text=='bad_input': status=400
            if text=='redirect': status=302
            self.send_response(status)
            if status==302: self.send_header('Location','http://127.0.0.1:1/')
            self.end_headers(); self.wfile.write(json.dumps(result).encode())
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    t=threading.Thread(target=server.serve_forever,daemon=True); t.start()
    monkeypatch.setattr(local_http,'NLLB_URL',f'http://127.0.0.1:{server.server_port}/nllb')
    monkeypatch.setattr(local_http,'HUNYUAN_URL',f'http://127.0.0.1:{server.server_port}/hunyuan')
    def no_online(*args): pytest.fail('Offline request called Mozhi')
    monkeypatch.setattr(main.mozhi,'translate',no_online)
    try: yield calls
    finally: server.shutdown(); server.server_close(); t.join()

@pytest.mark.parametrize('engine',['nllb-200','hunyuan-mt'])
def test_local_http_success(api,local_upstream,engine):
    for source,target,result in [('en','ru','Привет'),('ru','en','Hello')]:
        r=api.post('/api/v1/translate',json={'text':'test','source':source,'target':target,'engine':engine})
        assert r.status_code==200 and r.json()['translation']==result and r.json()['mode']=='offline'
    if engine=='nllb-200':
        assert local_upstream[0][1]=={'text':'test','source':'eng_Latn','target':'rus_Cyrl'}
        assert local_upstream[1][1]['target']=='eng_Latn'
    else:
        assert local_upstream[0][1]['model']=='hunyuan-mt'
        assert local_upstream[0][1]['messages'][0]['content'].endswith('\n\ntest')
        assert local_upstream[1][1]['messages'][0]['content'].startswith('Translate the following segment into English,')

@pytest.mark.parametrize('engine,text,status,code',[
    ('nllb-200','empty',502,'invalid_engine_response'),
    ('hunyuan-mt','empty',502,'invalid_engine_response'),
    ('hunyuan-mt','length',502,'output_token_limit'),
    ('nllb-200','loading',503,'engine_unavailable'),
    ('hunyuan-mt','bad_input',422,'engine_input_rejected'),
    ('nllb-200','redirect',502,'engine_failure'),
])
def test_local_http_errors(api,local_upstream,engine,text,status,code):
    r=api.post('/api/v1/translate',json={'text':text,'source':'en','target':'ru','engine':engine})
    assert r.status_code==status and r.json()['detail']['code']==code
    assert api.get('/api/v1/health').status_code==200

@pytest.mark.parametrize('engine',['nllb-200','hunyuan-mt','opus-mt'])
def test_global_local_busy(api,engine):
    assert main.LOCAL_LOCK.acquire(blocking=False)
    try:
        r=api.post('/api/v1/translate',json={'text':'x','source':'en','target':'ru','engine':engine})
        assert r.status_code==503 and r.json()['detail']['code']=='engine_busy'
        assert api.get('/api/v1/health').status_code==200
    finally: main.LOCAL_LOCK.release()


def test_local_http_unavailable(api,monkeypatch):
    monkeypatch.setattr(main.heavy,'translate',local_http.translate)
    import socket
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        monkeypatch.setattr(local_http,'NLLB_URL',f'http://127.0.0.1:{sock.getsockname()[1]}/nllb')
        r=api.post('/api/v1/translate',json={'text':'x','source':'en','target':'ru','engine':'nllb-200'})
        assert r.status_code==503 and r.json()['detail']['code']=='engine_unavailable'

@pytest.fixture
def managed_models(monkeypatch):
    import importlib.util, tempfile, socket, os, time
    spec=importlib.util.spec_from_file_location('managed_service',Path(__file__).resolve().parents[2]/'heavy-service/service.py')
    service=importlib.util.module_from_spec(spec); spec.loader.exec_module(service)
    with tempfile.TemporaryDirectory(prefix='otm-') as td:
        root=Path(td); lease=root/'model.lock'; lease.touch()
        monkeypatch.setattr(main.heavy,'ROOT',root)
        worker=root/'fake.py'
        worker.write_text('''import json,sys
from http.server import BaseHTTPRequestHandler,HTTPServer
class H(BaseHTTPRequestHandler):
 def do_GET(self):
  self.send_response(200); self.end_headers(); self.wfile.write(b'{"status":"ok"}')
 def do_POST(self):
  p=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
  text=p.get('text') or p['messages'][0]['content'].split('\\n\\n',1)[1]
  if text=='error': self.send_response(400); self.end_headers(); return
  data={'result':'Привет'} if 'text' in p else {'choices':[{'finish_reason':'stop','message':{'content':'Привет'}}]}
  self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(data).encode())
HTTPServer(('127.0.0.1',int(sys.argv[1])),H).serve_forever()
''')
        models={}; servers=[]; threads=[]
        for engine in (e.id for e in main.REGISTRY.engines.values() if e.managed):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
            model=service.Model(main.REGISTRY,engine,lease,idle=1,mode='on_demand')
            model.command=[sys.executable,str(worker),str(port)]; model.ready_url=f'http://127.0.0.1:{port}/'; model.start_timeout=4
            monkeypatch.setattr(local_http,'NLLB_URL' if model.profile=='nllb-api' else 'HUNYUAN_URL',f'http://127.0.0.1:{port}/translate')
            server=service.Server(str(root/model.definition.settings['socket']),service.Handler); server.model=model
            thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':0.05},daemon=True); thread.start()
            models[engine]=model; servers.append(server); threads.append(thread)
        try: yield models
        finally:
            for server,thread in zip(servers,threads):
                server.shutdown(); thread.join(); server.model.unload(); server.server_close()


def managed_translate(api,engine,text='Hello'):
    return api.post('/api/v1/translate',json={'engine':engine,'source':'en','target':'ru','text':text})


def test_managed_cold_warm_idle(api,managed_models):
    import os,time
    model=managed_models['nllb-200']
    assert model.child is None
    r=managed_translate(api,'nllb-200'); assert r.status_code==200 and r.json()['details']['cold_start'] is True
    pid=model.child.pid
    r=managed_translate(api,'nllb-200'); assert r.status_code==200 and r.json()['details']['cold_start'] is False and model.child.pid==pid
    deadline=time.monotonic()+3
    while model.child is not None and time.monotonic()<deadline: time.sleep(.05)
    assert model.child is None
    with pytest.raises(ProcessLookupError): os.kill(pid,0)


def test_managed_switch_and_unload(api,managed_models):
    import os
    first=managed_models['nllb-200']; second=managed_models['hunyuan-mt']
    assert managed_translate(api,'nllb-200').status_code==200; pid=first.child.pid
    assert managed_translate(api,'hunyuan-mt').status_code==200
    assert first.child is None and second.child is not None
    with pytest.raises(ProcessLookupError): os.kill(pid,0)
    r=api.post('/api/v1/local-models/hunyuan-mt/unload'); assert r.status_code==200 and r.json()['state']=='unloaded' and second.child is None


def test_managed_lease_blocks_direct_load(api,managed_models):
    assert managed_translate(api,'nllb-200').status_code==200
    with pytest.raises(main.opus.EngineError) as e: managed_models['hunyuan-mt'].load()
    assert e.value.code=='engine_busy'


def test_managed_error_unloads(api,managed_models):
    r=managed_translate(api,'nllb-200','error'); assert r.status_code==422 and r.json()['detail']['code']=='engine_input_rejected'
    assert managed_models['nllb-200'].child is None


def test_managed_disabled(api,managed_models):
    model=managed_models['nllb-200']; model.mode='disabled'
    r=managed_translate(api,'nllb-200'); assert r.status_code==503 and r.json()['detail']['code']=='engine_disabled' and model.child is None


def test_managed_status_no_load(api,managed_models):
    r=api.get('/api/v1/local-models'); assert r.status_code==200
    assert all(x['state']=='unloaded' for x in r.json()['models'])
    assert all(m.child is None for m in managed_models.values())


def test_managed_missing(api,tmp_path,monkeypatch):
    monkeypatch.setattr(main.heavy,'ROOT',tmp_path)
    r=managed_translate(api,'nllb-200'); assert r.status_code==503 and r.json()['detail']['code']=='engine_unavailable'
    assert all(x['state']=='unavailable' for x in api.get('/api/v1/local-models').json()['models'])


def test_managed_start_failure(api,managed_models):
    model=managed_models['nllb-200']; model.command=[sys.executable,'-c','raise SystemExit(2)']
    r=managed_translate(api,'nllb-200'); assert r.status_code==503 and r.json()['detail']['code']=='engine_unavailable'
    assert model.child is None and model.lease is None
    assert managed_translate(api,'hunyuan-mt').status_code==200
