"""Queue and publish an independent practice paper without touching chapters."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import time

from .storage import DataError, atomic_json, exam_exclusions_text


def read_paper(service, jobs, cid, paper_id=None, *, snapshot=None):
    from .exam import is_original_paper

    candidates = ([jobs.read(cid, paper_id)] if paper_id else
                  snapshot if snapshot is not None else jobs.list(cid))
    exclusions = None if paper_id else service.store.course_header(cid).get('exam_exclusions', '')
    for job in candidates:
        if job['kind'] == 'paper' and job['status'] == 'completed':
            if exclusions is not None and exclusions != job['settings'].get('exam_exclusions', ''):
                continue
            path = service.store.contained(cid, f"jobs/{job['id']}/paper.json")
            result = json.loads(path.read_text(encoding='utf-8'))
            if result.get('id') != job['id']:
                raise DataError('仿真卷记录与任务不一致')
            if (job['settings'].get('exam_exclusions') and result.get('scope_empty') is True
                    and result.get('questions') == [] and result.get('paper', {}).get('sections') == []):
                return result
            if is_original_paper(result):
                if (path.parent / 'reviews').is_dir():
                    from .challenges import AnswerReviewManager
                    reviews = AnswerReviewManager(service)
                    result['questions'] = [reviews.overlay(cid, job['id'], q) for q in result['questions']]
                return result
    if paper_id:
        raise DataError('仿真卷尚未完成或不属于当前课程')
    return None


def paper_reference(service, jobs, cid, paper_id, question_id, version=None):
    paper = read_paper(service, jobs, cid, paper_id)
    question = next((q for q in paper['questions'] if q['id'] == question_id), None)
    if question is None:
        raise DataError('题目不属于指定仿真卷')
    if version and question['reference_version'] != version:
        raise DataError('仿真卷答案版本不一致，请刷新后提交')
    return {**question, 'reference_paper_id': paper_id}


def _draft_path(service, job):
    return service.store.contained(job['course_id'], f"jobs/{job['id']}/paper_draft.json")


def read_draft(service, job):
    if job['kind'] != 'paper':
        raise DataError('该任务不是独立出卷任务')
    try:
        return json.loads(_draft_path(service, job).read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise DataError('独立出卷检查点无法读取') from exc


def save_paper(service, job, draft, additions=None):
    """Called inside JobManager.owned_commit."""
    from .paper_jobs import finish_paper

    result = finish_paper(service, job, draft, additions)
    for question in result['questions']:
        version_key = f"{job['id']}:{question['id']}:{question.get('reference_version', '')}"
        question['reference_version'] = 'ref_' + sha256(version_key.encode()).hexdigest()[:24]
    timestamp = datetime.now(timezone.utc)
    created = datetime.fromisoformat(job['created_at'])
    result['metrics'].update(elapsed_seconds=round((timestamp - created).total_seconds(), 3),
                             local_plan_seconds=draft.get('local_plan_seconds'),
                             model_required=bool(draft['missing'] or draft.get('exam_exclusions')))
    result['saved_at'] = timestamp.isoformat(timespec='milliseconds')
    target = service.store.contained(job['course_id'], f"jobs/{job['id']}/paper.json")
    atomic_json(target, result)
    total = len(result['questions'])
    stage = '所选往年卷没有本范围内的原题' if result.get('scope_empty') else '仿真卷已生成'
    job.update(status='completed', stage=stage, paper_metrics=result['metrics'], paper_missing=[], error=None,
               error_details=None, progress={'completed': total, 'total': total, 'phase': '出卷', 'unit': '题'})
    return result


def queue_build_paper(service, jobs, build_job):
    """Assemble one paper using an identifiable past exam inside this build."""
    from .exam import exam_source_ids

    cid = build_job['course_id']
    for job in jobs.list(cid):
        if job['kind'] == 'paper' and job['settings'].get('parent_build_id') == build_job['id']:
            return {**job, 'reused': True}
    ids = build_job['source_ids']
    state = service.store.read(cid)
    declared = [sid for sid in ids if state['sources'].get(sid, {}).get('kind') == 'exam']
    if not declared:
        return None
    preferred = build_job['settings'].get('exam_source_ids', [])
    # Older build settings remember the material ID from before it was marked as an exam.
    aliases = {state['sources'][sid].get('archive_source_id'): sid for sid in declared}
    candidates = [sid if sid in declared else aliases.get(sid) for sid in preferred]
    candidates = [sid for sid in candidates if sid] if preferred else declared
    if not candidates:
        return None
    readable = exam_source_ids(state, candidates)
    sid = (readable or candidates)[0]
    settings = {'exam_source_id': sid}
    settings['exam_exclusions'] = build_job['settings'].get('exam_exclusions', '')
    if locale := build_job['settings'].get('study_locale'):
        settings['study_locale'] = locale
    return queue_paper(service, jobs, cid, {'source_ids': ids}, settings,
                       parent_build_id=build_job['id'])


def queue_paper(service, jobs, cid, payload, settings, *, parent_build_id=None):
    from .exam import exam_blueprint, possible_exam
    from .paper_jobs import prepare_paper

    if payload.get('files'):
        raise DataError('独立出卷使用已经识别的归档资料')
    state = service.store.read(cid)
    exclusions = exam_exclusions_text(settings.get('exam_exclusions', state['course'].get('exam_exclusions', '')))
    sid = settings.get('exam_source_id')
    ids = payload.get('source_ids')
    if ids is None:
        ids = list(state['sources'])
    if (not isinstance(sid, str) or not isinstance(ids, list)
            or any(not isinstance(item, str) for item in ids) or sid not in ids):
        raise DataError('请选择本轮已归档的往年试卷')
    if not parent_build_id and settings.get('confirm_exam_candidate') is True:
        if not set(ids).issubset(state['sources']):
            raise DataError('选中资料不属于当前课程')
        source = state['sources'][sid]
        if source.get('kind') != 'exam':
            if not possible_exam(source, service.store, cid):
                raise DataError('该资料缺少可核对的试卷线索，请重新查看原件')
            exam_id = service.exam_sources(cid, [sid])[sid]
            ids = list(dict.fromkeys(exam_id if item == sid else item for item in ids))
            sid = exam_id
            settings = {**settings, 'exam_source_id': sid}
            state = service.store.read(cid)
    if state['sources'].get(sid, {}).get('kind') != 'exam':
        raise DataError('请选择已标为往年试卷的归档资料')
    if not state.get('exam_reviews', {}).get(sid) and state['sources'][sid]['status'] in ('partial', 'complete'):
        with service.store.transaction(cid) as state:
            service._index_exams(state, [sid])
    revision = state.get('exam_reviews', {}).get(sid, {}).get('revision')
    if not parent_build_id and not exam_blueprint(state, sid):
        raise DataError(f'往年卷《{state["sources"][sid]["filename"]}》已归档，尚未读到可核对的分区和题号，请在资料页检查识别结果')
    for old in jobs.list(cid):
        if not parent_build_id and old['kind'] == 'paper' and old['status'] in ('queued', 'running', 'waiting_agent'):
            if (old['settings'].get('exam_source_id') == sid and set(old['source_ids']) == set(ids)
                    and old['settings'].get('exam_revision') == revision
                    and old['settings'].get('exam_exclusions', '') == exclusions):
                return {**old, 'reused': True}
            if old['settings'].get('exam_source_id') == sid:
                raise DataError('本卷已有出卷任务，请先完成或取消当前任务')
    # Block background pickup until the local plan is available. Writing both
    # plan and progress under the lease makes a retry reuse the same gaps.
    paper_settings = {k: settings[k] for k in ('exam_source_id', 'study_locale') if k in settings}
    if revision:
        paper_settings['exam_revision'] = revision
    paper_settings['exam_exclusions'] = exclusions
    if parent_build_id:
        paper_settings['parent_build_id'] = parent_build_id
    job = jobs.create(cid, ids, kind='paper', request=str(payload.get('request', '')),
                      settings=paper_settings,
                      initial_worker='local-paper-plan')
    jid, token = job['id'], job['lease_token']
    try:
        started = time.perf_counter()
        draft = prepare_paper(service, job)
        draft['local_plan_seconds'] = round(time.perf_counter() - started, 3)
        with jobs.owned_commit(cid, jid, token) as owned:
            if draft['missing'] or draft.get('exam_exclusions'):
                atomic_json(_draft_path(service, owned), draft)
                reused = len(draft['questions'])
                missing = sum(gap['count'] for gap in draft['missing'])
                scoped = bool(draft.get('exam_exclusions'))
                stage = '待按不考范围筛选往年原题' if scoped else f'已复用{reused}题，待补{missing}题或解析'
                owned.update(status='waiting_agent', stage=stage,
                             progress={'completed': 0 if scoped else reused, 'total': reused + missing,
                                       'phase': '筛选原题' if scoped else '出卷', 'unit': '题'},
                             paper_missing=[{'title': gap['title'], 'count': gap['count']} for gap in draft['missing']])
            else:
                save_paper(service, owned, draft)
    except (OSError, ValueError, KeyError) as exc:
        jobs.update(cid, jid, token, status='failed', stage='出卷失败', error=str(exc),
                    error_details={'stage': '本地组卷', 'message': str(exc)})
    return jobs.read(cid, jid)
