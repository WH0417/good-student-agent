"""Run locally selected OCR and transcription as a cancellable module."""

from pathlib import Path
from threading import Event, Thread
import time

from .ingest import AUDIO, IMAGES
from .storage import DataError
from .watermarks import needs_cleanup


def supports_media(source, handwritten=False):
    suffix = Path(source.get('stored_path') or source.get('filename', '')).suffix.lower()
    return suffix in IMAGES if handwritten else suffix in IMAGES | AUDIO | {'.pdf'}


def needs_recognition(source):
    """Low-confidence text stays reviewable. Retry only genuinely missing work."""
    if needs_cleanup(source):
        return True
    if source.get('status') == 'complete':
        return False
    if source.get('status') == 'partial' and (source.get('segments') or source.get('segment_count')):
        return bool(source.get('failed_ranges') or any(
            page.get('status') in ('pending', 'failed') or page.get('method') == 'partial_native_text'
            or (page.get('status') == 'partial' and page.get('line_count') == 0)
            for page in source.get('page_results', [])))
    return True


def queue_media(service, jobs, cid, ids, settings):
    state = service.store.read(cid)
    handwriting = settings.get('handwritten_focus') is True
    if not ids or any(sid not in state['sources'] or not supports_media(state['sources'][sid], handwriting) for sid in ids):
        raise DataError('请选择已归档的图片、扫描文件或录音' if not handwriting else '请选择要识别的手写图片')
    for old in jobs.list(cid):
        if (old['kind'] == 'media' and old['status'] in ('queued', 'running', 'waiting_agent')
                and set(old['source_ids']).intersection(ids)):
            if (set(old['source_ids']) == set(ids) and bool(old['settings'].get('handwritten_focus')) == handwriting
                    and bool(old['settings'].get('whole_image_focus')) == (settings.get('whole_image_focus') is True)):
                return {**old, 'reused': True}
            raise DataError('选中的资料已有识别任务，请取消或等待现有任务完成')
    return jobs.create(cid, ids, kind='media', settings={'handwritten_focus': handwriting,
                                                        'whole_image_focus': settings.get('whole_image_focus') is True})


def media_steps(job):
    return job.get('steps') or [
        {'id': source['id'], 'title': source['filename'],
         'status': 'cancelled' if job['status'] == 'cancelled' else 'queued'}
        for source in job.get('input_sources', [])
    ]


def run_media_job(service, jobs, job, stop_event):
    cid, jid = job['course_id'], job['id']
    try:
        claimed = jobs.claim(cid, jid, 'local-media-runner')
    except DataError:
        return
    token = claimed['lease_token']
    steps = media_steps(claimed)
    errors = []
    slides = job['kind'] == 'slides'
    module_name = 'PPT 逐页分析' if slides else '资料识别'
    pulse_stop = Event()

    def heartbeat():
        while not pulse_stop.wait(20):
            try:
                jobs.heartbeat(cid, jid, token)
            except DataError:
                return

    pulse = Thread(target=heartbeat, daemon=True)
    pulse.start()

    def save(stage):
        if stop_event.is_set():
            raise DataError('本地识别服务已停止')
        with jobs.owned_commit(cid, jid, token) as owned:
            owned['stage'] = stage
            owned['steps'] = steps
            owned['progress'] = {'completed': sum(s['status'] in ('completed', 'partial', 'failed') for s in steps),
                                 'total': len(steps), 'phase': module_name, 'unit': '份'}

    try:
        state = service.store.read(cid)
        frozen = {v['id']: v['sha256'] for v in job['input_sources']}
        for step in steps:
            if step['status'] == 'completed':
                continue
            sid = step['id']
            source = state['sources'].get(sid)
            step.update(status='running')
            save(('正在分析：' if slides else '正在识别：') + step['title'])
            last_report = 0.0

            def on_progress(progress):
                nonlocal last_report
                step['progress'] = progress
                if time.monotonic() - last_report < .25:
                    if stop_event.is_set() or jobs._load(cid, jid)['status'] == 'cancelled':
                        raise DataError('任务已取消')
                    return
                last_report = time.monotonic()
                save(('正在分析：' if slides else '正在识别：') + step['title'])

            try:
                if not source or source.get('sha256') != frozen[sid]:
                    raise DataError('资料版本已变化，请重新选择')
                if slides:
                    from .slide_analysis import analyze_deck
                    deck = analyze_deck(service, cid, sid, on_progress=on_progress)
                    step.update(status='completed', message=f"已分析 {len(deck['pages'])} 页",
                                progress={'completed': len(deck['pages']), 'total': len(deck['pages']), 'unit': '页'})
                    save('已保存：' + step['title'])
                    continue
                integrated = bool(job['settings'].get('parent_build_id'))
                if job['settings'].get('handwritten_focus') or (integrated and supports_media(source, handwritten=True)):
                    from .handwriting import process_handwritten_focus
                    if (integrated and source.get('status') == 'partial' and source.get('segments')
                            and needs_recognition(source)):
                        service.process_source(cid, sid, on_progress=on_progress, retry_missing_only=True)
                    result = process_handwritten_focus(service, cid, sid, on_progress=on_progress,
                                                       whole_image_focus=job['settings'].get('whole_image_focus', False)
                                                       or (integrated and source.get('kind') == 'course_focus'))
                elif not needs_recognition(source) or (not integrated and source.get('status') == 'partial'
                                                        and source.get('segments') and not needs_cleanup(source)):
                    result = {'source': source, 'reused': True}
                else:
                    options = {'retry_missing_only': True} if integrated or needs_cleanup(source) else {}
                    result = service.process_source(cid, sid, on_progress=on_progress, **options)
                status = result['source']['status']
                step['status'] = {'complete': 'completed', 'partial': 'partial'}.get(status, 'failed')
                warnings = result['source'].get('warnings') or []
                removed = result['source'].get('processing', {}).get('watermark_lines')
                if warnings and step['status'] != 'completed':
                    step['message'] = str(warnings[0])
                if step['status'] == 'failed':
                    errors.append({'stage': module_name, 'source_id': sid, 'filename': step['title'],
                                   'message': step.get('message') or '尚未读取到可用内容'})
                if result.get('candidates'):
                    step['message'] = f"识别到 {len(result['candidates'])} 条待确认重点"
                elif removed and step['status'] == 'completed':
                    step['message'] = f"已过滤 {removed} 行水印"
            except (OSError, ValueError, RuntimeError) as exc:
                step.update(status='failed', message=str(exc))
                errors.append({'stage': module_name, 'source_id': sid, 'filename': step['title'], 'message': str(exc)})
            save('已保存：' + step['title'])
        statuses = {step['status'] for step in steps}
        if statuses == {'completed'}:
            status, stage = 'completed', 'PPT 逐页分析已保存' if slides else '资料已识别'
        elif statuses == {'failed'}:
            status, stage = 'failed', module_name + '失败'
        else:
            status, stage = 'partial', module_name + '完成，含待核对内容'
        jobs.update(cid, jid, token, status=status, stage=stage, error_details=errors[0] if errors else None)
    except (DataError, OSError, RuntimeError) as exc:
        try:
            jobs.update(cid, jid, token, status='failed', stage=module_name + '停止', error=str(exc))
        except DataError:
            pass  # A cancellation has already revoked this lease.
    finally:
        pulse_stop.set()
        pulse.join(timeout=1)
