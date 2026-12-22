"""Evidence for question provenance, priorities and saved simulation papers."""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
import math
from pathlib import Path
import re
import unicodedata

from .storage import DataError
from .exam_layout import CHOICE, EN_SECTION, FILL, SHORT, TRUTH


_LOCATIONS = ('page', 'slide', 'text_block', 'paragraph', 'timestamp', 'time_start', 'start', 'end', 'time_end')
_SECTION = re.compile(
    r'^\s*(?:(?P<ordinal>[一二三四五六七八九十]+)\s*[、.．]\s*'
    r'(?P<zh>[\u3400-\u9fff]{1,18}?题|填空|选择|判断|简答|问答|综合|计算|论述)(?=\s|[（(:：，,]|$)'
    rf'|(?P<en>{EN_SECTION}))(?P<tail>[^\n]*)', re.I | re.M,
)
_TOTAL_POINTS = re.compile(r'(?:共|合计|计|总分|满分)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*分|[(\[](\d+(?:\.\d+)?)\s*(?:分|marks?|points?)[)\]]', re.I)
_QUESTION_COUNT = re.compile(r'(?:共\s*(\d+)\s*(?:道|小)?题)|(\d+)\s+questions?\b', re.I)
_ITEM_POINTS = re.compile(r'每\s*(?:小)?题\s*(\d+(?:\.\d+)?)\s*分')
_ANSWER_KEY = re.compile(r'^\s*(?:参考答案(?:及解析)?|答案及解析|answer key|solutions)\s*[:：]?\s*$', re.I)
PAST_EXAM_POLICY = 'selected_past_exam_only'


def _question_ref(question, sources):
    sid = question.get('source_id')
    source = sources.get(sid, {})
    position = question.get('source') or {}
    locator = {key: position[key] for key in _LOCATIONS if position.get(key) is not None}
    source_location = source.get('location_type')
    if 'page' in locator and source_location in ('slide', 'text_block'):
        locator[source_location] = locator.pop('page')
    filename = source.get('filename') or position.get('file')
    if not filename:
        return None
    ref = {'source_id': sid, 'filename': filename, 'locator': locator}
    if question.get('label') is not None:
        ref['question_label'] = str(question['label'])
    return ref


def _original_references(question, state, scope):
    for qid in question.get('reference_ids', []):
        candidate = state['questions'].get(qid)
        if candidate and candidate.get('origin') != 'ai_generated' and candidate.get('source_id') in scope:
            yield qid, candidate


def _active_focus(state, scope):
    return {
        fid: item for fid, item in state['focus'].items()
        if item.get('status', 'active') == 'active'
        and (item.get('source_type') == 'user_designated'
             or item.get('source_type') == 'teacher_explicit'
             and any(e.get('source_id') in scope for e in item.get('evidence', [])))
    }


def _names_topic(text, title):
    text = unicodedata.normalize('NFKC', text or '').casefold()
    title = unicodedata.normalize('NFKC', title or '').strip().casefold()
    if not title:
        return False
    # ASCII identifiers should match a word, not a substring such as ID in GUID.
    first = r'(?<![a-z0-9_])' if re.match(r'[a-z0-9_]', title) else ''
    last = r'(?![a-z0-9_])' if re.search(r'[a-z0-9_]$', title) else ''
    return bool(re.search(first + re.escape(title) + last, text))


