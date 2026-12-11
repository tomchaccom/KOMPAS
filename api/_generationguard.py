"""생성 문제의 명확한 누락·유형 이탈만 검사한다. AI 코드는 실행하지 않는다."""
import ast
import re
import string


def _method(node):
    if isinstance(node, ast.Call):
        return node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ''
    return ''


def _constant(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, RecursionError):
        return None


def _input_value(node, value):
    if isinstance(node, ast.Name) and node.id == 'data':
        return value
    if isinstance(node, ast.Subscript):
        source, key = _input_value(node.value, value), _constant(node.slice)
        if isinstance(source, dict) and isinstance(key, (str, int)):
            return source.get(key)
    return None


def _nested(tree, cls):
    return any(isinstance(child, cls) and child.col_offset > parent.col_offset
               for parent in ast.walk(tree) if isinstance(parent, cls)
               for child in ast.walk(parent) if child is not parent)


def _binding(node, nodes):
    """이름의 값이 하나로 확인될 때만 따라간다. 분기·재할당은 추측하지 않는다."""
    if not isinstance(node, ast.Name):
        return node
    values = [n.value for n in nodes if isinstance(n, ast.Assign) and n.lineno < node.lineno
              and any(isinstance(t, ast.Name) and t.id == node.id for t in n.targets)]
    return values[0] if len(values) == 1 else None


def _from_set(node, nodes, seen=None):
    seen = set() if seen is None else seen
    if node is None or id(node) in seen:
        return False
    seen = seen | {id(node)}
    if isinstance(node, (ast.Set, ast.SetComp)) or _method(node) == 'set':
        return True
    if isinstance(node, ast.Name):
        return _from_set(_binding(node, nodes), nodes, seen)
    if _method(node) in ('sorted', 'list', 'tuple') and node.args:
        return _from_set(node.args[0], nodes, seen)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr in ('intersection', 'union', 'difference', 'symmetric_difference', 'copy')):
        return _from_set(node.func.value, nodes, seen)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.BitAnd, ast.BitOr, ast.BitXor, ast.Sub)):
        return _from_set(node.left, nodes, seen) and _from_set(node.right, nodes, seen)
    return False


def _input_collection(node, nodes, seen=None):
    seen = set() if seen is None else seen
    if node is None or id(node) in seen:
        return False
    seen = seen | {id(node)}
    if isinstance(node, ast.Name):
        return node.id == 'data' or _input_collection(_binding(node, nodes), nodes, seen)
    if isinstance(node, ast.Subscript):
        return _input_collection(node.value, nodes, seen)
    if _method(node) in ('set', 'list', 'tuple', 'dict') and node.args:
        return _input_collection(node.args[0], nodes, seen)
    return False


def _literal_string(node, nodes, seen=None):
    seen = set() if seen is None else seen
    if node is None or id(node) in seen:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return _literal_string(_binding(node, nodes), nodes, seen | {id(node)})
    return None


def _mapping(node, nodes, seen=None):
    seen = set() if seen is None else seen
    if node is None or id(node) in seen:
        return False
    if isinstance(node, (ast.Dict, ast.DictComp)) or _method(node) == 'dict':
        return True
    if isinstance(node, ast.Name):
        return _mapping(_binding(node, nodes), nodes, seen | {id(node)})
    return False


