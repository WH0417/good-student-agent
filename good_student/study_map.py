"""Compact study maps from authored themes and grounded, whole statements.

The overview owns its hierarchy. A link to a chapter never imports its tree.
The projection is disposable, so older packages remain readable and the
complete source, examples, annotations and chapter text stay intact.
"""
from collections import Counter, defaultdict
from html import unescape
from itertools import islice
from pathlib import Path
import re

from .knowledge import _MAP_NOISE, _mermaid_label


_TITLE = re.compile(r'^(?:第\s*[一二三四五六七八九十百\d]+\s*[章节讲]|(?:chapter|ch)\s*\d+'
                    r'(?:[-_]\d+ed)?\b|\d+(?=[\s、_-]))[\s：:、._-]*', re.I)
_DETAIL = re.compile(
    r'^(?:第?\s*\d+\s*[页题]|(?:例题?|习题|作业|图表?|表格?)\s*\d+\b|(?:例如|示例|举例|例如说|'
    r'例题|题型|题号|答案|注意事项|页码|来源|出处|提示|备注|如图|见图|参考答案|'
    r'example|fig(?:ure)?|exercise|slide|page)\s*[:：.，,\d]|(?:https?://|www\.))'
    r'|(?:待核对|需核实|回看原页|对照原页|回到课件|阅读材料|尚未生成|原图缺失|未识别|'
    r'仅供参考|版权所有|[0-9]{4}[-./年]\d{1,2}[-./月]\d{1,2})', re.I)
_BARE = re.compile(r'[+-]?\d+(?:[.,]\d+)*%?|[A-Za-z]\d+|[0-9a-fA-F]{16,}')
_RELATION = re.compile(
    r'决定|取决|影响|表示|用于|区分|意味着|通过|需要|必须|条件|前提|导致|依赖|才能|'
    r'等于|大于|小于|不能|不会|防止|相反|相比|优先|判断|根据|首先|再|越|增[大加]|减[少小]|'
    r'升高|降低|下降|改变|提高|计算|每[个次层]|只[有能计需]|产生|保持|来自|满足|若|则|先|后|'
    r'管理|负责|限制|反映|传输|保存|执行|提供|解释|得到|生成|选择|传播|分别|逐层|跟踪|时[要应]|关系|描述|依据|利用|'
    r'是|为|使|看|从|按|由|对比|[=≠≤≥→⇒]|'
    r'\b(?:is|are|when|if|then|because|depends?|requires?|means?|before|after|versus|vs)\b', re.I)
_FRAGMENT = re.compile(r'^(?:这[个种些一]|本[页章]|上述|如下|这里|其中|例如|比如|见第|图中|题中|什么是|如何|为什么|怎样|再用|再看|'
                       r'代入|下列|此外|所以|然后|最后|因此|由此|注意[，：]|它|其[作用]|'
                       r'this |these |for example|e\.g\.|see figure)', re.I)
_WORD = re.compile(r'[A-Za-z][A-Za-z0-9_+#]*|[\u3400-\u9fff]{2,}')


def _key(label):
    return re.sub(r'(?<=[\u3400-\u9fff])\s+|\s+(?=[\u3400-\u9fff])', '', label.strip(' 。；'))


def _terms(text):
    terms = set()
    for word in _WORD.findall(text):
        if word.isascii():
            if len(word) > 1:
                terms.add(word)
        else:
            terms.update(word[i:i+2] for i in range(len(word)-1))
    return terms


def _label(raw):
    value = raw.strip()
    wrapped = re.fullmatch(r'(?:[\w-]+)?(?:\(\((.+)\)\)|\[\"?(.+?)\"?\])', value)
    if wrapped:
        value = wrapped[1] or wrapped[2]
    return unescape(re.sub(r'<br\s*/?>', ' ', value, flags=re.I).strip('" ')).strip()


def _parse(text, title, pins):
    """Only interpret indentation-based maps. Preserve graph edges and cycles verbatim."""
    if not isinstance(text, str) or not re.match(r'^\s*mindmap\b', text):
        return None
    root = {'label': title, 'children': []}
    stack = [(-1, root)]
    for raw in text.expandtabs(4).strip().splitlines()[1:]:
        line = raw.strip()
        if not line or line.startswith(('%%', ':::', '::icon(')):
            continue
        depth = len(raw) - len(raw.lstrip())
        while depth <= stack[-1][0]:
            stack.pop()
        if len(stack) > 24:
            return None
        label = _label(line)
        if not label:
            continue
        name, _, takeaway = label.partition('｜')
        key = _key(name)
        parent = stack[-1][1]
        if key not in pins and (_MAP_NOISE.fullmatch(name) or _DETAIL.search(name)):
            stack.append((depth, parent))
            continue
        node = {'label': name.strip(), 'children': []}
        if takeaway.strip():
            node['takeaway'] = takeaway.strip()
        parent['children'].append(node)
        stack.append((depth, node))
    if len(root['children']) == 1:
        root = root['children'][0]
    return root


