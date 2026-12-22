"""Read-only projection of one published package for a new, anonymous learner.

Do not copy the workbench response or an on-disk course.  Both contain private
material, including inactive records, raw source pages and past requests.
"""
from __future__ import annotations

import re

from .classroom_flow import LECTURES
from .classroom_package import filter_focus, filter_questions
from .exam import exam_source_ids, question_evidence
from .focus_suggestions import focus_cards, listed_focus
from .jobs import JobManager
from .packages import _flag_visible_answer
from .paper_workflow import read_paper
from .review_notes import attach_question_notes, chapter_issues
from .storage import DataError


_PRIVATE = re.compile(
    r'(?:token|secret|password|apikey|credential|cookie|authorization|path|directory)$'
    r'|^(?:request|settings|responses|jobs|notes|attempts|progress|consent|runner|workbench)$'
)
_LOCAL = re.compile(
    r'(?i)(?:file://|(?<![a-z0-9])[a-z]:[\\/]|\\\\[^\\/\s]+\\|'
    r'(?<![\w/])/(?:home|Users|private/var|tmp|root|mnt)/)'
    r'[^"\'<>\r\n|，。；、)\x60]*'
)
_SECRET = re.compile(
    r'(?i)\b(?:bearer\s+[a-z0-9._~+/\-=]+|sk-[a-z0-9_\-]{15,}|gh[pousr]_[a-z0-9_]{20,}|'
    r'github_pat_[a-z0-9_]{20,}|AKIA[A-Z0-9]{16})'
    r'|\b(?:[a-z0-9_\-]{0,48}[_-])?(?:api[_-]?key|token|password|secret|authorization|cookie)'
    r'["\']?\s*[:=]\s*(?:(?:bearer|basic)\s+)?(?:"[^"\r\n]*"|\'[^\'\r\n]*\'|[^\s,\x60;&]+)'
)


def sanitize(value):
    """Scrub common credentials and local paths in presentation text/metadata.

    This is defense in depth after field selection. It cannot make arbitrary
    lecture prose, code, or the bytes of an original slide deck anonymous.
    """
    if isinstance(value, dict):
        result = {}
        for key, child in value.items():
            if _PRIVATE.search(re.sub('[^a-z0-9]', '', str(key).lower())):
                continue
            if key in ('file', 'filename') and isinstance(child, str):
                child = child.replace('\\', '/').rsplit('/', 1)[-1]
            result[key] = sanitize(child)
        return result
    if isinstance(value, (tuple, list)):
        return [sanitize(item) for item in value]
    if isinstance(value, str):
        return _SECRET.sub('[已隐藏]', _LOCAL.sub('[本地路径]', value))
    return value


def _fields(record, names):
    """Only export named scalar fields and flat lists, never arbitrary objects."""
    output = {}
    for key in names.split():
        if key not in record or isinstance(record[key], dict):
            continue
        value = record[key]
        if isinstance(value, list) and any(isinstance(i, (list, dict)) for i in value):
            continue
        output[key] = value
    return output


_LOCATION = 'page slide text_block paragraph timestamp time_start time_end start end line line_end cell'
_QUESTION = (
    'id type origin question options label answer explanation points topic_title chapter_id chapter_title '
    'focus_title focus_ids topic_ids reference_ids source_id answer_source_id answer_basis answer_origin explanation_origin '
    'answer_reference_precision answer_status answer_note answer_visible_in_stem reference_version '
    'candidate_answer candidate_explanation original_reference_answer independent_eligible practice_note '
    'requires_original_page code_type item_id tolerance'
)