def question_evidence(question, state, source_ids=None):
    """Describe the stem separately from the answer, and resolve current priorities."""
    scope = set(state['sources'] if source_ids is None else source_ids)
    referenced = list(_original_references(question, state, scope))
    generated = question.get('origin') == 'ai_generated'
    if generated:
        label = 'Agent 变式' if referenced else 'Agent 编写'
        refs = [_question_ref(item, state['sources']) for _, item in referenced]
        if not referenced and question.get('answer_reference_precision') != 'chapter':
            refs = [ref for ref in question.get('answer_source_refs', []) if ref.get('source_id') in scope]
    else:
        kind = state['sources'].get(question.get('source_id'), {}).get('kind') or (question.get('source') or {}).get('kind')
        label = {'exam': '试卷原题', 'exercise': '练习原题', 'homework': '练习原题'}.get(kind, '资料原题')
        refs = [_question_ref(question, state['sources'])]
        ref = question.get('source') or {}
        if refs[0] and question.get('exam_transcript') and ref.get('end_page') and 'page' in refs[0]['locator']:
            for page in range(ref['page'] + 1, ref['end_page'] + 1):
                refs.append({**refs[0], 'locator': {'page': page}})

    active = _active_focus(state, scope)
    foci = [fid for fid in question.get('focus_ids', []) if fid in active]
    stems = [question.get('question', ''), *(item.get('question', '') for _, item in referenced)]
    for fid, item in active.items():
        if fid not in foci and any(_names_topic(stem, item.get('topic_title')) for stem in stems):
            foci.append(fid)
    return {'question_source': {'label': label, 'refs': [deepcopy(ref) for ref in refs if ref],
                                'reference_ids': [qid for qid, _ in referenced]},
            'focus_ids': foci}


def validate_question_links(item, question, state, source_ids, chapter_source_ids):
    scope = set(source_ids)
    chapter_scope = set(chapter_source_ids)
    if any(state['questions'][qid].get('source_id') not in chapter_scope
           for qid in question.get('reference_ids', [])):
        raise DataError('变式原题不在本章资料范围内')
    ids = item.get('focus_ids', [])
    if not isinstance(ids, list) or any(not isinstance(fid, str) for fid in ids):
        raise DataError('练习重点关联应为编号列表')
    active = _active_focus(state, scope)
    explicit_topics = item.get('topic_ids') or []
    applicable = set(question_evidence(question, state, scope)['focus_ids'])
    for fid in ids:
        focus = active.get(fid)
        if focus is None:
            raise DataError('练习引用的重点不存在、已撤回或缺少本轮证据')
        if fid not in applicable and focus.get('topic_id') not in explicit_topics:
            raise DataError('练习重点需匹配题干、原题或明确关联的知识点')
    return list(dict.fromkeys(ids))


def exam_filename_kind(filename):
    """Suggest a file role without treating a mock, answer key, or 'example' as a past paper."""
    name = unicodedata.normalize('NFKC', filename).casefold().replace('_', ' ')
    answer = re.search(r'答案|题解|\b(?:solutions?|answer\s*key|answers?)\b', name)
    combined = re.search(r'(?:含|附|带|及|与|和)\s*(?:参考|标准)?答案|(?:with|and)\s+(?:solutions?|answers?)\b', name)
    exam = re.search(r'真题|往年|历年|试卷|考试题|(?:期末|期中)(?:.{0,8}(?:考试|[ab]\s*卷)|\s*(?:试题|卷))'
                     r'|\b(?:exams?|examinations?|past papers?)\b', name)
    if not exam and re.search(r'(?:19|20)\d{2}\s*(?:学年度?|年)', name):
        exam = re.search(r'[ab]\s*卷(?=$|[\s.（(【\[，,]|含答案|附答案)', name)
    if answer and not (exam and combined):
        return 'solution'
    if re.search(r'模拟|仿真|样题|样卷|练习|自测|习题|复习题|题库|\b(?:mock|sample|practice|exercises?)\b', name):
        return 'exercise'
    if re.search(r'讲解|讲评|复习|考试(?:大纲|范围|说明|安排)|试题分析|\b(?:study guide|review notes)\b', name):
        return None
    return 'exam' if exam else None