def _statements(text):
    """Never crop a sentence mid-condition, formula, or code block."""
    fenced = False
    for line in str(text or '').splitlines():
        line = line.strip()
        if line.startswith(('~~~', '```')):
            fenced = not fenced
            continue
        if fenced or line.startswith(('#', '|', '>', '$$', '![')):
            continue
        line = re.sub(r'^(?:[-*•]|\d+[.、)])\s+', '', line)
        line = re.sub(r'(?<![/\w])\*\*([^*\n]+)\*\*', r'\1', line)
        for piece in re.split(r'[。！？!?]|(?<=\.)\s+(?=[A-Z])', line):
            piece = piece.strip(' 。')
            piece = re.sub(r'（第\s*\d+(?:[–—~至-]\d+)?\s*页）$', '', piece)
            if (5 <= len(piece) <= (105 if piece.isascii() else 64)
                    and not _DETAIL.search(piece) and not _FRAGMENT.search(piece)
                    and not piece.endswith(('：', ':', '，', ',', '、', '…', '等于', '为', '是', '分别为', '如下'))
                    and not re.search(r'\d+\s*[×x]\s*\d+|(?:填空|简答|选择|判断)题|(?:假设|设有|已知|给定)\s*\d+|'
                                      r'略去|不讲|不考|考试|卷面|应对填空|简答|考点|要写清|不作要求|不要求', piece)
                    and not any(piece.count(char) % 2 for char in ('$', '`'))
                    and not re.search(r'第\s*\d+\s*[页题]|(?:课件|试卷|作业|老师|本节|PPT|讲义|本次考试|为例|复习|答题|原题|例题|示例|题目|考查|假设有|掌握|能解释|能画出)', piece)
                    and not _MAP_NOISE.fullmatch(piece)):
                yield piece


def _sentences(chapter):
    candidates = []
    for priority, key in ((3, 'summary'), (0, 'explanation')):
        parts = re.split(r'(?m)^#{1,6}\s+([^\n]+)$', str(chapter.get(key) or ''))
        for n in range(0, len(parts), 2):
            heading = _key(parts[n-1]) if n else ''
            if _DETAIL.search(heading) or re.search('例题|练习|算例|[待需]核对', heading):
                continue
            for sentence in _statements(parts[n]):
                if _RELATION.search(sentence):
                    candidates.append((sentence, _terms(sentence), priority, heading))
    return candidates


def _choose(node, sentences, used):
    """Prefer a stated rule to a list of labels; require support for the branch."""
    name = node['label']
    children = node['children']
    if node.get('takeaway') and not _DETAIL.search(node['takeaway']):
        return node['takeaway']
    terms = _terms(name)
    child_terms = [_terms(c['label']) - terms for c in children]
    recurring = {t for t, freq in Counter(t for group in child_terms for t in group).items() if freq > 1}
    child_terms = [group - recurring for group in child_terms]
    extra = set().union(*child_terms)
    options = []
    for sentence, tokens, priority, heading in sentences:
        match = len(tokens & terms)
        support = len(tokens & extra)
        related = sum(bool(tokens & group) for group in child_terms)
        exact = _key(name) in _key(sentence) and len(name) >= 2
        same_section = heading == _key(name)
        specific = match >= 2 and match * 2 >= len(terms)
        if not same_section and not exact and not specific and not (match and support >= 2) and related < 2:
            continue
        if children and not (same_section or support or match >= 3):
            continue
        score = (priority + 4 * exact + 9 * same_section + min(match, 4)
                 + min(support, 4) + min(related, 3)*3 - (len(sentence) > 48))
        options.append((score, sentence))
    # A concise authored child can already be the synthesis. Preserve the
    # relative order of connected steps; never invent a link between nouns.
    rules = []
    for child in children:
        text = child.get('takeaway') or child['label']
        if text in used or _key(text) == _key(name):
            continue
        if len(list(_statements(text))) == 1 and (re.search(r'[\u3400-\u9fff]{2,}(?:后|再|按|加|经|到|时|比|用|管|看|计|取)', text) or _RELATION.search(text) or
                len(children) == 1 and len(text) >= 9):
            rules.append(text.strip('。'))
    if rules:
        paired = len(rules) > 1 and len(rules[0]) + len(rules[1]) <= 36
        # A paired, branch-specific comparison outranks a chapter-wide
        # overview that happens to mention the same keywords.
        options.append((30 if paired else 7, '，'.join(rules[:2]) if paired else rules[0]))
    choices = [(score, text) for score, text in options if text not in used and _key(text) != _key(name)]
    return max(choices, default=(0, ''), key=lambda pair: pair[0])[1]


