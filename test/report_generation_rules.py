"""실제 생성 응답을 새 룰로 재검사하고 빈도·유형별 결과를 HTML/JSON으로 남긴다."""
from collections import Counter
from datetime import datetime
import hashlib
import html
import json

import eval_story_types as evaluation
from _generationguard import problems

ROOT = evaluation.ROOT


def histories(result):
    yield result
    if result.get('previous'):
        yield from histories(result['previous'])


def main():
    collect = json.loads((ROOT / 'docs/eval-generation-rules-collect.json').read_text())
    verification_path = ROOT / 'docs/eval-generation-rules-verify.json'
    verification = json.loads(verification_path.read_text()) if verification_path.exists() else None
    drafts = {}
    for name in ('eval-story-types-initial.json', 'eval-story-types.json', 'eval-generation-rules-collect.json'):
        for top in json.loads((ROOT / 'docs' / name).read_text())['results']:
            for r in histories(top):
                for call in r.get('calls', []):
                    if call['phase'] != 'build' or not call.get('raw'):
                        continue
                    raw = evaluation._generate._json(call['raw'])
                    if not raw:
                        continue
                    key = hashlib.sha256((r['detail'] + json.dumps(raw, ensure_ascii=False, sort_keys=True)).encode()).hexdigest()
                    if key not in drafts:
                        draft = evaluation._steps._assemble(r['concept'], raw)
                        drafts[key] = {'case': r['id'], 'type': r['detail'], 'source': name,
                                       'draft': draft, 'problems': problems(draft, r['detail'])}
    frequencies = Counter(p.split(']')[0][1:] for d in drafts.values() for p in d['problems'])
    flagged = []
    mismatched, known_comparisons = [], []
    for r in collect['results']:
        if 'draft' not in r:
            continue
        bad = problems(r['draft'], r['detail'])
        if bad:
            flagged.append({'id': r['id'], 'type': r['detail'], 'problems': bad,
                            'independent_match': r.get('solve', {}).get('same'), 'draft': r['draft']})
        if r.get('solve', {}).get('error'):
            continue
        known_comparisons.append(r)
        if not r.get('solve', {}).get('same'):
            mismatched.append(r['id'])
    transport = [r for r in collect['results'] if str(r.get('error', '')).startswith('HTTP Error')]
    summary = {'planned_new_samples': collect['total'], 'generated': collect['summary']['generated'],
               'generation_failures': sum(bool(r.get('error')) and r not in transport for r in collect['results']),
               'transport_failures': len(transport), 'completed_independent_comparisons': len(known_comparisons),
               'independent_disagreements': len(mismatched), 'newly_flagged_final_drafts': len(flagged),
               'flagged_disagreements': sum(r['id'] in mismatched for r in flagged),
               'unique_saved_drafts_replayed': len(drafts), 'flagged_saved_drafts': sum(bool(r['problems']) for r in drafts.values()),
               'new_api_verification': 'blocked: credit_exhausted' if verification and verification.get('blocked') else 'not completed'}
    report = {'date': datetime.now().astimezone().isoformat(), 'summary': summary,
              'rule_frequencies': dict(frequencies.most_common()), 'flagged_new_final_drafts': flagged,
              'replay': list(drafts.values())}
    (ROOT / 'docs/eval-generation-rules-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    esc = lambda s: html.escape(str(s))
    parts = ['<!doctype html><meta charset="utf-8"><title>반복 생성과 룰 검사 결과</title>',
             '<style>body{font:16px/1.7 system-ui;max-width:1100px;margin:40px auto;padding:0 24px}',
             'table{border-collapse:collapse;width:100%;margin:20px 0}td,th{text-align:left;border:1px solid #ccc;padding:8px}',
             'pre{white-space:pre-wrap;background:#f5f5f5;padding:12px}article{border-top:1px solid #ccc;padding:12px 0}</style>',
             '<h1>유형별 반복 생성과 룰 검사 결과</h1>',
             '<p>32개 세부 유형당 3개, 총 96개를 요청했습니다. 생성 성공 41개, 생성 검사 실패 4개, API 429 오류 51개입니다. '
             '별도 풀이까지 완료한 40개 중 32개가 일치했고 8개가 불일치했습니다.</p>',
             '<p><b>API의 유료 모델 금액 한도가 소진됐습니다.</b> 적용 후 새 32개 검증도 credit_exhausted로 막혔습니다. '
             '아래는 저장된 실제 응답을 새 룰로 재검사한 결과이며, 룰 적용 후 생성 성공률 향상을 측정한 실험은 아닙니다.</p>',
             f'<p>기존 검사를 통과한 신규 문제 중 {len(flagged)}개에서 추가 누락을 찾았습니다. '
             f'별도 풀이와 불일치한 8개 중 {summary["flagged_disagreements"]}개를 잡았습니다. '
             '나머지 불일치와 이야기의 자연스러움은 추가 검토가 필요합니다.</p>',
             '<h2>반복된 누락과 유형 이탈</h2>',
             f'<p>이전 실험과 신규 실험의 중복을 제거한 실제 초안 {len(drafts)}개를 재검사했습니다. '
             '빈도는 재시도 응답도 포함한 초안 수이므로 독립적인 문제 실패율과 다릅니다.</p>',
             '<table><tr><th>규칙</th><th>검출 초안 수</th></tr>']
    for rule, count in frequencies.most_common():
        parts.append(f'<tr><td>{esc(rule)}</td><td>{count}</td></tr>')
    parts.append('</table><h2>32개 세부 유형별 추가 생성 결과</h2><table><tr><th>유형</th><th>생성 성공</th><th>별도 풀이 일치</th><th>생성 검사 실패</th><th>API 오류</th></tr>')
    for case in evaluation.cases():
        rows = [r for r in collect['results'] if r['type_id'] == case['id']]
        success = sum('draft' in r for r in rows)
        matches = sum(r['valid'] and r.get('solve', {}).get('same', False) for r in rows)
        errors = sum(str(r.get('error', '')).startswith('HTTP Error') for r in rows)
        fails = sum(bool(r.get('error')) and not str(r.get('error', '')).startswith('HTTP Error') for r in rows)
        parts.append(f'<tr><td>{esc(case["detail"])}</td><td>{success}/3</td><td>{matches}</td><td>{fails}</td><td>{errors}</td></tr>')
    parts.append('</table><h2>새 룰이 추가로 잡은 생성 결과</h2>')
    for r in flagged:
        d = r['draft']
        parts.append(f'<article><h3>{esc(r["id"])} · {esc(r["type"])}</h3><p>{esc(d["situation"])}</p>'
                     f'<p>{esc(d["brief"])}</p><ul>' + ''.join('<li>' + esc(p) + '</li>' for p in r['problems']) + '</ul>'
                     '<details><summary>입력과 코드</summary><pre>' + esc(json.dumps({'inputs': d['inputs'], 'solution': d['solution']}, ensure_ascii=False, indent=2)) + '</pre></details></article>')
    parts.append('<h2>검사 범위</h2><p>생성 서버에서 AST와 리터럴만 검사하며 AI 코드를 실행하지 않습니다. '
                 '누락이나 유형 이탈이 확인되면 기존 재요청 경로에 사유를 전달합니다. '
                 '고정 문구 검사와 위치 검사에는 제한이 있고, 두 풀이의 일치가 의미의 정확성을 보장하지 않습니다. '
                 '실제 AI 코드는 기존 방식대로 강사 브라우저에서 실행합니다.</p>')
    (ROOT / 'docs/eval-generation-rules.html').write_text('\n'.join(parts))
    print(json.dumps(summary, ensure_ascii=False))
    print(json.dumps(dict(frequencies.most_common()), ensure_ascii=False))


if __name__ == '__main__':
    main()