def _unconditional_bounds_error(tree, inputs):
    """분기·반복 앞의 직선 코드에서 길이만 추적한다. AI 코드는 실행하지 않는다."""
    for value in inputs:
        if not isinstance(value, (list, str)):
            continue
        length = len(value)
        for statement in tree.body:
            if isinstance(statement, (ast.If, ast.For, ast.While, ast.Try, ast.With, ast.Match)):
                break
            if isinstance(statement, (ast.FunctionDef, ast.ClassDef)):
                continue
            if any(isinstance(n, (ast.Lambda, ast.IfExp, ast.BoolOp, ast.ListComp, ast.SetComp,
                                  ast.DictComp, ast.GeneratorExp)) for n in ast.walk(statement)):
                break
            statement_calls = [n for n in ast.walk(statement) if isinstance(n, ast.Call)]
            if any(not (isinstance(c.func, ast.Name) and c.func.id in ('print', 'len', 'str', 'int', 'float', 'bool', 'list', 'tuple', 'sorted')
                        or isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name) and c.func.value.id == 'data'
                        and c.func.attr in ('append', 'insert', 'pop', 'clear', 'copy', 'count', 'index')) for c in statement_calls):
                break
            mutation_calls = [n for n in ast.walk(statement) if isinstance(n, ast.Call)
                              and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                              and n.func.value.id == 'data' and _method(n) in ('append', 'insert', 'pop', 'clear', 'remove', 'extend')]
            if mutation_calls and not (len(mutation_calls) == 1 and isinstance(statement, (ast.Expr, ast.Assign))
                                       and statement.value is mutation_calls[0]):
                break
            for n in ast.walk(statement):
                if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id == 'data':
                    index = _constant(n.slice)
                    if type(index) is int and not -length <= index < length:
                        return True
            if isinstance(statement, ast.Delete):
                if (len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Subscript)
                        and isinstance(statement.targets[0].value, ast.Name) and statement.targets[0].value.id == 'data'
                        and type(_constant(statement.targets[0].slice)) is int):
                    length -= 1
                else:
                    break
            if isinstance(statement, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'data' for t in statement.targets):
                break
            calls = [n for n in ast.walk(statement) if isinstance(n, ast.Call)]
            unknown = False
            for call in calls:
                receiver = call.func.value if isinstance(call.func, ast.Attribute) else None
                if isinstance(receiver, ast.Name) and receiver.id == 'data':
                    method = _method(call)
                    if method in ('append', 'insert'):
                        length += 1
                    elif method == 'clear':
                        length = 0
                    elif method == 'pop':
                        index = _constant(call.args[0]) if call.args else -1
                        if type(index) is not int:
                            unknown = True
                        elif not -length <= index < length:
                            return True
                        else:
                            length -= 1
                    elif method not in ('copy', 'count', 'index'):
                        unknown = True
                elif _method(call) not in ('print', 'len', 'str', 'int', 'float', 'bool', 'list', 'tuple', 'sorted'):
                    unknown = True
            if unknown:
                break
    return False


