"""Save source-bound explanations for a single PowerPoint deck."""

import re
import unicodedata

from .chapter_sources import deck_sections, presentation_format
from .jobs import ACTIVE_STATUSES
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
    text = re.sub(r'(?m)^[ \t]*```[\w.+#-]*[ \t\r]*$', '', text)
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


def _queue_explanation(service, jobs, cid, source, previous, locale, parent=None, *, retry_failed=False, exclusions=''):
    from .slide_analysis import _lesson_content

    ids = [source['id']]
    if _lesson_content(service, cid, source, exclusions)['guidance_ready']:
        return {'course_id': cid, 'kind': 'slide_explain', 'status': 'completed', 'reused': True,
                'stage': '已复用 PPT 详解', 'source_ids': ids}
    failed = None
    for job in previous:
        if (job['kind'] != 'slide_explain' or job['source_ids'] != ids or not job['input_sources']
                or job['settings'].get('exam_exclusions', '') != exclusions
                or job['input_sources'][0].get('sha256') != source.get('sha256')):
            continue
        if retry_failed and job['status'] == 'waiting_agent' and job.get('error'):
            return jobs.resume(cid, job['id'], retry_waiting=True)
        if job['status'] in ACTIVE_STATUSES:
            return {**job, 'reused': True}
        if retry_failed and failed is None and job['status'] in ('failed', 'partial'):
            failed = job
        if not retry_failed and parent and job['settings'].get('parent_build_id') == parent and job['status'] in ('failed', 'partial', 'cancelled'):
            return {**job, 'reused': True}
    if failed:
        return jobs.resume(cid, failed['id'])
    settings = {'study_locale': locale} if locale else {}
    settings['exam_exclusions'] = exclusions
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
    snapshot = {source['id']: source['sha256'] for source in build['input_sources']}
    decks = [deck for deck in _selected_decks(service, cid, build['source_ids'])
             if deck.get('sha256') == snapshot.get(deck['id'])]
    if decks:
        previous = jobs.list(cid)
        _queue_base(service, jobs, cid, decks, previous, parent)
        for source in decks:
            _queue_explanation(service, jobs, cid, source, previous, build['settings'].get('study_locale'), parent,
                               exclusions=build['settings'].get('exam_exclusions', ''))


def slide_coverage(service, state, jobs, ids=None):
    """Report real teaching coverage, including known decks with unreadable pages."""
    from .consents import ConsentManager
    from .slide_analysis import _lesson_content

    cid = state['course']['id']
    latest = {}
    batches = {}
    for job in jobs:
        if job['settings'].get('exam_exclusions', '') != state['course'].get('exam_exclusions', ''):
            continue
        if job['kind'] == 'slide_explain' and job['source_ids'] and job['input_sources']:
            sid = job['source_ids'][0]
            version = job['input_sources'][0].get('sha256')
            if state['sources'].get(sid, {}).get('sha256') != version:
                continue
            previous = latest.get(sid)
            if previous is None or (job['status'] in ACTIVE_STATUSES and previous['status'] not in ACTIVE_STATUSES):
                latest[sid] = job
        elif job['kind'] == 'slide_batch' and job['status'] in ACTIVE_STATUSES:
            for sid in job['source_ids']:
                batches.setdefault(sid, job)
    coverage = []
    consents = ConsentManager(service)
    for sid in state['sources'] if ids is None else dict.fromkeys(ids):
        source = state['sources'].get(sid)
        if not source or not presentation_format(source, service.store, cid):
            continue
        lesson = _lesson_content(service, cid, source, state['course'].get('exam_exclusions', ''))
        total = len(source.get('pages', []))
        job = latest.get(sid)
        if not job or job['status'] not in ACTIVE_STATUSES:
            job = batches.get(sid) or job
        if lesson['guidance_ready']:
            status = 'completed'
        elif not total or source.get('status') not in ('complete', 'partial'):
            status = 'blocked'
        elif not job or job['status'] == 'completed':
            status = 'pending'
        else:
            status = job['status']
            if status in ('queued', 'waiting_agent') and not consents.check(job):
                status = 'awaiting_authorization'
        covered = {page for group in (*lesson['guided'], *lesson['skipped'])
                   for page in range(group['start'], group['end'] + 1)}
        message = ('课件尚无可用于讲解的原页，请检查本地识别结果。' if status == 'blocked'
                   else job.get('error') if job and status in ('failed', 'partial') else None)
        coverage.append({'source_id': sid, 'filename': source['filename'], 'status': status,
                         'completed_pages': len(covered), 'total_pages': total,
                         'job_id': job['id'] if job else None, 'message': message})
    return {'total': len(coverage), 'completed': sum(deck['status'] == 'completed' for deck in coverage),
            'decks': coverage}


