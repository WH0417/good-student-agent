"""Queue and publish an independent practice paper without touching chapters."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import time

from .storage import DataError, atomic_json


def read_paper(service, jobs, cid, paper_id=None, *, snapshot=None):
    from .exam import is_original_paper

    candidates = ([jobs.read(cid, paper_id)] if paper_id else
                  snapshot if snapshot is not None else jobs.list(cid))
    for job in candidates:
        if job['kind'] == 'paper' and job['status'] == 'completed':
            path = service.store.contained(cid, f"jobs/{job['id']}/paper.json")
            result = json.loads(path.read_text(encoding='utf-8'))
            if result.get('id') != job['id']:
                raise DataError('仿真卷记录与任务不一致')
            if is_original_paper(result):
                return result
    if paper_id:
        raise DataError('仿真卷尚未完成或不属于当前课程')
    return None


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
                             model_required=bool(draft['missing']))
    result['saved_at'] = timestamp.isoformat(timespec='milliseconds')
    target = service.store.contained(job['course_id'], f"jobs/{job['id']}/paper.json")
    atomic_json(target, result)
    total = len(result['questions'])
    job.update(status='completed', stage='仿真卷已生成', paper_metrics=result['metrics'], paper_missing=[], error=None,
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
    exams = exam_source_ids(service.store.read(cid), ids)
    if not exams:
        return None
    preferred = build_job['settings'].get('exam_source_ids', [])
    sid = next((sid for sid in preferred if sid in exams), exams[0])
    settings = {'exam_source_id': sid}
    if locale := build_job['settings'].get('study_locale'):
        settings['study_locale'] = locale
    return queue_paper(service, jobs, cid, {'source_ids': ids}, settings,
                       parent_build_id=build_job['id'])


def queue_paper(service, jobs, cid, payload, settings, *, parent_build_id=None):
    from .exam import exam_blueprint
    from .paper_jobs import prepare_paper

    if payload.get('files'):
        raise DataError('独立出卷使用已经识别的归档资料')
    state = service.store.read(cid)
    sid = settings.get('exam_source_id')
    ids = payload.get('source_ids')
    if ids is None:
        ids = list(state['sources'])
    if (not isinstance(sid, str) or not isinstance(ids, list)
            or any(not isinstance(item, str) for item in ids) or sid not in ids):
        raise DataError('请选择本轮已归档的往年试卷')
    if not exam_blueprint(state, sid):
        raise DataError('试卷尚无可核对的结构，请选择已识别的往年卷')
    for old in jobs.list(cid):
        if not parent_build_id and old['kind'] == 'paper' and old['status'] in ('queued', 'running', 'waiting_agent'):
            if old['settings'].get('exam_source_id') == sid and set(old['source_ids']) == set(ids):
                return {**old, 'reused': True}
            raise DataError('本课程已有独立出卷任务，请先完成当前任务')
    # Block background pickup until the local plan is available. Writing both
    # plan and progress under the lease makes a retry reuse the same gaps.
    paper_settings = {k: settings[k] for k in ('exam_source_id', 'study_locale') if k in settings}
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
            if draft['missing']:
                atomic_json(_draft_path(service, owned), draft)
                reused = len(draft['questions'])
                missing = sum(gap['count'] for gap in draft['missing'])
                owned.update(status='waiting_agent', stage=f'已复用{reused}题，待补{missing}题或解析',
                             progress={'completed': reused, 'total': reused + missing, 'phase': '出卷', 'unit': '题'},
                             paper_missing=[{'title': gap['title'], 'count': gap['count']} for gap in draft['missing']])
            else:
                save_paper(service, owned, draft)
    except (OSError, ValueError, KeyError) as exc:
        jobs.update(cid, jid, token, status='failed', stage='出卷失败', error=str(exc),
                    error_details={'stage': '本地组卷', 'message': str(exc)})
    return jobs.read(cid, jid)