def exam_blueprint(state, sid):
    """Read section names, question counts and scores that the sample supports."""
    source = state['sources'].get(sid, {})
    if source.get('kind') != 'exam' or source.get('status') not in ('complete', 'partial'):
        return []
    index = state.get('exam_reviews', {}).get(sid)
    if index and not index.get('legacy'):
        return [{'title': row['title'], 'question_count': row.get('expected') or len(row['questions']),
                 'exact': bool(row.get('expected')), **({'points': row['points']} if row.get('points') else {})}
                for row in index['sections']]
    heads = {}
    for q in state['questions'].values():
        if q.get('source_id') != sid or q.get('origin') == 'ai_generated' or not q.get('label'):
            continue
        ref = q.get('source') or {}
        if ref.get('head'):
            heads[(ref.get('page'), unicodedata.normalize('NFKC', ref['head'].strip()))] = q['label']
    if not heads:
        return []
    sections = []
    layout = {'title': '试题', 'count': 0, 'labels': []}
    saw_answer_key = False
    for page in source.get('pages', []):
        for raw in (page.get('text') or '').splitlines():
            line = unicodedata.normalize('NFKC', raw.strip())
            if _ANSWER_KEY.fullmatch(line):
                saw_answer_key = True
                break
            heading = _SECTION.fullmatch(line)
            if heading:
                if layout['count'] and not sections:
                    return []  # Earlier questions have no identifiable section.
                title = heading.group('zh') or heading.group('en')
                if any(section['title'].casefold() == title.casefold() for section in sections):
                    continue  # Repeat of a heading at a page break.
                layout = {'title': title, 'count': 0, 'labels': [], 'tail': heading.group('tail'),
                          'ordinal': heading.group('ordinal')}
                sections.append(layout)
                continue
            label = heads.get((page['number'], line))
            if label:
                layout['count'] += 1
                layout['labels'].append(label)
        if saw_answer_key:
            break
    if not sections:
        if layout['count'] < 2 or len(set(layout['labels'])) != layout['count']:
            return []
        return [{'title': layout['title'], 'question_count': layout['count'], 'exact': False}]

    from .vendor.coach.text import chinese_numeral
    ordinals = [chinese_numeral(item['ordinal']) for item in sections if item['ordinal']]
    if ordinals and ordinals != list(range(1, len(ordinals) + 1)):
        return []
    result = []
    for item in sections:
        caption = item['tail']
        stated_count = _QUESTION_COUNT.search(caption)
        stated_points = _TOTAL_POINTS.search(caption)
        per_question = _ITEM_POINTS.search(caption)
        exact = int(stated_count.group(1) or stated_count.group(2)) if stated_count else None
        points = Decimal(stated_points.group(1) or stated_points.group(2)) if stated_points else None
        if exact is None and points is not None and per_question:
            per = Decimal(per_question.group(1))
            if per > 0 and points % per == 0:
                exact = int(points / per)
        if exact is not None and exact < item['count'] or not item['count'] and not exact:
            return []  # Contradictory or missing section length.
        section = {'title': item['title'], 'question_count': exact or item['count'], 'exact': exact is not None}
        if points is not None and points > 0:
            section['points'] = int(points) if points == points.to_integral_value() else float(points)
        result.append(section)
    return result


def exam_source_ids(state, source_ids):
    """Only a readable and recognizably structured exam enables full simulation."""
    available = []
    for sid in source_ids:
        layout = exam_blueprint(state, sid)
        if layout:
            try:
                exam_originals(state, sid, layout)
            except DataError:
                continue
            available.append(sid)
    return available


_STUDY_DOCUMENT = re.compile(
    r'教材|教程|讲义|课件|讲解|讲评|复习|题库|答案|模拟(?:题|卷|考)|仿真(?:题|卷)|样卷|样题|练习|习题|自测'
    r'|\b(?:textbook|slides?|lecture|solutions?|answer key|mock|practice|sample|exercises?|study guide)\b', re.I)
_NUMBERED_ITEM = re.compile(r'^(?:(?:第\s*[\d一二三四五六七八九十]+\s*题)|(?:\d{1,3}[.、)](?!\d))'
                            r'|(?:\(\d{1,3}\))|(?:(?:question|problem|q)\s*[.#]?\s*\d+))\s*\S', re.I)


def marked_exam_evidence(source):
    """An answer-bearing PDF must show an exam cover AND scored question sections."""
    if (source.get('kind') not in ('material', 'solution') or not source.get('filename', '').lower().endswith('.pdf')
            or source.get('status') not in ('complete', 'partial')):
        return None
    pages = source.get('pages') or []
    first = re.sub(r'\s+', '', (pages[0].get('text') or '')[:1200]) if pages else ''
    if (not re.search('考试试卷|期末试卷|期末考试', first)
            or re.search('模拟|仿真|样卷|样题|题库|习题|练习|讲评|复习提纲', first[:160] + source['filename'])):
        return None
    evidence = {}
    for page in pages[:5]:
        text = unicodedata.normalize('NFKC', (page.get('text') or '')[:10000])
        if not re.search(r'(?:^|\s)(?:第?\d{1,2}[.、题])\s*\S', text):
            continue
        for m in re.finditer(r'([一二三四五六七八九十])\s*[.、(]\s*[^\n]{0,32}?\d+\s*分', text):
            evidence.setdefault(m[1], {'page': page['number'], 'heading': m[0]})
            if len(evidence) == 2:
                return {'id': source['id'], 'filename': source['filename'], 'evidence': list(evidence.values())}
    return None


