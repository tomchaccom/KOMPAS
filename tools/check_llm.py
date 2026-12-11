"""모델 설정 확인. --live를 주면 짧은 JSON 응답을 실제 API로 요청한다."""
import argparse
import json
import os
from pathlib import Path
import sys
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'api'))
from _llm import load_env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, default=ROOT / '.env.local')
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--light', action='store_true')
    args = parser.parse_args()
    load_env(args.env_file)
    import _llm
    selected = _llm.provider()
    model = _llm.model_name(light=args.light)
    status = {'provider': selected.name, 'endpoint': selected.endpoint, 'model': model,
              'key_configured': bool(os.environ.get(selected.key_env, '').strip())}
    if not args.live:
        print(json.dumps(status, ensure_ascii=False))
        return
    try:
        content = _llm.call([{'role': 'system', 'content': 'Respond with a JSON object only.'},
                             {'role': 'user', 'content': 'Return ok set to true.'}],
                            {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok']},
                            30, model=model)
        ok = json.loads(content) == {'ok': True}
        status['status'] = 'ok' if ok else 'unexpected_response'
    except urllib.error.HTTPError as exc:
        status.update(status='api_error', http_status=exc.code)
        try:
            error = json.loads(exc.read()).get('error', {})
            status['error_code'] = error.get('code')
        except (ValueError, AttributeError):
            pass
        ok = False
    except (RuntimeError, ValueError, urllib.error.URLError) as exc:
        status.update(status='error', error_type=type(exc).__name__)
        ok = False
    print(json.dumps(status, ensure_ascii=False))
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