class _Projection:
    def __init__(self, sources, include_code):
        self.sources = sources
        self.include_code = include_code

    def refs(self, references):
        result = []
        for ref in references or []:
            sid = ref.get('source_id')
            if sid not in self.sources:
                continue
            source = self.sources[sid]
            item = _fields(ref, 'source_id question_label position_pending')
            item['filename'] = source['filename']
            item['locator'] = _fields(ref.get('locator') or ref, _LOCATION)
            if source['kind'] != 'code' or self.include_code:
                item.update(_fields(ref, 'quote'))
            result.append(item)
        return result

    def review(self, record, prefix=''):
        details = []
        for issue in record.get(prefix + 'review_details', []):
            sid = issue.get('source_id')
            if sid not in self.sources or self.sources[sid]['kind'] == 'code' and not self.include_code:
                continue
            detail = _fields(issue, 'message source_id filename scope')
            detail['ranges'] = [r for r in issue.get('ranges', []) if isinstance(r, list)
                                and all(isinstance(n, int) for n in r)]
            detail['evidence'] = [
                dict(_fields(row, 'kind excerpt'), locator=_fields(row.get('locator', {}), _LOCATION))
                for row in issue.get('evidence', [])]
            details.append(detail)
        return {prefix + 'review_details': details,
                prefix + 'review_notes': list(dict.fromkeys(i['message'] for i in details))}

    def question(self, question):
        row = _fields(question, _QUESTION)
        if question.get('answer_review'):
            # Keep the current explanation and references, not the challenge history.
            row.pop('answer_note', None)
        row['source_ids'] = [s for s in question.get('source_ids', []) if s in self.sources]
        stem = question.get('question_source') or {}
        row['question_source'] = dict(_fields(stem, 'label reference_ids'), refs=self.refs(stem.get('refs')))
        for key in ('source_refs', 'answer_source_refs', 'explanation_source_refs'):
            row[key] = self.refs(question.get(key))
        if row.get('answer_source_id') and row['answer_source_id'] not in self.sources:
            for key in ('answer_source_id', 'original_reference_answer', 'candidate_answer', 'candidate_explanation'):
                row.pop(key, None)
            row.update(answer=None, explanation='', answer_origin='not_provided', answer_source_refs=[],
                       answer_basis='insufficient_material', answer_status='pending_generation',
                       independent_eligible=False)
        else:
            row.update(self.review(question))
        return row

    def classroom(self, classroom, include_classroom):
        items = []
        for record in classroom.get('items', []):
            code = record['kind'] == 'code'
            refs = self.refs(record.get('source_refs'))
            if not refs or not (code or include_classroom):
                continue
            item = _fields(record, 'id kind topic text brief claim_type teacher_explicit language chapter_ids '
                           'reviewed topic_reviewed user_confirmed alignment '
                           'topic_ids comparison_ids question_ids code_ids method_steps conditions pitfall')
            item['source_refs'] = refs
            item['page_refs'] = [_fields(p, 'source_id page') for p in record.get('page_refs', [])
                                 if p.get('source_id') in self.sources]
            item['steps'] = [_fields(step, 'line label state') for step in record.get('steps', [])]
            if code and self.include_code:
                item.update(_fields(record, 'snippet'))
            items.append(item)
        return {'items': items, 'candidates': []}

    def chapter(self, record, allowed_questions):
        result = _fields(record, 'id title status summary explanation mindmap pitfalls chapter_kind related_chapter_ids primary_source_id')
        result['source_ids'] = [s for s in record.get('source_ids', []) if s in self.sources]
        # An absent binding list allows legacy packages to look up decks by source ID.
        if 'material_bindings' in record:
            result['material_bindings'] = [_fields(b, 'source_id format start_page end_page')
                                           for b in record['material_bindings'] if b['source_id'] in self.sources]
        if 'questions' not in record:
            ids = [qid for qid in record.get('question_ids', []) if qid in allowed_questions]
            result.update(question_ids=ids, question_count=len(ids))
            return result
        result.update(self.review(record))
        result.update(self.review(record, 'summary_'))
        result['source_refs'] = self.refs(record.get('source_refs'))
        result['examples'] = [_fields(e, 'title question solution') for e in record.get('examples', [])]
        result['questions'] = [self.question(q) for q in record['questions'] if q['id'] in allowed_questions]
        result['focus_methods'] = []
        for method in record.get('focus_methods', []):
            row = _fields(method, 'topic_title focus_ids claim_type label method_steps example')
            if isinstance(method.get('example'), dict):
                row['example'] = _fields(method['example'], 'title question solution')
            row['source_refs'] = self.refs(method.get('source_refs'))
            result['focus_methods'].append(row)
        return result

    def comparison(self, record):
        result = _fields(record, 'id title summary concepts example pitfall')
        result['source_refs'] = self.refs(record.get('source_refs'))
        result['rows'] = [_fields(row, 'group dimension values') for row in record.get('rows', [])]
        return result

    def focus(self, record, questions):
        result = _fields(record, 'id topic_id topic_title claim_type source_type status method_steps example_prompt')
        if record.get('source_type') == 'agent_inferred':
            result.update(_fields(record, 'reason'))
        result['question_ids'] = [q for q in record.get('question_ids', []) if q in questions]
        result['evidence'] = self.refs(record.get('evidence'))
        result['method_source_refs'] = self.refs(record.get('method_source_refs'))
        result['subpoints'] = [self.focus(sub, questions) for sub in record.get('subpoints', [])]
        return result

    def paper(self, paper, question_ids):
        if not paper or not self.refs(paper.get('source_refs')):
            return None
        if any(qid not in question_ids for section in paper['sections'] for qid in section['question_ids']):
            return None
        return dict(_fields(paper, 'title policy total_points'), source_refs=self.refs(paper['source_refs']),
                    sections=[_fields(s, 'title points question_ids') for s in paper['sections']])