def possible_exam(source, store, cid):
    """Require two scored sections with actual question numbers before suggesting a paper."""
    from .chapter_sources import presentation_format

    name = source.get('filename') or ''
    if candidate := marked_exam_evidence(source):
        return candidate
    if (source.get('kind') != 'material' or source.get('status') not in ('complete', 'partial')
            or Path(name).suffix.lower() not in ('.pdf', '.docx', '.txt', '.md', '.markdown')
            or source.get('location_type') == 'slide' or _STUDY_DOCUMENT.search(name)
            or exam_filename_kind(name) in ('exercise', 'solution')):
        return None
    evidence = {}
    heading = None
    seen_section = False
    budget = 32_000
    for page in (source.get('pages') or [])[:8]:
        if budget <= 0:
            break
        text = (page.get('text') or '')[:budget]
        budget -= len(text)
        for raw in text.splitlines():
            line = unicodedata.normalize('NFKC', raw.strip())
            if _ANSWER_KEY.fullmatch(line):
                return None
            match = _SECTION.fullmatch(line)
            if match:
                seen_section = True
                tail = match['tail']
                heading = None
                if _TOTAL_POINTS.search(tail) or _ITEM_POINTS.search(tail):
                    heading = (match['zh'] or match['en'], {'page': page['number'], 'heading': raw.strip()[:100]})
            elif not seen_section and _STUDY_DOCUMENT.search(line[:160]):
                return None
            elif heading and _NUMBERED_ITEM.match(line):
                evidence.setdefault(*heading)
                heading = None
                if len(evidence) == 2:
                    if presentation_format(source, store, cid):
                        return None
                    return {'id': source['id'], 'filename': name, 'evidence': list(evidence.values())}
    return None


def possible_exams(state, store):
    archived = {source.get('sha256') for source in state['sources'].values() if source.get('kind') == 'exam'}
    candidates = []
    for source in state['sources'].values():
        if source.get('sha256') not in archived:
            candidate = possible_exam(source, store, state['course']['id'])
            if candidate:
                candidates.append(candidate)
    return candidates


def _points(value, label):
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0
            or isinstance(value, float) and not math.isfinite(value)):
        raise DataError(f'{label}必须是正的有限数值')
    return value


def _is_structure_ref(ref, state):
    sid = ref['source_id']
    position = ref['locator']
    page_number = next((position[key] for key in ('page', 'slide', 'text_block') if key in position), None)
    source = state['sources'][sid]
    if page_number is None and 'paragraph' in position:
        for segment in source.get('segments', []):
            if segment.get('locator', {}).get('paragraph') == position.get('paragraph'):
                location = segment['locator']
                page_number = location.get('page') or location.get('slide')
                segment_text = segment.get('text') or ''
                if (_SECTION.search(segment_text)
                        or any(q.get('source_id') == sid and (q.get('source') or {}).get('head') == segment_text.strip()
                               for q in state['questions'].values() if segment_text.strip())):
                    return True
                break
    if page_number is None:
        return False
    return (any(page.get('number') == page_number and _SECTION.search(page.get('text') or '')
                for page in source.get('pages', []))
            or any(q.get('source_id') == sid and q.get('origin') != 'ai_generated' and q.get('label')
                   and (q.get('source') or {}).get('page') == page_number for q in state['questions'].values()))


def _fits_question_type(title, question):
    if CHOICE.search(title):
        options = question.get('options') or []
        if not isinstance(options, list) or len(options) < 2 or any(not isinstance(option, str) for option in options):
            return False
        labels = [re.match(r'^([A-H])[.．、)）]', option) for option in options]
        return not any(labels) or (all(labels) and ''.join(m[1] for m in labels) == 'ABCDEFGH'[:len(labels)])
    if TRUTH.search(title):
        return question.get('type') == 'true_false'
    if FILL.search(title) or SHORT.search(title) or re.search(r'计算|综合|应用|设计|证明', title):
        return not question.get('options') and question.get('type') != 'true_false'
    return True


