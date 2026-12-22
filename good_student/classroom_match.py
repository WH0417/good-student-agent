"""Link supplementary evidence to actual chapter, slide and question identities."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
import re

from .ingest import stable_id

# Generic course and language keywords should not, on their own, attach a note.
_GENERIC = frozenset('课堂 知识 重点 掌握 复习 考试 考点 必考 老师 学生 说明 内容 安排 数据 介绍 课程 示例 '
                     '应用 基础 软件 程序 平台 方法 实验 实现 例子 系统 什么 这里 我们 了解 注意 进行 使用 '
                     '一个 下面 关于 这个 部分 如何 可以 不要 需要 不是 讲解 总结 补充 技术 问题 原理 '
                     'null true false none class public private static void int string return import include '
                     'main print console function extends package from alter into insert table create '
                     'node name data'.split())
_WORD = re.compile(r'[a-zA-Z][a-zA-Z0-9_]+|[\u3400-\u9fff]{2,}')
_ACTIONS = re.compile(r'读|写|上传|下载|入栈|出栈|入队|出队|加密|解密|压缩|解压|导入|导出')
_OVERVIEW = re.compile(r'课程大纲|内容回顾|章节小结|课后练习|复习思考题|目录页|^目录\s*$')


def tokens(text):
    result = set()
    for raw in _WORD.findall(str(text)):
        if raw.isascii():
            words = [raw, *re.findall(r'[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z]+', raw)]
            result.update(word.casefold() for word in words if len(word) >= 2)
        else:
            result.update(raw[i:i+2] for i in range(len(raw)-1))
            result.update(raw[i:i+3] for i in range(len(raw)-2))
    return result - _GENERIC


def _score(query, document):
    shared = query & document
    # Matching a distinctive identifier is stronger than a two-character overlap.
    return sum(4 if t.isascii() and len(t) > 2 else 1 for t in shared)


def _text(row):
    return ' '.join(str(row.get(key) or '') for key in
                    ('title', 'summary', 'explanation', 'question', 'concepts', 'example', 'pitfalls'))


def _chapter(ch, sources):
    pages = []
    headings = {}
    aids = ch.get('material_bindings') or []
    if not aids:
        # Early packages list every cited file as a source, including shared
        # handouts and neighbouring decks. Prefer the chapter's own deck.
        possible = []
        title = tokens(ch.get('title', ''))
        for sid in ch.get('source_ids', []):
            source = sources.get(sid, {})
            if source.get('kind') != 'material':
                continue
            label = Path(source.get('filename', ''))
            if re.search('试卷|试题|真题|习题|自测|参考答案|考试说明|复习资料[-_ ]*(?:题目|答案)', label.stem):
                continue
            fmt = label.suffix.lower().lstrip('.')
            if re.search(r'教材|课本|教科书|textbook', label.stem, re.I):
                fmt = 'book'
            possible.append((_score(title, tokens(label.stem)), {'source_id': sid, 'format': fmt}))
        best = max((score for score, _ in possible), default=0)
        aids = [aid for score, aid in possible if score == best]
    body = tokens(_text(ch))
    for binding in aids:
        sid = binding['source_id']
        source = sources.get(sid, {})
        deck = binding.get('format') != 'book' and (
            source.get('location_type') == 'slide' or binding.get('format') in ('pdf', 'ppt', 'pptx'))
        for page in source.get('pages', []):
            number = page['number']
            if (number < binding.get('start_page', 1) or number > binding.get('end_page', number)):
                continue
            text = page.get('text') or ''
            terms = tokens(text)
            body.update(terms)
            if deck and terms:
                heading = ' '.join(text.strip().splitlines()[:2])[:70]
                # Identify operations by their local heading, not by coincidental
                # mentions of the opposite operation in a long example.
                specific = re.findall(r'(读|写)(?:操作|请求|过程|流程)', heading)
                actions = set(specific or _ACTIONS.findall(heading))
                if not _OVERVIEW.search(heading):
                    pages.append((sid, number, terms, actions))
                    headings[sid, number] = tokens(heading)
    return {'id': ch['id'], 'title': tokens(ch.get('title', '')), 'body': body,
            'sources': set(ch.get('source_ids', [])), 'bindings': aids, 'pages': pages,
            'headings': headings}


def _locations(index, query, owner, actions):
    ranked = []
    directly = []
    for chapter in index:
        if owner in chapter['sources'] and not chapter['bindings']:
            directly.append(chapter)
        title = _score(query, chapter['title'])
        body = _score(query, chapter['body'])
        if title >= 1 or body >= 3:
            ranked.append((title * 6 + body, chapter))
    ranked.sort(key=lambda pair: -pair[0])
    if len(directly) == 1:
        selected = directly
    elif ranked:
        # Use a single best chapter unless there is positive evidence for
        # *distinct* named subjects in the same passage.
        selected = [ranked[0][1]]
        if len(ranked) > 1:
            first, second = ranked[0][1], ranked[1][1]
            if (_score(query, first['title'] - second['title']) >= 4
                    and _score(query, second['title'] - first['title']) >= 4):
                selected.append(second)
        # Two or more equally weak generic matches do not establish a chapter.
        if len(ranked) > 1 and ranked[0][0] == ranked[1][0] and ranked[0][0] < 6:
            selected = []
    else:
        selected = []
    pages = []
    for chapter in selected:
        candidates = []
        for sid, n, terms, operations in chapter['pages']:
            score = _score(query, terms)
            if score < 4:
                continue
            if actions and operations:
                if not actions.intersection(operations):
                    continue
                if actions == operations:
                    score += 6
            candidates.append((score, sid, n, operations))
        # A joint topic such as read/write can have one slide per operation.
        # Preserve both precisely named slides, but don't guess among generic ties.
        specific = []
        for action in sorted(actions):
            related = [row for row in candidates if row[3] == {action}]
            if related:
                best = max(row[0] for row in related)
                exact = [row for row in related if row[0] == best]
                if len(exact) <= 2:
                    specific.extend(exact)
        if not specific and candidates:
            best = max(row[0] for row in candidates)
            exact = [row for row in candidates if row[0] == best]
            if len(exact) == 1 and not (len(actions) > 1 and exact[0][3] < actions and exact[0][3]):
                specific = exact
        for _, sid, number, _ in sorted(specific, key=lambda row: (row[1], row[2])):
            pages.append({'source_id': sid, 'page': number})
    return [ch['id'] for ch in selected], pages


def _related(query, bank, maximum):
    scores = [(score, identifier) for identifier, terms in bank if (score := _score(query, terms)) >= 3]
    return [identifier for _, identifier in sorted(scores, key=lambda pair: -pair[0])[:maximum]]


# A heading on a meeting transcript can apply to a dozen unrelated remarks.
# Never use the heading to establish a match. Recheck the actual explanation
# against the quoted speech, then against material in this course.
_TEACHING = {'knowledge', 'example', 'tip', 'pitfall', 'extension'}
_FILLER = frozenset(('通过 相关 根据 对应 不同 其中 这样 以及 还是 不能 如果 其他 具体 比如 例如 这些 '
                    '这种 可能 一般 主要 然后 时候 得到 对于 因为 所以 相同 需要 之后 表示 过程 '
                    '步骤 结果 情况 选择 操作 模型 训练 样本 算法 结构 参数 输入 输出 学习 分析 '
                    '预测 分类 计算 处理 生成 方式 关系 区别 定义 常用 条件 重要 关键 代码 章节 讲义 '
                    '选择题 作业 题目 例题 问答 题型 解答 分值 判断 答案 公式 解释 作用 表达 '
                    '个数 左上 左上角 上角 当前 数量 直接 数值 多个 层的 平均 均值 测试 类别 '
                    '每次 为正 为负 最小 最大 多数 '
                    'the and for that from with this are has not can when what how').split())


def _teaching(item):
    return (item.get('kind') in _TEACHING and not any(item.get(field) for field in
            ('claim_type', 'teacher_explicit', 'user_confirmed', 'reason')))


def _grounded_terms(item):
    text = item.get('text') or ''
    body = tokens(text) - _FILLER
    quote = ' '.join(str(r.get('quote') or '') for r in item.get('source_refs', []))
    for change in item.get('corrections', []):
        if change.get('from') and change.get('to'):
            quote = quote.replace(change['from'], change['to'])
    evidence = tokens(quote) - _FILLER
    # A correctly copied brief must not legitimize a different explanation.
    actions = set(_ACTIONS.findall(text))
    spoken = set(_ACTIONS.findall(quote))
    if not (body & evidence) or (actions and spoken and not actions & spoken):
        return set(), set(), set()
    brief = tokens(item.get('brief') or '') - _FILLER
    return body, brief, (body | brief) & evidence


def _teaching_pages(ch, body, brief, anchors, actions, preferred):
    ranked = []
    for sid, n, terms, operations in ch['pages']:
        if actions and operations and not actions & operations:
            continue
        shared = body & terms
        if not ((shared & anchors) - ch['common']):
            continue
        if brief and not brief & terms:
            continue
        score = _score(body, terms) + _score(brief, terms)
        # A single recurring identifier or a single short CJK fragment is
        # insufficient to place a remark on an exact slide.
        if score < 3 or _score(anchors, terms) < 2 or (
                len(shared | (brief & terms)) == 1 and not actions & operations):
            continue
        heading = ch['headings'][sid, n]
        if score == 3 and not shared & heading:
            continue
        score += 2 * _score(anchors, terms) + 2 * _score(shared, heading)
        if actions and actions == operations:
            score += 6
        ranked.append((score, sid, n, operations))
    if not ranked:
        return []

    def best(rows):
        high = max(row[0] for row in rows)
        close = [r for r in rows if high - r[0] <= 1]
        manual = [r for r in close if (r[1], r[2]) in preferred]
        return manual or (close if len(close) == 1 else [])

    selected = []
    if len(actions) > 1:
        for action in sorted(actions):
            precise = [r for r in ranked if r[3] == {action}]
            if precise:
                selected.extend(best(precise))
    return [{'source_id': sid, 'page': n}
            for _, sid, n, _ in sorted(selected or best(ranked), key=lambda row: (row[1], row[2]))]


def _teaching_chapters(index, body, anchors, preferred):
    ranked = []
    context = body | anchors
    for ch in index:
        terms = ch['body']
        if not body & anchors & terms:
            continue
        score = _score(context, terms)
        support = _score(anchors, terms)
        title = _score(anchors, ch['title'])
        slides = _score(anchors, ch['slide_terms'])
        if ch['id'] not in preferred and (score < 3 or support + title + slides < 2):
            continue
        score += 2 * support + 3 * title + slides
        ranked.append((score, ch))
    if not ranked:
        return []
    ranked.sort(key=lambda row: -row[0])
    high, winner = ranked[0]
    manual = [ch for score, ch in ranked if ch['id'] in preferred and score * 2 >= high]
    if manual:
        return manual
    if len(ranked) > 1:
        second_score, other = ranked[1]
        if (_score(anchors, winner['title'] - other['title']) >= 4 and
                _score(anchors, other['title'] - winner['title']) >= 4):
            return [winner, other]
        if high - second_score <= 1:
            return []
    return [winner]


def _teaching_related(bank, body, anchors, maximum, common=()):
    ranked = []
    for key, terms in bank:
        overlap = body & terms
        direct = anchors & terms
        if not (overlap & direct) or direct.issubset(common):
            continue
        score = _score(body, terms)
        if score >= 3:
            ranked.append((_score(anchors, terms) + score, key))
    return [key for _, key in sorted(ranked, key=lambda pair: -pair[0])[:maximum]]


def _realign(items, index, chapters, comparisons):
    valid = {ch['id'] for ch in index}
    for ch in index:
        counts = Counter(t for _, _, terms, _ in ch['pages'] for t in terms)
        # Downweight deck-wide vocabulary, especially running titles. A rare
        # term shared by speech, explanation and slide must remain.
        ch['slide_terms'] = set(counts)
        ch['common'] = ch['title'] | {k for k, n in counts.items() if n >= 3 and n * 5 >= len(ch['pages'])}
    questions, direct = defaultdict(list), defaultdict(list)
    for ch in chapters:
        for q in ch.get('questions', []):
            if not q.get('id'):
                continue
            if q.get('item_id'):
                direct[q['item_id']].append(q['id'])
            else:
                questions[ch['id']].append((q['id'], tokens(q.get('question', ''))))
    pairs = [(row['id'], tokens(f"{row.get('title', '')} {row.get('concepts', '')}"))
             for row in comparisons if row.get('id')]
    code = {i['id']: i.get('chapter_ids', []) for i in items if i.get('kind') == 'code'}
    for item in items:
        if not _teaching(item):
            continue
        manual = item.get('manual_match')
        chosen = set(item.get('chapter_ids', [])) if manual else set()
        pages = {(p['source_id'], p['page']) for p in item.get('page_refs', [])} if manual else set()
        body, brief, anchors = _grounded_terms(item)
        matches = _teaching_chapters(index, body, anchors, chosen)
        ids = [ch['id'] for ch in matches]
        if not ids and anchors:
            labs = {cid for key in item.get('code_ids', []) for cid in code.get(key, []) if cid in valid}
            if len(labs) == 1:
                ids = list(labs)
        actions = set(_ACTIONS.findall(item.get('text') or ''))
        refs = [r for ch in matches for r in _teaching_pages(ch, body, brief, anchors, actions, pages)]
        common = set().union(*(ch['title'] for ch in matches))
        related = _teaching_related((q for cid in ids for q in questions[cid]), body, anchors, 6, common)
        item.update(chapter_ids=ids, page_refs=refs,
                    question_ids=list(dict.fromkeys(direct[item['id']] + related)),
                    comparison_ids=_teaching_related(pairs, body, anchors, 4) if ids else [],
                    alignment='page' if refs else 'chapter' if ids else 'course' if anchors else 'unverified')
    return items


def realign_teaching(items, sources, chapters, comparisons=()):
    """Revalidate the teaching links of a package view in place, leaving evidence,
    exam decisions and program dependency identities untouched.
    """
    if not any(_teaching(item) for item in items):
        return items
    if not isinstance(sources, dict):
        sources = {source['id']: source for source in sources}
    if isinstance(comparisons, dict):
        comparisons = comparisons.values()
    return _realign(items, [_chapter(ch, sources) for ch in chapters], chapters, comparisons)


def _dependency_versions(graph):
    """Hash callers with their callees, including mutually recursive groups.

    Iterative two-pass SCC traversal keeps deeply chained examples linear and
    avoids interpreter recursion limits. Leaf IDs remain their original hashes.
    """
    order, visited, reverse = [], set(), defaultdict(list)
    for key, neighbors in graph.items():
        for dep in neighbors:
            reverse[dep].append(key)
        if key in visited:
            continue
        stack = [(key, False)]
        while stack:
            node, close = stack.pop()
            if close:
                order.append(node)
            elif node not in visited:
                visited.add(node)
                stack.append((node, True))
                stack.extend((peer, False) for peer in graph[node] if peer not in visited)
    visited.clear()
    groups = []
    for key in reversed(order):
        if key in visited:
            continue
        group, todo = set(), [key]
        while todo:
            node = todo.pop()
            if node not in visited:
                visited.add(node)
                group.add(node)
                todo.extend(reverse[node])
        groups.append(group)
    versions = {}
    for group in reversed(groups):
        dependencies = {versions[dep] for node in group for dep in graph[node] if dep not in group}
        digest = stable_id('dependencies_', sorted(group), sorted(dependencies))
        for node in group:
            versions[node] = stable_id('code_', node, digest) if graph[node] else node
    return versions


_STRINGS = r'''|'(?:\\.|[^'\n\\])*'|"(?:\\.|[^"\n\\])*"'''
_C_COMMENTS = re.compile(r'//[^\n]*|/\*[\s\S]*?\*/' + _STRINGS)
_HASH_COMMENTS = re.compile(r'#[^\n]*' + _STRINGS)


def _link_programs(items):
    declarations = defaultdict(set)
    programs = [item for item in items if item['kind'] == 'code']
    for item in programs:
        if item['symbol'] and item['language'] not in ('sql', 'hive', 'markdown'):
            declarations[(item['language'], item['symbol'])].add(item['id'])
    graph = {}
    for item in programs:
        language = item['language']
        mask = _HASH_COMMENTS if language in ('python', 'bash', 'shell') else _C_COMMENTS
        text = mask.sub(' ', item['snippet'])
        identifiers = re.findall(r'\b([a-zA-Z_]\w*)\s*\(', text)
        if language in ('bash', 'shell'):
            identifiers.extend(re.findall(r'^\s*([\w-]+)\b', text, re.M))
        graph[item['id']] = {next(iter(declarations[language, name])) for name in identifiers
                             if len(declarations.get((language, name), ())) == 1} - {item['id']}
    versions = _dependency_versions(graph)
    code = {}
    for item in programs:
        item['code_ids'] = sorted(versions[neighbor] for neighbor in graph[item['id']])
        item['id'] = versions[item['id']]
        code[item['id']] = tokens(item['snippet'] + ' ' + item['topic'])
    return code


def link_items(items, sources, chapters, comparisons):
    sources = {source['id']: source for source in sources}
    index = [_chapter(ch, sources) for ch in chapters]
    questions = [(q['id'], tokens(q.get('question', ''))) for ch in chapters
                 for q in ch.get('questions', []) if q.get('id')]
    if isinstance(comparisons, dict):
        comparisons = comparisons.values()
    pairs = [(entry['id'], tokens(_text(entry))) for entry in comparisons if entry.get('id')]
    code = _link_programs(items)
    for item in items:
        owner = item['source_refs'][0]['source_id']
        if item['kind'] == 'code':
            query = code[item['id']]
        else:
            query = tokens(item['topic'] + ' ' + item['text'])
            item['code_ids'] = _related(query, code.items(), 4)
        if _teaching(item):
            continue
        actions = set(_ACTIONS.findall(item['text'])) if item['kind'] != 'code' else set()
        item['chapter_ids'], item['page_refs'] = _locations(index, query, owner, actions)
        item['comparison_ids'] = _related(query, pairs, 4)
        item['question_ids'] = _related(query, questions, 6)
    if any(_teaching(item) for item in items):
        _realign(items, index, chapters, comparisons)
    by_id = {item['id']: item for item in items}
    # A lesson linked to a code-only experiment can use its precise file binding.
    for item in items:
        if item['chapter_ids'] or item['kind'] == 'code' or _teaching(item):
            continue
        bound = {cid for key in item['code_ids'] for cid in by_id[key]['chapter_ids']}
        if len(bound) == 1:
            item['chapter_ids'] = list(bound)

