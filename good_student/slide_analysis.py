"""Course-scoped summaries and cached analysis of extracted slide text."""

from hashlib import sha256
import json
from pathlib import Path
import re

from .packages import PackageManager
from .review_notes import chapter_issues, details_at
from .storage import DataError, atomic_json


_VERSION = 1
_DECK_SUFFIXES = {'.ppt', '.pptx'}
_BULLET = re.compile(r'^\s*[•·●◆▪■►]+\s*')
_CATEGORY = (
    ('易错', re.compile(r'注意|容易|不要|不同|区别|不能|不得|避免|仅能|务必')),
    ('示例', re.compile(r'例[题如子]|示例|案例|例如|举例|假设')),
    ('步骤', re.compile(r'步骤|流程|依次|首先|其次|如何|方法|操作|执行|使用')),
    ('概念', re.compile(r'定义|概念|特点|原理|简称|是指|称为|用于|作用|分为')),
)
_COMMAND = re.compile(
    r'^(?:sudo\s+)?(?:chmod|chown|chgrp|umask|useradd|usermod|userdel|passwd|groupadd|'
    r'ls|pwd|cd|cp|mv|rm|mkdir|rmdir|touch|cat|head|tail|find|grep|awk|sed|wc|sort|'
    r'ps|top|kill|jobs|fg|bg|nice|renice|mount|umount|df|du|tar|gzip|man|echo|'
    r'systemctl|ip|ping|ssh|bash|sh|apt|apt-get|dpkg|rpm|yum|dnf|vim)(?:\s+[^\u3400-\u9fff]+)?$'
)
_PROMPT = re.compile(
    r'^(?:[$#＄＃]\s+|\[[\w.-]+@[\w.-]+(?:\s[^\]]+)?\][#$＄＃]?\s*|(?:示例)?命令\s*[:：]\s*)'
)


def _is_deck(source):
    path = source.get('stored_path') or source.get('filename') or ''
    return Path(path).suffix.lower() in _DECK_SUFFIXES


def slide_sources(state):
    """Return only archived slides with real extracted page positions."""
    return [sid for sid, source in state['sources'].items()
            if _is_deck(source) and source.get('pages') and source.get('status') in ('partial', 'complete')]


