"""Re-read a single exam question through the existing authorized job runner."""
from pathlib import Path

from .exam_review import _find, _fields, _validate_edit
from .storage import DataError


def queue(service, jobs, cid, sid, index, qid):
    part, _, row = _find(index, qid)
    settings = {'exam_source_id': sid, 'question_id': qid, 'exam_reread': True,
                'exam_revision': index['revision']}
    for job in jobs.list(cid):
        if (job['status'] in ('queued', 'running', 'waiting_agent')
                and all(job['settings'].get(k) == v for k, v in settings.items())):
            return job
    return jobs.create(cid, [sid], kind='question', settings=settings,
                       request=f"重读原卷第 {row['page']} 页 · {part['title']} · {row['label']}")


def _target(state, job):
    sid = job['settings']['exam_source_id']
    index = state.get('exam_reviews', {}).get(sid)
    if (not index or job['source_ids'] != [sid] or job['kind'] != 'question'
            or job['input_sources'][0]['sha256'] != state['sources'][sid]['sha256']
            or index['revision'] != job['settings']['exam_revision']):
        raise DataError('试题版本已更新，请重新选择需要重读的题目')
    return _find(index, job['settings']['question_id'])


def context(service, job):
    cid, sid = job['course_id'], job['settings']['exam_source_id']
    state = service.store.read(cid)
    part, _, row = _target(state, job)
    source = state['sources'][sid]
    question = state['questions'][row['id']]
    first, last = row['page'], row.get('end_page') or row['page']
    pages = list(dict.fromkeys([first, last, row.get('answer_page') or first]))
    result = {'filename': source['filename'], 'section': part['title'], 'label': row['label'],
              'page': first, 'end_page': last, 'column': row.get('column'), 'current': _fields(question),
              'original': (row.get('raw') or question['question'])[:10000], 'issues': row['issues']}
    if Path(source['filename']).suffix.lower() == '.pdf':
        from .source_preview import source_page_image
        for n in pages:
            path = service.store.contained(cid, f"jobs/{job['id']}/original-{n}.png")
            try:
                image = source_page_image(service, cid, sid, n)
                path.write_bytes(image)
                result.setdefault('page_images', []).append(str(path))
            except (OSError, DataError):
                result.setdefault('unavailable_pages', []).append(n)
    return result


def suggest(service, job, payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('note', ''), str):
        raise DataError('请提供原题识别建议')
    suggestion = _validate_edit(payload)
    suggestion['note'] = payload.get('note', '')[:1000]
    with service.store.transaction(job['course_id']) as state:
        _, _, row = _target(state, job)
        # Suggestions are never the authoritative transcript, including the answer.
        row['suggestion'] = suggestion
        service._event(state, 'exam_suggestion', source_id=job['source_ids'][0], question_id=row['id'])
    job.update(status='completed', stage='已重读原题，请核对建议')
    return {'saved': True, 'question_id': row['id']}
