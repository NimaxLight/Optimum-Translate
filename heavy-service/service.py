"""One isolated model child, a private Unix HTTP API, and idle eviction."""
import errno
import fcntl
import json
import os
import signal
import socket
import socketserver
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import local_http
from opus import EngineError

ENGINE = os.environ.get('MODEL_ENGINE', '')
IDLE = int(os.environ.get('MODEL_IDLE_SECONDS', '60'))
MODE = os.environ.get('MODEL_MODE', 'on_demand')
ROOT = Path('/run/optimum-heavy')
LOCKFILE = ROOT / 'model.lock'
MAX_BODY = 16384


def settings(engine):
    if engine == 'nllb-200':
        return ([sys.executable, '-c', 'from server import main; main()'],
                'http://127.0.0.1:49494/', 35)
    if engine == 'hunyuan-mt':
        return (['/app/llama-server', '--model', '/models/HY-MT1.5-1.8B-Q4_K_M.gguf',
                 '--alias', 'hunyuan-mt', '--host', '127.0.0.1', '--port', '8080',
                 '--threads', '2', '--threads-batch', '2', '--ctx-size', '2048',
                 '--batch-size', '256', '--ubatch-size', '128', '--parallel', '1',
                 '--n-gpu-layers', '0', '--temp', '0.7', '--top-k', '20', '--top-p', '0.6',
                 '--repeat-penalty', '1.05', '--no-warmup', '--sleep-idle-seconds', '-1'],
                'http://127.0.0.1:8080/health', 45)
    raise ValueError('Unknown engine')