def queue_slide_batch(service, jobs, cid, ids, study_locale=None):
    """Create an explicit batch without reopening the course's saved chapters."""
    from .consents import ConsentManager

    state = service.store.read(cid)
    if ids is not None and (not isinstance(ids, list) or any(type(sid) is not str or sid not in state['sources'] for sid in ids)):
        raise DataError('请选择本课程已归档的课件')
    previous = jobs.list(cid)
    coverage = slide_coverage(service, state, previous, ids)
    sources = list(dict.fromkeys(row['source_id'] for row in coverage['decks']
                                 if row['status'] not in ('completed', 'blocked')))
    if not sources:
        return {'course_id': cid, 'kind': 'slide_batch', 'status': 'completed', 'source_ids': [],
                'stage': '没有可补齐的课件讲解', 'reused': True}
    batch = next((job for job in previous if job['kind'] == 'slide_batch' and job['status'] in ACTIVE_STATUSES
                  and job['settings'].get('exam_exclusions', '') == state['course'].get('exam_exclusions', '')
                  and set(job['source_ids']) == set(sources)), None)
    if not batch:
        if state['course'].get('mode') is None:
            service.set_mode(cid, 'high')
        settings = {'study_locale': study_locale} if study_locale else {}
        batch = jobs.create(cid, sources, kind='slide_batch', settings=settings)
    if ConsentManager(service).check(batch):
        return plan_slide_batch(service, jobs, batch)
    return batch


def plan_slide_batch(service, jobs, batch, *, require_consent=True):
    """Called under the intake lock. A batch is complete once assigned to children."""
    cid, jid = batch['course_id'], batch['id']
    from .consents import ConsentManager

    current = jobs.read(cid, jid)
    if current['status'] not in ACTIVE_STATUSES:
        return current
    if require_consent and not ConsentManager(service).check(current):
        return current
    # Assign before marking the local scheduling task complete. After a crash
    # a repeated assignment reuses existing work.
    previous = jobs.list(cid)
    scopes = {item['id']: item['sha256'] for item in current['input_sources']}
    sources = _selected_decks(service, cid, current['source_ids'])
    for source in sources:
        if source.get('sha256') == scopes.get(source['id']):
            _queue_explanation(service, jobs, cid, source, previous, current['settings'].get('study_locale'), jid,
                               retry_failed=True, exclusions=current['settings'].get('exam_exclusions', ''))
    lease = jobs.claim(cid, jid, 'local-slide-planner')['lease_token']
    jobs.update(cid, jid, lease, status='completed', stage='课件讲解已安排')
    return jobs.read(cid, jid)


def queue_slide_analysis(service, jobs, cid, source_ids=None, *, parent_build_id=None):
    sources = _selected_decks(service, cid, source_ids, require_full_view=not parent_build_id)
    return _queue_base(service, jobs, cid, sources, jobs.list(cid), parent_build_id)


def queue_slide_explanation(service, jobs, cid, ids, study_locale=None, *, parent_build_id=None):
    if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str):
        raise DataError('请选择当前课程的一份课件')
    sources = _selected_decks(service, cid, ids, require_full_view=not parent_build_id)
    if not sources:
        raise DataError('请选择当前课程的一份课件')
    exclusions = (jobs.read(cid, parent_build_id)['settings'] if parent_build_id
                  else service.store.course_header(cid)).get('exam_exclusions', '')
    return _queue_explanation(service, jobs, cid, sources[0], jobs.list(cid), study_locale, parent_build_id,
                              exclusions=exclusions)