def _originals(state, manifest, bundle):
    originals = []
    allowed = set(manifest.get('original_question_ids', state['questions'])) - set(manifest.get('excluded_question_ids', []))
    for qid, question in state['questions'].items():
        if qid not in allowed or question.get('origin') == 'ai_generated' or question.get('source_id') not in state['sources']:
            continue
        q = dict(question, **question_evidence(question, state))
        sid = q.get('answer_source_id') or q['source_id']
        pos = _fields(q.get('answer_source') or q.get('source') or {}, _LOCATION)
        kind = state['sources'].get(sid, {}).get('location_type')
        if 'page' in pos and kind in ('slide', 'text_block'):
            pos[kind] = pos.pop('page')
        if q.get('answer') and sid in state['sources']:
            q.update(answer_origin='source', answer_basis='source_answer',
                     answer_source_refs=[{'source_id': sid, 'locator': pos}])
        else:
            q.update(answer=None, explanation='', answer_status='pending_generation', answer_origin='not_provided',
                     answer_basis='insufficient_material', answer_source_refs=[])
        originals.append(_flag_visible_answer(q))
    return filter_questions(originals, bundle)


def _standalone_paper(service, cid, manifest, project, issues):
    jobs = JobManager(service)
    selected = [job for job in jobs.list(cid) if job['kind'] == 'paper' and job['status'] == 'completed'
                and job['settings'].get('exam_source_id') in project.sources
                and set(job['source_ids']).issubset(manifest['source_ids'])]
    saved = read_paper(service, jobs, cid, snapshot=selected)
    if not saved or saved.get('base_package_id') not in (None, manifest['id'], *manifest.get('inherited_package_ids', [])):
        return None
    attach_question_notes(saved['questions'], issues, project.sources)
    questions = [project.question(q) for q in saved['questions'] if q.get('source_id') in project.sources]
    paper = project.paper(saved['paper'], {q['id'] for q in questions})
    if paper:
        return {'id': saved['id'], 'paper': paper, 'questions': questions, 'exam_source_id': saved['exam_source_id']}


def _code_sources(sources):
    result = {}
    for sid, source in sources.items():
        if source['kind'] != 'code' or not source.get('pages'):
            continue
        item = _fields(source, 'filename language notebook')
        if source.get('notebook'):
            item['cells'] = {str(p['number']): p['text'] for p in source['pages']}
        else:
            item['text'] = source['pages'][0]['text']
        result[sid] = item
    return result