class Model:
    def __init__(self, engine, lockfile=LOCKFILE, idle=IDLE, mode=MODE):
        self.engine = engine
        self.command, self.ready_url, self.start_timeout = settings(engine)
        self.lockfile = lockfile
        self.idle, self.mode = idle, mode
        self.child = None
        self.lease = None
        self.last = None
        self.phase = 'unloaded'

    def status(self):
        self.expire()
        return {'engine': self.engine, 'mode': self.mode,
                'state': 'disabled' if self.mode == 'disabled' else self.phase,
                'idle_seconds': self.idle}

    def expire(self):
        if self.child is not None and (self.child.poll() is not None or
                (self.last is not None and time.monotonic() - self.last >= self.idle)):
            self.unload()

    def unload(self):
        child = self.child
        if child is not None:
            # Kill the process group, not only its leader; retain lease until reaped.
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                pass
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait(timeout=5)
            self.child = None
            print(f'{self.engine}: child unloaded', flush=True)
        if self.lease is not None:
            self.lease.close()
            self.lease = None
        self.last = None
        self.phase = 'unloaded'

    def ready(self):
        try:
            with local_http.OPENER.open(self.ready_url, timeout=1) as r:
                if self.engine == 'hunyuan-mt':
                    return json.loads(r.read(4096)).get('status') == 'ok'
                return 200 <= r.status < 300
        except urllib.error.HTTPError as e:
            status = e.code
            e.close()
            # NLLB has no required root endpoint: an HTTP 404 indicates its HTTP
            # server is accepting requests. Final readiness is the actual POST.
            return self.engine == 'nllb-200' and status in (301,302,307,308,404,405)
        except (OSError, ValueError, AttributeError):
            return False

    def load(self):
        if self.mode == 'disabled':
            raise EngineError(503, 'engine_disabled', 'Local model is disabled.')
        self.expire()
        if self.child is not None:
            return False
        self.lease = open(self.lockfile, 'r+b')
        try:
            fcntl.flock(self.lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lease.close(); self.lease = None
            raise EngineError(503, 'engine_busy', 'Another heavy model is loaded.') from None
        try:
            self.phase = 'loading'
            self.child = subprocess.Popen(self.command, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                          start_new_session=True, pass_fds=(self.lease.fileno(),))
            print(f'{self.engine}: child started', flush=True)
            deadline = time.monotonic() + self.start_timeout
            while time.monotonic() < deadline:
                if self.child.poll() is not None:
                    print(f'{self.engine}: child exited ({self.child.returncode})', flush=True)
                    raise EngineError(503, 'engine_unavailable', 'Model process failed to start.')
                if self.ready():
                    self.phase = 'loaded'
                    return True
                time.sleep(0.15)
            raise EngineError(504, 'engine_timeout', 'Model startup timed out.')
        except BaseException:
            self.unload()
            raise

    def translate(self, req):
        start = time.perf_counter()
        cold = self.load()
        load_ms = round((time.perf_counter()-start)*1000,3) if cold else 0
        self.last = None
        try:
            result = local_http.translate(self.engine, req['source'], req['target'], req['text'])
        except BaseException:
            # No background inference survives an errored or timed-out request.
            self.unload()
            raise
        self.last = time.monotonic()
        result['details'].update(cold_start=cold, model_load_ms=load_ms,
                                 lifecycle='on_demand', idle_seconds=self.idle)
        return result


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, *args):
        pass

    def send_json(self, status, data):
        raw = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw)))
        self.send_header('Cache-Control','no-store')
        self.end_headers(); self.wfile.write(raw)

    def do_GET(self):
        if self.path == '/status':
            self.send_json(200,self.server.model.status())
        else:
            self.send_json(404,{'error':'not_found'})

    def do_POST(self):
        model = self.server.model
        if self.path == '/unload':
            model.unload()
            return self.send_json(200,model.status())
        if self.path != '/translate':
            return self.send_json(404,{'error':'not_found'})
        try:
            size = int(self.headers.get('Content-Length','0'))
            if not 0 < size <= MAX_BODY:
                raise ValueError()
            req = json.loads(self.rfile.read(size))
            if not isinstance(req,dict) or set(req) != {'source','target','text'}:
                raise ValueError()
            if (req['source'],req['target']) not in (('en','ru'),('ru','en')):
                raise ValueError()
            if not isinstance(req['text'],str) or not req['text'].strip() or len(req['text']) > 1500:
                raise ValueError()
        except (ValueError,UnicodeError,TimeoutError):
            return self.send_json(422,{'error':'invalid_request'})
        try:
            result = model.translate(req)
        except EngineError as e:
            return self.send_json(e.status,{'error':e.code})
        except (OSError,ValueError,subprocess.SubprocessError):
            model.unload()
            return self.send_json(502,{'error':'model_failure'})
        self.send_json(200,result)


class Server(socketserver.UnixStreamServer):
    request_queue_size = 4
    def service_actions(self):
        self.model.expire()
    def handle_error(self,*args):
        pass


def main():
    if MODE not in ('disabled','on_demand') or not 1 <= IDLE <= 3600:
        raise ValueError('Invalid lifecycle settings')
    os.umask(0o007)
    local_http.NLLB_URL = 'http://127.0.0.1:49494/api/translator'
    local_http.HUNYUAN_URL = 'http://127.0.0.1:8080/v1/chat/completions'
    path = ROOT / f'{ENGINE}.sock'
    model = Model(ENGINE)
    if path.exists() or path.is_symlink():
        if not stat.S_ISSOCK(path.lstat().st_mode):
            raise RuntimeError('Refusing to overwrite non-socket path')
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(1)
            try:
                probe.connect(str(path))
            except OSError as exc:
                if exc.errno not in (errno.ECONNREFUSED,errno.ENOENT): raise
                path.unlink(missing_ok=True)
            else:
                raise RuntimeError('Socket already active')
    def terminate(*args):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM,terminate)
    signal.signal(signal.SIGINT,terminate)
    with Server(str(path), Handler) as server:
        server.model = model
        os.chmod(path,0o660)
        print(f'{ENGINE}: supervisor ready',flush=True)
        try:
            server.serve_forever(poll_interval=0.25)
        finally:
            try: model.unload()
            finally: path.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
