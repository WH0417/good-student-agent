"""Course-scoped summaries and cached analysis of extracted slide text."""

from hashlib import sha256
import json
import re

from .packages import PackageManager
from .chapter_sources import presentation_format
from .review_notes import chapter_issues, details_at
from .storage import DataError, atomic_json


_VERSION = 1
_BULLET = re.compile(r'^\s*[•·●◆▪■►]+\s*')
_COMMAND = re.compile(
    r'^(?:sudo\s+)?(?:chmod|chown|chgrp|umask|useradd|usermod|userdel|passwd|groupadd|'
    r'ls|pwd|cd|cp|mv|rm|mkdir|rmdir|touch|cat|head|tail|find|grep|awk|sed|wc|sort|'
    r'ps|top|kill|jobs|fg|bg|nice|renice|mount|umount|df|du|tar|gzip|man|echo|'
    r'systemctl|ip|ping|ssh|bash|sh|apt|apt-get|dpkg|rpm|yum|dnf|vim)(?:\s+[^\u3400-\u9fff]+)?$'
)
_PROMPT = re.compile(
    r'^(?:[$#＄＃]\s+|\[[\w.-]+@[\w.-]+(?:\s[^\]]+)?\][#$＄＃]?\s*|(?:示例)?命令\s*[:：]\s*)'
)


def slide_sources(state, store=None):
    """Return only archived slides with real extracted page positions."""
    return [sid for sid, source in state['sources'].items()
            if source.get('pages') and source.get('status') in ('partial', 'complete')
            and presentation_format(source, store, state['course']['id'])]


