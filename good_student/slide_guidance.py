"""Save source-bound explanations for a single PowerPoint deck."""

from .storage import DataError, atomic_json


def queue_slide_analysis(service, jobs, cid):
    from .slide_analysis import has_cached_deck, slide_sources

    state = service.store.read(cid)
    if state['course']['mode'] != 'high':
        return None
    ids = [sid for sid in slide_sources(state) if not has_cached_deck(service, cid, state['sources'][sid])]
    if not ids:
        return None
    for job in jobs.list(cid):
        if job['kind'] == 'slides' and job['status'] in ('queued', 'running', 'waiting_agent'):
            return {**job, 'reused': True}
    return jobs.create(cid, ids, kind='slides')


def queue_slide_explanation(service, jobs, cid, ids, study_locale=None):
    from .slide_analysis import read_guided_deck, slide_sources

    state = service.store.read(cid)
    if state['course']['mode'] != 'high':
        raise DataError('请先切换到全面模式')
    if (not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str)
            or ids[0] not in slide_sources(state)):
        raise DataError('请选择当前课程的一份 PPT')
    if read_guided_deck(service, cid, ids[0]):
        return {'course_id': cid, 'kind': 'slide_explain', 'status': 'completed', 'reused': True,
                'stage': '已复用 PPT 详解', 'source_ids': ids}
    for job in jobs.list(cid):
        if (job['kind'] == 'slide_explain' and job['source_ids'] == ids
                and job['status'] in ('queued', 'waiting_agent', 'running')):
            return {**job, 'reused': True}
    return jobs.create(cid, ids, kind='slide_explain', settings={'study_locale': study_locale} if study_locale else {})


def deck_context(service, job, start=None, limit=8):
    state = service.store.read(job['course_id'])
    source = _source_for_job(state, job)
    pages = source.get('pages', [])
    if start is None:
        return {'course_name': state['course']['name'], 'slide_source_id': source['id'],
                'filename': source['filename'], 'slide_numbers': [p['number'] for p in pages],
                'note': '图示和公式可能未提取；仅依据真实页号讲解。'}
    if not 0 <= start or not 1 <= limit <= 12:
        raise DataError('分页起点不能为负，每次最多读12页')
    return {'filename': source['filename'], 'source_id': source['id'], 'total': len(pages),
            'next_start': start + limit if start + limit < len(pages) else None,
            'pages': [{'number': p['number'], 'text': p.get('text', '')[:1300],
                       'truncated': len(p.get('text', '')) > 1300} for p in pages[start:start + limit]]}


def _source_for_job(state, job):
    if job.get('kind') != 'slide_explain' or len(job.get('source_ids', [])) != 1:
        raise DataError('该任务不是单份课件详解')
    source = state['sources'].get(job['source_ids'][0])
    if not source or source.get('sha256') != job['input_sources'][0]['sha256']:
        raise DataError('课件版本已变化，请重新选择')
    return source


def save_guided_deck(service, job, payload):
    from .slide_analysis import deck_identity, guidance_path

    cid = job['course_id']
    source = _source_for_job(service.store.read(cid), job)
    pages = {p['number'] for p in source.get('pages', [])}
    groups = payload.get('guided') if isinstance(payload, dict) else None
    if not pages or not isinstance(groups, list) or not groups or len(groups) > len(pages):
        raise DataError('请提交与实际课件对应的讲解分组')
    valid = []
    covered = set()
    for row in groups:
        if not isinstance(row, dict):
            raise DataError('每组讲解必须包含页码、标题和正文')
        first, last, title, text = (row.get(key) for key in ('start', 'end', 'title', 'text'))
        if (type(first) is not int or type(last) is not int or first not in pages or last not in pages
                or last < first or not isinstance(title, str) or not title.strip() or len(title) > 120
                or not isinstance(text, str) or not 12 <= len(text.strip()) <= 4500):
            raise DataError('讲解范围、标题或正文无效')
        numbers = set(range(first, last + 1))
        if numbers - pages or numbers.intersection(covered):
            raise DataError('讲解页码超出课件或分组重叠')
        covered.update(numbers)
        valid.append({'start': first, 'end': last, 'title': title.strip(), 'text': text.strip()})
    if covered != pages:
        raise DataError('讲解未覆盖实际页码：' + '、'.join(map(str, sorted(pages - covered)[:12])))
    valid.sort(key=lambda row: row['start'])
    record = {'identity': deck_identity(source), 'guided': valid}
    atomic_json(guidance_path(service, cid, source['id']), record)
    return {'source_id': source['id'], 'pages': len(pages), 'groups': len(valid)}