def _select(nodes, pins, limit):
    """Rank only when dense. Preserve the teaching order and explicit priorities."""
    seen, unique = set(), []
    for node in nodes:
        key = _key(node['label'])
        if not key or key in seen:
            continue
        seen.add(key)
        if key not in pins and not (node['children'] or node.get('takeaway')):
            if (len(nodes) > 5 and _BARE.fullmatch(key)) or len(key) > 95:
                continue
        unique.append(node)
    if len(unique) <= limit:
        return unique
    def score(node):
        return (bool(node.get('takeaway')), bool(node['children']), bool(_RELATION.search(node['label'])),
                len(node['label']) >= 5)
    best = sorted(range(len(unique)), key=lambda i: score(unique[i]), reverse=True)[:limit]
    def pinned(node):
        return _key(node['label']) in pins or any(pinned(c) for c in node['children'])
    return [n for i, n in enumerate(unique) if i in best or pinned(n)]


def _chapter_map(tree, sentences, pins):
    used, branches = set(), []
    def marked(children):
        for child in children:
            if _key(child['label']) in pins:
                yield child
            yield from marked(child['children'])
    for raw in _select(tree['children'], pins, 6):
        if _key(raw['label']) == _key(tree['label']) and raw['children']:
            branches.extend(_chapter_map(raw, sentences, pins)['children'])
            continue
        children = marked(raw['children'])
        branch = {'label': raw['label'], 'children': [dict(label=n['label'], children=[]) for n in children]}
        rule = _choose(raw, sentences, used)
        if rule:
            used.add(rule)
            branch['takeaway'] = rule
        branches.append(branch)
    return dict(label=tree['label'], distilled=True, children=branches)


def _name(label):
    label = re.sub(r'\.(pdf|pptx?)$', '', label, flags=re.I)
    label = re.sub(r'[\s（(]*(?:授课版|(?:新)?课件持续更新)[）)]?\s*$', '', label)
    return _key(_TITLE.sub('', label)).strip()


def _chapter_index(chapters):
    names = defaultdict(set)
    for chapter in chapters:
        for name in (chapter['title'], chapter.get('mindmap_nodes', {}).get('label', '')):
            if _name(name):
                names[_name(name)].add(chapter['id'])
    return {name: next(iter(ids)) for name, ids in names.items() if len(ids) == 1}


def _chapter_point(chapter, subject):
    """Use the chapter synopsis or opening principle, never an arbitrary leaf."""
    for text in (chapter.get('summary'), chapter.get('explanation')):
        opening = list(islice(_statements(text), 3))
        valid = [s for s in opening if _RELATION.search(s) and len(s) <= (98 if s.isascii() else 48)
                 and not s.startswith(('先练', '做题', '算完', '练习', '写成', '代入', '例，', '解，', '当题目'))
                 and not re.search(r'\d+[.、]|\d+[/×]\d+|[A-Za-z]\d+\s*=', s)]
        if valid:
            return max(valid, key=lambda s: (subject in s, len(s) >= 12))
    return ''


def _topic_point(label, owner, evidence):
    """Recover a cross-chapter topic only if a single sentence covers its terms."""
    terms = _terms(label)
    if not terms:
        return ''
    ranked = []
    for cid, sentences in evidence.items():
        if owner and cid != owner:
            continue
        for text, words, source, _ in sentences:
            if not (terms & words) or _key(text) == _key(label):
                continue
            exact = len(label) >= 3 and _key(label) in _key(text)
            hits = len(terms & words)
            if not exact and not (hits >= 2 and hits * 4 >= 3 * len(terms)):
                continue
            if len(terms) == 1 and not text.startswith(label):
                continue
            ranked.append((hits + 3 * exact + source, cid, text))
    if not ranked:
        return ''
    best = max(ranked, key=lambda match: match[0])
    if any(other != best[1] and score >= best[0]-1 for score, other, _ in ranked):
        return ''
    return best[2]


