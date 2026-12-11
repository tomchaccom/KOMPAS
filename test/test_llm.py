"""공통 모델 인터페이스 — 외부 호출은 가짜로 대체한다.

uv run --with-requirements requirements.txt python test/test_llm.py
"""
import io
import json
import os
import sys
import tempfile
from pathlib import Path
import urllib.error
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), 'api'))
import _llm

fail = 0


def t(name, condition):
    global fail
    print(('  ok  ' if condition else '  FAIL ') + name)
    fail += not condition


def raises(fn, cls):
    try:
        fn()
    except cls:
        return True
    return False


MESSAGES = [{'role': 'system', 'content': 'JSON 하나만 응답한다.'}, {'role': 'user', 'content': 'ok를 true로 응답한다.'}]
SCHEMA = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok']}

with patch.dict(os.environ, {}, clear=True):
    t('기본 공급자는 기존 게이트웨이', _llm.provider().name == 'pickle')
    t('기존 기본 모델 이름 유지', _llm.model_name() == 'openai/gpt-5.4')
    t('기존 가벼운 모델 이름 유지', _llm.model_name(light=True) == 'openai/gpt-5.4-mini')
    t('키 없으면 네트워크 호출 전에 설정 오류', raises(lambda: _llm.call(MESSAGES, SCHEMA, 10), RuntimeError))

seen = []


def send(body, key, timeout):
    seen.append((body, key, timeout))
    return '{"ok":true}'


with patch.dict(os.environ, {'LLM_PROVIDER': 'openai', 'OPENAI_API_KEY': 'direct-key', 'PICKLE_API_KEY': 'gateway-key'}, clear=True):
    t('OpenAI 공식 주소 선택', _llm.provider().endpoint == 'https://api.openai.com/v1/chat/completions')
    t('OpenAI 기본 모델은 공급자 접두어가 없다', _llm.model_name() == 'gpt-5.4' and _llm.model_name(light=True) == 'gpt-5.4-mini')
    t('기존 모델 이름을 넘겨도 OpenAI 이름으로 변환', _llm.model_name('openai/gpt-5.4') == 'gpt-5.4')
    result = _llm.call(MESSAGES, SCHEMA, 10, transport=send)
    body, key, timeout = seen[-1]
    t('OpenAI 키를 선택하고 게이트웨이 키는 사용하지 않는다', key == 'direct-key')
    t('공통 인터페이스가 JSON 문자열을 반환', result == '{"ok":true}')
    t('OpenAI 토큰 파라미터 사용', body.get('max_completion_tokens') == 4096 and 'max_tokens' not in body)
    t('OpenAI structured outputs는 strict', body['response_format']['json_schema']['strict'] is True)
    t('원래 메시지·스키마를 수정하지 않는다', MESSAGES[0]['content'] == 'JSON 하나만 응답한다.' and 'additionalProperties' not in SCHEMA)
    with patch.dict(os.environ, {'LLM_MODEL': 'openai/custom-model', 'LLM_MODEL_LIGHT': 'openai/custom-light'}):
        t('기본·경량 모델을 각각 설정 가능', _llm.model_name() == 'custom-model' and _llm.model_name(light=True) == 'custom-light')

with patch.dict(os.environ, {'LLM_PROVIDER': 'openai', 'PICKLE_API_KEY': 'gateway-key'}, clear=True):
    t('OpenAI 키가 없을 때 게이트웨이 키로 대신 호출하지 않는다', raises(lambda: _llm.call(MESSAGES, SCHEMA, 10, transport=send), RuntimeError))
with patch.dict(os.environ, {'LLM_PROVIDER': 'unknown'}, clear=True):
    t('모르는 공급자는 명확히 거절', raises(_llm.provider, ValueError))

attempts = []


def unsupported(body, key, timeout):
    attempts.append(body)
    if len(attempts) == 1:
        raise urllib.error.HTTPError('test', 400, 'bad schema', {}, None)
    return '{}'