def deck_context(service, job, start=None, limit=8, offset=0):
    state = service.store.read(job['course_id'])
    source = _source_for_job(state, job)
    pages = source.get('pages', [])
    if offset < 0 or (offset and (start is None or limit != 1)):
        raise DataError('续读页内文字时请指定单页 --slide-start 和 --slide-limit 1')
    if start is None:
        exclusions = job['settings'].get('exam_exclusions', '')
        draft = _read_guidance_draft(service, job['course_id'], source, exclusions)
        from .slide_analysis import _lesson_content

        lesson = _lesson_content(service, job['course_id'], source, exclusions)
        saved = _covered_pages(lesson if lesson['guidance_ready'] else draft)
        return {'course_name': state['course']['name'], 'slide_source_id': source['id'], 'exam_exclusions': exclusions,
                'filename': source['filename'], 'slide_numbers': [p['number'] for p in pages],
                'accounted_pages': sorted(saved),
                'remaining_pages': [p['number'] for p in pages if p['number'] not in saved],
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


def guidance_draft_path(service, cid, sid, exclusions=''):
    from .slide_analysis import guidance_path
    return guidance_path(service, cid, sid, exclusions, draft=True)


def _read_guidance_draft(service, cid, source, exclusions=''):
    from .slide_analysis import _read_matching

    return _read_matching(guidance_draft_path(service, cid, source['id'], exclusions), source) or {}


def _covered_pages(record):
    return {number for key in ('guided', 'skipped') for item in record.get(key, [])
            for number in range(item['start'], item['end'] + 1)}


def save_guided_deck(service, job, payload, *, partial=False, source_identity=None):
    from .slide_analysis import _lesson_content, _read_matching, deck_identity, guidance_path

    cid = job['course_id']
    exclusions = job.get('settings', {}).get('exam_exclusions', '')
    source = _source_for_job(service.store.read(cid), job)
    identity = deck_identity(source)
    if source_identity is not None and identity != source_identity:
        raise DataError('课件的识别结果在讲解期间发生变化，请从当前版本继续。')
    pages = {p['number']: p.get('text') or '' for p in source.get('pages', [])}
    if not isinstance(payload, dict) or not pages:
        raise DataError('请提交与实际课件对应的讲解分组')
    sections = deck_sections(source)
    groups, skipped = payload.get('guided'), payload.get('skipped', [])
    if not isinstance(groups, list) or not isinstance(skipped, list) or len(groups) + len(skipped) > len(pages):
        raise DataError('讲解 guided 和略过页 skipped 需为实际课件的页段列表')
    if not groups and not skipped:
        lesson = _lesson_content(service, cid, source, exclusions)
        if partial and lesson['guidance_ready']:
            return {'source_id': source['id'], 'pages': len(pages), 'groups': len(lesson['guided']),
                    'completed_pages': len(pages), 'guidance_ready': True,
                    'skipped_pages': len(_covered_pages({'skipped': lesson['skipped']}))}
        raise DataError('请至少提交一个主题讲解或说明可略过的页段')
    record = {'identity': identity, 'guidance_version': GUIDANCE_VERSION,
              'guided': [], 'skipped': []}
    existing = _read_guidance_draft(service, cid, source, exclusions) if partial else {}
    supplied = set()
    for key, rows in (('guided', groups), ('skipped', skipped)):
        for row in rows:
            if not _in_pages(row, pages):
                raise DataError('页码范围超出实际课件')
            start, end = row['start'], row['end']
            numbers = range(start, end + 1)
            if not supplied.isdisjoint(numbers):
                raise DataError('讲解或略过页的范围重叠')
            if _crosses_chapter([row], sections):
                raise DataError('请按 chapter_ranges 拆分跨章节的页段')
            supplied.update(numbers)
            clean = {'start': start, 'end': end}
            # An unusually long original page can combine several independently authored subtopics.
            text_limit = max(20_000, len(pages[start])) if start == end else 20_000
            fields = (('title', 160), ('text', text_limit)) if key == 'guided' else (('reason', 400),)
            for field, bound in fields:
                value = row.get(field)
                if not isinstance(value, str) or not value.strip() or len(value.strip()) > bound:
                    raise DataError(f'第 {start}–{end} 页的 {field} 为空或过长')
                clean[field] = value.strip()
            if key == 'guided' and _copies_slides(clean['text'], _range_text(pages, start, end)):
                raise DataError(f'第 {start}–{end} 页的讲解全文均为课件摘录；请用具体情境解释概念和判断过程')
            record[key].append(clean)
    for key in ('guided', 'skipped'):
        for row in existing.get(key, []):
            numbers = set(range(row['start'], row['end'] + 1))
            if numbers <= supplied:
                continue
            if not numbers.isdisjoint(supplied):
                raise DataError('本批与已保存的主题页段重叠，请从剩余页继续，或一次完整替换该主题。')
            record[key].append(row)
        record[key].sort(key=lambda row: row['start'])
    missing = pages.keys() - _covered_pages(record)
    if missing and not partial:
        raise DataError('这些原页缺少去向，请合入相应主题或写明略过原因：' + '、'.join(map(str, sorted(missing)[:12])))
    draft = guidance_draft_path(service, cid, source['id'], exclusions)
    if missing:
        atomic_json(draft, record)
    else:
        path = guidance_path(service, cid, source['id'], exclusions)
        previous = _read_matching(path, source)
        if previous and previous.get('guidance_version') != GUIDANCE_VERSION:
            # Keep the previous authored edition recoverable after the first upgrade.
            atomic_json(path.with_name('slide_guidance_legacy.json'), previous)
        atomic_json(path, record)
        draft.unlink(missing_ok=True)
    return {'source_id': source['id'], 'pages': len(pages), 'groups': len(record['guided']),
            'completed_pages': len(pages) - len(missing), 'guidance_ready': not missing,
            'skipped_pages': sum(row['end'] - row['start'] + 1 for row in record['skipped'])}


def commit_slide_guidance(service, owned, payload, *, partial=False, source_identity=None):
    """Save a checked page result and update the currently owned job."""
    result = save_guided_deck(service, owned, payload, partial=partial, source_identity=source_identity)
    ready = result['guidance_ready']
    owned.update(status='completed' if ready else 'running', error=None, error_details=None,
                 stage='PPT 详解已保存' if ready else '已保存部分讲解，正在继续',
                 progress={'completed': result['completed_pages'], 'total': result['pages'],
                           'phase': 'PPT 详解', 'unit': '页'})
    return result