def _course_map(tree, chapters, pins, evidence):
    names = _chapter_index(chapters)
    chapters_by_id = {ch['id']: ch for ch in chapters}
    # Remove file sequence codes only when the same prefix recurs across
    # this course. Standalone model names and numbered standards stay literal.
    prefix = re.compile(r'^([A-Za-z]+[-_])\d+[-_](.+)$')
    prefixes = Counter(match[1] for ch in chapters if (match := prefix.match(ch['title'])))
    title_terms = {cid: _terms(_name(ch['title'])) for cid, ch in chapters_by_id.items()}
    frequency = Counter(t for terms in title_terms.values() for t in terms)
    def identify(name):
        if name in names:
            return names[name]
        words = _terms(name)
        matches = []
        for cid, terms in title_terms.items():
            rare = [word for word in words & terms if frequency[word] == 1]
            if (len(rare) >= 2 and 2 * len(words & terms) >= len(words) or
                    any(t.isascii() and len(t) >= 3 for t in rare)):
                matches.append(cid)
        return matches[0] if len(matches) == 1 else None
    linked = set()
    def branch(raw, level):
        result = {'label': raw['label'], 'children': []}
        if raw.get('takeaway') and not _DETAIL.search(raw['takeaway']):
            result['takeaway'] = raw['takeaway']
        name = _name(raw['label'])
        cid = identify(name) if not raw['children'] or level >= 2 else names.get(name)
        if cid and cid not in linked:
            result['chapter_id'] = cid
            linked.add(cid)
            match = prefix.match(name)
            if match and prefixes[match[1]] > 1:
                result['label'] = re.sub(r'[-_]20\d{6}$', '', match[2])
            if 'takeaway' not in result and name in names:
                conclusion = _chapter_point(chapters_by_id[cid], result['label'])
                if conclusion:
                    result['takeaway'] = conclusion
        if level == 1 and not cid:
            result['children'] = [branch(child, 2) for child in _select(raw['children'], pins, 5)]
        elif raw['children'] and 'takeaway' not in result:
            rule = _choose(raw, [], set())
            if rule:
                result['takeaway'] = rule
        if not result['children'] and 'takeaway' not in result:
            rule = _topic_point(result['label'], cid, evidence)
            if rule:
                result['takeaway'] = rule
        return result
    return dict(label=tree['label'], distilled=True,
                children=[branch(n, 1) for n in _select(tree['children'], pins, 7)])


def as_mermaid(tree):
    lines = ['mindmap']
    def visit(node, depth):
        label = node['label']
        if node.get('takeaway'):
            label += '｜' + node['takeaway']
        lines.append('  ' * depth + 'n%d["%s"]' % (len(lines), _mermaid_label(label)))
        for child in node['children']:
            visit(child, depth+1)
    visit(tree, 1)
    return '\n'.join(lines)


def outline_map(entries):
    """The lightweight CLI has excerpts, but no authored chapter hierarchy.

    Keep small maps literal. For dense slide indexes, group by the actual
    source and prefer supported headings over the longest list of slide titles.
    """
    groups = defaultdict(list)
    pins = set()
    for text, item, marked in entries:
        if marked:
            pins.add(_key(text))
        ref = next(iter(item.get('source_refs', [])), {})
        source = (ref.get('source_id'), ref.get('filename'))
        node = {'label': text, 'children': []}
        if not marked and item.get('content_type') != 'code':
            sentence = next((s for s in _statements(item.get('text', '')[:1200])
                             if _RELATION.search(s) and _key(text) in _key(s) and _key(text) != _key(s)), '')
            if sentence:
                node['takeaway'] = sentence
        groups[source].append(node)
    result = []
    for (_, filename), branches in groups.items():
        selected = _select(branches, pins, 5)
        if len(groups) > 1 and filename and len(branches) > 1:
            result.append(dict(label=Path(filename).stem, children=selected))
        else:
            result.extend(selected)
    return as_mermaid(dict(label='课程知识脉络', children=result)) + '\n'


def project_maps(bundle):
    """Derive the same study maps for new builds, existing snapshots and export."""
    pins = {_key(f['topic_title']) for f in bundle.get('focus', []) if f.get('topic_title')
            and f.get('status', 'active') == 'active' and f.get('source_type') != 'agent_inferred'}
    chapters = bundle['chapters']
    evidence = {}
    for chapter in chapters:
        tree = _parse(chapter.get('mindmap'), chapter['title'], pins)
        if tree and tree['children']:
            evidence[chapter['id']] = _sentences(chapter)
            chapter_map = _chapter_map(tree, evidence[chapter['id']], pins)
            if chapter_map['children']:
                chapter['mindmap_nodes'] = chapter_map
    tree = _parse(bundle.get('mindmap'), bundle['manifest'].get('course_name', ''), pins)
    if tree and tree['children']:
        overview = _course_map(tree, chapters, pins, evidence)
        if overview['children']:
            bundle['mindmap_nodes'] = overview
