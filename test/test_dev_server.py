"""python3 test/test_dev_server.py — 로컬 시연 API 전달, 외부 호출 없음."""
import http.client
import io
from pathlib import Path
import sys
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import dev_server

fail = 0


def t(name, condition):
    global fail
    print(('  ok  ' if condition else '  FAIL ') + name)
    fail += not condition


seen = []


class Upstream:
    def __init__(self, host, timeout):
        self.host = host

    def request(self, method, path, body, headers):
        seen.append((self.host, method, path, body, headers))

    def getresponse(self):
        response = io.BytesIO(b'event: result\ndata: {"status":401}\n\n')
        response.status = 401
        response.getheader = lambda key, default=None: 'text/event-stream'
        return response

    def close(self):
        pass


server = dev_server.ThreadingHTTPServer(('127.0.0.1', 0), dev_server.Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    with patch.object(dev_server.http.client, 'HTTPSConnection', Upstream):
        conn = http.client.HTTPConnection('127.0.0.1', server.server_port)
        conn.request('POST', '/api/mission-steps?demo=1', b'{"action":"examples"}',
                     {'Authorization': 'Bearer test-token', 'Accept': 'text/event-stream',
                      'Content-Type': 'application/json', 'Cookie': 'local-only=1'})
        response = conn.getresponse()
        t('배포 서버의 상태·SSE 본문을 유지', response.status == 401
          and response.getheader('Content-Type') == 'text/event-stream'
          and response.read() == b'event: result\ndata: {"status":401}\n\n')
        host, method, path, body, headers = seen[-1]
        t('고정된 KOMPAS 서버로 요청 경로·본문·로그인 토큰 전달',
          host == dev_server.API_HOST and method == 'POST' and path == '/api/mission-steps?demo=1'
          and body == b'{"action":"examples"}' and headers['Authorization'] == 'Bearer test-token')
        t('로컬 쿠키는 전송하지 않는다', 'Cookie' not in headers)
        conn.close()
        conn = http.client.HTTPConnection('127.0.0.1', server.server_port)
        conn.request('POST', '/teacher.html', b'{}')
        response = conn.getresponse()
        t('API 밖의 POST는 전달하지 않는다', response.status == 404 and len(seen) == 1)
        response.read()
        conn.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join()

sys.exit(bool(fail))
