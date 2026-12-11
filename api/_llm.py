"""공통 모델 인터페이스: call(messages, schema, timeout, model=None) → JSON 문자열."""
from dataclasses import dataclass
import http.client
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.request


@dataclass(frozen=True)
class Provider:
    name: str
    endpoint: str
    key_env: str
    model: str
    light_model: str


PROVIDERS = {
    'pickle': Provider('pickle', 'https://llm.pcl.kr/v1/chat/completions', 'PICKLE_API_KEY',
                       'openai/gpt-5.4', 'openai/gpt-5.4-mini'),
    'openai': Provider('openai', 'https://api.openai.com/v1/chat/completions', 'OPENAI_API_KEY',
                       'gpt-5.4', 'gpt-5.4-mini'),
}


def load_env(path):
    """로컬 CLI에서 명시한 파일만 읽는다. 서버는 배포 환경변수를 사용한다."""
    path = Path(path)
    allowed = {'LLM_PROVIDER', 'OPENAI_API_KEY', 'PICKLE_API_KEY', 'LLM_MODEL', 'LLM_MODEL_LIGHT'}
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        key, sep, value = line.removeprefix('export ').partition('=')
        if sep and key.strip() in allowed:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            os.environ.setdefault(key.strip(), value)


def provider():
    name = (os.environ.get('LLM_PROVIDER') or 'pickle').strip().lower()
    if name not in PROVIDERS:
        raise ValueError('LLM_PROVIDER 는 pickle 또는 openai 여야 합니다.')
    return PROVIDERS[name]


def model_name(model=None, light=False):
    selected = provider()
    name = model or os.environ.get('LLM_MODEL_LIGHT' if light else 'LLM_MODEL') or (
        selected.light_model if light else selected.model)
    return name.removeprefix('openai/') if selected.name == 'openai' else name


def flat(s, defs=None, strict=False):
    """공통 스키마 정리. 길이는 설명으로 옮기고 실제 길이 검사는 앱에서 한다."""
    defs = s.get('$defs', {}) if defs is None else defs
    if isinstance(s, dict):
        if '$ref' in s:
            rest = {k: v for k, v in s.items() if k != '$ref'}
            return flat({**defs[s['$ref'].split('/')[-1]], **rest}, defs, strict)
        o = {k: flat(v, defs, strict) for k, v in s.items()
             if k not in ('$defs', 'maxLength') and not (strict and k == 'default')}
        if 'maxLength' in s:
            o['description'] = (o.get('description', '') + f" ({s['maxLength']}자 안)").strip()
        if o.get('type') == 'object':
            o.setdefault('additionalProperties', False)
            if strict:
                o['additionalProperties'] = False
                o['required'] = list(o.get('properties', {}))
        return o
    if isinstance(s, list):
        return [flat(v, defs, strict) for v in s]
    return s


def post(body, key, timeout, url=None):
    end = time.monotonic() + timeout
    for attempt in (1, 2):
        req = urllib.request.Request(url or provider().endpoint, data=json.dumps(body).encode(), method='POST',
                                     headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
        try:
            with urllib.request.urlopen(req, timeout=max(1, end - time.monotonic())) as response:
                choice = json.loads(response.read())['choices'][0]
            message = choice['message']
            if message.get('refusal'):
                raise RuntimeError('모델이 응답을 거절했습니다.')
            if choice.get('finish_reason') == 'length':
                raise RuntimeError('모델 응답이 토큰 한도로 중단됐습니다.')
            content = message.get('content')
            if not isinstance(content, str) or not content.strip():
                raise RuntimeError('모델의 응답이 비어 있습니다.')
            return content
        except urllib.error.HTTPError as exc:
            if exc.code not in (502, 503, 504) or attempt == 2 or end - time.monotonic() < 5:
                raise
        except (http.client.RemoteDisconnected, ConnectionResetError):
            if attempt == 2 or end - time.monotonic() < 5:
                raise


def call(messages, schema, timeout, model=None, transport=None):
    selected = provider()
    key = re.sub(r'\s', '', os.environ.get(selected.key_env, ''))
    if not key:
        raise RuntimeError(selected.key_env + ' 가 설정되지 않았습니다.')
    send = transport or post
    direct = selected.name == 'openai'
    body = {'model': model_name(model), 'messages': messages,
            **({'max_completion_tokens': 4096} if direct else {'max_tokens': 1500})}
    structured = {'name': 'mission', 'schema': flat(schema, strict=direct)}
    if direct:
        structured['strict'] = True
    end = time.monotonic() + timeout
    try:
        return send({**body, 'response_format': {'type': 'json_schema', 'json_schema': structured}}, key, timeout)
    except urllib.error.HTTPError as exc:
        if direct or exc.code != 400:
            raise
    # 기존 게이트웨이의 스키마 미지원 시 JSON 모드로 내리는 동작을 유지한다.
    messages = [{**messages[0], 'content': messages[0]['content'] + '\n\n스키마:\n' +
                 json.dumps(schema, ensure_ascii=False)}] + messages[1:]
    return send({**body, 'messages': messages, 'response_format': {'type': 'json_object'}}, key,
                max(1, end - time.monotonic()))
