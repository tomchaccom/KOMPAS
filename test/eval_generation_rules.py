"""유형별 반복 생성과 룰 적용 후 새 표본 평가. 기존 보고서는 보존한다.

uv run --with-requirements requirements.txt python test/eval_generation_rules.py collect --key-file /path/.env
uv run --with-requirements requirements.txt python test/eval_generation_rules.py verify --key-file /path/.env
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import hashlib
import json
import re
import tempfile

import eval_story_types as evaluation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['collect', 'verify'])
    parser.add_argument('--key-file')
    parser.add_argument('--samples', type=int)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--only', default='')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--tag', default='', help='기존 결과를 보존할 별도 결과 이름')
    parser.add_argument('--retry-errors', action='store_true', help='--resume와 함께 API 오류가 난 표본만 다시 시도')
    parser.add_argument('--retry-rules', action='store_true', help='새 룰에 걸리는 기존 최종 초안만 다시 생성')
    args = parser.parse_args()
    if args.retry_errors and not args.resume:
        parser.error('--retry-errors는 --resume와 함께 사용하세요.')
    if args.retry_rules and (not args.resume or args.phase != 'verify'):
        parser.error('--retry-rules는 verify --resume와 함께 사용하세요.')
    if args.tag and not re.fullmatch(r'[a-z0-9-]+', args.tag):
        parser.error('--tag에는 영문 소문자, 숫자, 하이픈만 사용하세요.')
    evaluation.load_key(args.key_file)
    samples = args.samples if args.samples is not None else (3 if args.phase == 'collect' else 1)
    if samples < 1:
        parser.error('--samples는 1 이상이어야 합니다.')
    types = evaluation.cases()
    if args.only:
        types = [c for c in types if c['id'] in args.only.split(',')]
    cases = [{**c, 'type_id': c['id'], 'id': f"{c['id']}-s{sample + 1}", 'sample': sample}
             for c in types for sample in range(samples)]
    order = {c['id']: i for i, c in enumerate(cases)}
    path = evaluation.ROOT / f'docs/eval-generation-rules-{args.tag or args.phase}.json'
    previous = json.loads(path.read_text()) if args.resume and path.exists() else {}
    records = previous.get('results', [])
    for r in records:
        r.setdefault('sources', previous.get('sources', {}))
    done = {r['id'] for r in records if not ((args.retry_errors and (
        str(r.get('error', '')).startswith('HTTP Error')
        or str(r.get('solve', {}).get('error', '')).startswith('HTTP Error')))
        or (args.retry_rules and r.get('draft') and evaluation._steps.generation_problems(r['draft'], r['detail'])))}
    pending = [c for c in cases if c['id'] not in done]
    sources = {}
    for name in ('_steps.py', '_generationguard.py'):
        source = evaluation.ROOT / 'api' / name
        if source.exists():
            sources[name] = hashlib.sha256(source.read_bytes()).hexdigest()
    sources['codemission.js'] = hashlib.sha256((evaluation.ROOT / 'js/core/codemission.js').read_bytes()).hexdigest()
    meta = {'started': datetime.now().astimezone().isoformat(), 'phase': args.phase,
            'sources': sources, 'types': len({c['id'] for c in types} | {r['type_id'] for r in records}), 'samples_per_type': samples,
            'new_rules_enabled': args.phase == 'verify',
            'total': len({c['id'] for c in cases} | {r['id'] for r in records}), 'models': {'examples_solve': evaluation._steps.MINI,
                                          'build': evaluation._generate.MODEL},
            'provider': evaluation._llm.provider().name,
            'selection': '소재 제안 목록에서 표본 번호에 해당하는 소재를 선택; 재시도 실패도 보존'}
    if args.phase == 'collect':
        evaluation._steps.generation_problems = lambda *args: []
    with tempfile.TemporaryDirectory(prefix='kompas-rules-eval-') as temp:
        evaluation.engine.OUT = temp
        evaluation.engine.TIMEOUT[0] = evaluation.engine.node(op='timeout')
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(evaluation.evaluate, c) for c in pending]
            for future in as_completed(futures):
                if future.cancelled():
                    continue
                r = future.result()
                r['sources'] = sources
                r['new_rules_enabled'] = args.phase == 'verify'
                if r.get('blocked'):
                    meta['blocked'] = r['blocked']
                    for queued in futures:
                        queued.cancel()
                old = next((x for x in records if x['id'] == r['id']), None)
                if old:
                    r['previous'] = old
                    records.remove(old)
                records.append(r)
                records.sort(key=lambda x: order.get(x['id'], len(order)))
                summary = {'generated': sum('draft' in x for x in records),
                           'valid': sum(x['valid'] for x in records),
                           'valid_and_matched': sum(x['valid'] and x.get('solve', {}).get('same', False) for x in records),
                           'llm_calls': sum(len(x['calls']) for x in records)}
                path.write_text(json.dumps({**meta, 'updated': datetime.now().astimezone().isoformat(),
                                            'summary': summary, 'results': records}, ensure_ascii=False, indent=2))
                print(json.dumps({'done': len(records), 'total': len(cases), 'case': r['id'],
                                  'valid': r['valid'], 'same': r.get('solve', {}).get('same'),
                                  'error': r.get('error')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
