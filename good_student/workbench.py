"""Loopback-only workbench. Model work is explicitly claimed by the host Agent."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import uuid
from urllib.request import urlopen
from urllib.parse import urlencode
import webbrowser

from .packages import PackageManager
from .service import StudentService
from .storage import DataError, atomic_json, exam_exclusions_text, file_lock, now

SUPPORTED = {'.ppt', '.pptx', '.pdf', '.docx', '.txt', '.md', '.markdown',
             '.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff',
             '.mp3', '.m4a', '.wav', '.aac', '.flac', '.ogg', '.mp4'}
AUDIO = {'.mp3', '.m4a', '.wav', '.aac', '.flac', '.ogg', '.mp4'}


def material_kind(path):
    from .exam import exam_filename_kind

    path = Path(path)
    if path.suffix.lower() in AUDIO:
        return 'audio'
    name = path.stem.lower()
    for words, kind in ((('逐字稿', 'transcript'), 'transcript'), (('纪要',), 'summary')):
        if any(word in name for word in words):
            return kind
    return exam_filename_kind(name) or 'material'


def scan_directory(directory):
    base = Path(directory).expanduser()
    if not base.is_absolute() or not base.is_dir():
        raise DataError('请选择存在的资料文件夹')
    base = base.resolve()
    result = []
    for current, directories, files in os.walk(base, followlinks=False):
        directories[:] = sorted(d for d in directories if not d.startswith('.') and d not in ('node_modules', '__pycache__'))
        for name in sorted(files):
            path = Path(current) / name
            if path.suffix.lower() not in SUPPORTED or path.is_symlink():
                continue
            resolved = path.resolve()
            if not resolved.is_relative_to(base):
                continue
            result.append({'path': str(resolved), 'name': str(resolved.relative_to(base)),
                           'size': resolved.stat().st_size, 'kind': material_kind(resolved)})
            if len(result) > 5000:
                raise DataError('文件较多，请选择具体课程文件夹')
    return result


def create_job(service, jobs, payload):
    cid = str(payload.get('course_id', ''))
    service.store.course_header(cid)
    with file_lock(service.store.contained(cid, 'jobs/.intake.lock'), timeout=15):
        return _create_job(service, jobs, payload)


def _study_locale(value):
    if value is not None and value not in ('en', 'zh-CN'):
        raise DataError('请选择 English 或简体中文')
    return value


def _review_only_build(packages, job):
    if job['kind'] != 'build' or job['status'] != 'partial' or not job.get('package_id'):
        return False
    cid = job['course_id']
    return packages.review_only(cid, packages._manifest(cid, job['package_id']))


def _create_job(service, jobs, payload):
    cid = str(payload.get('course_id', ''))
    course = service.store.course_header(cid)
    kind = str(payload.get('kind', 'build'))
    if kind not in ('build', 'paper', 'media', 'slides', 'slide_explain', 'slide_batch', 'question', 'review', 'challenge'):
        raise DataError('任务类型无效')
    settings = payload.get('settings') or {}
    if not isinstance(settings, dict):
        raise DataError('任务设置无效')
    locale = _study_locale(payload.get('study_locale', settings.get('study_locale')))
    if locale:
        settings = {**settings, 'study_locale': locale}
    if 'comparison_action' in settings:
        if kind != 'question':
            raise DataError('对比总结请求的任务类型须为 question')
        from .comparison_requests import queue_comparison
        return queue_comparison(service, jobs, cid, payload, settings)
    if kind == 'paper':
        from .paper_workflow import queue_paper
        return queue_paper(service, jobs, cid, payload, settings)
    if kind == 'slide_batch':
        from .slide_guidance import queue_slide_batch
        if payload.get('files'):
            raise DataError('请先将课件归档到本课程')
        return queue_slide_batch(service, jobs, cid, payload.get('source_ids'), locale)
    if kind in ('slides', 'slide_explain'):
        from .slide_guidance import queue_slide_analysis, queue_slide_explanation
        if payload.get('files'):
            raise DataError('请先将课件归档到本课程')
        if kind == 'slide_explain':
            return queue_slide_explanation(service, jobs, cid, payload.get('source_ids'), locale)
        return queue_slide_analysis(service, jobs, cid) or {
            'course_id': cid, 'kind': 'slides', 'status': 'completed', 'source_ids': [],
            'stage': '没有需要分析的课件', 'reused': True,
        }
    file_kinds = settings.get('file_kinds', {})
    if not isinstance(file_kinds, dict):
        raise DataError('资料类型设置无效')
    valid_kinds = {'auto', 'material', 'course_focus', 'exam', 'exercise', 'solution', 'transcript', 'summary', 'audio'}
    if any(kind not in valid_kinds for kind in file_kinds.values()):
        raise DataError('资料类型无效')
    if kind == 'build' and settings.get('resume_job_id'):
        from .build_workflow import plan_build, retry_modules, retryable_modules
        job = jobs.read(cid, settings['resume_job_id'])
        if job['kind'] != 'build' or job['status'] not in ('partial', 'failed'):
            raise DataError('只能继续部分完成或失败的课程整理任务')
        children = retryable_modules(jobs, job)
        if _review_only_build(PackageManager(service), job) and not children:
            return {**job, 'reused': True, 'review_only': True}
        resumed = jobs.resume(cid, job['id'])
        if children:
            retry_modules(service, jobs, resumed, children)
        plan_build(service, jobs, resumed)
        return resumed
    # Do not import new files into an already frozen active build.
    if kind == 'build':
        explicit_scope = 'exam_exclusions' in payload or 'exam_exclusions' in settings
        exclusions = exam_exclusions_text(payload.get('exam_exclusions',
            settings.get('exam_exclusions', course.get('exam_exclusions', ''))))
        settings = {**settings, 'exam_exclusions': exclusions}
        existing = next((j for j in jobs.list(cid) if j['kind'] == 'build' and
                         j['status'] in ('queued', 'running', 'waiting_agent')), None)
        if existing:
            if existing['settings'].get('exam_exclusions', '') != exclusions:
                raise DataError('已有整理任务使用其他不考范围，请等待完成或取消后再提交')
            if explicit_scope:
                service.set_exam_exclusions(cid, exclusions)
            from .build_workflow import plan_build
            plan_build(service, jobs, existing)
            return {**existing, 'reused': True}
    paths = payload.get('files', [])
    if not isinstance(paths, list) or len(paths) > 5000:
        raise DataError('资料文件列表无效')
    validated = []
    for raw in paths:
        path = Path(raw).expanduser()
        if not path.is_absolute() or not path.is_file() or path.suffix.lower() not in SUPPORTED:
            raise DataError(f'资料不存在或格式暂不支持：{path}')
        resolved = path.resolve()
        requested_kind = file_kinds.get(raw, file_kinds.get(str(resolved), 'auto'))
        if kind == 'media':
            from .media_jobs import supports_media
            if not supports_media({'filename': resolved.name}, settings.get('handwritten_focus') is True):
                raise DataError('识别模块仅接收相应格式的媒体资料')
        validated.append((resolved, material_kind(resolved) if requested_kind == 'auto' else requested_kind))
    ids = payload.get('source_ids')
    if ids is not None and (not isinstance(ids, list) or any(not isinstance(s, str) for s in ids)):
        raise DataError('资料选择无效')
    selected = list(ids or [])
    if validated:
        selected.extend(record['source']['id'] for record in service.import_materials(cid, validated))
    if not paths and ids is None:
        selected = list(service.store.read(cid)['sources'])
    exam_ids = settings.get('exam_source_ids', [])
    if (not isinstance(exam_ids, list) or any(not isinstance(sid, str) for sid in exam_ids)
            or exam_ids and (kind not in ('build', 'media') or not set(exam_ids).issubset(selected))):
        raise DataError('只能将本次选中的已归档资料标为往年卷')
    if exam_ids:
        replaced = service.exam_sources(cid, exam_ids)
        selected = [replaced.get(sid, sid) for sid in selected]
        settings = {**settings, 'exam_source_ids': list(dict.fromkeys(replaced[sid] for sid in exam_ids))}
    if kind == 'build' and not selected:
        raise DataError('请先选择课程资料')
    if kind == 'media':
        from .media_jobs import queue_media
        return queue_media(service, jobs, cid, list(dict.fromkeys(selected)), settings)
    if kind == 'build' and service.store.course_header(cid).get('mode') is None:
        service.set_mode(cid, 'high')
    if kind == 'build' and explicit_scope:
        service.set_exam_exclusions(cid, exclusions)
    job = jobs.create(cid, list(dict.fromkeys(selected)), request=str(payload.get('request', '')),
                      kind=kind, settings=settings)
    if kind == 'build':
        from .build_workflow import plan_build
        plan_build(service, jobs, job)
    return job


def runtime_build_id(web=None):
    from . import __version__
    if web is None:
        web = Path(__file__).resolve().parents[1] / 'web'
    digest = sha256()
    roots = [(Path(__file__).resolve().parent, 'good_student', '*.py'), (web, 'web', '*')]
    for root, name, pattern in roots:
        for path in sorted(root.rglob(pattern)):
            if path.is_file() and '__pycache__' not in path.parts:
                digest.update(f'{name}/{path.relative_to(root).as_posix()}\0'.encode())
                digest.update(sha256(path.read_bytes()).digest())
    return f'{__version__}+{digest.hexdigest()[:12]}'


def create_app(data_dir, token, *, web_dir=None, defaults=None, test_mode=False):
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse, FileResponse
    from fastapi.staticfiles import StaticFiles
    from .jobs import JobManager
    from .exam import exam_source_ids, possible_exams, question_evidence
    from .paper_workflow import read_paper
    from .runner import AutoRunner
    from .consents import ConsentManager
    from contextlib import asynccontextmanager

    root = Path(data_dir).resolve()
    service = StudentService(root)
    jobs, packages = JobManager(service), PackageManager(service)
    consents = ConsentManager(service)
    web = Path(web_dir or Path(__file__).resolve().parents[1] / 'web').resolve()
    runner = AutoRunner(service) if not test_mode else None
    from .translation_setup import LocalTranslationSetup
    translation_setup = LocalTranslationSetup(root.parent)
    @asynccontextmanager
    async def lifespan(app):
        if runner:
            runner.start()
        try:
            yield
        finally:
            if runner:
                runner.stop()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.service, app.state.jobs, app.state.packages = service, jobs, packages
    app.state.defaults = defaults or {}
    app.state.identity = sha256(str(root).encode()).hexdigest()[:24]
    app.state.build_id = runtime_build_id(web)
    app.state.runner = runner

    def ok(data):
        return {'ok': True, 'data': data}

    def activity_versions(course_id, snapshot):
        directory = service.store.course_dir(course_id)
        content = sha256()
        slides = sha256()

        def stamp(digest, path):
            try:
                stat = path.stat()
            except FileNotFoundError:
                return
            identity = (path.name, path.parent.name, stat.st_ino, stat.st_mtime_ns, stat.st_size)
            digest.update(repr(identity).encode())

        stamp(content, directory / 'state.json')
        stamp(content, consents.path)
        package_root = directory / 'packages'
        for path in (package_root / 'current.json', package_root / 'latest.json',
                     *sorted(package_root.glob('pkg_*/manifest.json')),
                     *sorted(package_root.glob('pkg_*/comparison-updates.json'))):
            stamp(content, path)
        for job in snapshot:
            job_dir = directory / 'jobs' / job['id']
            stamp(content, job_dir / 'response.json')
            if job['kind'] == 'paper' and job['status'] == 'completed':
                stamp(content, job_dir / 'paper.json')
            if job['kind'] == 'challenge' and job['status'] == 'completed':
                content.update(repr((job['id'], job['updated_at'])).encode())
            if job['kind'] in ('slide_batch', 'slide_explain'):
                slides.update(repr((job['id'], job['status'], job.get('error'))).encode())
        for folder in sorted((directory / 'processing').glob('src_*')):
            for name in ('slide_analysis.json', 'slide_guidance.json'):
                stamp(slides, folder / name)
            for path in sorted(folder.glob('slide_guidance_*.json')):
                stamp(slides, path)
        return {'content_version': content.hexdigest(), 'slide_version': slides.hexdigest()}

    @lru_cache(maxsize=64)
    def legacy_review_only(course_id, package_id, version):
        return packages.review_only(course_id, packages._manifest(course_id, package_id))

    def annotated_job(job, *, course_name=None, snapshot=None, version=None):
        response = consents.annotate(job, course_name=course_name)
        if job['kind'] in ('media', 'slides'):
            from .media_jobs import media_steps
            response['steps'] = media_steps(job)
        elif job['kind'] == 'build' and job.get('package_id'):
            manifest = packages._manifest(job['course_id'], job['package_id'])
            if job['status'] == 'partial':
                from .build_workflow import retryable_modules
                review_only = manifest.get('review_only')
                if review_only is None:
                    review_only = (legacy_review_only(job['course_id'], job['package_id'], version) if version
                                   else packages.review_only(job['course_id'], manifest))
                if review_only and not retryable_modules(jobs, job, snapshot=snapshot):
                    response.update(review_only=True, stage='章节已整理 · 资料待核对')
            unfinished_status = {'cancelled': 'cancelled', 'partial': 'not_completed',
                                 'failed': 'not_completed'}.get(job['status'], 'queued')
            active_chapter = job.get('active_chapter_id') if job['status'] == 'running' else None
            response['steps'] = [{'id': c['id'], 'title': c['title'], 'status': 'completed' if c['status'] == 'complete'
                                  else 'running' if c['id'] == active_chapter else unfinished_status}
                                 for c in manifest['chapters']]
        elif job['kind'] == 'paper' and job.get('paper_missing'):
            response['steps'] = [{'id': f'paper-{i}', 'title': gap['title'],
                                  'status': 'cancelled' if job['status'] == 'cancelled' else 'queued',
                                  'message': f"待补{gap['count']}题解析"}
                                 for i, gap in enumerate(job['paper_missing'])]
        return response

    @app.middleware('http')
    async def local_guard(request: Request, call_next):
        hostname = request.url.hostname
        if hostname not in ('127.0.0.1', 'localhost') and not (test_mode and hostname == 'testserver'):
            return JSONResponse({'ok': False, 'error': '仅允许本机访问'}, status_code=403)
        origin = request.headers.get('origin')
        if origin and origin != str(request.base_url).rstrip('/'):
            return JSONResponse({'ok': False, 'error': '请求来源无效'}, status_code=403)
        if request.url.path.startswith('/api/') and request.url.path != '/api/health':
            supplied = request.headers.get('x-session-token', '')
            if not supplied.isascii() or not secrets.compare_digest(supplied, token):
                return JSONResponse({'ok': False, 'error': '请从 Agent 提供的本地入口打开工作台'}, status_code=401)
            try:
                size = int(request.headers.get('content-length', '0'))
            except ValueError:
                size = 2_000_000
            limit = {'/api/upload': 200 * 1024 * 1024, '/api/dictation': 4 * 1024 * 1024}.get(
                request.url.path, 1_000_000)
            if size > limit:
                return JSONResponse({'ok': False, 'error': '请求内容过大'}, status_code=413)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'"
        return response

    @app.exception_handler(DataError)
    @app.exception_handler(ValueError)
    @app.exception_handler(TypeError)
    @app.exception_handler(KeyError)
    @app.exception_handler(OSError)
    async def input_error(request, exc):
        return JSONResponse({'ok': False, 'error': str(exc), 'error_details': getattr(exc, 'details', None)}, status_code=400)

    @app.get('/api/health')
    def health():
        return ok({'service': 'good-student-workbench', 'identity': app.state.identity, 'build_id': app.state.build_id})

    @app.get('/api/runner')
    def runner_status():
        return ok(runner.snapshot() if runner else {'available': False, 'status': 'manual', 'message': '由当前 Agent 接手任务'})

    @app.get('/api/defaults')
    def get_defaults():
        path = root / '.workbench/defaults.json'
        saved = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        return ok({**saved, **app.state.defaults, 'build_id': app.state.build_id})

    @app.get('/api/courses')
    def courses():
        return ok(service.store.list_courses())

    @app.post('/api/courses')
    def add_course(payload: dict):
        state = service.store.create(payload.get('name', ''), payload.get('mode', 'high'),
                                     payload.get('score_max', 100), payload.get('passing_score', 60))
        return ok(state['course'])

    @app.post('/api/mode')
    def set_mode(payload: dict):
        cid = payload['course_id']
        _study_locale(payload.get('study_locale'))
        course = service.set_mode(cid, payload['mode'], payload.get('score_max'), payload.get('passing_score'))
        return ok(course)

    @app.post('/api/exam-scope')
    def set_exam_scope(payload: dict):
        return ok(service.set_exam_exclusions(payload.get('course_id', ''), payload.get('exam_exclusions')))

    @app.get('/api/study-translation/status')
    def study_translation_status():
        return ok(translation_setup.status())

    @app.post('/api/study-translation/prepare')
    def prepare_study_translation(payload: dict):
        course = service.store.course_dir(payload.get('course_id'))
        if not (course / 'state.json').is_file():
            raise DataError('课程不存在')
        return ok(translation_setup.prepare())

    @app.post('/api/study-translation')
    def translate_study_text(payload: dict):
        from .study_translation import TranslationUnavailable
        course = service.store.course_dir(payload.get('course_id'))
        if not (course / 'state.json').is_file():
            raise DataError('课程不存在')
        target = _study_locale(payload.get('locale'))
        texts = payload.get('texts')
        if (target is None or not isinstance(texts, list) or len(texts) > 64
                or any(not isinstance(t, str) or len(t) > 16000 for t in texts)
                or sum(map(len, texts)) > 48000):
            raise DataError('翻译内容或目标语言无效')
        try:
            return ok({'translations': translation_setup.translate(course, texts, target)})
        except TranslationUnavailable:
            from .study_translation import cached_translations
            return JSONResponse({'ok': False, 'code': 'translation_setup_required',
                                 'data': {'translations': cached_translations(course, texts, target)},
                                 'error': '请先准备本地翻译模型。'}, status_code=503)

    @app.get('/api/chapter-insights')
    def get_chapter_insights(course_id: str, package_id: str | None = None, chapter_id: str | None = None):
        from .slide_analysis import chapter_insights
        return ok(chapter_insights(service, course_id, package_id, chapter_id))

    @app.get('/api/slide-image')
    def slide_image(course_id: str, source_id: str, page: int):
        from .slide_preview import render_slide
        return FileResponse(render_slide(service, course_id, source_id, page), media_type='image/jpeg')

    @app.get('/api/slide-original')
    def slide_original(course_id: str, source_id: str):
        from .slide_preview import original_deck
        deck, source = original_deck(service, course_id, source_id, allow_pdf=True)
        return FileResponse(deck, filename=source['filename'], media_type='application/octet-stream')

    @app.get('/api/source-page-image')
    def source_image(course_id: str, source_id: str, page: int, paragraph: int | None = None):
        from fastapi.responses import Response
        from .source_preview import source_page_image
        return Response(source_page_image(service, course_id, source_id, page, paragraph), media_type='image/png')

    @app.get('/api/course')
    def course(course_id: str):
        course_jobs = jobs.list(course_id)
        versions = activity_versions(course_id, course_jobs)
        state = service.store.read(course_id)
        response = {key: deepcopy(state.get(key, {})) for key in
                    ('course', 'progress', 'attempts', 'notes', 'focus', 'question_views', 'next_task', 'workbench')}
        response['sources'] = [service._source_metadata(s) for s in state['sources'].values()]
        response['topics'] = [{k: v for k, v in topic.items() if k != 'text'} for topic in state['topics'].values()]
        from .packages import _flag_visible_answer
        originals = []
        for item in state['questions'].values():
            if item.get('origin') == 'ai_generated':
                continue
            question = deepcopy(item)
            sid = question.get('answer_source_id') or question.get('source_id')
            position = question.get('answer_source') or question.get('source') or {}
            source = state['sources'].get(sid, {})
            locator = {k: v for k, v in position.items() if k in ('page', 'slide', 'paragraph', 'text_block', 'time_start', 'timestamp')}
            if 'page' in locator and source.get('location_type') in ('slide', 'text_block'):
                locator[source['location_type']] = locator.pop('page')
            question['answer_source_refs'] = ([{'source_id': sid, 'filename': source.get('filename', ''), 'locator': locator}]
                                              if question.get('answer') and sid else [])
            question['answer_basis'] = 'source_answer' if question.get('answer') else 'insufficient_material'
            question['answer_origin'] = 'source' if question.get('answer') else 'not_provided'
            if not question.get('answer'):
                question['answer_status'] = 'pending_generation'
            question.update(question_evidence(question, state))
            originals.append(_flag_visible_answer(question))
        response['original_questions'] = originals
        response.update(versions)
        response['jobs'] = [annotated_job(j, course_name=state['course']['name'], snapshot=course_jobs,
                                          version=versions['content_version']) for j in course_jobs]
        from .slide_guidance import slide_coverage
        response['slide_coverage'] = slide_coverage(service, state, course_jobs)
        from .handwriting import list_handwritten_candidates
        response['focus_candidates'] = list_handwritten_candidates(state)
        response['paper'] = read_paper(service, jobs, course_id, snapshot=course_jobs)
        from .review_notes import attach_question_notes, chapter_issues
        source_notes = chapter_issues({'source_ids': list(state['sources'])}, state['sources'])
        for source in response['sources']:
            source['review_details'] = [note for note in source_notes if note['source_id'] == source['id']]
        attach_question_notes(originals, source_notes, state['sources'])
        if response['paper']:
            attach_question_notes(response['paper']['questions'], source_notes, state['sources'])
        response['exam_sources'] = [
            {'id': sid, 'filename': state['sources'][sid]['filename']}
            for sid in exam_source_ids(state, list(state['sources']))
        ]
        response['exam_candidates'] = possible_exams(state, service.store)
        response['consent'] = consents.describe(course_id)
        response['runner'] = runner.snapshot() if runner else {'available': False, 'status': 'manual'}
        response['package'] = packages.read(course_id, state=state)
        response['preview'] = packages.read(course_id, preview=True, state=state)
        for bundle in (response['package'], response['preview']):
            if bundle:
                bundle['focus'] = [item for item in bundle['focus']
                                   if state['focus'].get(item['id'], item).get('status', 'active') == 'active']
        visible = response['package'] or response['preview']
        from .focus_suggestions import focus_cards
        response['focus'] = focus_cards(state, visible, response['focus'].values())
        preview = response['preview']
        if (preview and visible and preview['manifest']['id'] != visible['manifest']['id']):
            response['preview_focus'] = focus_cards(state, preview, state['focus'].values())
        versions = {q['id']: q.get('reference_version') for q in (visible or {}).get('practice', [])}
        for topic_id, progress in response['progress'].items():
            qid = progress.get('question_id')
            if (progress.get('status') == 'practice_passed' and qid in versions
                    and progress.get('reference_version') != versions[qid]):
                progress.update(status='needs_review', basis='reference_changed')
        responses = []
        for job in response['jobs']:
            path = service.store.contained(course_id, f"jobs/{job['id']}/response.json")
            if path.exists():
                responses.append(json.loads(path.read_text(encoding='utf-8')))
        response['responses'] = responses
        # Course state, packages and job projections already contain JSON values.
        # Serialize once here instead of recursively copying the whole study pack again.
        return JSONResponse(ok(response))

    @app.post('/api/scan')
    def scan(payload: dict):
        return ok(scan_directory(payload.get('path', '')))

    @app.post('/api/pick')
    def pick(payload: dict):
        kind = payload.get('kind', 'files')
        if kind not in ('directory', 'files', 'audio'):
            raise DataError('选择类型无效')
        from .filepicker import choose
        return ok({'paths': choose(kind)})

    @app.post('/api/upload')
    async def upload(request: Request, course_id: str, filename: str):
        service.store.course_header(course_id)
        safe_name = filename.replace('\\', '/').rsplit('/', 1)[-1]
        if not safe_name or Path(safe_name).suffix.lower() not in SUPPORTED or len(safe_name) > 220:
            raise DataError('文件名或资料格式暂不支持')
        folder = root / '.workbench' / 'imports' / uuid.uuid4().hex
        folder.mkdir(parents=True)
        target = folder / safe_name
        count = 0
        try:
            with target.open('wb') as output:
                async for block in request.stream():
                    count += len(block)
                    if count > 200 * 1024 * 1024:
                        raise DataError('单文件超过200MB，请分段后添加')
                    output.write(block)
            if not count:
                raise DataError('不能添加空文件')
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return ok({'path': str(target), 'name': safe_name, 'size': count, 'kind': material_kind(safe_name)})

    @app.post('/api/dictation')
    async def dictation(request: Request):
        from starlette.concurrency import run_in_threadpool
        from .dictation import MAX_BYTES, transcribe_dictation

        audio = bytearray()
        async for block in request.stream():
            if len(audio) + len(block) > MAX_BYTES:
                raise DataError('录音超过4MB，请分段听写。')
            audio.extend(block)
        text = await run_in_threadpool(transcribe_dictation, bytes(audio))
        return ok({'text': text})

    @app.post('/api/jobs')
    def queue(payload: dict):
        return ok(annotated_job(create_job(service, jobs, payload)))

    @app.post('/api/jobs/cancel')
    def cancel(payload: dict):
        job = jobs.cancel(payload['course_id'], payload['job_id'])
        if job['kind'] == 'media' and job['settings'].get('parent_build_id'):
            from .build_workflow import reconcile_build
            reconcile_build(service, jobs, jobs.read(job['course_id'], job['settings']['parent_build_id']))
        return ok(annotated_job(job))

    @app.post('/api/isbn')
    def isbn(payload: dict):
        from .book_lookup import lookup_isbn
        cid = payload.get('course_id')
        if cid:
            service.store.read(cid)
        result = lookup_isbn(payload.get('isbn'))
        if cid:
            with service.store.transaction(cid) as state:
                state['course']['isbn'] = result['isbn']
                state.setdefault('workbench', {})['book_lookup'] = result
        return ok(result)

    @app.post('/api/consent')
    def permission(payload: dict):
        if payload.get('allow') is True:
            granted = consents.grant(payload['course_id'], payload['job_id'])
            job = jobs.read(payload['course_id'], payload['job_id'])
            if job['kind'] == 'slide_batch':
                from .slide_guidance import plan_slide_batch
                with file_lock(service.store.contained(job['course_id'], 'jobs/.intake.lock'), timeout=15):
                    plan_slide_batch(service, jobs, job)
            elif job['status'] in ('partial', 'failed') and not _review_only_build(packages, job):
                jobs.resume(payload['course_id'], payload['job_id'])
            return ok(granted)
        if payload.get('allow') is False:
            return ok(consents.revoke(payload['course_id']))
        raise DataError('请明确选择允许或撤销本课程授权')

    @app.get('/api/jobs')
    def get_jobs(course_id: str):
        snapshot = jobs.list(course_id)
        name = service.store.course_header(course_id)['name']
        version = activity_versions(course_id, snapshot)['content_version']
        return ok([annotated_job(j, course_name=name, snapshot=snapshot, version=version) for j in snapshot])

    @app.get('/api/activity')
    def activity(course_id: str, slide_version: str = '', content_version: str = ''):
        snapshot = jobs.list(course_id)
        name = service.store.course_header(course_id)['name']
        versions = activity_versions(course_id, snapshot)
        result = {**versions, 'runner': runner.snapshot() if runner else {'available': False, 'status': 'manual'},
                  'jobs': [annotated_job(j, course_name=name, snapshot=snapshot, version=versions['content_version'])
                           for j in snapshot]}
        # The caller reloads the full snapshot on a material/package/answer change.
        # Only a slide checkpoint needs this separate, smaller update.
        if content_version == versions['content_version'] and slide_version != versions['slide_version']:
            from .slide_guidance import slide_coverage
            result['slide_coverage'] = slide_coverage(service, service.store.read(course_id), snapshot)
        return ok(result)

    @app.get('/api/package')
    def get_package(course_id: str, package_id: str | None = None, preview: bool = False):
        return ok(packages.read(course_id, package_id, preview=preview))

    @app.get('/api/search')
    def search(course_id: str, q: str, package_id: str | None = None):
        return ok(packages.search(course_id, q, package_id))

    @app.post('/api/progress')
    def progress(payload: dict):
        cid, chapter_id, status = payload['course_id'], payload['chapter_id'], payload['status']
        if status not in ('read', 'self_assessed', 'needs_review'):
            raise DataError('学习标记无效')
        bundle = packages.read(cid, payload.get('package_id'), preview=True)
        if not bundle or not any(ch['id'] == chapter_id for ch in bundle['manifest']['chapters']):
            raise DataError('章节不属于当前课程复习包')
        with service.store.transaction(cid) as state:
            wb = state.setdefault('workbench', {})
            wb.setdefault('reading', {})[chapter_id] = {'status': status, 'at': now(), 'basis': 'user_report'}
            wb['last_chapter'] = chapter_id
        return ok(wb)

    @app.post('/api/focus')
    def add_focus(payload: dict):
        return ok(service.add_focus(payload['course_id'], payload['title'], payload.get('note') or payload['title']))

    @app.post('/api/focus-delete')
    def delete_focus(payload: dict):
        cid = payload['course_id']
        visible = packages.read(cid, payload.get('package_id')) or packages.read(cid, preview=True)
        return ok(service.retract_focus(cid, payload.get('focus_id'), '用户从重点清单删除',
                                       bundle=visible, allow_inferred=True))

    @app.post('/api/focus-confirm')
    def confirm_handwritten(payload: dict):
        from .handwriting import confirm_handwritten_focus
        return ok(confirm_handwritten_focus(service, payload['course_id'], payload['candidate_id'], payload.get('title')))

    @app.post('/api/reveal')
    def reveal(payload: dict):
        reference = practice_reference(payload)
        return ok(service.show_question(payload['course_id'], payload['question_id'], True, reference=reference))

    @app.post('/api/challenge')
    def challenge(payload: dict):
        from .challenges import AnswerReviewManager
        paper, package = payload.get('paper_id'), payload.get('package_id')
        if (bool(paper) == bool(package) or paper and not AnswerReviewManager._paper_id(paper)
                or package and AnswerReviewManager._paper_id(package)):
            raise DataError('请选择题目所属的复习包或仿真卷')
        return ok(consents.annotate(AnswerReviewManager(service).request(payload['course_id'], paper or package,
                  payload['question_id'], payload.get('reason') or '用户请求重新核对答案与解题过程。',
                  reference_version=payload.get('reference_version'),
                  study_locale=_study_locale(payload.get('study_locale')))))

    def package_reference(cid, qid, pid=None, expected_version=None):
        bundle = packages.read(cid, pid, preview=bool(pid))
        if not bundle and pid is None:
            bundle = packages.read(cid, preview=True)
        if not bundle:
            return None
        question = next((q for q in bundle['practice'] if q['id'] == qid), None)
        if question is None:
            if pid:
                raise DataError('题目不属于指定复习包')
            return None
        if expected_version and question.get('reference_version') != expected_version:
            raise DataError('这道题的答案刚更新，请刷新后再提交。')
        return {**question, 'reference_package_id': bundle['manifest']['id']}

    def practice_reference(payload):
        cid, qid = payload['course_id'], payload['question_id']
        paper_id, version = payload.get('paper_id'), payload.get('reference_version')
        if not paper_id:
            return package_reference(cid, qid, payload.get('package_id'), version)
        from .paper_workflow import paper_reference
        return paper_reference(service, jobs, cid, paper_id, qid, version)

    @app.post('/api/answer')
    def answer(payload: dict):
        cid, qid = payload['course_id'], payload['question_id']
        locale = _study_locale(payload.get('study_locale'))
        reference = practice_reference(payload)
        attempt = service.answer(cid, qid, payload.get('response', ''), payload.get('used_hint', False), reference=reference)
        if attempt['result'] == 'unsure' and not attempt.get('reference_paper_id'):
            attempt['review_job'] = jobs.create(cid, request='请评阅这次开放题作答，反馈正确部分、缺漏及改进方向。',
                                                kind='review', settings={'question_id': qid, 'attempt_id': attempt['id'],
                                                                        'package_id': attempt.get('reference_package_id'),
                                                                        **({'study_locale': locale} if locale else {})})
            attempt['review_job'] = consents.annotate(attempt['review_job'])
        return ok(attempt)

    @app.get('/api/paper-export')
    def export_paper(course_id: str, paper_id: str, study_locale: str = 'zh-CN'):
        from fastapi.responses import HTMLResponse
        from .paper_export import printable_paper
        if not paper_id:
            raise DataError('请选择要导出的仿真卷')
        paper = read_paper(service, jobs, course_id, paper_id)
        return HTMLResponse(printable_paper(paper, _study_locale(study_locale)),
                            headers={'Content-Disposition': f'attachment; filename="{paper["id"]}.html"'})

    @app.post('/api/export')
    def export(payload: dict):
        from .localized_export import write_study_archive
        cid = payload['course_id']
        locale = _study_locale(payload.get('study_locale'))
        result = packages.export(cid, payload.get('package_id'))
        directory = Path(result['directory'])
        course = service.store.course_dir(cid)
        filenames = [s.get('filename') for s in service.store.read(cid)['sources'].values()] if locale else []
        archive = write_study_archive(directory, locale,
                                      lambda texts, target: translation_setup.translate(course, texts, target), filenames)
        relative = archive.relative_to(service.store.course_dir(cid)).as_posix()
        result['download_url'] = f'/api/download?course_id={cid}&path={relative}'
        return ok(result)

    @app.get('/api/download')
    def download(course_id: str, path: str):
        target = service.store.contained(course_id, path)
        exports = service.store.contained(course_id, 'exports')
        if not target.is_relative_to(exports) or not target.is_file():
            raise DataError('导出文件不存在')
        return FileResponse(target, filename=target.name)

    app.mount('/', StaticFiles(directory=web, html=True), name='workbench')
    return app


def serve(data_dir, token, port=0, web_dir=None):
    import uvicorn
    root = Path(data_dir).resolve()
    statefile = root / '.workbench/server.json'
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', port))
    sock.listen(128)
    actual_port = sock.getsockname()[1]
    app = create_app(root, token, web_dir=web_dir)
    record = {'pid': os.getpid(), 'port': actual_port, 'token': token,
              'identity': app.state.identity, 'url': f'http://127.0.0.1:{actual_port}', 'started_at': now()}
    atomic_json(statefile, record)
    try:
        uvicorn.Server(uvicorn.Config(app, log_level='warning', access_log=False)).run(sockets=[sock])
    finally:
        sock.close()
        if statefile.exists() and json.loads(statefile.read_text(encoding='utf-8')).get('pid') == os.getpid():
            statefile.unlink()


def launch(data_dir, *, defaults=None, browser=True, study_locale=None):
    _study_locale(study_locale)
    root = Path(data_dir).resolve()
    folder = root / '.workbench'
    folder.mkdir(parents=True, exist_ok=True)
    identity = sha256(str(root).encode()).hexdigest()[:24]
    with file_lock(folder / 'launch.lock', timeout=15):
        changes = {k: v for k, v in (defaults or {}).items() if v is not None}
        if changes:
            path = folder / 'defaults.json'
            old = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
            atomic_json(path, {**old, **changes})
        statefile = folder / 'server.json'
        record = None
        if statefile.exists():
            try:
                saved = json.loads(statefile.read_text(encoding='utf-8'))
                if saved.get('identity') == identity and saved.get('url') == f"http://127.0.0.1:{int(saved['port'])}":
                    with urlopen(saved['url'] + '/api/health', timeout=2) as stream:
                        if json.load(stream).get('data', {}).get('identity') == identity:
                            record = saved
            except (ValueError, OSError, KeyError):
                pass
        if record is None:
            token = secrets.token_urlsafe(32)
            atomic_json(folder / 'launch.json', {'token': token})
            with (folder / 'server.log').open('ab') as logfile:
                child = subprocess.Popen([sys.executable, '-X', 'utf8', '-B', '-m', 'good_student.workbench_cli',
                                          '--data-dir', str(root), 'serve'],
                                         cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL,
                                         stdout=logfile, stderr=logfile,
                                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                                         start_new_session=os.name != 'nt')
            for _ in range(100):
                if child.poll() is not None:
                    raise DataError('本地工作台未启动，请查看项目 data/.workbench/server.log')
                if statefile.exists():
                    candidate = json.loads(statefile.read_text(encoding='utf-8'))
                    if candidate.get('token') == token:
                        try:
                            with urlopen(candidate['url'] + '/api/health', timeout=1):
                                record = candidate
                            break
                        except OSError:
                            pass
                time.sleep(0.1)
            if record is None:
                raise DataError('本地工作台启动超时，已保留日志')
    from .desktop_shortcut import ensure_desktop_shortcut
    shortcut = ensure_desktop_shortcut(root, build_id=runtime_build_id())
    fragment = {'token': record['token']}
    if shortcut:
        fragment.update(shortcut=shortcut['status'], shortcut_name=shortcut['name'])
    url = record['url'] + (('/?study_locale=' + study_locale) if study_locale else '') + '#' + urlencode(fragment)
    try:
        opened = webbrowser.open(url, new=2) if browser else False
    except (OSError, webbrowser.Error):
        opened = False
    return {'url': url, 'browser_opened': bool(opened), 'pid': record['pid'],
            **({'desktop_shortcut': shortcut} if shortcut else {}),
            'data_dir': str(root), 'message': '工作台已启动；生成任务由活跃 Agent 接管。'}
