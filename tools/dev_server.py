"""Local slides with live deployed APIs: python3 tools/dev_server.py --port 8125."""
import argparse
import http.client
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
API_HOST = 'cut-check-lilac.vercel.app'


class Handler(SimpleHTTPRequestHandler):
    def do_POST(self):
        path = urlsplit(self.path)
        if not path.path.startswith('/api/'):
            self.send_error(404)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 <= size <= 1_048_576:
                raise ValueError()
        except ValueError:
            self.send_error(400, 'Invalid request size')
            return
        body = self.rfile.read(size)
        headers = {key: self.headers[key] for key in ('Content-Type', 'Accept', 'Authorization')
                   if key in self.headers}
        conn = http.client.HTTPSConnection(API_HOST, timeout=75)
        started = False
        try:
            conn.request('POST', path.path + ('?' + path.query if path.query else ''), body, headers)
            response = conn.getresponse()
            self.send_response(response.status)
            self.send_header('Content-Type', response.getheader('Content-Type', 'application/json'))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            started = True
            while chunk := response.read1(8192):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (OSError, http.client.HTTPException):
            if not started:
                data = json.dumps({'error': '배포 서버에 연결하지 못했어요.'}, ensure_ascii=False).encode()
                self.send_response(502)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.end_headers()
                self.wfile.write(data)
        finally:
            conn.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8125)
    parser.add_argument('--directory', type=Path, default=ROOT)
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), partial(Handler, directory=str(args.directory)))
    print(f'Local: http://localhost:{args.port}/slide3.html#9 → API: https://{API_HOST}', flush=True)
    server.serve_forever()
