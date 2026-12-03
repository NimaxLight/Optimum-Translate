"""Local Unix-socket supervisor. At most one model process at a time."""
import errno
import json
import os
import socket
import socketserver
import stat
import subprocess
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

SOCKET = Path('/run/optimum-opus/opus.sock')
WORKER = Path(__file__).with_name('worker.py')
MAX_BODY = 16384
WORKER_TIMEOUT = 25
ERRORS = {
    'unsupported_direction': (422, 'Unsupported language direction.'),
    'input_token_limit': (422, 'OPUS-MT input exceeds 512 tokens.'),
    'output_token_limit': (502, 'OPUS-MT output may be truncated.'),
    'empty_translation': (502, 'OPUS-MT returned empty translation.'),
    'model_unavailable': (503, 'OPUS-MT model is missing.'),
    'model_failure': (502, 'OPUS-MT process failed.'),
    'engine_timeout': (504, 'OPUS-MT process timed out.'),
}


def run_worker(req):
    try:
        proc = subprocess.run([sys.executable, str(WORKER)], input=json.dumps(req, ensure_ascii=False).encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=WORKER_TIMEOUT, check=True)
        result = json.loads(proc.stdout)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except subprocess.TimeoutExpired:
        return {'error': 'engine_timeout'}
    except (OSError, ValueError, subprocess.CalledProcessError):
        return {'error': 'model_failure'}


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, *args):
        pass

    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/health':
            self.send_json(200, {'status': 'ok'})
        else:
            self.send_json(404, {'error': 'not_found'})

    def do_POST(self):
        if self.path != '/translate':
            return self.send_json(404, {'error': 'not_found'})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_BODY:
                raise ValueError()
            req = json.loads(self.rfile.read(size))
            if not isinstance(req, dict) or set(req) != {'source', 'target', 'text'}:
                raise ValueError()
            if (req['source'], req['target']) not in (('en','ru'),('ru','en')):
                raise ValueError()
            if not isinstance(req['text'], str) or not req['text'].strip() or len(req['text']) > 1500:
                raise ValueError()
        except (ValueError, UnicodeError, TimeoutError):
            return self.send_json(422, {'error': 'invalid_request', 'message': 'Invalid OPUS-MT request.'})
        result = run_worker(req)
        if 'error' in result:
            code = result['error']
            if not isinstance(code, str) or code not in ERRORS:
                code = 'model_failure'
            status, message = ERRORS[code]
            return self.send_json(status, {'error': code, 'message': message})
        if not isinstance(result.get('translation'), str) or not result['translation'].strip():
            return self.send_json(502, {'error': 'model_failure', 'message': 'Invalid worker response.'})
        self.send_json(200, result)


class Server(socketserver.UnixStreamServer):
    request_queue_size = 4
    def handle_error(self, request, client_address):
        # Client disconnects and timeouts must not log request content.
        pass


def main():
    os.umask(0o077)
    if SOCKET.exists() or SOCKET.is_symlink():
        if not stat.S_ISSOCK(SOCKET.lstat().st_mode):
            raise RuntimeError('Refusing to overwrite non-socket path')
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(1)
            try:
                probe.connect(str(SOCKET))
            except OSError as exc:
                if exc.errno not in (errno.ECONNREFUSED, errno.ENOENT):
                    raise
                SOCKET.unlink(missing_ok=True)
            else:
                raise RuntimeError('OPUS-MT socket is already active')
    with Server(str(SOCKET), Handler) as server:
        os.chmod(SOCKET, 0o600)
        print('OPUS-MT supervisor ready (Unix socket; network disabled by Compose)', flush=True)
        try:
            server.serve_forever()
        finally:
            SOCKET.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
