"""Local exam transcripts, versioned corrections, and per-source readiness."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

from .practice import _identifier
from .storage import DataError, now

FORMAT = 1


def _source(state, sid):
    source = state['sources'].get(sid) if isinstance(sid, str) else None
    if not source or source.get('kind') != 'exam':
        raise DataError('请选择本课程已归档的往年卷')
    return source


def _path(store, state, source):
    cid = state['course']['id']
    file = store.contained(cid, source['stored_path'])
    if file.parent != store.contained(cid, 'sources') or not file.is_file():
        raise DataError('原卷文件缺失，请重新导入')
    with file.open('rb') as stream:
        from hashlib import file_digest
        if file_digest(stream, 'sha256').hexdigest() != source['sha256']:
            raise DataError('文件与归档试卷的版本不符，请重新导入')
    return file


def _extract(store, state, sid, only=None):
    source = _source(state, sid)
    if source['status'] not in ('partial', 'complete'):
        raise DataError('原卷文字尚未识别，请先完成资料识别')
    file = _path(store, state, source)
    if file.suffix.lower() != '.pdf':
        from .exam_layout import parse_exam
        return parse_exam(source, file)
    # PDFium cannot share its native global state with a concurrent OCR thread.
    payload = {k: source.get(k) for k in ('filename', 'id', 'pages', 'page_results', 'status', 'kind')}
    if only:
        # Read from the section heading through the next boundary. A common
        # answer key may apply to questions on several earlier pages.
        part, _, _ = _find(state['exam_reviews'][sid], only)
        pages = [n for r in part['questions'] for n in (r['page'], r.get('end_page'), r.get('answer_page')) if n]
        bounds = range(max(1, min(pages) - 1), max(pages) + 2)
        payload['pages'] = [p for p in payload['pages'] if p['number'] in bounds]
        payload['exam_page_range'] = [p['number'] for p in payload['pages']]
    try:
        child = subprocess.run([sys.executable, '-B', '-m', 'good_student.exam_review'],
                               cwd=Path(__file__).resolve().parents[1],
                               input=json.dumps([payload, str(file)], ensure_ascii=False).encode(),
                               capture_output=True, timeout=60,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if child.returncode:
            raise DataError('无法读取试卷版面，请核对 PDF 文件或重新识别')
        return json.loads(child.stdout)
    except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
        raise DataError('试卷版面读取失败，请检查 PDF 后重试') from exc


def _key(source):
    return _identifier('input_', FORMAT, source.get('sha256'), source.get('status'),
                       source.get('processed_at'), source.get('pages'), source.get('page_results'))


def _legacy(state, sid):
    from .exam import exam_blueprint, exam_originals
    plan = exam_blueprint(state, sid)
    if not plan:
        return None
    found = exam_originals(state, sid, plan)
    rows = []
    for part in plan:
        rows.append({**part, 'questions': [dict(id=q['id'], label=str(q['label']),
                    page=q['source']['page'], end_page=q['source']['page'], issues=[])
                    for q in found[part['title']]]})
    return {'sections': rows, 'issues': [], 'legacy': True}


def _stub(state, sid):
    try:
        result = _legacy(state, sid)
        if result:
            return result
        issue = '未识别到完整的分区和题号，请重新识别原卷'
    except DataError as exc:
        issue = str(exc)
    return {'sections': [], 'issues': [issue], 'legacy': True}


def _new_card(source, part, row, position):
    page = int(row['page'])
    end = int(row.get('end_page') or page)
    answer_page = int(row.get('answer_page') or page)
    pages = {p['number'] for p in source['pages']}
    if page not in pages or end not in pages or end < page or answer_page not in pages:
        raise DataError('原卷页码与归档记录不一致')
    sid = source['id']
    label, text, options = str(row['label']), row['question'].strip(), row.get('options') or []
    answer = str(row.get('answer') or '').strip() or None
    qid = _identifier('q_', sid, part['title'], label, page, row.get('column'), position, text, options, answer)
    ref = {'file': source['filename'], 'page': page, 'kind': 'exam', 'head': text.split('\n')[0]}
    if row.get('column') is not None:
        ref['column'] = row['column']
    if end > page:
        ref['end_page'] = end
    choice = bool(options) or row.get('type') == 'choice' or re.search('选择|单选|多选', part['title'])
    q = dict(id=qid, number=position, label=label, question=text, options=options,
             answer=answer, type='choice' if choice else row.get('type', 'subjective'),
             points=row.get('points'), source=ref, source_id=sid, source_ids=[sid],
             origin='original', reference_ids=[], topic_ids=[], chapter=1, chapter_guessed=True,
             answer_source_id=sid if answer else None,
             answer_source={**ref, 'page': answer_page} if answer else None, exam_transcript=True)
    if choice and ('多选' in part['title'] or re.fullmatch(r'[A-H](?:[\s、,，]*[A-H])+', answer or '')):
        q['multiple_choice'] = True
    if row.get('requires_original_page'):
        q.update(requires_original_page=True, independent_eligible=False,
                 practice_note='本题需对照原卷图表。原页可能含有答案。')
    return q


def _build(state, sid, parsed):
    source = _source(state, sid)
    cards, sections = {}, []
    for part in parsed['sections']:
        entry = {k: part[k] for k in ('title', 'points', 'expected') if part.get(k) is not None}
        entry['questions'] = []
        for pos, row in enumerate(part['questions'], 1):
            card = _new_card(source, part, row, pos)
            cards[card['id']] = card
            record = {k: row[k] for k in ('column', 'end_page', 'raw', 'note', 'answer_page') if k in row}
            record.update(id=card['id'], page=row['page'], label=card['label'], issues=row.get('issues') or [])
            entry['questions'].append(record)
        sections.append(entry)
    return {'sections': sections, 'issues': parsed.get('issues') or []}, cards


def _entries(index):
    for part in index['sections']:
        for pos, row in enumerate(part['questions'], 1):
            yield part, pos, row


def _find(index, qid):
    for part, pos, row in _entries(index):
        if row['id'] == qid:
            return part, pos, row
    raise DataError('试题不存在或已更新，请刷新后重试')


def _match(other, part, row):
    hits = [candidate for section, _, candidate in _entries(other)
            if section['title'] == part['title'] and candidate['page'] == row['page']
            and candidate['label'] == row['label'] and (candidate.get('column') == row.get('column')
                or candidate.get('column') is None or row.get('column') is None)]
    return hits[0] if len(hits) == 1 else None


def _install(state, sid, index, cards):
    bank = state['questions']
    old_ids = [qid for qid, q in bank.items() if q.get('source_id') == sid and q.get('origin') == 'original']
    # Published papers and chapters still refer to their immutable original IDs.
    for qid in old_ids:
        previous = bank.pop(qid)
        if qid not in cards:
            state.setdefault('exam_archive', {}).setdefault(qid, previous)
    bank.update(cards)
    index['input_key'] = _key(state['sources'][sid])
    index['revision'] = _identifier('rev_', index['input_key'], [
        {**p, 'questions': [{k: v for k, v in r.items() if k != 'suggestion'} for r in p['questions']]}
        for p in index['sections']], index['issues'])
    index['updated_at'] = now()
    state.setdefault('exam_reviews', {})[sid] = index


def refresh_bank(state, originals):
    """Rebuilding an unrelated source must not discard a corrected transcript."""
    for sid, index in state.get('exam_reviews', {}).items():
        if not index.get('legacy') and index['sections']:
            originals = {k: q for k, q in originals.items() if q.get('source_id') != sid}
            for _, _, row in _entries(index):
                originals[row['id']] = state['questions'][row['id']]
    return originals


def recognize(store, state, sid, *, force=False, only=None):
    """Parse one frozen source. A failed retry leaves the published questions intact."""
    source = _source(state, sid)
    previous = state.get('exam_reviews', {}).get(sid)
    if not force and previous and previous['input_key'] == _key(source):
        return previous
    legacy = _stub(state, sid) if not previous or previous.get('legacy') else None
    try:
        parsed = _extract(store, state, sid, only)
        index, cards = _build(state, sid, parsed)
        if legacy and legacy['sections'] and not parsed.get('multicolumn') and not only:
            old_count = sum(len(x['questions']) for x in legacy['sections'])
            more_details = (len(index['sections']) > len(legacy['sections']) or len(cards) > old_count
                            or (legacy['sections'][0]['title'] == '试题' and index['sections']))
            if not more_details and (not force or len(cards) < old_count or any(
                    r['issues'] for _, _, r in _entries(index))):
                index, cards = legacy, {}
        if not index['sections'] or not any(_entries(index)):
            raise DataError('未读到可定位的题号，请检查原卷文字或扫描页')
    except (ValueError, TypeError, KeyError, OSError, ImportError) as exc:
        if force or previous and previous['sections']:
            raise DataError(f'《{source["filename"]}》识别失败，原结果已保留。{exc}') from exc
        index, cards = legacy or _stub(state, sid), {}
        if not index['sections']:
            index['issues'] = [str(exc)]
    if index.get('legacy'):
        cards = {row['id']: state['questions'][row['id']] for _, _, row in _entries(index)}
        if not cards:
            cards = {k: q for k, q in state['questions'].items() if q.get('source_id') == sid}
    if previous and only:
        part, _, row = _find(previous, only)
        match = _match(index, part, row)
        if not match and source['filename'].lower().endswith('.pdf'):
            # A repeated heading may include its global section number in the
            # title. Re-establish the original identity before changing a card.
            index, cards = _build(state, sid, _extract(store, state, sid))
            match = _match(index, part, row)
        if not match:
            raise DataError('本题位置已有变化，保留现有结果，请重新识别整卷')
        revised = deepcopy(previous)
        target = _find(revised, only)[2]
        card = cards[match['id']]
        cards = {r['id']: state['questions'][r['id']] for _, _, r in _entries(previous)}
        if row.get('checked'):
            target['suggestion'] = _fields(card)
        else:
            target.clear()
            target.update(match)
            cards.pop(only)
            cards[card['id']] = card
        index = revised
        index.pop('legacy', None)
    elif previous:
        for part, _, row in _entries(previous):
            if not row.get('checked'):
                continue
            match = _match(index, part, row)
            if not match:
                raise DataError('已校对的题目无法重新定位，保留原识别结果')
            cards.pop(match['id'])
            match.clear()
            match.update(row)
            cards[row['id']] = state['questions'][row['id']]
    _install(state, sid, index, cards)
    return index


def _fields(card):
    return {k: card.get(k) for k in ('question', 'options', 'answer')}


def _clean(text):
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', text)).lower()


def _validate_edit(data):
    question, options, answer = data.get('question'), data.get('options'), data.get('answer')
    if (not isinstance(question, str) or not question.strip() or len(question) > 32000
            or not isinstance(options, list) or len(options) > 16
            or not all(isinstance(o, str) and 0 < len(o.strip()) <= 8000 for o in options)
            or answer is not None and (not isinstance(answer, str) or len(answer) > 32000)):
        raise DataError('请输入完整题干、分行选项和原卷答案')
    return {'question': question.strip(), 'options': [o.strip() for o in options],
            'answer': (answer or '').strip() or None}


def _grounded(before, after, evidence):
    """Prevent substituting unrelated questions during transcription fixes."""
    a, b = _clean(before), _clean(after)
    if a == b or (b and b in evidence):
        return True
    if not b:
        return False
    n = min(len(b), 3)
    grams = {b[i:i+n] for i in range(len(b)-n+1)}
    return sum(gram in evidence for gram in grams) >= .55 * len(grams)


def correct(state, sid, qid, data, *, verified=False):
    """Commit one reviewed transcription. No question may be inserted or moved."""
    from .exam import _fits_question_type
    source = _source(state, sid)
    index = state['exam_reviews'][sid]
    part, pos, row = _find(index, qid)
    original = state['questions'][qid]
    fields = _validate_edit(data)
    candidate = {**row, **fields, 'type': original['type'],
                 'requires_original_page': original.get('requires_original_page', False)}
    if verified:
        for key in ('requires_original_page', 'note', 'answer_page', 'column'):
            if key in data:
                candidate[key] = data[key]
                row[key] = data[key]
    if not verified:
        evidence = _clean(' '.join([row.get('raw') or '', original['question'], *original['options'],
                        *(p['text'] for p in source['pages']
                          if row['page'] <= p['number'] <= (row.get('end_page') or row['page'])
                          or p['number'] == row.get('answer_page'))]))
        if (not _grounded(original['question'], fields['question'], evidence)
                or any(o not in original['options'] and not _grounded('', re.sub(r'^[A-H][.、]\s*', '', o), evidence)
                       for o in fields['options'])):
            raise DataError('校对内容与原题所在页不符，请仅修正识别错误')
        if original.get('answer_source_id') not in (None, sid) and fields['answer'] != original.get('answer'):
            raise DataError('单独答案资料中的原答案不可更改')
        if original.get('answer') and not fields['answer']:
            raise DataError('原卷已提供答案，不能清空')
        if fields['answer'] and fields['answer'] != original.get('answer'):
            if not _grounded('', fields['answer'], evidence):
                raise DataError('请仅录入在原页能够核对的答案，无原答案时留空')
    card = _new_card(source, part, candidate, pos)
    if not _fits_question_type(part['title'], card) or card['type'] == 'choice' and len(card['options']) < 2:
        raise DataError('请对照原页，按 A、B、C 的顺序补全选项')
    if card['options'] and re.fullmatch(r'[A-H\s、,，]+', card.get('answer') or ''):
        if set(re.findall('[A-H]', card['answer'])) - set('ABCDEFGH'[:len(card['options'])]):
            raise DataError('答案超出选项范围，请核对原卷')
    if original.get('answer_source_id') not in (None, sid):
        for key in ('answer_source', 'answer_source_id', 'source_ids'):
            card[key] = original[key]
    if not row.get('checked'):
        row['initial_id'] = qid
    row.update(id=card['id'], checked=True, issues=[])
    row.pop('suggestion', None)
    index.pop('legacy', None)
    cards = {r['id']: state['questions'][r['id']] for _, _, r in _entries(index) if r is not row}
    cards[card['id']] = card
    _install(state, sid, index, cards)


def check_rows(state, sid, index):
    """Same checks drive the UI and the assembler, including old archived courses."""
    from .exam import _fits_question_type
    source = _source(state, sid)
    issues = [f"第 {p.get('page', '?')} 页未识别" for p in source.get('page_results', [])
              if p.get('status') == 'failed']
    seen, titles, problems = set(), set(), {}
    for part in index['sections']:
        title = part['title']
        if title in titles:
            issues.append(f'{title}分区定位冲突')
        titles.add(title)
        expected = part.get('expected') or part.get('question_count')
        rows = part['questions']
        if not rows or expected and len(rows) != expected:
            issues.append(f'{title}可定位 {len(rows)} / {expected or "?"} 道原题')
        labels = [str(r['label']) for r in rows]
        if len(set(labels)) != len(labels):
            issues.append(f'{title}题号重叠')
        elif labels and all(l.isascii() and l.isdecimal() for l in labels):
            nums = list(map(int, labels))
            if nums != list(range(nums[0], nums[0]+len(nums))):
                issues.append(f'{title}题号未连续识别')
        for row in rows:
            qid = row['id']
            q = state['questions'].get(qid, {})
            reasons = list(row.get('issues') or [])
            if (qid in seen or q.get('source_id') != sid or q.get('origin') != 'original'
                    or q.get('source', {}).get('page') != row['page'] or str(q.get('label')) != str(row['label'])):
                reasons.append('原卷定位冲突')
            seen.add(qid)
            if (not str(q.get('question') or '').strip() or not _fits_question_type(title, q)
                    or q.get('type') == 'choice' and len(q.get('options') or []) < 2):
                reasons.append('题干、题型或选项未能完整识别')
            if reasons:
                problems[qid] = list(dict.fromkeys(reasons))
    return issues, problems


def ordered(state, sid, index):
    issues, problems = check_rows(state, sid, index)
    for part, _, row in _entries(index):
        if row['id'] in problems:
            issues.append(f"{part['title']}第 {row['page']} 页第 {row['label']} 题：" + '、'.join(problems[row['id']]))
    if issues:
        raise DataError(f"《{state['sources'][sid]['filename']}》请先核对：" + '；'.join(issues))
    return {part['title']: [state['questions'][row['id']] for row in part['questions']]
            for part in index['sections']}


def report(state, sid, jobs=(), *, detail=False):
    source = _source(state, sid)
    index = state.get('exam_reviews', {}).get(sid) or _stub(state, sid)
    sections = index['sections']
    warnings = list(index['issues'])
    gaps, problems = check_rows(state, sid, index)
    count = sum(len(s['questions']) for s in sections)
    enabled = bool(count and not gaps and not problems and source['status'] in ('complete', 'partial'))
    if not count:
        status = 'failed' if index.get('revision') or source['status'] == 'failed' else 'unread'
    else:
        status = 'ready' if enabled and not warnings else 'review'
    revision = index.get('revision')
    paper_id = next((j['id'] for j in jobs if j['kind'] == 'paper' and j['status'] == 'completed'
                     and j['settings'].get('exam_source_id') == sid
                     and j['settings'].get('exam_exclusions', '') == state['course'].get('exam_exclusions', '')
                     and j['settings'].get('exam_revision') == revision), None)
    result = dict(id=sid, filename=source['filename'], status=status, revision=revision,
                  page_count=len(source['pages']), section_count=len(sections), question_count=count,
                  review_count=len(problems)+len(gaps), can_generate=enabled, paper_id=paper_id,
                  suggestion_count=sum(bool(r.get('suggestion')) for _, _, r in _entries(index)),
                  issues=list(dict.fromkeys(gaps + warnings)))
    if detail:
        result['sections'] = []
        for part in sections:
            view = {**part, 'questions': []}
            result['sections'].append(view)
            for row in part['questions']:
                q = state['questions'][row['id']]
                view['questions'].append({'end_page': row['page'], 'column': None, **row, **_fields(q),
                    'issues': problems.get(row['id'], []), 'multiple_choice': q.get('multiple_choice', False)})
    return result


def update(service, jobs, payload):
    cid, sid = payload['course_id'], payload['source_id']
    action, qid = payload.get('action'), payload.get('question_id')
    if action not in ('recognize', 'correct', 'retry', 'agent'):
        raise DataError('请选择识别或校对操作')
    from .jobs import ACTIVE_STATUSES
    if any(j['status'] in ACTIVE_STATUSES and j['settings'].get('exam_source_id') == sid and
           (j['kind'] == 'paper' or j['settings'].get('exam_reread')) for j in jobs.list(cid)):
        raise DataError('这份试卷正在处理，请等待完成或取消当前任务')
    state = service.store.read(cid)
    _source(state, sid)
    index = state.get('exam_reviews', {}).get(sid)
    rev = (index or {}).get('revision')
    if rev != payload.get('revision'):
        raise DataError('试卷已更新，请刷新后重新校对')
    if not index:
        index = recognize(service.store, state, sid, force=action == 'recognize')
    if action != 'recognize':
        _find(index, qid)
    if action == 'agent':
        if not rev:
            raise DataError('请先重新识别本卷再请求重读')
        from .exam_reread import queue
        return {'job': queue(service, jobs, cid, sid, index, qid)}
    if action == 'correct':
        correct(state, sid, qid, payload)
    elif rev or action == 'retry':
        recognize(service.store, state, sid, force=True, only=qid if action == 'retry' else None)
    # Publish only the affected exam. OCR, practice or a competing edit may have
    # completed while PDFium was working outside the write lock.
    with service.store.transaction(cid) as current:
        if (rev != current.get('exam_reviews', {}).get(sid, {}).get('revision')
                or _key(_source(current, sid)) != _key(state['sources'][sid])):
            raise DataError('试卷已更新，请刷新后重新校对')
        index = state['exam_reviews'][sid]
        cards = {k: q for k, q in state['questions'].items() if q.get('source_id') == sid and q.get('origin') == 'original'}
        _install(current, sid, index, cards)
        service._event(current, 'exam_'+action, source_id=sid, question_id=qid)
    return report(current, sid, jobs.list(cid), detail=True)


if __name__ == '__main__':
    from .exam_layout import parse_exam
    details, filename = json.load(sys.stdin.buffer)
    sys.stdout.buffer.write(json.dumps(parse_exam(details, Path(filename)), ensure_ascii=False).encode())