with patch.dict(os.environ, {'PICKLE_API_KEY': 'gateway-key'}, clear=True):
    _llm.call(MESSAGES, SCHEMA, 10, transport=unsupported)
    t('기존 게이트웨이의 JSON 모드 폴백 유지', len(attempts) == 2 and attempts[1]['response_format'] == {'type': 'json_object'})
    t('게이트웨이 토큰 파라미터 유지', attempts[0].get('max_tokens') == 1500 and 'max_completion_tokens' not in attempts[0])
attempts.clear()
with patch.dict(os.environ, {'LLM_PROVIDER': 'openai', 'OPENAI_API_KEY': 'direct-key'}, clear=True):
    t('OpenAI 400은 숨기지 않고 호출자에게 전달', raises(lambda: _llm.call(MESSAGES, SCHEMA, 10, transport=unsupported), urllib.error.HTTPError)
      and len(attempts) == 1)

optional = {'type': 'object', 'properties': {'label': {'type': 'string', 'default': '이름'}}}
strict = _llm.flat(optional, strict=True)
t('OpenAI strict에서 모든 속성이 필수이고 객체가 닫힌다', strict['required'] == ['label'] and strict['additionalProperties'] is False)
t('OpenAI 스키마의 default를 제거', 'default' not in strict['properties']['label'])
t('게이트웨이 스키마는 기존 선택 속성을 유지', 'required' not in _llm.flat(optional))

requests = []
reply = {'choices': [{'message': {'content': '{"ok":true}'}, 'finish_reason': 'stop'}]}


def urlopen(req, timeout):
    requests.append(req)
    return io.BytesIO(json.dumps(reply).encode())


with patch.dict(os.environ, {'LLM_PROVIDER': 'openai', 'OPENAI_API_KEY': 'direct-key'}, clear=True), patch.object(_llm.urllib.request, 'urlopen', urlopen):
    _llm.call(MESSAGES, SCHEMA, 10)
    t('실제 전송 경로도 OpenAI 공식 주소', requests[-1].full_url == 'https://api.openai.com/v1/chat/completions')
    t('Bearer 헤더에 선택한 키 전달', requests[-1].get_header('Authorization') == 'Bearer direct-key')
    reply['choices'][0]['finish_reason'] = 'length'
    t('토큰 한도로 잘린 응답을 정상 결과로 쓰지 않는다', raises(lambda: _llm.call(MESSAGES, SCHEMA, 10), RuntimeError))
    reply['choices'][0] = {'message': {'refusal': 'no', 'content': None}, 'finish_reason': 'stop'}
    t('거절 응답 처리', raises(lambda: _llm.call(MESSAGES, SCHEMA, 10), RuntimeError))
    reply['choices'][0] = {'message': {'content': ''}, 'finish_reason': 'stop'}
    t('빈 응답 처리', raises(lambda: _llm.call(MESSAGES, SCHEMA, 10), RuntimeError))

with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'LLM_MODEL': 'existing-model'}, clear=True):
    config = Path(temp) / '.env.local'
    config.write_text('LLM_PROVIDER=openai\nOPENAI_API_KEY="direct-key"\nLLM_MODEL=other-model\nUNRELATED=ignore\n')
    _llm.load_env(config)
    t('명시한 파일에서 공급자와 키를 읽는다', _llm.provider().name == 'openai' and os.environ['OPENAI_API_KEY'] == 'direct-key')
    t('기존 프로세스 환경변수는 덮어쓰지 않는다', os.environ['LLM_MODEL'] == 'existing-model')
    t('모델 설정 외의 환경변수는 읽지 않는다', 'UNRELATED' not in os.environ)

with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {}, clear=True):
    config = Path(temp) / '.env.local'
    config.write_text('LLM_PROVIDER=openai\nOPENAI_API_KEY=direct-key\nLLM_MODEL=openai/gpt-5.4\nLLM_MODEL_LIGHT=openai/gpt-5.4-mini\n')
    import eval_story_types
    eval_story_types.load_key(config)
    t('생성 평가 도구도 OpenAI 주소와 모델로 전환', eval_story_types._generate.API_URL == 'https://api.openai.com/v1/chat/completions'
      and eval_story_types._generate.MODEL == 'gpt-5.4' and eval_story_types._steps.MINI == 'gpt-5.4-mini')

print('\n' + (f'FAIL {fail}' if fail else 'ALL PASS'))
sys.exit(bool(fail))
