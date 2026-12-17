"""Build independent papers from the selected past paper's original questions."""

from copy import deepcopy
import json
import re

from .exam import (
    PAST_EXAM_POLICY, _is_structure_ref, exam_blueprint, exam_originals,
    is_original_paper, question_evidence, validate_mock_exam,
)
from .packages import PackageManager, _flag_visible_answer, excluded_ids
from .storage import DataError, now


_SUPPLEMENT_FIELDS = {'question_id', 'answer', 'explanation', 'answer_source_refs', 'explanation_source_refs'}
_BLOCKED_STATUS = {'needs_support', 'pending_generation', 'needs_review'}
_CONTEXT_CUE = re.compile(r'如(?:下|上)(?:图|表)|如(?:图|表)所示|根据(?:[上下](?:图|表|文)|上述|以上材料)|见(?:上|下)?[图表]')


def _scope(service, job):
    state = service.store.read(job['course_id'])
    selected = job['settings'].get('exam_source_id')
    frozen = {ref['id']: ref['sha256'] for ref in job['input_sources']}
    sources = job['source_ids']
    if any(sid not in frozen or state['sources'].get(sid, {}).get('sha256') != frozen[sid] for sid in sources):
        raise DataError('本轮资料版本已变化，请重新选择资料')
    revision = job['settings'].get('exam_revision')
    if revision and revision != state.get('exam_reviews', {}).get(selected, {}).get('revision'):
        raise DataError('原卷校对内容已更新，请重新组卷')
    layout = exam_blueprint(state, selected) if selected in sources else []
    if not layout:
        filename = state['sources'].get(selected, {}).get('filename', '')
        raise DataError(f'所选往年卷《{filename}》无可用卷面结构，请核对该文件的识别状态、分区标题及题号')
    manifest = {'source_ids': sources, 'input_sources': job['input_sources']}
    return state, manifest, selected, layout


def _sample_reference(state, sample):
    source = state['sources'][sample]
    kind = source.get('location_type')
    kind = kind if kind in ('page', 'slide', 'text_block') else 'page'
    for page in source['pages']:
        ref = {'source_id': sample, 'locator': {kind: page['number']}, 'filename': source['filename']}
        if _is_structure_ref(ref, state):
            return ref
    raise DataError('未能定位往年卷的题号或分区')


def _plain_text(value):
    return isinstance(value, str) and bool(value.strip())


def _official_answer(original, selected):
    if (original.get('answer_source_id') or original.get('source_id')) in selected:
        return original.get('answer')
    return None


def _prepare_answer(manager, original, state, manifest, item):
    """Reuse the immutable source stem and verify all answer evidence."""
    if not _plain_text(item.get('explanation')):
        raise DataError('必须为该原题提供实际解析')
    official = _official_answer(original, manifest['source_ids'])
    supplied = item.get('answer')
    if _plain_text(official) and supplied is not None and supplied != official:
        raise DataError('已识别的原卷答案不可改写')
    if not _plain_text(official) and not _plain_text(supplied):
        raise DataError('这道原题缺少可核对的答案')
    refs = item.get('answer_source_refs')
    if refs is not None:
        refs = manager._check_refs(state, manifest, manifest, refs)
    if not _plain_text(official) and not refs:
        raise DataError('补写答案须标注实际资料出处')
    prepared = {'question_id': original['id'], 'explanation': item['explanation']}
    if _plain_text(supplied):
        prepared['answer'] = supplied
    if refs:
        prepared['answer_source_refs'] = refs
    if 'explanation_source_refs' in item:
        prepared['explanation_source_refs'] = item['explanation_source_refs']
    question, _ = manager._prepare_question(state, manifest, manifest, prepared)
    question = manager._answer_evidence(state, manifest, manifest, question, prepared, refs or [])
    question.update(question_evidence(question, state, manifest['source_ids']))
    question = _flag_visible_answer(question)
    if question.get('requires_original_page'):
        question['independent_eligible'] = False
    elif _CONTEXT_CUE.search(question['question']):
        note = '原题引用图表或共用材料，请对照标注的原卷页作答。'
        question['practice_note'] = ' '.join(filter(None, [question.get('practice_note'), note]))
        question['requires_original_page'] = True
        question['independent_eligible'] = False
    return question


