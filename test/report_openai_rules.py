"""OpenAI 반복 생성 96개와 룰 보완 후 새 32개의 결과를 요약한다."""
from collections import Counter
from datetime import datetime
import html
import json
import re

import eval_story_types as evaluation
from _generationguard import problems

ROOT = evaluation.ROOT
DESCRIPTIONS = {
    'output.separator': '수동 문자열 연결도 구분자를 명시',
    'output.set-order': '집합에서 나온 이름의 출력 순서 명시',
    'input.unstated-item': '코드에서 임의로 넣거나 빼는 항목 차단',
    'code.out-of-bounds': '짧은 자료에서 무조건 범위를 벗어나는 조회·삭제 차단',
    'code.redundant-update': '추가 직후 같은 값으로 덮는 무의미한 수정 차단',
    'output.duplicate-count': '중복이 있을 때 항목 수와 종류 수 구별',
    'output.mapping-format': '표 전체를 출력할 때 출력 모양 명시',
    'input.row-contract': '첫 행과 나머지 행의 뜻이 다른 입력은 역할 명시',
    'counter.empty-axis': '빈값 반례의 자료·실행 결과가 실제로 비어 있는지 확인',
}


def history(row):
    yield row
    if row.get('previous'):
        yield from history(row['previous'])


def main():
    before = json.loads((ROOT / 'docs/eval-generation-rules-openai-before.json').read_text())
    after = json.loads((ROOT / 'docs/eval-generation-rules-openai-after.json').read_text())
    flagged = []
    frequencies = Counter()
    for row in before['results']:
        if not row.get('draft'):
            continue
        bad = problems(row['draft'], row['detail'])
        checked = evaluation.engine.node(op='check', draft=row['draft'], runs=row['runs'], uses=row['rounds'][-1]['uses'])
        bad += ['[counter.empty-axis] ' + p['msg'] for p in checked if p['code'] == 'counter-empty']
        if bad:
            flagged.append({'id': row['id'], 'detail': row['detail'], 'valid_before': row['valid'],
                            'matched_before': row.get('solve', {}).get('same'), 'problems': bad, 'draft': row['draft']})
            frequencies.update(p.split(']')[0][1:] for p in bad)
    feedback = Counter()
    all_after = [r for row in after['results'] for r in history(row)]
    for row in all_after:
        for call in row['calls']:
            feedback.update(set(re.findall(r'\[((?:output|input|code|type)\.[a-z-]+)\]', call.get('retry_feedback', ''))))
    invalid_after = [{'id': r['id'], 'problems': problems(r['draft'], r['detail'])}
                     for r in after['results'] if r.get('draft') and problems(r['draft'], r['detail'])]
    runtime_after = {}
    for row in after['results']:
        if row.get('draft'):
            runtime_after[row['id']] = evaluation.engine.node(op='check', draft=row['draft'], runs=row['runs'], uses=row['rounds'][-1]['uses'])
    runtime_issues = [{'id': key, 'problems': value} for key, value in runtime_after.items() if value]
    current_valid = {r['id'] for r in after['results'] if r.get('draft') and r['valid']
                     and not runtime_after.get(r['id']) and not problems(r['draft'], r['detail'])}
    after_summary = {**after['summary'], 'valid': len(current_valid),
                     'valid_and_matched': sum(r['id'] in current_valid and r.get('solve', {}).get('same', False) for r in after['results'])}
    summary = {'provider': after['provider'], 'models': after['models'],
               'before': {'samples': before['total'], **before['summary']},
               'after': {'samples': after['total'], **after_summary},
               'after_draws_including_targeted_retries': len(all_after),
               'after_llm_calls_including_history': sum(len(r['calls']) for r in all_after),
               'flagged_before_drafts': len(flagged),
               'newly_flagged_previously_valid': sum(r['valid_before'] for r in flagged),
               'remaining_static_issues': invalid_after, 'remaining_runtime_issues': runtime_issues}
    report = {'date': datetime.now().astimezone().isoformat(), 'summary': summary,
              'rule_frequencies_in_before_final_drafts': dict(frequencies),
              'retry_feedback_frequencies': dict(feedback), 'flagged_before_drafts': flagged}
    (ROOT / 'docs/eval-openai-rules-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    esc = lambda s: html.escape(str(s))
    parts = ['<!doctype html><meta charset="utf-8"><title>OpenAI 생성 룰 추가 검증</title>',
             '<style>body{font:16px/1.7 system-ui;max-width:1100px;margin:40px auto;padding:0 24px}table{width:100%;border-collapse:collapse}',
             'td,th{border:1px solid #ccc;text-align:left;padding:8px}article{border-top:1px solid #ccc;margin-top:24px;padding-top:16px}',
             'pre{white-space:pre-wrap;background:#f5f5f5;padding:12px}</style>',
             '<h1>OpenAI 생성 룰 추가 검증</h1>',
             f'<p>문제 생성 {esc(after["models"]["build"])} · 소재 및 별도 풀이 {esc(after["models"]["examples_solve"])} · OpenAI 공식 API 직접 호출.</p>',
             '<table><tr><th>구분</th><th>유형별 표본</th><th>생성 성공</th><th>실행 검사 통과</th><th>검사 통과·별도 풀이 일치</th></tr>']
    for name, data in [('보완 전 기존 룰', before), ('보완 후 새 문제', after)]:
        s = after_summary if data is after else data['summary']
        parts.append(f'<tr><td>{name}</td><td>{data["total"]}개</td><td>{s["generated"]}</td><td>{s["valid"]}</td><td>{s["valid_and_matched"]}</td></tr>')
    parts += ['</table>',
              f'<p>보완 후에는 유형별 1개씩 새로 요청했습니다. 이후 새 룰에 걸린 유형의 재생성 {len(all_after) - len(after["results"])}회도 이력에 보존했습니다. '
              '전후 문제와 표본 수가 다르며, 경계값 검사 수정과 재시도도 포함하므로 합격률 차이를 순수한 룰 효과로 해석할 수 없습니다.</p>',
              '<p>자동 검사와 별도 풀이 일치는 이야기의 자연스러움이나 모든 의미적 오류가 해결됐다는 뜻은 아닙니다. '
              '불일치 중에는 별도 풀이가 요청을 잘못 읽은 사례도 있어 일괄 차단하지 않았습니다.</p>',
              '<h2>추가·보완한 룰</h2><table><tr><th>규칙</th><th>검사 내용</th><th>보완 전 최종 초안에서 검출</th></tr>']
    for rule, description in DESCRIPTIONS.items():
        parts.append(f'<tr><td>{esc(rule)}</td><td>{description}</td><td>{frequencies[rule]}</td></tr>')
    parts += ['</table>',
              '<p>0건인 룰도 이전 실제 생성 사례와 회귀 테스트로 확인했습니다. 구분자를 /로 직접 쓴 정상 요청을 허용하고, '
              '경계값 자료의 답이 첫 자료와 같아도 앞의 다른 자료에서 반대 결과를 확인하면 허용하도록 기존 검사의 오탐을 줄였습니다. '
              '경계값을 포함한 모든 자료의 답이 같은 경우는 계속 거절합니다.</p>',
              '<h2>32개 세부 유형별 결과</h2><table><tr><th>유형</th><th>보완 전 검사·풀이 일치</th><th>새 문제 결과</th><th>새 문제 제목 또는 거절 사유</th></tr>']
    for case in evaluation.cases():
        rows = [r for r in before['results'] if r['type_id'] == case['id']]
        matched = sum(r['valid'] and r.get('solve', {}).get('same', False) for r in rows)
        current = next(r for r in after['results'] if r['type_id'] == case['id'])
        ok = current['id'] in current_valid and current.get('solve', {}).get('same')
        title = current.get('draft', {}).get('title') or json.dumps(current.get('reasons') or current.get('error'), ensure_ascii=False)
        parts.append(f'<tr><td>{esc(case["detail"])}</td><td>{matched}/{len(rows)}</td><td>{"통과·일치" if ok else "제외 또는 확인 필요"}</td><td>{esc(title)}</td></tr>')
    parts += ['</table><h2>보완 전 생성물에서 잡아낸 실제 사례</h2>',
              f'<p>실행 당시 기존 검사를 통과했던 문제 {sum(r["valid_before"] for r in flagged)}개에서 추가 누락을 검출했습니다. '
              '범위 초과 등 이미 실행 검사에서 실패한 사례는 그보다 앞선 서버 검사에서 잡도록 옮겼습니다.</p>']
    for row in flagged:
        d = row['draft']
        parts.append(f'<article><h3>{esc(row["id"])} · {esc(row["detail"])}</h3><p>{esc(d["situation"])}</p><p>{esc(d["brief"])}</p><ul>' +
                     ''.join('<li>' + esc(p) + '</li>' for p in row['problems']) + '</ul><details><summary>입력과 모범 코드</summary><pre>' +
                     esc(json.dumps({'inputs': d['inputs'], 'solution': d['solution']}, ensure_ascii=False, indent=2)) + '</pre></details></article>')
    parts.append('<h2>보완 후 생성된 전체 문제</h2>')
    for row in after['results']:
        parts.append(f'<article><h3>{esc(row["detail"])}</h3>')
        if row.get('draft'):
            d = row['draft']
            if runtime_after.get(row['id']):
                parts.append('<p>최종 기준 재검사: ' + esc(json.dumps(runtime_after[row['id']], ensure_ascii=False)) + '</p>')
            parts.append(f'<p>{esc(d["situation"])}</p><p><b>{esc(d["brief"])}</b></p><details><summary>입력·출력·풀이</summary><pre>' +
                         esc(json.dumps({'inputs': d['inputs'], 'runs': row['runs'], 'solution': d['solution'], 'solve': row.get('solve')},
                                        ensure_ascii=False, indent=2)) + '</pre></details>')
        else:
            parts.append('<pre>' + esc(json.dumps({'error': row.get('error'), 'reasons': row.get('reasons')}, ensure_ascii=False)) + '</pre>')
        parts.append('</article>')
    (ROOT / 'docs/eval-openai-rules.html').write_text('\n'.join(parts))
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