def exam_originals(state, sid, layout):
    """Resolve the complete ordered set of recognizable questions in one sample."""
    source = state['sources'][sid]
    index = state.get('exam_reviews', {}).get(sid)
    if index and not index.get('legacy'):
        from .exam_review import ordered
        if layout != exam_blueprint(state, sid):
            raise DataError('试卷分区已变化，请重新组卷')
        return ordered(state, sid, index)
    heads = {}
    found = {part['title']: [] for part in layout}
    for question in state['questions'].values():
        ref = question.get('source') or {}
        if (question.get('source_id') == sid and question.get('origin') == 'original'
                and question.get('label') and ref.get('head')):
            key = (ref.get('page'), unicodedata.normalize('NFKC', ref['head'].strip()))
            heads.setdefault(key, []).append(question)
    section = '试题'
    stop = False
    for page in source['pages']:
        for raw in (page.get('text') or '').splitlines():
            line = unicodedata.normalize('NFKC', raw.strip())
            if _ANSWER_KEY.fullmatch(line):
                stop = True
                break
            heading = _SECTION.fullmatch(line)
            if heading:
                section = heading.group('zh') or heading.group('en')
                continue
            matches = heads.get((page['number'], line), [])
            if matches and section in found:
                if len(matches) != 1:
                    raise DataError(f'{section}有重复题号或题干定位冲突，请核对原卷')
                found[section].append(matches[0])
        if stop:
            break
    gaps = []
    for page in source.get('page_results', []):
        if page.get('status') == 'failed':
            gaps.append(f"第 {page.get('page', '?')} 页未识别")
    for part in layout:
        title, expected = part['title'], part['question_count']
        questions = found[title]
        labels = [str(question['label']) for question in questions]
        if len(questions) != expected:
            gaps.append(f'{title}可定位 {len(questions)} / {expected} 道原题')
        if len(set(labels)) != len(labels):
            gaps.append(f'{title}题号重叠')
        if labels and all(label.isascii() and label.isdecimal() for label in labels):
            numbers = [int(label) for label in labels]
            if numbers != list(range(numbers[0], numbers[0] + len(numbers))):
                gaps.append(f'{title}题号未连续识别')
        incomplete = [str(question['label']) for question in questions if
                      not str(question.get('question') or '').strip() or
                      not _fits_question_type(title, question)]
        if incomplete:
            locations = [f"第 {(q.get('source') or {}).get('page', '?')} 页第 {q['label']} 题"
                         for q in questions if str(q['label']) in incomplete]
            gaps.append(f'{title}{"、".join(locations)}的题干、题型或选项未能完整识别')
    if gaps:
        raise DataError(f'所选往年卷《{source["filename"]}》有识别缺口，无法按原题成卷：' + '；'.join(gaps))
    return found


def is_original_paper(result):
    """Hide older mixed-model papers from the original-only paper view."""
    try:
        paper, questions = result['paper'], result['questions']
        if paper.get('policy') != PAST_EXAM_POLICY:
            return False
        source_ids = {ref['source_id'] for ref in paper['source_refs']}
        ordered = [qid for section in paper['sections'] for qid in section['question_ids']]
        return (len(source_ids) == 1 and len(ordered) == len(set(ordered)) == len(questions) > 0
                and {question['id'] for question in questions} == set(ordered)
                and all(question.get('source_id') in source_ids and question.get('origin') == 'original'
                        for question in questions))
    except (KeyError, TypeError, AttributeError):
        return False