def _reuse(manager, original, candidate, state, manifest):
    if (candidate.get('origin') != 'original' or candidate.get('source_id') != original.get('source_id')
            or candidate.get('question') != original.get('question')
            or (candidate.get('options') or []) != (original.get('options') or [])
            or not _plain_text(candidate.get('answer')) or candidate.get('answer_status') in _BLOCKED_STATUS
            or not _plain_text(candidate.get('explanation'))):
        return None
    answer_sid = candidate.get('answer_source_id')
    if answer_sid and answer_sid not in manifest['source_ids']:
        return None
    if candidate.get('answer_reference_precision') == 'file' and candidate.get('answer_origin') == 'source':
        # The original file-only answer citation is regenerated from the immutable question.
        candidate = {**candidate, 'answer_source_refs': None}
    try:
        return _prepare_answer(manager, original, state, manifest, candidate)
    except DataError:
        return None


def _old_question_records(service, job, sample):
    """Yield reusable annotations, including genuine originals in older mixed papers."""
    root = service.store.contained(job['course_id'], 'jobs')
    for path in sorted(root.glob('job_*/paper.json'), key=lambda item: item.stat().st_mtime_ns, reverse=True):
        if path.parent.name == job['id']:
            continue
        try:
            previous = json.loads(path.read_text(encoding='utf-8'))
            if previous.get('exam_exclusions', '') != job['settings'].get('exam_exclusions', ''):
                continue
            if previous['paper']['source_refs'][0]['source_id'] == sample:
                yield from previous['questions']
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue


def prepare_paper(service, job):
    state, manifest, sample, layout = _scope(service, job)
    originals = exam_originals(state, sample, layout)
    manager = PackageManager(service)
    cid = job['course_id']
    base = manager.selected_manifest(cid, job['settings'].get('package_id'), preview=True)
    sample_questions = {q['id']: q for questions in originals.values() for q in questions}
    answers = {}
    def reuse(candidates):
        for candidate in candidates:
            qid = candidate.get('id')
            if qid in sample_questions and qid not in answers:
                verified = _reuse(manager, sample_questions[qid], candidate, state, manifest)
                if verified:
                    answers[qid] = verified
                    if len(answers) == len(sample_questions):
                        return

    reuse(_old_question_records(service, job, sample))
    missing_ids = sample_questions.keys() - answers.keys()
    exclusions = job['settings'].get('exam_exclusions', '')
    if base and missing_ids and base.get('exam_exclusions', '') == exclusions:
        chapters = manager._read_chapters(cid, base, state, question_ids=missing_ids)
        reuse(q for chapter in chapters for q in chapter['questions'])
    for qid, question in sample_questions.items():
        if qid not in answers:
            verified = _reuse(manager, question, question, state, manifest)
            if verified:
                answers[qid] = verified
    sections, missing, reusable = [], [], []
    for shape in layout:
        title = shape['title']
        ids = [question['id'] for question in originals[title]]
        row = {'title': title, 'question_ids': ids}
        if 'points' in shape:
            row['points'] = shape['points']
        sections.append(row)
        reusable.extend(answers[qid] for qid in ids if qid in answers)
        needed = [qid for qid in ids if qid not in answers]
        if needed:
            missing.append({'title': title, 'count': len(needed), 'original_question_ids': needed})
    paper = {'title': f"{state['course']['name']} · {state['sources'][sample]['filename']} · 往年卷原题",
             'source_refs': [_sample_reference(state, sample)], 'sections': sections,
             'policy': PAST_EXAM_POLICY}
    if all('points' in section for section in sections):
        paper['total_points'] = sum(section['points'] for section in sections)
    draft = {'paper': paper, 'questions': reusable, 'missing': missing,
             'exam_source_id': sample, 'base_package_id': base['id'] if base else None}
    if exclusions:
        draft.update(exam_exclusions=exclusions, scope_questions=[
            {'id': q['id'], 'section': title, 'question': q['question'], 'label': q.get('label')}
            for title, entries in originals.items() for q in entries])
    return draft


