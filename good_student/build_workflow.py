"""Schedule the modules for one frozen course build, including headless use."""

import json
from threading import Event

from .media_jobs import needs_recognition, run_media_job, supports_media
from .storage import DataError, atomic_json, file_lock


def retryable_modules(jobs, build, *, snapshot=None):
    children = [job for job in (snapshot if snapshot is not None else jobs.list(build['course_id']))
                if job['settings'].get('parent_build_id') == build['id']]
    return [job for job in children if job['status'] == 'failed' or (
        job['status'] == 'partial' and any(step['status'] == 'failed' for step in job.get('steps', [])))]


def retry_modules(service, jobs, build, retry):
    """Resume failed children only on an explicit retry, preserving cancellations."""
    cid, jid = build['course_id'], build['id']
    path = service.store.contained(cid, f'jobs/{jid}/modules.json')
    if path.exists():
        plan = json.loads(path.read_text(encoding='utf-8'))
        atomic_json(path, {**plan, 'scheduled': False})
    for child in retry:
        jobs.resume(cid, child['id'])


def stop_pending_modules(store, cid, snapshot):
    """Called under both intake and job locks. Do not restart modules on a late callback."""
    from .jobs import ACTIVE_STATUSES
    for job in snapshot:
        if job['kind'] != 'build' or job['status'] not in ACTIVE_STATUSES | {'cancelled'}:
            continue
        path = store.contained(cid, f"jobs/{job['id']}/modules.json")
        # A cancelled build without a plan cannot start modules. Corrupt
        # plans cannot be scheduled either and must not block other stops.
        try:
            plan = json.loads(path.read_text(encoding='utf-8'))
        except (FileNotFoundError, ValueError):
            continue
        if (not isinstance(plan, dict) or not plan or plan.get('stop_scheduling')
                or (plan.get('scheduled') and plan.get('slides_reconciled'))):
            continue
        atomic_json(path, {**plan, 'stop_scheduling': True})


def plan_build(service, jobs, build):
    """Called under the intake lock. Return the local job blocking generation, if any."""
    cid, jid = build['course_id'], build['id']
    path = service.store.contained(cid, f'jobs/{jid}/modules.json')
    plan = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    if plan.get('stop_scheduling'):
        return None
    from .slide_guidance import queue_build_slides

    if plan.get('scheduled'):
        # Older active builds may have a saved plan from before full deck
        # scheduling. Only reconcile the slide jobs; preserve other modules.
        if not plan.get('slides_reconciled') and not build['settings'].get('classroom_base_id'):
            queue_build_slides(service, jobs, build)
            atomic_json(path, {**plan, 'slides_reconciled': True})
        return None
    # Cancelling chapter writing does not cancel independent requested modules.
    if not plan and build['status'] not in ('queued', 'waiting_agent', 'running'):
        return None
    if 'media_job_id' not in plan:
        state = service.store.read(cid)
        selected = build['settings'].get('classroom_new_ids', build['source_ids'])
        ids = [sid for sid in selected if supports_media(state['sources'][sid])
               and (supports_media(state['sources'][sid], handwritten=True)
                    or needs_recognition(state['sources'][sid]))]
        media = None
        if ids:
            # A crash after creating the child but before writing the plan must reuse it.
            media = next((job for job in jobs.list(cid) if job['kind'] == 'media'
                          and job['settings'].get('parent_build_id') == jid), None)
            if not media:
                media = jobs.create(cid, ids, kind='media', settings={'parent_build_id': jid})
        plan['media_job_id'] = media['id'] if media else None
        atomic_json(path, plan)
    if plan['media_job_id']:
        media = jobs.read(cid, plan['media_job_id'])
        if media['status'] in ('queued', 'running', 'waiting_agent'):
            return media

    from .paper_workflow import queue_build_paper
    if not build['settings'].get('classroom_base_id'):
        queue_build_slides(service, jobs, build)
        queue_build_paper(service, jobs, build)
    atomic_json(path, {**plan, 'scheduled': True, 'slides_reconciled': True})
    return None


def reconcile_build(service, jobs, build):
    cid = build['course_id']
    with file_lock(service.store.contained(cid, 'jobs/.intake.lock'), timeout=15):
        return plan_build(service, jobs, jobs.read(cid, build['id']))


def prepare_headless_build(service, jobs, build):
    """A direct Agent invocation can finish local work without an open browser/server."""
    media = reconcile_build(service, jobs, build)
    if media and media['status'] != 'running':
        run_media_job(service, jobs, media, Event())
        media = reconcile_build(service, jobs, build)
    if media:
        raise DataError('所选资料正在本地识别，完成后可领取章节整理任务')
    for job in jobs.list(build['course_id']):
        if (job['kind'] == 'slides' and job['settings'].get('parent_build_id') == build['id']
                and job['status'] in ('queued', 'waiting_agent')):
            run_media_job(service, jobs, job, Event())
