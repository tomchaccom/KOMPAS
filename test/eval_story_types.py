"""실제 API로 교사 화면의 모든 세부 유형을 생성하고 실행·별도 풀이를 비교한다.

uv run --with-requirements requirements.txt python test/eval_story_types.py --key-file /path/to/.env
결과: docs/eval-story-types.json, docs/eval-story-types.html
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import html
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error

import eval_stepwise as engine

ROOT = Path(engine.ROOT)
sys.path.insert(0, str(ROOT / 'api'))
import _generate
import _steps
import _llm


def load_key(path):
    if path:
        _llm.load_env(path)
    key_env = _llm.provider().key_env
    if not os.environ.get(key_env, '').strip():
        raise SystemExit(key_env + '가 없습니다. --key-file 또는 환경변수로 설정하세요.')
    _generate.MODEL = _llm.model_name()
    _generate.API_URL = _llm.provider().endpoint
    _steps.MINI = _llm.model_name(light=True)


def cases():
    js = "global.window=global;require('./js/core/codemission.js');console.log(JSON.stringify(CC.codemission.TYPES))"
    groups = json.loads(subprocess.check_output(['node', '-e', js], cwd=ROOT, text=True))
    return [{'id': f"{g['id']}-{i + 1}", 'group': g['label'], 'type': label,
             'concept': concept, 'detail': f"{g['label']} · {label}"}
            for g in groups for i, (label, concept) in enumerate(g['items'])]


def evaluate(case):
    result = {**case, 'calls': [], 'rounds': [],
              'prompt_sha256': hashlib.sha256((_steps.EX_SYSTEM + _steps.BUILD_SYSTEM +
                                               json.dumps(_steps.TYPE_NEED, ensure_ascii=False)).encode()).hexdigest()}
    start = time.monotonic()
    phase = ['examples']

    def call(messages, schema, timeout):
        model = _steps.MINI if phase[0] in ('examples', 'solve') else _generate.MODEL
        t0 = time.monotonic()
        record = {'phase': phase[0], 'model': model}
        if phase[0] == 'build' and len(messages) > 2:
            record['retry_feedback'] = messages[-1]['content']
        try:
            raw = _generate.pickle_llm(messages, schema, timeout, model=model)
            record['status'] = 'ok'
            record['raw'] = raw
            return raw
        except Exception as exc:
            record['status'] = type(exc).__name__
            if isinstance(exc, urllib.error.HTTPError):
                record['http_status'] = exc.code
                try:
                    error = json.loads(exc.read()).get('error', {})
                    if isinstance(error, dict):
                        record['error_code'] = error.get('code')
                except (ValueError, AttributeError):
                    pass
            raise
        finally:
            record['seconds'] = round(time.monotonic() - t0, 2)
            result['calls'].append(record)

    try:
        if isinstance(case.get('example'), dict):
            result['examples'] = [case['example']]
            result['selected'] = case['example']
        else:
            result['examples'] = _steps.examples(case['concept'], None, [], call,
                                                 type_detail=case['detail'])['examples']
            result['selected'] = result['examples'][case.get('sample', 0) % len(result['examples'])]
        phase[0] = 'build'
        problems = case.get('problems') or []
        for _ in range(2):
            draft = _steps.build(case['concept'], result['selected'], '', None, problems,
                                 call, type_detail=case['detail'])['draft']
            runs, uses = engine.run_all(draft)
            problems = engine.node(op='check', draft=draft, runs=runs, uses=uses)
            result['rounds'].append({'draft': draft, 'runs': runs, 'uses': uses, 'problems': problems})
            if not problems:
                break
            problems = [p['msg'] for p in problems]
        result.update(draft=draft, runs=runs, valid=not problems)
        phase[0] = 'solve'
        try:
            code = _steps.solve(draft['situation'], draft['brief'], draft['inputs'], call)['code']
            solved = [engine.py(engine.node(op='line', draft=draft, v=x['v']) + '\n' + code)
                      for x in draft['inputs']]
            result['solve'] = {'code': code, 'runs': solved,
                               'same': all(not a['error'] and not b['error']
                                           and a['output'].strip() == b['output'].strip()
                                           for a, b in zip(runs, solved))}
        except Exception as exc:
            result['solve'] = {'error': str(exc), 'same': False}
    except Exception as exc:
        result.update(error=str(exc), reasons=getattr(exc, 'reasons', None), valid=False)
    result['seconds'] = round(time.monotonic() - start, 2)
    blocked = next((c['error_code'] for c in result['calls'] if c.get('error_code') in
                    ('credit_exhausted', 'insufficient_quota', 'billing_hard_limit_reached')), None)
    if blocked:
        result['blocked'] = blocked
    return result


def save(results, total):
    generated = sum('draft' in r for r in results)
    valid = sum(r['valid'] for r in results)
    matched = sum(r['valid'] and r.get('solve', {}).get('same', False) for r in results)
    meta = {'date': datetime.now().astimezone().isoformat(), 'total': total,
            'selection': '각 세부 유형에서 제안된 첫 소재를 선택',
            'models': {'examples_solve': _steps.MINI, 'build': _generate.MODEL},
            'summary': {'generated': generated, 'valid': valid, 'valid_and_matched': matched,
                        'llm_calls': sum(len(r['calls']) for r in results)},
            'results': results}
    (ROOT / 'docs/eval-story-types.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    esc = lambda s: html.escape(str(s))
    parts = ['<!doctype html><meta charset="utf-8"><title>유형별 문제 생성 결과</title>',
             '<style>body{font:16px/1.7 system-ui;max-width:1000px;margin:40px auto;padding:0 24px}',
             'article{border-top:1px solid #ccc;padding:20px 0}pre{white-space:pre-wrap;background:#f5f5f5;padding:12px}',
             'table{border-collapse:collapse;width:100%}td,th{text-align:left;border:1px solid #ddd;padding:8px}</style>',
             '<h1>유형별 문제 생성 결과</h1>',
             f'<p>{len(results)}/{total}개 평가. 모델: 소재·별도 풀이 {esc(_steps.MINI)}, 문제 생성 {esc(_generate.MODEL)}.</p>',
             f'<p>생성 성공 {generated}개 · 생성·실행 검사 통과 {valid}개 · 검사 통과 및 별도 풀이 일치 {matched}개.</p>',
             '<p>각 세부 유형에서 첫 제안 소재를 선택했습니다. 실행 검사는 로컬 Python에서 수행했습니다. '
             '자동 검사 통과는 이야기의 자연스러움이나 세부 유형 적합성을 보장하지 않습니다. '
             '이야기 평가는 아래 내용 검토 의견을 함께 읽어 주세요. 이전 프롬프트와 같은 문제로 비교한 실험은 아닙니다.</p>',
             '<table><tr><th>유형</th><th>제목</th><th>자동 확인</th><th>내용 검토</th></tr>']
    for r in results:
        status = '통과·일치' if r['valid'] and r.get('solve', {}).get('same') else '확인 필요'
        parts.append(f"<tr><td><a href=\"#{esc(r['id'])}\">{esc(r['detail'])}</a></td>"
                     f"<td>{esc(r.get('draft', {}).get('title', '생성 실패'))}</td><td>{status}</td>"
                     f"<td>{esc(r.get('review', '미검토'))}</td></tr>")
    parts.append('</table>')
    for r in results:
        parts.append(f"<article id=\"{esc(r['id'])}\"><h2>{esc(r['detail'])}</h2>")
        parts.append(f"<p>생성·실행: {'통과' if r['valid'] else '실패'} · 별도 풀이: "
                     f"{'일치' if r.get('solve', {}).get('same') else '미확인 또는 불일치'} · {r['seconds']}초</p>")
        if r.get('review'):
            parts.append('<p><b>내용 검토:</b> ' + esc(r['review']) + '</p>')
        if 'draft' in r:
            d = r['draft']
            parts.append(f"<h3>{esc(d['title'])}</h3><p>{esc(d['situation'])}</p><p><b>{esc(d['brief'])}</b></p>")
            parts.append('<table><tr><th>입력</th><th>값</th><th>실행 결과</th></tr>')
            for x, run in zip(d['inputs'], r['runs']):
                parts.append(f"<tr><td>{esc(x['name'])}</td><td><code>{esc(x['v'])}</code></td>"
                             f"<td>{esc(run['error'] or run['output'].strip())}</td></tr>")
            parts.append('</table><details><summary>풀이와 검사 기록</summary><pre>' +
                         esc(json.dumps({'solution': d['solution'], 'solve': r.get('solve'),
                                         'problems': r['rounds'][-1]['problems']}, ensure_ascii=False, indent=2)) + '</pre></details>')
        if r.get('error'):
            parts.append('<pre>' + esc(json.dumps({'error': r['error'], 'reasons': r.get('reasons')}, ensure_ascii=False)) + '</pre>')
            raw = next((c.get('raw') for c in reversed(r['calls']) if c['phase'] == 'build' and c.get('raw')), None)
            if raw:
                parts.append('<details><summary>검사에서 거절된 AI 초안</summary><pre>' + esc(raw) + '</pre></details>')
        parts.append('</article>')
    (ROOT / 'docs/eval-story-types.html').write_text('\n'.join(parts))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--key-file')
    parser.add_argument('--only', help='평가할 세부 유형 ID, 쉼표 구분')
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--resume', action='store_true', help='기존 결과를 보존하고 선택한 유형만 다시 평가')
    args = parser.parse_args()
    load_key(args.key_file)
    all_cases = cases()
    selected = all_cases
    if args.only:
        selected = [c for c in selected if c['id'] in args.only.split(',')]
        if not selected:
            raise SystemExit('일치하는 세부 유형이 없습니다.')
    order = {c['id']: i for i, c in enumerate(all_cases)}
    with tempfile.TemporaryDirectory(prefix='kompas-story-eval-') as temp:
        engine.OUT = temp
        engine.TIMEOUT[0] = engine.node(op='timeout')
        result_path = ROOT / 'docs/eval-story-types.json'
        results = json.loads(result_path.read_text())['results'] if args.resume and result_path.exists() else []
        completed = 0
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(evaluate, case) for case in selected]
            for future in as_completed(futures):
                result = future.result()
                completed += 1
                old = next((r for r in results if r['id'] == result['id']), None)
                if old:
                    result['previous'] = old
                    results.remove(old)
                results.append(result)
                results.sort(key=lambda r: order[r['id']])
                save(results, len(all_cases) if args.resume else len(selected))
                print(json.dumps({'done': completed, 'total': len(selected), 'type': result['detail'],
                                  'valid': result['valid'], 'same': result.get('solve', {}).get('same'),
                                  'error': result.get('error')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