def _supplements(additions, needed):
    supplied = additions.get('sections') if isinstance(additions, dict) else additions
    if supplied is None:
        supplied = []
    if not isinstance(supplied, list) or any(not isinstance(row, dict) or not isinstance(row.get('section'), str)
                                             for row in supplied):
        raise DataError('补充解析需按原卷分区提交')
    grouped = {row['section']: row.get('questions') for row in supplied}
    if len(grouped) != len(supplied) or set(grouped) != set(needed):
        raise DataError('提交分区必须与待补解析分区一致')
    items = {}
    for title, rows in grouped.items():
        expected = set(needed[title]['original_question_ids'])
        if not isinstance(rows, list) or len(rows) != len(expected):
            raise DataError(f'{title}补解析的数量与指定原题不一致')
        received = set()
        for item in rows:
            if not isinstance(item, dict) or not isinstance(item.get('question_id'), str):
                raise DataError('只允许为指定往年卷原题补充答案或解析')
            if set(item) - _SUPPLEMENT_FIELDS or item['question_id'] not in expected or item['question_id'] in received:
                raise DataError('只允许给该分区的指定原题补解析，不能换题或改写题目')
            received.add(item['question_id'])
            items[item['question_id']] = item
    return items


def finish_paper(service, job, draft, additions=None):
    state, manifest, sample, layout = _scope(service, job)
    manager = PackageManager(service)
    if (draft.get('exam_source_id') != sample
            or draft.get('paper', {}).get('policy') != PAST_EXAM_POLICY):
        raise DataError('旧版仿真卷草稿不符合往年卷原题规则，请重新出卷')
    originals = exam_originals(state, sample, layout)
    by_id = {q['id']: q for questions in originals.values() for q in questions}
    scope = job['settings'].get('exam_exclusions', '')
    if scope != draft.get('exam_exclusions', ''):
        raise DataError('试卷草稿与本次不考范围不一致')
    requested = additions.get('excluded_question_ids') if isinstance(additions, dict) else None
    if scope and requested is None:
        raise DataError('本卷须先按不考范围核对原题并提交 excluded_question_ids')
    omitted = set(excluded_ids([] if requested is None else requested, by_id, scope))
    paper = deepcopy(draft['paper'])
    if omitted:
        paper['title'] += '（本次考试范围）'
        paper.pop('total_points', None)
        for section in paper['sections']:
            if omitted.intersection(section['question_ids']):
                section['question_ids'] = [qid for qid in section['question_ids'] if qid not in omitted]
                section.pop('points', None)
        paper['sections'] = [section for section in paper['sections'] if section['question_ids']]
    questions = {}
    for question in draft['questions']:
        qid = question['id']
        if qid in omitted:
            continue
        verified = _reuse(manager, by_id[qid], question, state, manifest) if qid in by_id else None
        if not verified:
            raise DataError('待复用原题的答案或解析不可用，请重新规划出卷')
        questions[qid] = verified
    needed = {}
    for row in draft['missing']:
        ids = [qid for qid in row['original_question_ids'] if qid not in omitted]
        if ids:
            needed[row['title']] = {**row, 'original_question_ids': ids, 'count': len(ids)}
    supplements = _supplements(additions, needed)
    for qid, item in supplements.items():
        if qid not in by_id or qid in questions:
            raise DataError('只允许补全所选原题的缺失答案或解析')
        questions[qid] = _prepare_answer(manager, by_id[qid], state, manifest, item)
    if paper['sections']:
        paper = validate_mock_exam(paper, state, manifest, [{'questions': list(questions.values())}], manager._check_refs,
                                   excluded_originals=omitted)
    ordered = [questions[qid] for section in paper['sections'] for qid in section['question_ids']]
    reused = len(questions) - len(supplements)
    result = {'id': job['id'], 'paper': paper, 'questions': ordered, 'exam_source_id': sample,
              'base_package_id': draft.get('base_package_id'), 'created_at': now(),
              'metrics': {'reused': reused, 'generated': 0,
                          'added': len(supplements), 'repaired': len(supplements)}}
    if scope:
        result.update(exam_exclusions=scope, excluded_question_ids=[qid for qid in by_id if qid in omitted])
    if omitted and omitted == set(by_id):
        return {**result, 'scope_empty': True}
    if not is_original_paper(result):
        raise DataError('仿真卷的题目来源校验失败')
    return result
