"""Save source-bound explanations for a single PowerPoint deck."""

import re
import unicodedata

from .chapter_sources import deck_sections
from .storage import DataError, atomic_json


GUIDANCE_VERSION = 2
_LEGACY_POINT = re.compile(
    r'^\s*(?:[-*•>#]+\s*)?(?:\d+[.)、]\s*)?'
    r'(?:(?:要点|步骤|概念|易错|示例|key point|step|concept|pitfall|example)\s*[·:：]\s*)?', re.I)


def _plain_text(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text).casefold() if c.isalnum())


def _copies_slides(text, source_text):
    # Ignore wrapping, punctuation and the labels formerly attached to OCR
    # lines. Quotations in a worked explanation are fine. Reject a lesson only
    # if every line is an identifiable extract from the referenced pages.
    lines = [_plain_text(_LEGACY_POINT.sub('', line)) for line in re.split(r'[。！？；;\n]+|(?<=[.!?])\s+', text)]
    return any(lines) and all(line in source_text for line in lines if line)


def _range_text(pages, start, end):
    return ''.join(_plain_text(text) for num, text in pages.items() if start <= num <= end)


def _in_pages(row, pages):
    if not isinstance(row, dict):
        return False
    start, end = row.get('start'), row.get('end')
    return (type(start) is int and type(end) is int and start in pages and end in pages
            and 0 < end - start + 1 <= len(pages) and all(n in pages for n in range(start, end + 1)))


def readable_lessons(source, saved):
    """Old authored lessons can still be read while new ones are prepared."""
    pages = {p['number']: p.get('text') or '' for p in source.get('pages', [])}
    current = saved.get('guidance_version') == GUIDANCE_VERSION
    lessons = []
    groups = saved.get('guided')
    skips = saved.get('skipped', [])
    if not isinstance(groups, list) or not isinstance(skips, list):
        return {'guided': [], 'skipped': [], 'guidance_ready': False}
    for row in groups:
        if not _in_pages(row, pages) or not isinstance(row.get('title'), str) or not isinstance(row.get('text'), str):
            continue
        if not current and _copies_slides(row['text'], _range_text(pages, row['start'], row['end'])):
            continue
        lessons.append(row)
    skips = [row for row in skips if _in_pages(row, pages) and isinstance(row.get('reason'), str)]
    ranges = sorted((*lessons, *skips), key=lambda row: row['start'])
    accounted = [n for row in ranges for n in range(row['start'], row['end'] + 1)]
    ready = current and bool(ranges) and accounted == sorted(pages) and not _crosses_chapter(ranges, deck_sections(source))
    return {'guided': lessons, 'skipped': skips, 'guidance_ready': ready}


def _queue_base(service, jobs, cid, sources, previous, parent=None):
    from .slide_analysis import has_cached_deck

    existing = [job for job in previous if parent and job['kind'] == 'slides'
                and job['settings'].get('parent_build_id') == parent]
    assigned = {sid for job in existing for sid in job['source_ids']}
    ids = [source['id'] for source in sources if source['id'] not in assigned
           and not has_cached_deck(service, cid, source)]
    if not ids:
        return {**existing[0], 'reused': True} if existing else None
    for job in previous:
        if (not parent and job['kind'] == 'slides' and set(ids) <= set(job['source_ids'])
                and job['status'] in ('queued', 'running', 'waiting_agent')):
            return {**job, 'reused': True}
    return jobs.create(cid, ids, kind='slides', settings={'parent_build_id': parent} if parent else {})


def _queue_explanation(service, jobs, cid, source, previous, locale, parent=None):
    from .slide_analysis import _lesson_content

    ids = [source['id']]
    for job in previous:
        if job['kind'] != 'slide_explain' or job['source_ids'] != ids:
            continue
        if parent and job['settings'].get('parent_build_id') == parent and job['status'] != 'completed':
            return {**job, 'reused': True}
        if not parent and job['status'] in ('queued', 'running', 'waiting_agent'):
            return {**job, 'reused': True}
    if _lesson_content(service, cid, source)['guidance_ready']:
        return {'course_id': cid, 'kind': 'slide_explain', 'status': 'completed', 'reused': True,
                'stage': '已复用 PPT 详解', 'source_ids': ids}
    settings = {'study_locale': locale} if locale else {}
    if parent:
        settings['parent_build_id'] = parent
    return jobs.create(cid, ids, kind='slide_explain', settings=settings)


def _selected_decks(service, cid, ids, *, require_full_view=False):
    from .slide_analysis import slide_sources

    state = service.store.read(cid)
    if require_full_view and state['course']['mode'] != 'high':
        return []
    selected = state['sources'] if ids is None else {sid: state['sources'][sid] for sid in ids if sid in state['sources']}
    return [selected[sid] for sid in slide_sources({**state, 'sources': selected}, service.store)]


def queue_build_slides(service, jobs, build):
    """Plan both slide modules under the intake lock from one scoped snapshot."""
    cid, parent = build['course_id'], build['id']
    decks = _selected_decks(service, cid, build['source_ids'])
    if decks:
        previous = jobs.list(cid)
        _queue_base(service, jobs, cid, decks, previous, parent)
        for source in decks:
            _queue_explanation(service, jobs, cid, source, previous, build['settings'].get('study_locale'), parent)