def deck_identity(source):
    pages = [(page.get('number'), page.get('text', '')) for page in source.get('pages', [])]
    encoded = json.dumps(pages, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return {'version': _VERSION, 'source_sha256': source.get('sha256'), 'page_digest': sha256(encoded).hexdigest()}


def _cache_path(service, cid, sid):
    return service.store.contained(cid, f'processing/{sid}/slide_analysis.json')


def guidance_path(service, cid, sid):
    return service.store.contained(cid, f'processing/{sid}/slide_guidance.json')


def _read_matching(path, source):
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if isinstance(saved, dict) and saved.get('identity') == deck_identity(source):
        return saved
    return None


def _cached_deck(service, cid, source):
    saved = _read_matching(_cache_path(service, cid, source['id']), source)
    deck = saved.get('deck') if saved else None
    if isinstance(deck, dict) and deck.get('source_id') == source['id'] and isinstance(deck.get('pages'), list):
        return deck
    return None


def has_cached_deck(service, cid, source):
    return _cached_deck(service, cid, source) is not None


def _guided_deck(service, cid, source):
    saved = _read_matching(guidance_path(service, cid, source['id']), source)
    guided = saved.get('guided') if saved else None
    if not isinstance(guided, list):
        return []
    return [item for item in guided if isinstance(item, dict)
            and all(key in item for key in ('start', 'end', 'title', 'text'))]


def read_guided_deck(service, cid, sid):
    state = service.store.read(cid)
    source = state['sources'].get(sid)
    return _guided_deck(service, cid, source) if source and _is_deck(source) else []


def _with_guidance(service, cid, source, deck):
    guided = _guided_deck(service, cid, source)
    return {**deck, 'guided': guided} if guided else deck


def _lines(text):
    seen = set()
    for raw in text.splitlines():
        line = ' '.join(_BULLET.sub('', raw).split())
        if not line or line in seen or re.fullmatch(r'\d+', line):
            continue
        seen.add(line)
        yield line


def _short(text, size):
    text = text.strip()
    return text if len(text) <= size else text[:size - 1].rstrip() + '…'


def _commands(lines):
    result = []
    for line in lines:
        candidates = re.findall(r'`([^`]+)`', line)
        # Recognize a displayed shell prompt or a command label, without
        # interpreting surrounding prose as runnable shell syntax.
        code = _PROMPT.sub('', line)
        if code != line or re.search(r'\s', code):
            candidates.append(code)
        for item in candidates:
            item = item.strip()
            if len(item) <= 130 and _COMMAND.fullmatch(item) and item not in result:
                result.append(item)
    return result[:4]


def _ref(source, page):
    loc = source.get('location_type')
    loc = loc if loc in ('slide', 'page', 'text_block', 'image') else 'page'
    return {'source_id': source['id'], 'filename': source['filename'], 'locator': {loc: page['number']}}


def _card(source, page):
    lines = list(_lines(page.get('text') or ''))
    title = f"第 {page['number']} 页"
    if lines and len(lines[0]) <= 72 and not lines[0].endswith(('。', '；', '！', '？')):
        title = lines.pop(0)
    points = []
    selected = set()
    # Give the different types a place on the card even when the first text
    # block is long. Restore source order after selection.
    for category, match in _CATEGORY:
        for index, line in enumerate(lines):
            if index not in selected and match.search(line):
                points.append((index, f'{category} · {_short(line, 168)}'))
                selected.add(index)
                break
    for index, line in enumerate(lines):
        if len(points) >= 4:
            break
        if index not in selected:
            points.append((index, f'要点 · {_short(line, 168)}'))
    return {'number': page['number'], 'title': title,
            'points': [point for _, point in sorted(points)] or (
                ['本页仅提取到标题，请参照课件。'] if title != f"第 {page['number']} 页"
                else ['本页无已提取的文字，请查看原幻灯片。']),
            'commands': _commands(lines + [title]), 'ref': _ref(source, page)}


def analyze_deck(service, cid, sid, on_progress=None):
    state = service.store.read(cid)
    source = state['sources'].get(sid)
    if not source or sid not in slide_sources(state):
        raise DataError('该资料不是本课可分析的 PPT')
    pages = source['pages']
    total = len(pages)

    def report(completed):
        if on_progress:
            on_progress({'completed': completed, 'total': total, 'unit': '页', 'phase': 'PPT 逐页分析'})

    deck = _cached_deck(service, cid, source)
    if deck is not None:
        report(total)
        return _with_guidance(service, cid, source, deck)

    report(0)
    cards = []
    for index, page in enumerate(pages, 1):
        cards.append(_card(source, page))
        if index < total and index % 12 == 0:
            report(index)
    deck = {'source_id': sid, 'filename': source['filename'], 'pages': cards,
            'warnings': ['基于 PPT 已提取的文字分析，图表、公式和动画请对照原页。']}
    report(total)  # Cancel before publishing new results.
    atomic_json(_cache_path(service, cid, sid), {'identity': deck_identity(source), 'deck': deck})
    return _with_guidance(service, cid, source, deck)


def _active_manifest(service, manager, cid, package_id):
    if package_id:
        return manager._manifest(cid, package_id)
    for pointer in ('latest', 'current'):
        path = service.store.contained(cid, f'packages/{pointer}.json')
        if path.is_file():
            try:
                package_id = json.loads(path.read_text(encoding='utf-8'))['package_id']
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise DataError('无法读取本课复习包指向') from exc
            return manager._manifest(cid, package_id)
    root = service.store.contained(cid, 'packages')
    manifests = [manager._manifest(cid, path.parent.name) for path in root.glob('pkg_*/manifest.json')
                 if re.fullmatch(r'pkg_[0-9a-f]{12}', path.parent.name)]
    return max(manifests, key=lambda item: (item.get('created_at', ''), item['id']), default=None)


def _chapter_data(manager, cid, manifest, chapter_id):
    if not chapter_id:
        return None, None
    plans = manifest.get('chapters', []) if manifest else []
    plan = next((item for item in plans if item.get('id') == chapter_id), None)
    if not plan:
        raise DataError('章节不属于当前课程复习包')
    if plan.get('status') != 'complete':
        return plan, None
    path = manager._chapter_path(cid, manifest['id'], chapter_id)
    try:
        chapter = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise DataError('无法读取该章已有讲解') from exc
    if not isinstance(chapter, dict) or chapter.get('id') != chapter_id:
        raise DataError('章节记录异常')
    return plan, chapter


def _confirmed_points(state, ids, plan, chapter):
    selected = set(ids)
    relevant_text = ' '.join(str(item.get('title', '')) + str(item.get('summary', '')) for item in (plan or {}, chapter or {}))
    points, refs = [], []
    for item in state.get('focus', {}).values():
        if item.get('status', 'active') != 'active' or item.get('source_type') not in ('user_designated', 'teacher_explicit'):
            continue
        title = item.get('topic_title')
        if not title:
            continue
        evidence = [e for e in [*item.get('evidence', []), item.get('candidate_context') or {}]
                    if e.get('source_id') in selected and e.get('locator')]
        if item['source_type'] == 'teacher_explicit' and not evidence:
            continue
        topic = state.get('topics', {}).get(item.get('topic_id'), {})
        selected_topic = any(ref.get('source_id') in selected for ref in topic.get('source_refs', []))
        if plan and not (evidence or selected_topic or title in relevant_text):
            continue
        label = '你确认的重点' if item['source_type'] == 'user_designated' else '老师明确强调'
        points.append({'label': label, 'topic': _short(title, 120)})
        for ref in evidence[:2]:
            sid = ref['source_id']
            refs.append({'source_id': sid, 'filename': state['sources'][sid]['filename'], 'locator': ref['locator']})
        if len(points) == 5:
            break
    return points, refs


def _fallback_summary(state, ids):
    selected = [state['sources'][sid] for sid in ids]
    selected.sort(key=lambda source: source.get('kind') != 'course_focus')
    points, refs = [], []
    for source in selected:
        pages = [p for p in source.get('pages', []) if str(p.get('text') or '').strip()]
        pages = sorted(pages, key=lambda page: not re.search(r'重点|必考|学习目标|主要内容|小结', page['text']))
        for page in pages[:2 if source.get('kind') == 'course_focus' else 1]:
            lines = [line for line in _lines(page['text']) if len(line) > 5]
            if not lines:
                continue
            lines.sort(key=lambda line: not re.search(r'重点|必考|了解|掌握|注意', line))
            points.append('- ' + '；'.join(_short(line, 110) for line in lines[:2]))
            refs.append(_ref(source, page))
            if len(points) >= 5:
                return points, refs
    return points, refs


def _focus_summary(state, ids, plan, chapter, *, include_example):
    confirmed, refs = _confirmed_points(state, ids, plan, chapter)
    sections = [{'items': confirmed}] if confirmed else []
    if chapter and str(chapter.get('summary') or '').strip():
        sections.append({'text': chapter['summary'].strip()})
        refs.extend(r for r in chapter.get('source_refs', []) if r.get('source_id') in ids)
        if include_example and chapter.get('examples'):
            example = chapter['examples'][0]
            question, solution = str(example.get('question') or ''), str(example.get('solution') or '')
            if 0 < len(question) <= 400 and 0 < len(solution) <= 700:
                sections.append({'heading': '典型例子', 'text': f'{question}\n\n{solution}'})
        pitfalls = [f'- {_short(str(item), 150)}' for item in chapter.get('pitfalls', [])[:3]]
        if pitfalls:
            sections.append({'heading': '易混点', 'text': '\n'.join(pitfalls)})
    else:
        points, evidence = _fallback_summary(state, ids)
        if points:
            sections.append({'heading': '资料中的复习线索', 'text': '\n'.join(points)})
            refs.extend(evidence)
    unique = {json.dumps(ref, ensure_ascii=False, sort_keys=True): ref for ref in refs}
    # Keep the Markdown representation available to existing API clients.
    blocks = []
    for section in sections:
        if 'items' in section:
            blocks.append('\n'.join(f"- {item['label']} · {item['topic']}" for item in section['items']))
        else:
            title = f"**{section['heading']}**\n\n" if 'heading' in section else ''
            blocks.append(title + section['text'])
    return {'text': '\n\n'.join(blocks) or '暂无可用于总结的资料文字。',
            'sections': sections, 'refs': list(unique.values())[:12]}


def chapter_insights(service, cid, package_id=None, chapter_id=None):
    state = service.store.read(cid)
    manager = PackageManager(service)
    manifest = _active_manifest(service, manager, cid, package_id)
    plan, chapter = _chapter_data(manager, cid, manifest, chapter_id)
    scope = (plan or manifest or {}).get('source_ids', list(state['sources']))
    scope = [sid for sid in scope if sid in state['sources']]
    mode = state['course'].get('mode') or 'pass'
    focus = _focus_summary(state, scope, plan, chapter, include_example=mode == 'high')
    slides = {'status': 'hidden', 'decks': []}
    if mode == 'high':
        selected = [state['sources'][sid] for sid in scope if _is_deck(state['sources'][sid])]
        readable = set(slide_sources(state))
        available = [source for source in selected if source['id'] in readable]
        if not available:
            slides.update(status='missing', message='课件尚未提取出页面文字。' if selected else '这里没有 PPT 课件。')
        else:
            decks = []
            issues = chapter_issues(chapter or plan or {}, state['sources'])
            for source in available:
                cached = _cached_deck(service, cid, source)
                if cached is not None:
                    deck = _with_guidance(service, cid, source, cached)
                    for page in deck['pages']:
                        details = details_at(issues, source['id'], page['number'])
                        page['review_details'] = details
                        page['review_notes'] = list(dict.fromkeys(item['message'] for item in details))
                    decks.append(deck)
            complete = len(decks) == len(available)
            message = None if complete else 'PPT 逐页分析正在等待加载。'
            if complete and len(available) < len(selected):
                message = f'另有 {len(selected) - len(available)} 份课件尚未提取出页面文字。'
            slides.update(status='ready' if complete else 'waiting', decks=decks,
                          message=message)
    return {'mode': mode, 'focus': focus, 'slides': slides}