def build_offline_course(service, packages, course_id, package_id=None, *, include_classroom=False, include_code=False):
    """Return a fresh /api/course-shaped snapshot, never personal workbench state."""
    if type(include_code) is not bool or type(include_classroom) is not bool:
        raise DataError('请选择是否分享代码原文和课堂补充')
    state = service.store.read(course_id)
    bundle = packages.read(course_id, package_id, state=state)
    if not bundle or bundle['manifest'].get('status') not in ('partial', 'complete'):
        raise DataError('请先整理并保存复习包，再导出离线网页版')
    manifest = bundle['manifest']
    excluded = set(manifest.get('excluded_source_ids', []))
    sources = {s: state['sources'][s] for s in manifest['source_ids'] if s not in excluded and s in state['sources']
               and (include_classroom or state['sources'][s]['kind'] not in LECTURES)}
    if any(s['id'] in sources and s.get('sha256') != sources[s['id']].get('sha256')
           for s in manifest.get('input_sources', [])):
        raise DataError('资料版本已变化，请先选择与资料对应的复习包')
    project = _Projection(sources, include_code)
    lessons = project.classroom(bundle.get('classroom', {}), include_classroom)
    item_ids = {item['id'] for item in lessons['items']}
    questions = [q for q in bundle['practice'] if (not q.get('item_id') or q['item_id'] in item_ids)
                 and (not q.get('source_id') or q['source_id'] in sources)]
    ids = {q['id'] for q in questions}
    scoped = dict(state, sources=sources)
    originals = _originals(scoped, manifest, bundle)
    issues = chapter_issues({'source_ids': list(sources)}, sources)
    attach_question_notes(originals, issues, sources)
    scoped['questions'] = {q['id']: q for q in originals}
    scoped['focus'] = {fid: mark for fid, mark in state['focus'].items()
                       if mark.get('source_type') == 'user_designated' or mark.get('status', 'active') != 'active'
                       or project.refs(mark.get('evidence'))}
    chapters = [project.chapter(ch, ids) for ch in bundle['chapters']]
    summary = _fields(manifest, 'id course_id course_name status mode score_max passing_score study_locale review_only')
    summary['source_ids'] = list(sources)
    summary['chapters'] = [project.chapter(ch, ids) for ch in manifest['chapters']
                           if ch['id'] not in manifest.get('excluded_chapter_ids', [])]
    bank = dict(manifest=manifest, chapters=chapters, practice=questions, overview=bundle['overview'],
                focus_methods=bundle.get('focus_methods', []))
    # Apply confirmed exclusions and ambiguous claims for the selected package,
    # without shipping the private decision log or the candidate transcripts.
    bank['classroom'] = {**bundle.get('classroom', {}), 'items': lessons['items']}
    cards = filter_focus(focus_cards(scoped, bank, scoped['focus'].values()), bank)
    question_ids = ids.union(scoped['questions'])
    focus = [project.focus(card, question_ids) for card in cards.values()
             if listed_focus(card) and card.get('status', 'active') == 'active']
    mock = project.paper(bundle.get('mock_exam'), ids)
    package = dict(manifest=summary, overview=bundle['overview'], mindmap=bundle['mindmap'], chapters=chapters,
                   comparisons=[project.comparison(item) for item in bundle['comparisons']],
                   classroom=lessons, practice=[project.question(q) for q in questions], focus=focus,
                   focus_methods=[m for ch in chapters for m in ch['focus_methods']],
                   mock_exam=mock, mock_exam_status='ready' if mock else 'missing')
    # Rebuild only from the shareable fields, never copy private branch metadata.
    from .study_map import project_maps
    project_maps(package)
    metadata = [dict(_fields(s, 'id filename kind status location_type language notebook'),
                     page_count=len(s.get('pages', []))) for s in sources.values()]
    exams = set(exam_source_ids(state, list(sources)))
    return sanitize({
        'course': _fields(state['course'], 'id name mode score_max passing_score'),
        'sources': metadata, 'package': package, 'preview': None, 'focus': focus,
        'topics': [dict(_fields(topic, 'id title'), source_refs=refs) for topic in state['topics'].values()
                   if (refs := project.refs(topic.get('source_refs')))],
        'original_questions': [project.question(q) for q in originals],
        'exam_sources': [s for s in metadata if s['id'] in exams],
        'paper': _standalone_paper(service, course_id, manifest, project, issues),
        'code_sources': _code_sources(sources) if include_code else {},
    }) | {'progress': {}, 'attempts': [], 'question_views': {}, 'notes': [], 'workbench': {'reading': {}},
          'jobs': [], 'responses': []}