def queue_slide_analysis(service, jobs, cid, source_ids=None, *, parent_build_id=None):
    sources = _selected_decks(service, cid, source_ids, require_full_view=not parent_build_id)
    return _queue_base(service, jobs, cid, sources, jobs.list(cid), parent_build_id)


def queue_slide_explanation(service, jobs, cid, ids, study_locale=None, *, parent_build_id=None):
    if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str):
        raise DataError('请选择当前课程的一份课件')
    sources = _selected_decks(service, cid, ids, require_full_view=not parent_build_id)
    if not sources:
        raise DataError('请选择当前课程的一份课件')
    return _queue_explanation(service, jobs, cid, sources[0], jobs.list(cid), study_locale, parent_build_id)


def deck_context(service, job, start=None, limit=8, offset=0):
    state = service.store.read(job['course_id'])
    source = _source_for_job(state, job)
    pages = source.get('pages', [])
    if offset < 0 or (offset and (start is None or limit != 1)):
        raise DataError('续读页内文字时请指定单页 --slide-start 和 --slide-limit 1')
    if start is None:
        return {'course_name': state['course']['name'], 'slide_source_id': source['id'],
                'filename': source['filename'], 'slide_numbers': [p['number'] for p in pages],
                'chapter_ranges': [{'title': title, 'start': first, 'end': last}
                                   for title, first, last in deck_sections(source)],
                'note': '图示和公式可能未提取；仅依据真实页号讲解。'}
    if not 0 <= start or not 1 <= limit <= 12:
        raise DataError('分页起点不能为负，每次最多读12页')
    batch = []
    for page in pages[start:start + limit]:
        text = page.get('text') or ''
        last = offset + 1300
        batch.append({'number': page['number'], 'text': text[offset:last],
                      'truncated': len(text) > last, 'next_offset': last if len(text) > last else None})
    return {'filename': source['filename'], 'source_id': source['id'], 'total': len(pages),
            'next_start': start + limit if start + limit < len(pages) else None,
            'pages': batch}


def _source_for_job(state, job):
    if job.get('kind') != 'slide_explain' or len(job.get('source_ids', [])) != 1:
        raise DataError('该任务不是单份课件详解')
    source = state['sources'].get(job['source_ids'][0])
    if not source or source.get('sha256') != job['input_sources'][0]['sha256']:
        raise DataError('课件版本已变化，请重新选择')
    return source


def _crosses_chapter(groups, sections):
    return any(group['start'] < first <= group['end'] for _, first, _ in sections for group in groups)


def save_guided_deck(service, job, payload):
    from .slide_analysis import _read_matching, deck_identity, guidance_path

    cid = job['course_id']
    source = _source_for_job(service.store.read(cid), job)
    pages = {p['number']: p.get('text') or '' for p in source.get('pages', [])}
    if not isinstance(payload, dict) or not pages:
        raise DataError('请提交与实际课件对应的讲解分组')
    sections = deck_sections(source)
    groups, skipped = payload.get('guided'), payload.get('skipped', [])
    if not isinstance(groups, list) or not isinstance(skipped, list) or len(groups) + len(skipped) > len(pages):
        raise DataError('讲解 guided 和略过页 skipped 需为实际课件的页段列表')
    record = {'identity': deck_identity(source), 'guidance_version': GUIDANCE_VERSION,
              'guided': [], 'skipped': []}
    covered = set()
    for key, rows in (('guided', groups), ('skipped', skipped)):
        for row in rows:
            if not _in_pages(row, pages):
                raise DataError('页码范围超出实际课件')
            start, end = row['start'], row['end']
            numbers = range(start, end + 1)
            if not covered.isdisjoint(numbers):
                raise DataError('讲解或略过页的范围重叠')
            if _crosses_chapter([row], sections):
                raise DataError('请按 chapter_ranges 拆分跨章节的页段')
            covered.update(numbers)
            clean = {'start': start, 'end': end}
            fields = (('title', 160), ('text', 20000)) if key == 'guided' else (('reason', 400),)
            for field, bound in fields:
                value = row.get(field)
                if not isinstance(value, str) or not value.strip() or len(value.strip()) > bound:
                    raise DataError(f'第 {start}–{end} 页的 {field} 为空或过长')
                clean[field] = value.strip()
            if key == 'guided' and _copies_slides(clean['text'], _range_text(pages, start, end)):
                raise DataError(f'第 {start}–{end} 页的讲解全文均为课件摘录；请用具体情境解释概念和判断过程')
            record[key].append(clean)
        record[key].sort(key=lambda row: row['start'])
    missing = pages.keys() - covered
    if missing:
        raise DataError('这些原页缺少去向，请合入相应主题或写明略过原因：' + '、'.join(map(str, sorted(missing)[:12])))
    path = guidance_path(service, cid, source['id'])
    previous = _read_matching(path, source)
    if previous and previous.get('guidance_version') != GUIDANCE_VERSION:
        # Keep the previous authored edition recoverable after the first upgrade.
        atomic_json(path.with_name('slide_guidance_legacy.json'), previous)
    atomic_json(path, record)
    return {'source_id': source['id'], 'pages': len(pages), 'groups': len(groups),
            'skipped_pages': sum(row['end'] - row['start'] + 1 for row in skipped)}