def validate_mock_exam(payload, state, manifest, chapters, check_refs, *, excluded_originals=()):
    if not isinstance(payload, dict) or not isinstance(payload.get('title'), str) or not payload['title'].strip():
        raise DataError('全仿真卷必须提供标题')
    frozen = {record['id']: record.get('sha256') for record in manifest['input_sources']}
    blueprints = {sid: exam_blueprint(state, sid) for sid in manifest['source_ids']
                  if state['sources'].get(sid, {}).get('sha256') == frozen.get(sid)}
    blueprints = {sid: plan for sid, plan in blueprints.items() if plan}
    if not blueprints:
        raise DataError('未识别到本轮选中且结构可读的往年卷')
    refs = check_refs(state, manifest, {'source_ids': set(blueprints)}, payload.get('source_refs'))
    primary = refs[0]['source_id']
    if not any(ref['source_id'] == primary and _is_structure_ref(ref, state) for ref in refs):
        raise DataError('仿真卷出处应定位到样卷实际的题号或分区')
    if any(ref['source_id'] != primary for ref in refs):
        raise DataError('一套仿真卷只能使用一份所选往年卷的题目')
    layout = blueprints[primary]
    originals = exam_originals(state, primary, layout)
    if excluded_originals:
        layout = [section for section in layout if any(q['id'] not in excluded_originals
                  for q in originals[section['title']])]
    available = {}
    for chapter in chapters:
        for question in chapter['questions']:
            # The practice API uses the first card for a reused question ID.
            available.setdefault(question['id'], question)
    sections = payload.get('sections')
    if not isinstance(sections, list) or len(sections) != len(layout):
        raise DataError('全仿真卷需覆盖主样卷所有已识别的分区')
    seen = set()
    result = {'title': payload['title'].strip(), 'source_refs': refs, 'sections': [],
              'policy': PAST_EXAM_POLICY}
    warnings = state['sources'][primary].get('warnings')
    if warnings:
        result['warnings'] = deepcopy(warnings)
    for section, expected in zip(sections, layout):
        if not isinstance(section, dict) or not isinstance(section.get('title'), str) or not section['title'].strip():
            raise DataError('试卷分区必须提供标题')
        ids = section.get('question_ids')
        if not isinstance(ids, list) or not ids or any(not isinstance(qid, str) for qid in ids):
            raise DataError('每个试卷分区必须引用已整理的题目')
        if section['title'].strip().casefold() != expected['title'].casefold():
            raise DataError(f"全仿真卷分区顺序和题型应与主样卷一致：{expected['title']}")
        canonical = [q for q in originals[expected['title']] if q['id'] not in excluded_originals]
        if ids != [original['id'] for original in canonical]:
            raise DataError(f"{expected['title']}须按原顺序收录往年卷原题，不可换题或填入变式")
        for qid, original in zip(ids, canonical):
            if qid in seen:
                raise DataError('仿真卷不应重复使用同一道题')
            seen.add(qid)
            question = available.get(qid)
            if (not question or not str(question.get('answer') or '').strip()
                    or not str(question.get('explanation') or '').strip()
                    or question.get('answer_status') in ('needs_support', 'pending_generation')):
                raise DataError('试卷题目不属于本复习包或缺少可用的答案和解析')
            if (question.get('origin') != 'original' or question.get('source_id') != primary
                    or question.get('question') != original.get('question')
                    or (question.get('options') or []) != (original.get('options') or [])):
                raise DataError('仿真卷原题题干和选项须按所选往年卷保留')
            answer_sid = original.get('answer_source_id') or primary
            if (original.get('answer') and answer_sid in manifest['source_ids']
                    and question['answer'] != original['answer']):
                raise DataError('仿真卷已识别的原卷答案不可改写')
            if not _fits_question_type(expected['title'], question):
                raise DataError(f"题目与主样卷的{expected['title']}题型不一致")
        item = {'title': section['title'].strip(), 'question_ids': ids}
        if section.get('points') is not None:
            score = _points(section['points'], '分区分值')
            if score != expected.get('points') or len(canonical) != len(originals[expected['title']]):
                raise DataError(f"{expected['title']}所填分值缺少样卷证据或与原分值不一致")
            item['points'] = score
        result['sections'].append(item)
    if payload.get('total_points') is not None:
        total = _points(payload['total_points'], '试卷总分')
        if (any('points' not in section for section in result['sections']) or Decimal(str(total)) !=
                sum(Decimal(str(section['points'])) for section in result['sections'])):
            raise DataError('试卷总分必须等于各分区分值之和')
        result['total_points'] = total
    return result
