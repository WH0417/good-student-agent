"""Agent-only bridge for local UI tasks and complete, precomputed study packs."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, redirect_stdout
import json
from pathlib import Path
import sys
import threading
import time

from .service import StudentService
from .storage import DataError, atomic_json, file_lock, now


def parser():
    p = argparse.ArgumentParser(description='好学生工作台内部入口')
    p.add_argument('--data-dir', required=True, type=Path)
    commands = p.add_subparsers(dest='command', required=True)
    open_ui = commands.add_parser('open')
    open_ui.add_argument('--course')
    open_ui.add_argument('--materials')
    open_ui.add_argument('--recording', action='append')
    open_ui.add_argument('--no-browser', action='store_true')
    open_ui.add_argument('--study-locale', choices=('en', 'zh-CN'))
    commands.add_parser('refresh-shortcut', help='更新当前本地工程的 Windows 桌面快捷方式')
    serving = commands.add_parser('serve')
    serving.add_argument('--port', type=int, default=0)
    for name in ('jobs', 'wait'):
        cmd = commands.add_parser(name)
        cmd.add_argument('--course')
        if name == 'wait':
            cmd.add_argument('--timeout', type=float, default=40)
    create = commands.add_parser('job-create')
    create.add_argument('--course', required=True)
    create.add_argument('--file', action='append', default=[])
    create.add_argument('--source', action='append')
    create.add_argument('--request', default='')
    create.add_argument('--exam-exclusions', help='本课程不考的范围；留空清除，未指定则沿用已有偏好')
    create.add_argument('--kind', default='build', choices=('build', 'code_lesson', 'paper', 'media', 'slides', 'slide_explain', 'slide_batch', 'question', 'review', 'challenge'))
    create.add_argument('--code-mode', choices=('reference', 'on_demand', 'full'))
    create.add_argument('--code-key')
    create.add_argument('--settings', type=Path)
    for name in ('claim', 'resume', 'heartbeat', 'release', 'context', 'chapter-context', 'prepare-source', 'checkpoint',
                 'classroom-save', 'package-create', 'chapter-save', 'overview-save', 'exam-save', 'paper-save', 'slide-save', 'publish', 'respond', 'challenge-resolve'):
        cmd = commands.add_parser(name)
        cmd.add_argument('--course', required=True)
        cmd.add_argument('--job', required=True)
        if name == 'claim':
            cmd.add_argument('--worker', required=True)
        elif name not in ('context', 'chapter-context', 'resume'):
            cmd.add_argument('--lease', required=True)
        if name in ('classroom-save', 'package-create', 'chapter-save', 'overview-save', 'exam-save', 'paper-save', 'slide-save', 'respond', 'challenge-resolve'):
            cmd.add_argument('--file', required=True, type=Path)
        if name in ('chapter-save', 'chapter-context'):
            cmd.add_argument('--chapter', required=True)
        if name in ('context', 'prepare-source'):
            cmd.add_argument('--source')
        if name == 'context':
            cmd.add_argument('--start', type=int, default=0)
            cmd.add_argument('--limit', type=int, default=40)
            cmd.add_argument('--compact', action='store_true')
            cmd.add_argument('--query')
            cmd.add_argument('--budget', type=int, default=12000)
            cmd.add_argument('--question-id')
            cmd.add_argument('--slide-start', type=int)
            cmd.add_argument('--slide-limit', type=int, default=8)
            cmd.add_argument('--slide-offset', type=int, default=0, help='单页正文的续读位置')
        if name == 'prepare-source':
            cmd.add_argument('--retry', action='store_true', help='重新识别已有部分正文的录音或扫描件')
        if name == 'checkpoint':
            cmd.add_argument('--stage', required=True)
            cmd.add_argument('--progress', type=Path)
            cmd.add_argument('--chapter', help='正在整理的已计划章节编号')
        if name == 'release':
            cmd.add_argument('--error')
        if name in ('publish', 'slide-save'):
            cmd.add_argument('--partial', action='store_true')
    return p


@contextmanager
def live_step(jobs, cid, jid, token):
    jobs.heartbeat(cid, jid, token)
    stop = threading.Event()
    def pulse():
        while not stop.wait(30):
            try:
                jobs.heartbeat(cid, jid, token)
            except (ValueError, OSError):
                break
    thread = threading.Thread(target=pulse, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1)


def _json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def compact_context(service, packages, cid, state, job):
    from .chapter_sources import material_chapters
    from .exam import exam_blueprint, exam_source_ids
    from .material_context import source_summary

    ids = set(job['source_ids'])
    sources = [source_summary(state['sources'][sid]) for sid in job['source_ids']]
    questions = [{'id': q['id'], 'source_id': q.get('source_id'), 'label': q.get('label'),
                  'preview': q['question'][:150], 'has_answer': bool(q.get('answer')) and
                  (not q.get('answer_source_id') or q['answer_source_id'] in ids)}
                 for q in state['questions'].values() if q.get('origin') != 'ai_generated'
                 and q.get('source_id') in ids]
    focus = [dict({k: f.get(k) for k in ('id', 'topic_title', 'source_type', 'claim_type', 'topic_id')},
                  evidence=[e for e in f.get('evidence', []) if e.get('source_id') in ids])
             for f in packages._current_focus(state, ids)]
    manifest = packages._manifest(cid, job['package_id']) if job.get('package_id') else {}
    exams = exam_source_ids(state, job['source_ids'])
    return {
        'job': {k: job.get(k) for k in ('id', 'course_id', 'kind', 'request', 'mode', 'generation_mode',
                                       'score_max', 'passing_score', 'status', 'stage', 'package_id')},
        'course_name': state['course']['name'], 'exam_exclusions': job['settings'].get('exam_exclusions', ''),
        'sources': sources, 'focus': focus, 'questions': questions,
        'handwritten_clues': [
            {k: item.get(k) for k in ('source_id', 'locator', 'topic_guess')}
            for item in state['candidates'].values()
            if item.get('origin') == 'handwritten_ocr' and item.get('status') == 'pending'
            and item.get('source_id') in ids
        ],
        'material_chapters': material_chapters(service.store, cid, state, job['source_ids']),
        'exam_source_ids': exams, 'exam_blueprints': {sid: exam_blueprint(state, sid) for sid in exams},
        'chapters': [{k: ch.get(k) for k in ('id', 'title', 'source_ids', 'question_count', 'status', 'question_ids')}
                     for ch in manifest.get('chapters', [])],
        'overview_ready': bool(manifest.get('overview_ready')),
        'comparisons_ready': manifest.get('comparisons_ready'),
    }


def _record_chapter_progress(job, manifest):
    chapters = manifest['chapters']
    completed = sum(chapter['status'] == 'complete' for chapter in chapters)
    job['progress'] = {'completed': completed, 'total': len(chapters), 'phase': '章节整理', 'unit': '章'}
    if completed < len(chapters):
        job['stage'] = '正在整理章节'
    else:
        ready = manifest.get('overview_ready') and manifest.get('comparisons_ready') is not False
        job['stage'] = '准备发布复习包' if ready else '正在整理总览和知识总结'


def dispatch(args):
    from .workbench import launch, serve, create_job
    if args.command == 'refresh-shortcut':
        from .desktop_shortcut import ensure_desktop_shortcut
        from .workbench import runtime_build_id
        result = ensure_desktop_shortcut(args.data_dir, build_id=runtime_build_id(), force=True)
        if not result or result.get('status') == 'failed':
            raise DataError('无法更新 Windows 桌面快捷方式')
        return result
    if args.command == 'open':
        return launch(args.data_dir, defaults={'course_id': args.course,
                      'material_directory': args.materials, 'recording_paths': args.recording},
                      browser=not args.no_browser, study_locale=args.study_locale)
    if args.command == 'serve':
        token = _json(args.data_dir.resolve() / '.workbench/launch.json')['token']
        serve(args.data_dir, token, args.port)
        return {'stopped': True}
    from .jobs import JobManager
    from .packages import PackageManager
    service = StudentService(args.data_dir)
    jobs, packages = JobManager(service), PackageManager(service)
    if args.command in ('jobs', 'wait'):
        timeout = args.timeout if args.command == 'wait' else 0
        if not 0 <= timeout <= 50:
            raise DataError('每次等待应在0到50秒之间')
        end = time.monotonic() + timeout
        while True:
            courses = [args.course] if args.course else [c['id'] for c in service.store.list_courses() if not c.get('error')]
            result = [j for cid in courses for j in jobs.list(cid)]
            pending = [j for j in result if j['status'] in ('queued', 'waiting_agent')
                       and j['kind'] not in ('media', 'slides', 'slide_batch')]
            if pending or time.monotonic() >= end:
                return {'pending': pending, 'jobs': result}
            time.sleep(min(1, max(0, end - time.monotonic())))
    if args.command == 'job-create':
        if args.exam_exclusions is not None and args.kind != 'build':
            raise DataError('--exam-exclusions 适用于新课程整理任务')
        job = create_job(service, jobs, {'course_id': args.course, 'files': args.file,
                         **({'exam_exclusions': args.exam_exclusions} if args.exam_exclusions is not None else {}),
                         'source_ids': args.source, 'request': args.request, 'kind': args.kind,
                         'settings': {**(_json(args.settings) if args.settings else {}),
                                      **({'code_mode': args.code_mode} if args.code_mode else {}),
                                      **({'code_key': args.code_key} if args.code_key else {})}})
        if job['kind'] == 'slide_batch' and job['status'] == 'queued':
            # The current Agent may claim the individual jobs without a browser.
            # This schedules only local job files. AutoRunner still checks consent.
            from .slide_guidance import plan_slide_batch
            cid = job['course_id']
            with file_lock(service.store.contained(cid, 'jobs/.intake.lock'), timeout=15):
                return plan_slide_batch(service, jobs, job, require_consent=False)
        return job
    cid, jid = args.course, args.job
    if args.command == 'claim':
        job = jobs.read(cid, jid)
        if job['kind'] == 'build':
            from .build_workflow import prepare_headless_build
            prepare_headless_build(service, jobs, job)
        owned = jobs.claim(cid, jid, args.worker)
        if not owned['settings'].get('classroom_enabled'):
            return owned
        from .classroom_flow import prepare
        try:
            with live_step(jobs, cid, jid, owned['lease_token']):
                return prepare(service, jobs, owned)
        except (OSError, ValueError) as error:
            jobs.update(cid, jid, owned['lease_token'], stage='课堂或代码识别失败', error=str(error), status='failed')
            raise
    if args.command == 'resume':
        if jobs.read(cid, jid)['kind'] == 'build':
            return create_job(service, jobs, {'course_id': cid, 'settings': {'resume_job_id': jid}})
        return jobs.resume(cid, jid)
    job = jobs.read(cid, jid)
    if job['settings'].get('exam_reread'):
        from .exam_reread import context, suggest
        if args.command == 'context':
            return context(service, job)
        if args.command == 'respond':
            with jobs.owned_commit(cid, jid, args.lease) as owned:
                return suggest(service, owned, _json(args.file))
        if args.command not in ('heartbeat', 'checkpoint', 'release'):
            raise DataError('重读任务只能查看指定原题并提交校对建议')
    if ((job['kind'] == 'code_lesson' or job['settings'].get('classroom_base_id')) and args.command not in
            ('context', 'heartbeat', 'release', 'checkpoint', 'classroom-save')):
        raise DataError('增量任务仅通过 classroom-save 更新，不重建章节或试卷')
    comparison = job['kind'] == 'question' and 'comparison_action' in job['settings']
    if comparison and args.command not in ('context', 'heartbeat', 'release', 'checkpoint', 'respond'):
        raise DataError('重点对比任务请使用 context 读取资料、respond 提交结果')
    if job['kind'] == 'paper' and args.command not in ('context', 'heartbeat', 'release', 'checkpoint', 'paper-save'):
        raise DataError('独立出卷任务只允许读取选中资料和提交补题，不能改动章节或识别结果')
    if job['kind'] == 'slide_explain' and args.command not in ('context', 'heartbeat', 'release', 'checkpoint', 'slide-save'):
        raise DataError('课件详解任务不可修改章节或识别结果')
    if args.command == 'chapter-context':
        if not job.get('package_id'):
            raise DataError('任务尚无章节内容')
        return packages.read_chapter(cid, job['package_id'], args.chapter)
    if args.command == 'context':
        if job['kind'] == 'slide_explain':
            from .slide_guidance import deck_context
            return deck_context(service, job, args.slide_start, args.slide_limit, args.slide_offset)
        state = service.store.read(cid)
        if job['settings'].get('classroom_enabled'):
            from .classroom_flow import clean_view, review_context
            if not args.query and not args.question_id and not args.source:
                review = review_context(service, job, state)
                if review['incremental']:
                    return {'classroom': review}
                full = compact_context(service, packages, cid, state, job)
                full['classroom'] = review
                return full
            state = clean_view(service, job, state)
        if args.query is not None:
            from .material_context import retrieve_context
            if args.source and args.source not in job['source_ids']:
                raise DataError('资料不在本次任务范围内')
            ids = [args.source] if args.source else job['source_ids']
            return retrieve_context(service.store, cid, state, ids, args.query, args.budget)
        if args.question_id:
            if job['kind'] == 'challenge' and job['settings'].get('paper_id'):
                from .paper_workflow import paper_reference
                if args.question_id != job['settings'].get('question_id'):
                    raise DataError('题目不属于本次答案复核')
                return paper_reference(service, jobs, cid, job['settings']['paper_id'],
                                       args.question_id, job['settings'].get('reference_version'))
            question = state['questions'].get(args.question_id)
            if not question or question.get('source_id') not in job['source_ids'] or question.get('origin') == 'ai_generated':
                raise DataError('原题不在本次任务范围内')
            if question.get('answer_source_id') and question['answer_source_id'] not in job['source_ids']:
                question = {k: v for k, v in question.items()
                            if k not in ('answer', 'answer_source', 'answer_source_id', 'explanation')}
                question['source_ids'] = [sid for sid in question.get('source_ids', []) if sid in job['source_ids']]
            return question
        if job['kind'] == 'paper' and not args.source:
            from .material_context import source_summary
            from .paper_workflow import read_draft

            draft = read_draft(service, job)
            return {'missing': draft['missing'], 'reused': len(draft['questions']),
                    **({'exam_exclusions': draft['exam_exclusions'], 'scope_questions': draft['scope_questions']}
                       if draft.get('exam_exclusions') else {}),
                    'mode': job['mode'], 'course_name': state['course']['name'],
                    'sample_source_id': draft['exam_source_id'],
                    'sources': [source_summary(state['sources'][sid]) for sid in job['source_ids']]}
        if args.compact and not args.source and job['kind'] == 'build':
            return compact_context(service, packages, cid, state, job)
        if args.source:
            if args.source not in job['source_ids']:
                raise DataError('资料不在本次任务范围内')
            return service.source_slice(cid, args.source, args.start, args.limit, state=state)
        if comparison:
            from .comparison_requests import comparison_context
            return comparison_context(packages, cid, job, state)
        if job['settings'].get('code_id'):
            from .classroom_flow import question_item
            return {'request': job['request'], 'code': question_item(packages, cid, job['settings'], job['source_ids'])}
        package = packages.read(cid, job['package_id'], preview=True) if job.get('package_id') else None
        review_attempt = next((a for a in state['attempts'] if a['id'] == job['settings'].get('attempt_id')), None)
        review_question = state['questions'].get(job['settings'].get('question_id'))
        reference_package = (review_attempt or {}).get('reference_package_id') or job['settings'].get('package_id')
        related_chapter = None
        reference_paper = (review_attempt or {}).get('reference_paper_id') or job['settings'].get('paper_id')
        if reference_paper:
            from .paper_workflow import paper_reference
            review_question = paper_reference(service, jobs, cid, reference_paper, job['settings'].get('question_id'),
                                              job['settings'].get('reference_version'))
        elif reference_package:
            reference = packages.read(cid, reference_package)
            if reference:
                review_question = next((q for q in reference['practice'] if q['id'] == job['settings'].get('question_id')), review_question)
                chapter_id = job['settings'].get('chapter_id')
                related_chapter = next((ch for ch in reference['chapters'] if ch['id'] == chapter_id), None)
                if related_chapter is None:
                    related_chapter = next((ch for ch in reference['manifest']['chapters']
                                            if ch['id'] == chapter_id and ch.get('status') == 'source'), None)
        if job['kind'] != 'build':
            return {'job': job, 'review_context': review_attempt, 'review_question': review_question,
                    'related_chapter': related_chapter, 'challenge_reason': job['settings'].get('reason'),
                    'sources': [service._source_metadata(state['sources'][sid]) for sid in
                                ((related_chapter or {}).get('source_ids') or job['source_ids'])]}
        compact = None if package is None else {
            'manifest': package['manifest'],
            'chapters': [{'id': ch['id'], 'title': ch['title'], 'summary': ch['summary']} for ch in package['chapters']]}
        return {'job': job, 'sources': [service._source_metadata(state['sources'][sid]) for sid in job['source_ids']],
                'topics': [{k: v for k, v in topic.items() if k != 'text'} for topic in state['topics'].values()
                           if any(ref.get('source_id') in job['source_ids'] for ref in topic.get('source_refs', []))],
                'focus': list(state['focus'].values()),
                'questions': [{k: v for k, v in q.items() if k not in ('answer', 'explanation')}
                              for q in state['questions'].values() if set(q.get('source_ids', [])).intersection(job['source_ids'])],
                'package': compact,
                'review_context': review_attempt, 'review_question': review_question, 'related_chapter': related_chapter}
    if args.command == 'heartbeat':
        return jobs.heartbeat(cid, jid, args.lease)
    if args.command == 'release':
        return jobs.release(cid, jid, args.lease, args.error)
    if args.command == 'prepare-source':
        with live_step(jobs, cid, jid, args.lease):
            if args.source not in job['source_ids']:
                raise DataError('资料不在本次任务范围内')
            source = service.store.read(cid)['sources'][args.source]
            if source['status'] == 'complete' or (not args.retry and source.get('segments')):
                return {'source': service._source_metadata(source), 'reused': True}
            def report_media_progress(progress):
                jobs.update(cid, jid, args.lease, stage='正在识别：' + source['filename'],
                            progress={**progress, 'source_id': args.source, 'filename': source['filename']})
            return service.process_source(cid, args.source, on_progress=report_media_progress)
    if args.command == 'publish' and job.get('package_id'):
        jobs.update(cid, jid, args.lease, stage='正在校验并发布复习包')
    if args.command == 'classroom-save':
        jobs.update(cid, jid, args.lease, stage='校验课堂补充与代码讲解')
    with jobs.owned_commit(cid, jid, args.lease) as owned:
        owned['error'] = None
        owned['error_details'] = None
        if args.command == 'classroom-save':
            from .classroom_flow import commit_reviews
            return commit_reviews(service, packages, owned, _json(args.file))
        if args.command == 'slide-save':
            from .slide_guidance import commit_slide_guidance
            return commit_slide_guidance(service, owned, _json(args.file), partial=args.partial)
        if args.command == 'paper-save':
            from .paper_workflow import read_draft, save_paper
            result = save_paper(service, owned, read_draft(service, owned), _json(args.file))
            return {'paper_id': result['id'], 'metrics': result['metrics']}
        if args.command == 'challenge-resolve':
            from .challenges import AnswerReviewManager
            if owned['kind'] != 'challenge':
                raise DataError('该任务不是答案复核任务')
            record = AnswerReviewManager(service).resolve(cid, owned, _json(args.file))
            owned.update(status='completed', stage='答案已重新核对并保存')
            return record
        if args.command == 'checkpoint':
            owned['stage'] = args.stage
            if args.chapter:
                manifest = packages._manifest(cid, owned['package_id']) if owned.get('package_id') else {}
                if owned['kind'] != 'build' or not any(chapter['id'] == args.chapter for chapter in manifest.get('chapters', [])):
                    raise DataError('正在整理的章节必须来自该任务的章节计划')
                owned['active_chapter_id'] = args.chapter
            if args.progress:
                progress = _json(args.progress)
                if not isinstance(progress, dict):
                    raise DataError('任务进度须为对象')
                owned['progress'] = progress
            return {'saved': True, 'stage': args.stage}
        if args.command == 'package-create':
            if owned.get('package_id'):
                manifest = packages._manifest(cid, owned['package_id'])
            else:
                plan = _json(args.file)
                scope = {key: plan[key] for key in ('excluded_chapter_ids', 'excluded_question_ids', 'excluded_focus_ids')
                         if isinstance(plan, dict) and key in plan}
                from .classroom_flow import teacher_scope
                build = dict(owned, teacher_exclusions=teacher_scope(service, owned))
                manifest = packages.create(cid, build, plan['chapters'] if isinstance(plan, dict) else plan, **scope)
                owned['package_id'] = manifest['id']
            _record_chapter_progress(owned, manifest)
            return manifest
        if args.command in ('chapter-save', 'overview-save', 'exam-save', 'publish'):
            pid = owned.get('package_id')
            if not pid:
                raise DataError('请先建立复习包章节计划')
            if args.command == 'chapter-save':
                result = packages.write_chapter(cid, pid, args.chapter, _json(args.file))
                if owned.get('active_chapter_id') == args.chapter:
                    owned['active_chapter_id'] = None
                _record_chapter_progress(owned, packages._manifest(cid, pid))
                return {'chapter_id': result['id'], 'title': result['title'], 'saved': True}
            if args.command == 'overview-save':
                item = _json(args.file)
                if item.get('comparisons') is None and packages._manifest(cid, pid).get('comparisons_ready') is False:
                    raise DataError('请在概览 JSON 的 comparisons 中一起提交重点对比总结')
                result = packages.write_overview(cid, pid, item['overview'], item['mindmap'],
                                                 comparisons=item.get('comparisons'), comparison_note=item.get('comparison_note'))
                _record_chapter_progress(owned, packages._manifest(cid, pid))
                return result
            if args.command == 'exam-save':
                result = packages.write_mock_exam(cid, pid, _json(args.file))
                owned['stage'] = '全仿真卷已保存'
                return result
            from .classroom_flow import publish_supplements
            publish_supplements(service, packages, owned)
            manifest = packages.publish(cid, pid, partial=args.partial)
            owned.update(status='completed' if manifest['status'] == 'complete' else 'partial',
                         stage='复习资料已完成' if manifest['status'] == 'complete' else '部分完成，请查看资料说明')
            return manifest
        if args.command == 'respond':
            if job['kind'] == 'build':
                raise DataError('资料生成任务须通过复习包发布')
            text = args.file.read_text(encoding='utf-8-sig').strip()
            if not text:
                raise DataError('答疑内容不能为空')
            response = {'job_id': jid, 'kind': job['kind'], 'request': job['request'],
                        'text': text, 'at': now(), 'chapter_id': job['settings'].get('chapter_id'),
                        'package_id': job['settings'].get('package_id')}
            if job['settings'].get('code_id'):
                response['code_id'] = job['settings']['code_id']
            if comparison:
                from .comparison_requests import save_comparison_response
                response = save_comparison_response(packages, cid, owned, text)
            atomic_json(service.store.contained(cid, f'jobs/{jid}/response.json'), response)
            owned.update(status='completed', stage='答疑已保存')
            return response
    raise DataError('操作不支持')


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        with redirect_stdout(sys.stderr):
            result = dispatch(args)
        compact = args.command == 'context' and (args.compact or args.query is not None)
        print(json.dumps({'ok': True, 'data': result}, ensure_ascii=False, indent=None if compact else 2,
                         separators=(',', ':') if compact else None, allow_nan=False))
        return 0
    except (DataError, ValueError, OSError, KeyError, TypeError, ImportError) as exc:
        details = {'stage': args.command, 'message': str(exc)}
        if getattr(args, 'job', None) and getattr(args, 'lease', None):
            try:
                from .jobs import JobManager
                service = StudentService(args.data_dir)
                if getattr(args, 'source', None):
                    source = service.store.read(args.course)['sources'].get(args.source, {})
                    details.update(source_id=args.source, filename=source.get('filename'))
                elif getattr(args, 'file', None):
                    details['filename'] = args.file.name
                JobManager(service).update(args.course, args.job, args.lease, error=str(exc), error_details=details)
            except (DataError, OSError, ValueError, KeyError):
                pass
        print(json.dumps({'ok': False, 'error': str(exc), 'error_details': details}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    raise SystemExit(main())
