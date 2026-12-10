"""생성 결과에서 재현한 누락과 세부 유형 검사. 실제 API 호출 없이 실행한다.

uv run --with-requirements requirements.txt python test/test_generationguard.py
"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), 'api'))
from _generationguard import problems
import _steps
from _generate import GenerateError

fail = 0


def t(name, condition):
    global fail
    print(('  ok  ' if condition else '  FAIL ') + name)
    fail += not condition


def draft(code, brief='결과를 보여 주세요.', values=None, situation='자료가 적혀 있어요.'):
    return {'solution': code, 'brief': brief, 'situation': situation,
            'inputs': [{'v': repr(v)} for v in (values if values is not None else [[1, 2], [3], [4, 5, 6]])]}


def has(d, rule, detail=''):
    return any('[' + rule + ']' in p for p in problems(d, detail))


d = draft("result = data[-1] if data != '' else '없음'\nprint(result)",
          '번호판의 마지막 글자를 보여 주세요.', ['7215', '8', ''])
t('실제 생성 사례: 빈 번호판의 처리 누락', has(d, 'input.missing-position') and has(d, 'output.fallback-word'))
d['brief'] = '마지막 글자를 보여 주고, 없으면 없음이라고 보여 주세요.'
t('빈 값의 출력이 명시되면 허용', not problems(d))
d = draft("if len(data) >= 4:\n    data[3] = '과학'\nprint(data)",
          '4교시 과목을 과학으로 고친 뒤 시간표를 보여 주세요.', [['국어']])
t('실제 생성 사례: 없는 4교시의 처리를 명시해야 한다', has(d, 'input.missing-position'))
d['brief'] = '4교시 과목을 과학으로 고치고, 없으면 원래 시간표를 보여 주세요.'
t('없는 4교시를 그대로 두는 요청이면 허용', not problems(d))
t('먼저 항목을 넣은 뒤 조회하면 원래 길이로 판단하지 않는다', not has(
    draft("data.insert(0, '우유')\nprint(data[0])", values=[[]]), 'input.missing-position'))
t('슬라이스는 범위를 넘겨도 허용', not has(draft('print(data[:4])', values=[[]]), 'input.missing-position'))
t('입력 형식 오류는 기존 검사에 맡기고 검사 중 예외를 내지 않는다',
  not problems({'solution': 'print(data)', 'inputs': None}))
t('중간 계산에만 쓰는 낱말은 출력 규칙으로 요구하지 않는다', not has(
    draft("note = '통과' if data else '재도전'\nprint(len(data))"), 'output.fallback-word'))
t('print 안의 조건식 출력도 검사', has(draft("print('통과' if data else '재도전')"), 'output.fallback-word'))

d = draft("pos = data.find('3')\nprint(pos)", '3이 처음 나타나는 자리를 알려 주세요.', ['123'])
t('실제 생성 사례: 위치 번호 시작 기준 누락', has(d, 'output.index-base', '문자열 · 찾기·바꾸기'))
d['brief'] = '첫 글자를 0번으로 세어 3이 처음 나타나는 자리를 알려 주세요.'
t('0번부터 세는 기준이 있으면 허용', not problems(d, '문자열 · 찾기·바꾸기'))
d['brief'] = '1부터 세어 3이 처음 나타나는 자리를 알려 주세요.'
t('1부터 세는 기준이 있으면 허용', not has(d, 'output.index-base', '문자열 · 찾기·바꾸기'))

d = draft('print(f"오늘의 급식: {data}원")', '오늘의 급식 안내를 정해진 형식으로 보여 주세요.', [1000])
t('실제 생성 사례: 코드에만 출력 형식이 있다', has(d, 'output.format', '문자열 · 형식화'))
d['brief'] = '오늘의 급식: 금액원 형식으로 보여 주세요.'
t('출력 형식의 고정 문구를 명시하면 허용', not problems(d, '문자열 · 형식화'))
t('기본 format 함수도 검사 중 예외를 내지 않는다', not problems(
    draft("print(format(data, 'd'))", values=[1000]), '문자열 · 형식화'))
d = draft("print(' '.join(data))", '이름을 이어 보여 주세요.', [['민수', '지우']])
t('구분자 없는 연결 요청을 거절', has(d, 'output.separator'))
d['brief'] = '이름을 공백으로 이어 보여 주세요.'
t('공백을 명시한 연결 요청을 허용', not problems(d))

cases = [
    ('문자열 · 찾기·바꾸기', 'type.string-search', 'print(len(data.split()))', "print(data.replace('a', 'b'))"),
    ('문자열 · 형식화', 'type.string-format', 'print(data)', 'print(f"{data}")'),
    ('튜플 · 조회·인덱스', 'type.tuple-create', 'print(data[-1])', 'items = tuple(data)\nprint(items[-1])'),
    ('튜플 · 언패킹', 'type.tuple-unpack', 'items = tuple(data)\nprint(items[-1])', 'a, b = tuple(data[:])\nprint(a + b)'),
    ('딕셔너리 · 키·값 순회', 'type.dict-iterate', 'total = 0\nfor name, price in data:\n    total += price\nprint(total)',
     'menu = dict(data)\ntotal = 0\nfor name, price in menu.items():\n    total += price\nprint(total)'),
    ('집합 · 포함 확인', 'type.set-membership', 'print(len(set(data)))', "print('민수' in set(data))"),
    ('반복문 · 중첩 반복', 'type.nested-loop', 'total = 0\nfor x in data:\n    total += x\nprint(total)',
     'total = 0\nfor row in data:\n    for cell in row:\n        total += cell\nprint(total)'),
]
for detail, rule, bad, good in cases:
    t(detail + ' 이탈 차단', has(draft(bad), rule, detail))
    t(detail + ' 해당 연산 허용', not has(draft(good), rule, detail))
t('딕셔너리 키로 순회하며 값을 조회하는 풀이도 허용', not has(
    draft('menu = dict(data)\nt = 0\nfor name in menu:\n    t += menu[name]\nprint(t)'), 'type.dict-iterate', '딕셔너리 · 키·값 순회'))
t('딕셔너리 키를 도는 생성기 표현식도 허용', not has(
    draft('menu = dict(data)\nprint(sum(menu[k] for k in menu))'), 'type.dict-iterate', '딕셔너리 · 키·값 순회'))
t('부분집합 포함 검사도 허용', not has(draft('print(set(data).issubset({1, 2}))'), 'type.set-membership', '집합 · 포함 확인'))
t('순차 반복 두 개를 중첩 반복으로 보지 않는다', has(draft(
    'for x in data:\n    x += 1\nfor y in data:\n    y += 1\nprint(y)'), 'type.nested-loop', '반복문 · 중첩 반복'))
t('중첩 컴프리헨션도 허용', not has(draft('print([x for row in data for x in row])'), 'type.nested-loop', '반복문 · 중첩 반복'))
t('for 안의 while도 중첩 반복으로 허용', not has(draft('for x in data:\n    while x > 0:\n        x -= 1\nprint(x)'),
  'type.nested-loop', '반복문 · 중첩 반복'))
t('주석에 연산 이름만 써서는 유형 검사를 통과할 수 없다', has(
    draft('# data.replace()\nprint(data)'), 'type.string-search', '문자열 · 찾기·바꾸기'))

print('\n[OpenAI 반복 생성에서 재현한 사례]')
d = draft("result = ''\nfor x in data:\n    result += ',' + x\nprint(result)",
          '이름을 거꾸로 이어 보여 주고, 없으면 없음이라고 보여 주세요.', [['민수', '지우']])
t('수동 연결 코드도 구분자 누락을 검사', has(d, 'output.separator'))
d['brief'] = '이름을 쉼표로 이어 보여 주세요.'
t('수동 연결에서 쉼표를 명시하면 허용', not has(d, 'output.separator'))
d = draft("print('/'.join(data))", '두 메뉴를 /로 이어 보여 주세요.', [['밥', '국']])
t('슬래시를 직접 명시한 요청을 잘못 막지 않는다', not has(d, 'output.separator'))
t('구분 없이 붙이는 요청은 빈 구분자를 허용', not has(draft("print(''.join(data))", '이름을 구분 없이 붙여 보여 주세요.'), 'output.separator'))

d = draft("today = '급식'\ndata.append(today)\nprint(data)",
          '오늘 메뉴를 맨 끝에 더한 뒤 목록을 보여 주세요.', [['밥', '국']], '급식실 칠판에 메뉴가 있어요.')
t('급식실이라는 말만으로 임의 항목 급식을 추가할 수 없다', has(d, 'input.unstated-item'))
d['brief'] = '급식을 맨 끝에 더한 뒤 목록을 보여 주세요.'
t('명시한 고정 항목과 한국어 조사를 허용', not has(d, 'input.unstated-item'))
t('입력에서 받은 새 항목은 하드코딩으로 보지 않는다', not has(draft("data['목록'].append(data['새것'])\nprint(data['목록'])",
  values=[{'목록':['밥'],'새것':'국'}]), 'input.unstated-item'))
t('중간 결과 목록의 표시는 입력 항목 검사와 구분', not has(draft("result = []\nresult.append('표시')\nprint(result)"), 'input.unstated-item'))
t('변환한 표에도 임의의 반과 대표 이름을 넣을 수 없다', has(draft("d = dict(data)\nd['3반'] = '하준'\nprint(len(d))",
  '바뀐 반 명단의 수를 알려 주세요.', [[['1반','민서']]]), 'input.unstated-item'))
t('명시한 반과 대표 이름은 표 수정에 허용', not has(draft("d = dict(data)\nd['3반'] = '하준'\nprint(len(d))",
  '3반 대표를 하준으로 바꾼 뒤 반 수를 알려 주세요.', [[['1반','민서']]]), 'input.unstated-item'))
t('소유·장소 조사로 연결한 고정 항목도 허용', not has(draft("d = dict(data)\nd['3반'] = '하준'\nprint(len(d))",
  '3반의 대표는 하준으로 바꾸고 반 수를 알려 주세요.', [[['1반','민서']]]), 'input.unstated-item'))
t('표에서 삭제할 고정 이름도 명시해야 한다', has(draft("d = dict(data)\ndel d['1반']\nprint(len(d))",
  '없어진 반을 뺀 뒤 반 수를 알려 주세요.', [[['1반','민서']]]), 'input.unstated-item'))

d = draft("names = set(data['목록'])\nnames.add(data['이름'])\nanswer = ','.join(sorted(names))\nprint(answer)",
          '최종 명단을 쉼표로 이어 보여 주세요.', [{'목록':['지우','민수'],'이름':'서연'}])
t('집합 결과에 출력 순서가 없으면 거절', has(d, 'output.set-order'))
d['brief'] = '최종 명단을 가나다순으로 쉼표로 이어 보여 주세요.'
t('집합 결과의 가나다순이 명시되면 허용', not has(d, 'output.set-order'))
t('원래 리스트를 잇는 코드는 집합 순서 규칙으로 막지 않는다', not has(
    draft("print(','.join(data))", '이름을 쉼표로 이어 보여 주세요.'), 'output.set-order'))
t('집합의 개수만 출력하면 순서를 요구하지 않는다', not has(draft('names = set(data)\nprint(len(names))'), 'output.set-order'))
d = draft("books = set(data['목록'])\nbooks.add(data['새책'])\nprint(len(books))", '남는 책 제목 수를 알려 주세요.',
          [{'목록':['로봇','우주','로봇'],'새책':'우주'}])
t('같은 책 제목이 반복될 때 수와 종류 수를 구분', has(d, 'output.duplicate-count', '집합 · 추가·삭제'))
d['brief'] = '남는 책 제목이 몇 종류인지 알려 주세요.'
t('종류 수를 명시하면 허용', not has(d, 'output.duplicate-count', '집합 · 추가·삭제'))

d = draft("data.insert(1, '민준')\ndel data[3]\nprint(data)", "2번에 민준을 넣고 4번 이름을 뺀 목록을 보여 주세요.", [['가온']])
t('추가한 뒤에도 없는 자리를 삭제하면 거절', has(d, 'code.out-of-bounds'))
t('추가 후 실제로 생긴 자리는 허용', not has(draft("data.insert(0, '우유')\nprint(data[0])", values=[[]]), 'code.out-of-bounds'))
t('pop으로 줄어든 길이도 검사', has(draft('data.pop()\nprint(data[1])', values=[[1,2]]), 'code.out-of-bounds'))
t('짧은 자료를 분기로 처리한 코드는 허용', not has(draft('if data:\n    print(data[0])\nelse:\n    print(0)', values=[[]]), 'code.out-of-bounds'))
t('조건식으로 보호한 조회는 허용', not has(draft('print(data[0] if data else 0)', values=[[]]), 'code.out-of-bounds'))
t('단락 평가로 보호한 조회는 허용', not has(draft('print(data and data[0])', values=[[]]), 'code.out-of-bounds'))
t('호출 결과가 길이를 바꾸면 추측하지 않는다', not has(draft('grow(data)\nprint(data[0])', values=[[]]), 'code.out-of-bounds'))
t('한 표현식의 복잡한 변경 순서는 추측하지 않는다', not has(draft('print(data.append(1), data[0])', values=[[]]), 'code.out-of-bounds'))
t('호출하지 않은 람다 본문을 실행된 변경으로 보지 않는다', not has(draft('f = lambda: data.clear()\nprint(data[0])', values=[[1]]), 'code.out-of-bounds'))

t('같은 값을 추가하고 다시 덮는 불필요한 수정 거절', has(draft("data.append('국')\ndata[-1] = '국'\nprint(data)"), 'code.redundant-update'))
t('추가 후 다른 값으로 고치는 코드는 허용', not has(draft("data.append('국')\ndata[-1] = '김치'\nprint(data)"), 'code.redundant-update'))
t('두 함수 호출은 같은 표현식이어도 결과가 같다고 추측하지 않는다', not has(draft('data.append(next_value())\ndata[-1] = next_value()\nprint(data)'), 'code.redundant-update'))
t('재고표 전체의 출력 형식 누락을 검사', has(draft("stock = dict(data)\nstock['우유'] = 3\nprint(stock)",
  '바뀐 재고표를 보여 주세요.', [[['빵',5]]]), 'output.mapping-format'))
t('표의 구체적인 출력 모양을 명시하면 허용', not has(draft('stock = dict(data)\nprint(stock)',
  '재고를 {이름: 수량} 꼴로 보여 주세요.', [[['빵',5]]]), 'output.mapping-format'))
t('특정 항목의 값은 표 전체 출력으로 보지 않는다', not has(draft("stock = dict(data)\nprint(stock['빵'])",
  '빵의 남은 수량을 보여 주세요.', [[['빵',5]]]), 'output.mapping-format'))
t('입력 목록을 그대로 보여 주는 요청은 표 형식 규칙으로 막지 않는다', not has(draft('print(data)',
  '목록을 그대로 보여 주세요.'), 'output.mapping-format'))
d = draft("books = dict([data[0]])\nfor kind, name in data[1:]:\n    books[name] = 1\nprint(len(books))",
  '대여 기록을 반영한 책 종류 수를 알려 주세요.', [[['수학',2],['반납','수학'],['새대여','과학']]])
t('초기값 행과 명령 행을 설명 없이 섞은 입력 거절', has(d, 'input.row-contract'))
d['situation'] = '첫 행은 현재 책과 수량이고 나머지 행은 처리 종류와 책 이름이에요.'
t('행마다 뜻이 다른 입력을 명시한 경우에는 추측해 막지 않는다', not has(d, 'input.row-contract'))
t('자료형이 다른 일반 속성표를 dict로 읽는 코드는 허용', not has(draft('info = dict(data)\nprint(info["나이"])',
  '나이를 알려 주세요.', [[['이름','민수'],['나이',13]]]), 'input.row-contract'))
t('같은 칸 뜻의 행은 첫 행을 따로 읽어도 허용', not has(draft('total = data[0][1]\nfor name, count in data[1:]:\n    total += count\nprint(total)',
  values=[[['수학',2],['과학',1]]]), 'input.row-contract'))

# 서버 검사에서 걸리면 기존의 재요청 경로로 사유를 전달한다.
base = {'title': '번호판 확인', 'situation': '버스 번호판이 적혀 있어요.',
        'brief': '번호판의 마지막 글자를 보여 주세요.',
        'inputs': [{'name': '긴 번호', 'v': "'7215'"}, {'name': '짧은 번호', 'v': "'8'"}, {'name': '빈 번호', 'v': "''"}],
        'axis': 'empty', 'cards': [{'label': '번호 확인', 'decoy': False}, {'label': '마지막 글자 확인', 'decoy': False},
                                   {'label': '결과 표시', 'decoy': False}, {'label': '앞 글자 확인', 'decoy': True}],
        'success': '마지막 글자나 없음이 나오면 성공',
        'solution': "result = data[-1] if data != '' else '없음'\nprint(result)"}
fixed = copy.deepcopy(base)
fixed['brief'] = '마지막 글자를 보여 주고, 없으면 없음이라고 보여 주세요.'
calls = []


def fake(messages, schema, timeout):
    calls.append(copy.deepcopy(messages))
    return json.dumps(base if len(calls) == 1 else fixed, ensure_ascii=False)


result = _steps.build('index', {}, '', None, [], fake, type_detail='문자열 · 인덱스·자르기')
t('누락 사유를 전달해 고친 문제를 반환', len(calls) == 2
  and '[input.missing-position]' in calls[1][-1]['content']
  and result['draft']['brief'] == fixed['brief'])
candidate = _steps._assemble('index', fixed)
candidate['solution'] = "print (data[-1] if data else '없음')"
t('print 뒤 공백을 허용', not any('print 는' in p for p in _steps.validate_draft(candidate)))
candidate['solution'] = 'note = "print("\nprint(data)'
t('문자열 안의 print를 호출로 세지 않는다', not any('print 는' in p for p in _steps.validate_draft(candidate)))
candidate['solution'] = 'print (data)\nprint (data)'
t('공백으로 print 두 번 검사를 피할 수 없다', any('print 는' in p for p in _steps.validate_draft(candidate)))

print('\n' + (f'FAIL {fail}' if fail else 'ALL PASS'))
sys.exit(bool(fail))