def deck_identity(source):
    pages = [(page.get('number'), page.get('text', '')) for page in source.get('pages', [])]
    encoded = json.dumps(pages, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return {'version': _VERSION, 'source_sha256': source.get('sha256'), 'page_digest': sha256(encoded).hexdigest()}


def _cache_path(service, cid, sid):
    return service.store.contained(cid, f'processing/{sid}/slide_analysis.json')


def guidance_path(service, cid, sid, exclusions='', *, draft=False):
    suffix = '_' + sha256(exclusions.encode('utf-8')).hexdigest() if exclusions else ''
    stem = 'slide_guidance_draft' if draft else 'slide_guidance'
    return service.store.contained(cid, f'processing/{sid}/{stem}{suffix}.json')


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
        # Older caches contain four keyword-selected lines per page. Read the
        # archived text again so the source view also includes the omitted lines.
        if any('source_text' not in page for page in deck['pages']):
            return {**deck, 'pages': [_card(source, page) for page in source['pages']]}
        return deck
    return None


def has_cached_deck(service, cid, source):
    return _cached_deck(service, cid, source) is not None


def _lesson_content(service, cid, source, exclusions=''):
    from .slide_guidance import _read_guidance_draft, readable_lessons

    saved = _read_matching(guidance_path(service, cid, source['id'], exclusions), source)
    lessons = readable_lessons(source, saved or {})
    if lessons['guidance_ready']:
        return lessons
    draft = _read_guidance_draft(service, cid, source, exclusions)
    return readable_lessons(source, draft) if draft else lessons


def read_guided_deck(service, cid, sid):
    state = service.store.read(cid)
    source = state['sources'].get(sid)
    return _lesson_content(service, cid, source, state['course'].get('exam_exclusions', ''))['guided'] if source and presentation_format(source, service.store, cid) else []


def _with_guidance(service, cid, source, deck, exclusions=''):
    return {**deck, 'format': presentation_format(source, service.store, cid),
            **_lesson_content(service, cid, source, exclusions)}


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
    text = page.get('text') or ''
    lines = list(_lines(text))
    title = f"第 {page['number']} 页"
    if lines and len(lines[0]) <= 72 and not lines[0].endswith(('。', '；', '！', '？')):
        title = lines[0]
    return {'number': page['number'], 'title': title, 'source_text': text,
            'commands': _commands(lines), 'ref': _ref(source, page)}


def analyze_deck(service, cid, sid, on_progress=None):
    state = service.store.read(cid)
    source = state['sources'].get(sid)
    if not source or sid not in slide_sources(state, service.store):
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
    return plan, manager._saved_chapter(cid, manifest['id'], plan)


def _confirmed_points(state, ids, plan, chapter):
    selected = set(ids)
    bounded = {b['source_id']: (b['start_page'], b['end_page'])
               for b in (plan or {}).get('material_bindings', []) if 'start_page' in b}
    def relevant(ref):
        sid = ref.get('source_id')
        if sid not in selected:
            return False
        if sid not in bounded:
            return True
        loc = ref.get('locator') or {}
        page = next((loc[k] for k in ('slide', 'page', 'text_block') if isinstance(loc.get(k), int)), None)
        return page is not None and bounded[sid][0] <= page <= bounded[sid][1]
    relevant_text = ' '.join(str(item.get('title', '')) + str(item.get('summary', '')) for item in (plan or {}, chapter or {}))
    points, refs = [], []
    for item in state.get('focus', {}).values():
        if item.get('status', 'active') != 'active' or item.get('source_type') not in ('user_designated', 'teacher_explicit'):
            continue
        title = item.get('topic_title')
        if not title:
            continue
        evidence = [e for e in [*item.get('evidence', []), item.get('candidate_context') or {}]
                    if relevant(e) and e.get('locator')]
        if item['source_type'] == 'teacher_explicit' and not evidence:
            continue
        topic = state.get('topics', {}).get(item.get('topic_id'), {})
        selected_topic = any(relevant(ref) for ref in topic.get('source_refs', []))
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


def _focus_summary(state, ids, plan, chapter, *, include_example, use_source_fallback=True):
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
    elif use_source_fallback:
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
    if manifest:
        manifest['chapters'] = manager.chapter_directory(cid, state, manifest)
    plan, chapter = _chapter_data(manager, cid, manifest, chapter_id)
    scope = (plan or manifest or {}).get('source_ids', list(state['sources']))
    scope = [sid for sid in scope if sid in state['sources']]
    mode = state['course'].get('mode') or 'pass'
    bindings = (plan or {}).get('material_bindings')
    # A textbook can supply several chapters. Limit the preview to the bound
    # page range instead of quoting the same cover or first chapter every time.
    summary_state = state
    if bindings and not chapter:
        bound_sources = state['sources'].copy()
        for b in bindings:
            if 'start_page' in b:
                source = bound_sources[b['source_id']]
                bound_sources[b['source_id']] = {**source, 'pages': [
                    p for p in source.get('pages', []) if b['start_page'] <= p['number'] <= b['end_page']]}
        summary_state = {**state, 'sources': bound_sources}
    exclusions = (manifest if manifest else state['course']).get('exam_exclusions', '')
    if manifest and manifest.get('excluded_focus_ids'):
        omitted = set(manifest['excluded_focus_ids'])
        summary_state = {**summary_state, 'focus': {fid: item for fid, item in state['focus'].items() if fid not in omitted}}
    focus = _focus_summary(summary_state, scope, plan, chapter, include_example=mode == 'high',
                           use_source_fallback=not exclusions)
    slides = {'status': 'hidden', 'decks': []}
    if mode == 'high':
        deck_ids = scope if bindings is None else [b['source_id'] for b in bindings if b['format'] != 'book']
        selected = [state['sources'][sid] for sid in deck_ids if sid in state['sources']
                    and presentation_format(state['sources'][sid], service.store, cid)]
        available = [s for s in selected if s.get('pages') and s.get('status') in ('partial', 'complete')]
        if not available:
            slides.update(status='missing', message='课件尚未提取出页面文字。' if selected else '这里没有 PPT 课件。')
        else:
            decks = []
            issues = chapter_issues(chapter or plan or {}, state['sources'])
            for source in available:
                cached = _cached_deck(service, cid, source)
                if cached is None:
                    # The source is already indexed even if a separate lesson or
                    # the background page-index task finishes first.
                    cached = {'source_id': source['id'], 'filename': source['filename'],
                              'pages': [_card(source, page) for page in source['pages']]}
                deck = _with_guidance(service, cid, source, cached, exclusions)
                bounds = next((b for b in bindings or [] if b['source_id'] == source['id']
                               and 'start_page' in b), None)
                if bounds:
                    start, end = bounds['start_page'], bounds['end_page']
                    deck['pages'] = [p for p in deck['pages'] if start <= p['number'] <= end]
                    if 'guided' in deck:
                        # Preserve the actual page numbers. A saved group spanning
                        # two source chapters cannot be attributed to either alone.
                        deck['guided'] = [g for g in deck['guided'] if start <= g['start'] and g['end'] <= end]
                    deck['skipped'] = [g for g in deck['skipped'] if start <= g['start'] and g['end'] <= end]
                for page in deck['pages']:
                    details = details_at(issues, source['id'], page['number'])
                    page['review_details'] = details
                    page['review_notes'] = list(dict.fromkeys(item['message'] for item in details))
                decks.append(deck)
            missing = len(selected) - len(available)
            message = f'另有 {missing} 份课件尚未提取出页面文字。' if missing else None
            slides.update(status='ready', decks=decks, message=message)
    return {'mode': mode, 'focus': focus, 'slides': slides,
            'related_chapter_ids': (plan or {}).get('related_chapter_ids', [])}