def problems(draft, type_detail=''):
    """→ [규칙 ID를 포함한 사유]. 의미를 확정할 수 없는 이야기는 이 함수가 판정하지 않는다."""
    code = draft.get('solution') or ''
    type_detail = str(type_detail or '').strip()
    try:
        tree = ast.parse(code)
    except (SyntaxError, TypeError):
        return []  # 기존 문법 검사가 사유를 낸다
    nodes = list(ast.walk(tree))
    calls = {_method(n) for n in nodes if isinstance(n, ast.Call)}
    text = str(draft.get('situation') or '') + ' ' + str(draft.get('brief') or '')
    brief = str(draft.get('brief') or '')
    out = []

    def add(rule, message):
        out.append(f'[{rule}] {message}')

    # 위치를 출력하는 find() 문제에서 0부터인지 1부터인지 빠지면 두 풀이가 모두 합리적이다.
    if (type_detail == '문자열 · 찾기·바꾸기' and calls & {'find', 'rfind', 'index', 'rindex'}
            and re.search(r'자리|위치|몇\s*번째', brief)
            and not re.search(r'[01]\s*(?:번|부터|에서\s*시작)|첫.{0,12}[01]', text)):
        add('output.index-base', '찾은 위치를 0부터 셀지 1부터 셀지 요청에 적어 주세요.')

    inputs = []
    rows = draft.get('inputs')
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and isinstance(row.get('v'), str) and len(row['v']) <= 120:
            try:
                inputs.append(ast.literal_eval(row['v']))
            except (ValueError, TypeError, SyntaxError, RecursionError):
                pass
    first_row = any(isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id == 'data'
                    and _constant(n.slice) == 0 for n in nodes)
    later_rows = any(isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id == 'data'
                     and isinstance(n.slice, ast.Slice) and _constant(n.slice.lower) == 1 for n in nodes)
    whole_mapping = any(_method(n) == 'dict' and n.args and isinstance(n.args[0], ast.Name)
                        and n.args[0].id == 'data' for n in nodes if isinstance(n, ast.Call))
    mixed_rows = False
    for value in inputs:
        if isinstance(value, list) and len(value) >= 2 and all(isinstance(row, list) and len(row) == 2 for row in value):
            signatures = {tuple('number' if type(cell) in (int, float) else type(cell).__name__ for cell in row) for row in value}
            mixed_rows |= len(signatures) > 1
    if (first_row and later_rows and mixed_rows and not whole_mapping
            and not (re.search(r'첫|맨\s*앞', text) and re.search(r'나머지|이후|다음\s*행|뒤의\s*행', text))):
        add('input.row-contract', '첫 행과 나머지 행의 칸 뜻이 다른데 입력 설명이 없어요. 초기 자료와 처리할 일을 한 목록에 숨기지 말고 단순한 입력으로 바꿔 주세요.')
    missing_index = False
    for n in nodes:
        if isinstance(n, ast.Subscript):
            index = _constant(n.slice)
            changed = any(
                getattr(prior, 'lineno', n.lineno) < n.lineno and (
                    isinstance(prior, ast.Call) and isinstance(prior.func, ast.Attribute)
                    and prior.func.attr in ('append', 'extend', 'insert', 'pop', 'remove', 'clear')
                    and ast.dump(prior.func.value) == ast.dump(n.value)
                    or isinstance(prior, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == 'data' for t in prior.targets)
                ) for prior in nodes)
            if type(index) is int and not changed:
                for value in inputs:
                    source = _input_value(n.value, value)
                    if isinstance(source, (list, str)) and not -len(source) <= index < len(source):
                        missing_index = True
    if missing_index and not re.search(r'없으면|없다면|없을\s*(?:때|경우)|없는\s*경우|부족하면|짧으면|미만이면|부족한\s*경우', text):
        add('input.missing-position', '자료 중 요청한 자리가 없는 경우가 있어요. 그때의 결과를 요청에 적거나 자료를 바꿔 주세요.')
    if _unconditional_bounds_error(tree, inputs):
        add('code.out-of-bounds', '자료 중 무조건 실행되는 자리 조회·삭제가 범위를 벗어나는 경우가 있어요. 짧은 자료도 처리해 주세요.')

    print_calls = [n for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'print']
    if any(_mapping(a, nodes) for n in print_calls for a in n.args) and not re.search(r'[{}]|콜론|따옴표', brief):
        add('output.mapping-format', '표 전체를 출력하려면 이름과 값을 어떤 모양으로 보여 줄지 요청에 적어 주세요. 특정 항목의 값이나 개수를 물어도 돼요.')
    output_names = {a.id for n in print_calls for a in n.args if isinstance(a, ast.Name)}
    fallback_words = set()
    output_values = [a for n in print_calls for a in n.args]
    output_values.extend(n.value for n in nodes if isinstance(n, ast.Assign)
                         and any(isinstance(t, ast.Name) and t.id in output_names for t in n.targets))
    for value in output_values:
        fallback_words.update(x.value for x in ast.walk(value) if isinstance(x, ast.Constant)
                              and isinstance(x.value, str) and x.value in ('없음', '통과', '재도전'))
    missing_words = sorted(w for w in fallback_words if w not in text)
    if missing_words:
        add('output.fallback-word', '코드가 출력하는 고정 낱말을 요청에도 적어 주세요: ' + ', '.join(missing_words))

    separators = {n.func.value.value for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and n.func.attr == 'join' and isinstance(n.func.value, ast.Constant) and isinstance(n.func.value.value, str)}
    concat_values = list(output_values)
    concat_values.extend(n.value for n in nodes if isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name)
                         and n.target.id in output_names and isinstance(n.op, ast.Add))
    for value in concat_values:
        if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
            separators.update(n.value for n in ast.walk(value) if isinstance(n, ast.Constant)
                              and isinstance(n.value, str) and n.value in (',', ', ', ' ', '/', '-', ''))
    if (re.search(r'이어|연결', brief) and separators
            and not re.search(r'쉼표|공백|띄어쓰기|줄바꿈|구분\s*없이|["\'`]|[/,;|]\s*(?:로|으로)', brief)
            and not (separators == {''} and '붙여' in brief)):
        add('output.separator', '여러 값을 이어 보여 줄 때의 구분자를 요청에 적어 주세요.')

    set_joins = [n for value in output_values for n in ast.walk(value) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute) and n.func.attr == 'join' and n.args
                and _from_set(n.args[0], nodes)]
    if set_joins and not re.search(r'가나다|사전순|오름차순|내림차순|입력.{0,5}순|원래.{0,5}순|나온.{0,5}순', text):
        add('output.set-order', '집합에서 나온 이름을 이어 보여 줄 때는 가나다순 등 출력 순서를 요청에 적어 주세요.')

    if type_detail == '집합 · 추가·삭제':
        lists = [v for value in inputs for v in (value.values() if isinstance(value, dict) else [value]) if isinstance(v, list)]
        duplicates = any(all(isinstance(x, (str, int, float, bool)) for x in value)
                         and len(value) != len(set(value)) for value in lists)
        counts_set = any(_method(n) == 'len' and n.args and _from_set(n.args[0], nodes)
                         for value in output_values for n in ast.walk(value) if isinstance(n, ast.Call))
        if duplicates and counts_set and not re.search(r'종류|가짓|몇\s*가지|한\s*번씩|한\s*번만|같은.{0,8}하나', text):
            add('output.duplicate-count', '같은 항목이 반복되는 자료예요. 항목 수인지 종류 수인지 요청에서 구별해 주세요.')

    # 입력 자료에 임의의 고정 항목을 넣거나 지우는 경우, 그 항목이 문제에 실제로 제시됐는지 확인한다.
    fixed_items = []
    for n in nodes:
        if not isinstance(n, ast.Call) or not isinstance(n.func, ast.Attribute) or not _input_collection(n.func.value, nodes):
            continue
        position = 1 if n.func.attr == 'insert' else 0
        if n.func.attr not in ('append', 'insert', 'remove', 'add', 'discard') or len(n.args) <= position:
            continue
        fixed_items.append(n.args[position])
    for n in nodes:
        targets = n.targets if isinstance(n, (ast.Assign, ast.Delete)) else []
        for target in targets:
            if (isinstance(target, ast.Subscript) and _mapping(target.value, nodes)
                    and _input_collection(target.value, nodes)):
                fixed_items.append(target.slice)
                if isinstance(n, ast.Assign):
                    fixed_items.append(n.value)
    for item in fixed_items:
        literal = _literal_string(item, nodes)
        if literal and len(literal.strip()) >= 2 and re.search(r'[가-힣A-Za-z]', literal):
            pattern = (r'(?<![가-힣A-Za-z0-9])' + re.escape(literal) +
                       r'(?=(?:으로|에서|에게|의|을|를|이|가|은|는|와|과|만|도|에|로)?(?:은|는|도|만)?(?:\s|[.?!,;:\'"`]|$))')
            if not re.search(pattern, text):
                add('input.unstated-item', '코드가 입력 자료를 바꿀 때 쓰는 고정 항목을 문제에 적어 주세요: ' + literal)

    for parent in nodes:
        for field in ('body', 'orelse', 'finalbody'):
            statements = getattr(parent, field, None)
            if not isinstance(statements, list):
                continue
            for first, second in zip(statements, statements[1:]):
                call = first.value if isinstance(first, ast.Expr) and isinstance(first.value, ast.Call) else None
                if (call and isinstance(call.func, ast.Attribute) and call.func.attr == 'append' and len(call.args) == 1
                        and isinstance(second, ast.Assign) and len(second.targets) == 1 and isinstance(second.targets[0], ast.Subscript)):
                    target = second.targets[0]
                    if (_constant(target.slice) == -1 and ast.dump(call.func.value) == ast.dump(target.value)
                            and ast.dump(call.args[0]) == ast.dump(second.value)
                            and not any(isinstance(x, (ast.Call, ast.NamedExpr)) for x in ast.walk(second.value))):
                        add('code.redundant-update', '바로 추가한 값을 같은 값으로 다시 덮고 있어요. 실제로 달라지는 변경으로 문제를 구성해 주세요.')

    if type_detail == '문자열 · 형식화':
        literals = []
        for n in nodes:
            if isinstance(n, ast.JoinedStr):
                literals.extend(x.value for x in n.values if isinstance(x, ast.Constant) and isinstance(x.value, str))
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and _method(n) == 'format'
                    and isinstance(n.func.value, ast.Constant) and isinstance(n.func.value.value, str)):
                try:
                    literals.extend(part for part, _, _, _ in string.Formatter().parse(n.func.value.value))
                except ValueError:
                    pass
        required = [re.sub(r'\s+', '', s).strip(' :/,-.!?') for s in literals]
        plain = re.sub(r'\s+', '', text)
        if any(s and s not in plain for s in required):
            add('output.format', '출력에 붙일 고정 문구와 형식을 요청에 보여 주세요. 코드에만 형식이 있어요.')

    def require(ok, rule, message):
        if not ok:
            add('type.' + rule, message)

    if type_detail == '문자열 · 찾기·바꾸기':
        require(bool(calls & {'find', 'rfind', 'index', 'rindex', 'replace', 'startswith', 'endswith', 'count'})
                or any(isinstance(n, (ast.In, ast.NotIn)) for n in nodes), 'string-search', '찾기·바꾸기 유형인데 문자열을 찾거나 바꾸는 연산이 없어요.')
    elif type_detail == '문자열 · 형식화':
        require('format' in calls or any(isinstance(n, ast.JoinedStr) for n in nodes),
                'string-format', '형식화 유형의 모범 답안은 f-string 또는 format()을 사용해 주세요.')
    elif type_detail.startswith('튜플 ·'):
        require('tuple' in calls or any(isinstance(n, ast.Tuple) and isinstance(n.ctx, ast.Load) for n in nodes),
                'tuple-create', '입력은 리스트로 받고, 풀이에서 튜플을 만들어 사용해 주세요.')
        if type_detail.endswith('언패킹'):
            require(any(isinstance(n, (ast.Tuple, ast.List)) and isinstance(n.ctx, ast.Store) and len(n.elts) >= 2 for n in nodes),
                    'tuple-unpack', '언패킹 유형인데 두 이름 이상으로 풀어 받는 부분이 없어요.')
    elif type_detail == '딕셔너리 · 키·값 순회':
        keyed_loop = any(isinstance(n, ast.For) and isinstance(n.iter, ast.Name)
                         and any(isinstance(s, ast.Subscript) and isinstance(s.value, ast.Name)
                                 and s.value.id == n.iter.id for s in ast.walk(n)) for n in nodes)
        keyed_comprehension = any(
            isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp))
            and any(isinstance(g.iter, ast.Name)
                    and any(isinstance(s, ast.Subscript) and isinstance(s.value, ast.Name)
                            and s.value.id == g.iter.id for s in ast.walk(n)) for g in n.generators)
            for n in nodes)
        require('items' in calls or keyed_loop or keyed_comprehension,
                'dict-iterate', '키·값 순회 유형인데 딕셔너리의 키와 값을 함께 순회하지 않아요.')
    elif type_detail == '집합 · 포함 확인':
        require(bool(calls & {'issubset', 'issuperset'}) or any(isinstance(n, (ast.In, ast.NotIn)) for n in nodes),
                'set-membership', '포함 확인 유형인데 포함 여부를 확인하지 않아요.')
    elif type_detail == '반복문 · 중첩 반복':
        require(_nested(tree, (ast.For, ast.While)) or any(isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp))
                                            and len(n.generators) >= 2 for n in nodes),
                'nested-loop', '중첩 반복 유형인데 반복 안의 반복이 없어요.')
    return list(dict.fromkeys(out))
