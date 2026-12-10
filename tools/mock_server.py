"""Local UI preview: python3 tools/mock_server.py --port 8123.

Serves repository files and mock generation responses. No AI calls or persistence.
"""
import argparse
import json
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control', 'no-store, max-age=0')
        super().end_headers()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ('/api/mission-steps', '/api/generate-mission'):
            self.send_error(404, 'Mock endpoint not supported')
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 65536:
                raise ValueError('Invalid request size')
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError('Expected object')
        except (ValueError, UnicodeError):
            self.send_error(400, 'Invalid JSON request')
            return
        result = {'mock': True, 'message': 'Mock 응답을 받았어요. 실제 문제는 생성하거나 저장하지 않았어요.'}
        action = body.get('action')
        if action == 'quota':
            result['disabled'] = False
        elif action == 'examples':
            detail = str(body.get('typeDetail') or '선택한 개념')[:80]
            result['examples'] = [
                {'title': '간식 확인 (샘플)', 'situation': '학생들의 간식 정보를 확인하는 상황이에요.', 'why': detail + '을 연습하는 샘플 스토리예요.'},
                {'title': '급식표 확인 (샘플)', 'situation': '요일별 급식 정보를 확인하는 상황이에요.', 'why': detail + '을 연습하는 샘플 스토리예요.'},
            ]
        stream = 'text/event-stream' in self.headers.get('Accept', '')
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8' if stream else 'application/json; charset=utf-8')
        self.end_headers()
        try:
            if stream:
                for code, msg in [('start', 'Mock 서버에 연결했어요.'), ('draft', '샘플 응답을 준비하는 중이에요.'), ('review', '실제 생성 없이 응답을 마무리해요.')]:
                    event = json.dumps({'code': code, 'msg': msg}, ensure_ascii=False)
                    self.wfile.write(f'event: step\ndata: {event}\n\n'.encode())
                    self.wfile.flush()
                    time.sleep(0.35)
                event = json.dumps({'status': 200, 'body': result}, ensure_ascii=False)
                self.wfile.write(f'event: result\ndata: {event}\n\n'.encode())
            else:
                self.wfile.write(json.dumps(result, ensure_ascii=False).encode())
        except (BrokenPipeError, ConnectionResetError):
            pass


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8123)
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), partial(Handler, directory=str(ROOT)))
    print(f'Mock preview: http://localhost:{args.port}/teacher.html', flush=True)
    server.serve_forever()
