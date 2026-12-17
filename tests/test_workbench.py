"""Exercise the local workbench through HTTP, including course isolation."""
from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient

from good_student.storage import atomic_json
from good_student.filepicker import PickerError
from good_student.workbench import create_app


class WorkbenchTest(unittest.TestCase):
    def test_unlabelled_scored_sections_need_confirmation_before_paper_assembly(self):
        service = self.app.state.service
        text = ('一、选择题（共2题，共4分）\n1. 哪种结构后进先出？\nA. 栈\nB. 队列\n'
                '2. 哪种结构先进先出？\nA. 栈\nB. 队列\n二、简答题（共1题，共6分）\n1. 解释栈的用途。')

        def save(name, contents=text, kind='material'):
            path = self.materials / name
            path.write_text(contents, encoding='utf-8')
            return service.import_material(self.cid, path, kind)['source']['id']

        candidate = save('111.txt')
        practice = save('222.txt', '期末模拟卷\n' + text)
        save('只有分值.txt', text.split('2. 哪种')[0])
        save('随堂练习.txt', text + '\n附录')
        save('数据库教材.md', text + '\n教学参考')
        save('333.txt', text + '\n另附', 'exercise')
        before = service.store.read(self.cid)['revision']
        course = self.get('/api/course', course_id=self.cid)
        self.assertEqual(service.store.read(self.cid)['revision'], before)
        self.assertEqual(course['exam_sources'], [])
        self.assertEqual([item['id'] for item in course['exam_candidates']], [candidate])
        evidence = course['exam_candidates'][0]['evidence']
        self.assertEqual([v['page'] for v in evidence], [1, 1])
        self.assertIn('共4分', evidence[0]['heading'])
        self.assertIn('共6分', evidence[1]['heading'])
        def request(sid, **settings):
            return self.client.post('/api/jobs', json={'kind': 'paper', 'course_id': self.cid,
                'source_ids': [sid], 'settings': {'exam_source_id': sid, **settings}})
        self.assertEqual(request(candidate).status_code, 400)
        self.assertEqual(request(practice, confirm_exam_candidate=True).status_code, 400)
        self.assertEqual(self.client.post('/api/jobs', json={'course_id': self.other, 'kind': 'paper',
            'source_ids': [candidate], 'settings': {'exam_source_id': candidate, 'confirm_exam_candidate': True}}).status_code, 400)
        self.assertEqual(service.store.read(self.cid)['revision'], before)
        result = request(candidate, confirm_exam_candidate=True)
        self.assertEqual(result.status_code, 200, result.text)
        job = result.json()['data']
        self.assertEqual(job['status'], 'waiting_agent', job.get('error'))
        new = job['settings']['exam_source_id']
        self.assertNotEqual(new, candidate)
        self.assertEqual(job['source_ids'], [new])
        self.assertEqual(service.store.read(self.cid)['sources'][new]['archive_source_id'], candidate)
        refreshed = self.get('/api/course', course_id=self.cid)
        self.assertEqual([row['id'] for row in refreshed['exam_sources']], [new])
        self.assertEqual(refreshed['exam_candidates'], [])
        self.assertEqual(request(candidate, confirm_exam_candidate=True).json()['data']['id'], job['id'])

    def test_activity_poll_tracks_authorization_progress_and_saved_results_without_reloading_course(self):
        service, jobs = self.app.state.service, self.app.state.jobs
        source = service.import_material(self.cid, self.source, 'material')['source']
        job = jobs.create(self.cid, [source['id']], kind='question')
        course = self.get('/api/course', course_id=self.cid)
        params = {key: course[key] for key in ('content_version', 'slide_version')}
        with patch.object(service.store, 'read', side_effect=AssertionError('unchanged course decoded')), \
             patch.object(self.app.state.packages, 'read', side_effect=AssertionError('bundle reloaded')):
            result = self.get('/api/activity', course_id=self.cid, **params)
            self.assertEqual(set(result), {'content_version', 'slide_version', 'jobs', 'runner'})
            self.assertTrue(result['jobs'][0]['authorization_required'])
            self.assertEqual(result['jobs'][0]['authorization']['course_name'], '数据库')
        self.post('/api/consent', {'course_id': self.cid, 'job_id': job['id'], 'allow': True})
        newer = self.get('/api/activity', course_id=self.cid, **params)
        self.assertFalse(newer['jobs'][0]['authorization_required'])
        self.assertNotEqual(newer['content_version'], params['content_version'])
        owned = jobs.claim(self.cid, job['id'], 'test')
        jobs.update(self.cid, job['id'], owned['lease_token'], progress={'completed': 1, 'total': 2})
        running = self.get('/api/activity', course_id=self.cid)
        self.assertEqual(running['content_version'], newer['content_version'])
        self.assertEqual(running['jobs'][0]['progress']['percent'], 50)
        jobs.update(self.cid, job['id'], owned['lease_token'], status='completed')
        atomic_json(service.store.contained(self.cid, f"jobs/{job['id']}/response.json"), {'text': 'done'})
        finished = self.get('/api/activity', course_id=self.cid)
        self.assertNotEqual(finished['content_version'], running['content_version'])
        self.assertEqual(finished['jobs'][0]['progress']['percent'], 100)
        self.assertEqual(self.get('/api/activity', course_id=self.other)['jobs'], [])

    def test_slide_checkpoint_refreshes_only_coverage_and_package_changes_invalidate_content(self):
        service = self.app.state.service
        course = self.get('/api/course', course_id=self.cid)
        params = {key: course[key] for key in ('content_version', 'slide_version')}
        atomic_json(service.store.contained(self.cid, 'processing/src_test/slide_guidance_draft.json'), {})
        with patch.object(self.app.state.packages, 'read', side_effect=AssertionError('bundle reloaded')):
            slides = self.get('/api/activity', course_id=self.cid, **params)
        self.assertNotEqual(slides['slide_version'], params['slide_version'])
        self.assertEqual(slides['content_version'], params['content_version'])
        self.assertIn('slide_coverage', slides)
        atomic_json(service.store.contained(self.cid, 'packages/pkg_000000000001/manifest.json'), {})
        published = self.get('/api/activity', course_id=self.cid, **params)
        self.assertNotEqual(published['content_version'], params['content_version'])

    def test_explanation_batch_backfills_legacy_course_without_reopening_chapters(self):
        service, jobs = self.app.state.service, self.app.state.jobs
        with service.store.transaction(self.cid) as state:
            for name in ('old', 'new', 'broken', 'outside'):
                sid = f'src_{name}'
                pages = [{'number': 1, 'text': '一个办法'}] if name != 'broken' else []
                state['sources'][sid] = {'id': sid, 'sha256': f'hash-{name}', 'filename': f'{name}.pptx',
                                         'kind': 'material', 'status': 'complete' if pages else 'failed',
                                         'location_type': 'slide', 'pages': pages}
        legacy = jobs.create(self.cid, ['src_old'], kind='build')
        packages = self.app.state.packages
        manifest = packages.create(self.cid, legacy, [
            {'id': 'material_src_old', 'title': 'old', 'source_ids': ['src_old']}])
        owned = jobs.claim(self.cid, legacy['id'], 'old-version')
        jobs.update(self.cid, legacy['id'], owned['lease_token'], status='completed', package_id=manifest['id'])
        retry = jobs.create(self.cid, ['src_old'], kind='slide_explain')
        owned = jobs.claim(self.cid, retry['id'], 'old-version')
        jobs.update(self.cid, retry['id'], owned['lease_token'], status='failed', error='测试中断')
        batch = self.post('/api/jobs', {'course_id': self.cid, 'kind': 'slide_batch',
                          'source_ids': ['src_old', 'src_new', 'src_broken']})
        self.assertTrue(batch['authorization_required'])
        self.assertEqual(batch['authorization']['source_names'], ['old.pptx', 'new.pptx'])
        self.assertEqual(jobs.read(self.cid, retry['id'])['status'], 'failed')
        self.post('/api/consent', {'course_id': self.cid, 'job_id': batch['id'], 'allow': True})
        children = {j['source_ids'][0]: j for j in jobs.list(self.cid) if j['kind'] == 'slide_explain'}
        self.assertEqual(set(children), {'src_old', 'src_new'})
        self.assertEqual(children['src_old']['id'], retry['id'])
        self.assertEqual(jobs.read(self.cid, legacy['id'])['status'], 'completed')
        coverage = self.get('/api/course', course_id=self.cid)['slide_coverage']
        self.assertEqual((coverage['total'], coverage['completed']), (4, 0))
        self.assertEqual({d['source_id']: d['status'] for d in coverage['decks']},
                         {'src_old': 'waiting_agent', 'src_new': 'queued', 'src_broken': 'blocked',
                          'src_outside': 'pending'})

    def test_study_translation_is_course_scoped_and_reports_partial_cached_results(self):
        from good_student.study_translation import save_reviewed_translations, TranslationUnavailable
        course = self.app.state.service.store.course_dir(self.cid)
        save_reviewed_translations(course, {'章节标题': 'Chapter title'}, 'en')
        payload = {'course_id': self.cid, 'locale': 'en', 'texts': ['章节标题']}
        path = '/api/study-translation'
        self.assertEqual(self.post(path, payload)['translations'], ['Chapter title'])
        with patch('good_student.study_translation._model', side_effect=TranslationUnavailable('missing')):
            mixed = self.client.post(path, json={**payload, 'texts': ['章节标题', '未翻译内容']})
            self.assertEqual(mixed.status_code, 503)
            self.assertEqual(mixed.json()['data']['translations'], ['Chapter title', None])
            other = self.client.post(path, json={**payload, 'course_id': self.other})
            self.assertEqual(other.json()['data']['translations'], [None])
        for args in ({'texts': ['a'] * 65}, {'texts': ['a' * 16001]}, {'locale': 'unsupported'},
                     {'course_id': '../elsewhere'}):
            self.assertEqual(self.client.post(path, json={**payload, **args}).status_code, 400)

    def test_new_jobs_freeze_display_language_without_changing_course_name(self):
        job = self.post('/api/jobs', {'course_id': self.cid, 'kind':'question', 'request':'Explain the stack',
                                      'study_locale': 'en'})
        self.assertEqual(job['settings']['study_locale'], 'en')
        self.assertEqual(self.app.state.service.store.read(self.cid)['course']['name'], '数据库')
        self.assertEqual(self.client.post('/api/jobs', json={'course_id': self.cid, 'study_locale':'unknown'}).status_code, 400)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = self.root / "data"
        self.web = self.root / "web"
        self.web.mkdir()
        (self.web / "index.html").write_text("<!doctype html><title>好学生</title>", encoding="utf-8")
        self.app = create_app(self.data, "test-secret", web_dir=self.web, test_mode=True,
                              defaults={"mode": "pass"})
        self.client = self.make_client()
        self.cid = self.post("/api/courses", {"name": "数据库", "mode": "pass"})["id"]
        self.other = self.post("/api/courses", {"name": "高数", "mode": "high"})["id"]
        self.materials = self.root / "资料"
        self.materials.mkdir()
        self.source = self.materials / "栈.md"
        self.private_marker = "PRIVATE_FULL_SOURCE_7cdbf4"
        self.source.write_text("# 栈\n栈采用后进先出原则，最后进入的元素最先取出。\n" +
                               self.private_marker * 100, encoding="utf-8")
        (self.materials / "ignore.exe").write_bytes(b"not a material")

    def tearDown(self):
        self.client.close()
        self.temp.cleanup()

    def make_client(self):
        return TestClient(self.app, base_url="http://127.0.0.1:8765",
                          headers={"x-session-token": "test-secret"})

    def post(self, url, payload):
        response = self.client.post(url, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertTrue(data["ok"], data)
        return data["data"]

    def get(self, url, **params):
        response = self.client.get(url, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["ok"], response.text)
        return response.json()["data"]

    def test_archived_pdf_can_switch_role_without_a_new_job(self):
        pdf = self.materials / '网络.pdf'
        pdf.write_bytes(b'pdf placeholder')
        service = self.app.state.service
        src = service.import_material(self.cid, pdf, 'pdf_book', auto_process=False)['source']
        sid = src['id']
        with service.store.transaction(self.cid) as state:
            state['sources'][sid].update(pages=[{'number':1, 'text':'分组交换'}], status='complete')
        payload = dict(course_id=self.cid, source_id=sid, pdf_role='slides')
        self.post('/api/pdf-role', payload)
        course = self.get('/api/course', course_id=self.cid)
        self.assertEqual(course['sources'][0]['pdf_display'], 'slides')
        self.assertEqual(course['slide_coverage']['decks'][0]['status'], 'pending')
        self.assertEqual(course['jobs'], [])
        for change in ({'course_id': self.other}, {'pdf_role': 'exam'}):
            result = self.client.post('/api/pdf-role', json={**payload, **change})
            self.assertEqual(result.status_code, 400)
        self.post('/api/pdf-role', dict(payload, pdf_role='book'))
        self.assertEqual(self.get('/api/course', course_id=self.cid)['slide_coverage']['total'], 0)
        job = self.post('/api/jobs', {'course_id':self.cid,'files':[str(pdf)],'kind':'build',
                                       'settings':{'file_kinds':{str(pdf):'pdf_slides'}}})
        self.assertEqual(job['source_ids'], [sid])
        self.assertEqual(service.store.read(self.cid)['sources'][sid]['pdf_role'], 'slides')
        self.assertEqual(self.client.post('/api/pdf-role', json=dict(payload, pdf_role='book')).status_code, 400)

    def queue(self):
        return self.post("/api/jobs", {"course_id": self.cid, "files": [str(self.source)],
                                       "request": "生成全科复习包"})

    def test_exam_exclusions_are_course_local_and_frozen_when_submitted(self):
        payload = {"course_id": self.cid, "exam_exclusions": "  第三章；附录 A  "}
        self.assertEqual(self.post("/api/exam-scope", payload)["exam_exclusions"], "第三章；附录 A")
        self.assertEqual(self.get("/api/course", course_id=self.cid)["course"]["exam_exclusions"], "第三章；附录 A")
        self.assertFalse(self.get("/api/course", course_id=self.other)["course"].get("exam_exclusions"))
        self.assertEqual(self.client.post("/api/exam-scope", json={**payload, "exam_exclusions": []}).status_code, 400)
        build = self.queue()
        self.assertEqual(build["settings"]["exam_exclusions"], "第三章；附录 A")
        self.post("/api/exam-scope", {**payload, "exam_exclusions": ""})
        conflict = self.client.post("/api/jobs", json={"course_id": self.cid, "source_ids": build["source_ids"]})
        self.assertEqual(conflict.status_code, 400)
        jobs = self.app.state.jobs
        child = jobs.create(self.cid, build["source_ids"], kind="slide_explain", settings={"parent_build_id": build["id"]})
        self.assertEqual(child["settings"]["exam_exclusions"], "第三章；附录 A")
        lease = jobs.claim(self.cid, build["id"], "test")["lease_token"]
        jobs.update(self.cid, build["id"], lease, status="failed", error="测试中断")
        resumed = self.post("/api/jobs", {"course_id": self.cid, "settings": {"resume_job_id": build["id"]}})
        self.assertEqual(resumed["settings"]["exam_exclusions"], "第三章；附录 A")
        jobs.cancel(self.cid, build["id"])
        new = self.post("/api/jobs", {**payload, "source_ids": build["source_ids"], "exam_exclusions": "第五章"})
        self.assertEqual(new["settings"]["exam_exclusions"], "第五章")
        self.assertEqual(self.get("/api/course", course_id=self.cid)["course"]["exam_exclusions"], "第五章")

    def prepare_package(self, original=False):
        service, manager, jobs = self.app.state.service, self.app.state.packages, self.app.state.jobs
        job = self.queue()
        sid = job["source_ids"][0]
        questions = [
            {"question": "栈采用什么原则？", "answer": "A",
             "options": ["A. 后进先出", "B. 先进先出"],
             "explanation": "只在栈顶进行操作，最后进入的元素最先取出。"},
            {"question": "解释栈为何采用后进先出原则。", "answer": "栈只允许在栈顶插入和删除，后插入者先删除。",
             "explanation": "插入使新元素成为栈顶；删除从同一个栈顶执行，因而后进先出。"},
        ]
        if original:
            with service.store.transaction(self.cid) as state:
                state["questions"]["q_original_fixture"] = {
                    "id": "q_original_fixture", "question": "下列哪项是栈的操作原则？",
                    "origin": "exercise", "source_id": sid, "source_ids": [sid],
                    "options": ["A. 后进先出", "B. 先进先出"], "answer": None,
                    "explanation": None, "topic_ids": [], "type": "choice",
                }
            questions = [{"question_id": "q_original_fixture", "answer": "A",
                          "explanation": "最后进入栈顶的元素最先离开。"}]
        plan = [{"id": "stack", "title": "栈", "source_ids": [sid], "question_count": len(questions)}]
        manifest = manager.create(self.cid, job, plan)
        pid = manifest["id"]
        chapter = manager.write_chapter(self.cid, pid, "stack", {
            "summary": "栈是一种在同一端进行插入和删除的线性结构。",
            "explanation": "栈只在栈顶进行操作，最后进入的元素最先取出。学习时先掌握后进先出原则，再理解入栈和出栈步骤。",
            "mindmap": "flowchart TD\n A[栈] --> B[后进先出]\n A --> C[栈顶操作]",
            "examples": [{"title": "连续入栈", "question": "依次将A、B入栈，再出栈得到谁？",
                          "solution": "B最后进入，位于栈顶，因此先取出B；A仍留在栈内。"}],
            "pitfalls": ["空栈不能继续出栈。"], "warnings": [],
            "source_refs": [{"source_id": sid, "locator": {"text_block": 1}}],
            "questions": questions,
        })
        manager.write_overview(self.cid, pid, "先理解栈的后进先出原则，再学习基本操作并完成典型练习。",
                                "flowchart TD\n A[课程] --> B[栈]", comparisons=[], comparison_note="本轮资料仅提供栈的定义。")
        manager.publish(self.cid, pid)
        owned = jobs.claim(self.cid, job["id"], "test-builder")
        jobs.complete(self.cid, job["id"], owned["lease_token"], pid)
        return pid, chapter["questions"]

    def test_health_is_public_but_api_requires_session_token(self):
        unauthenticated = TestClient(self.app, base_url="http://127.0.0.1:8765")
        try:
            health = unauthenticated.get("/api/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json()["data"]["service"], "good-student-workbench")
            self.assertNotIn("test-secret", health.text)
            self.assertEqual(unauthenticated.get("/api/courses").status_code, 401)
            self.assertEqual(unauthenticated.post("/api/scan", json={"path": str(self.materials)}).status_code, 401)
            self.assertEqual(unauthenticated.get("/api/courses", headers={"x-session-token": "wrong"}).status_code, 401)
        finally:
            unauthenticated.close()

    def test_host_origin_request_size_and_static_security_headers(self):
        self.assertEqual(self.client.get("/api/courses", headers={"host": "evil.example"}).status_code, 403)
        self.assertEqual(self.client.get("/api/courses", headers={"origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.client.get("/api/courses", headers={"origin": "http://127.0.0.1:8765"}).status_code, 200)
        self.assertEqual(self.client.post("/api/scan", content=b"{}",
                                         headers={"content-length": "1000001", "content-type": "application/json"}).status_code, 413)
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers["x-content-type-options"], "nosniff")
        self.assertEqual(page.headers["referrer-policy"], "no-referrer")
        self.assertIn("frame-ancestors 'none'", page.headers["content-security-policy"])
        self.assertNotIn("test-secret", page.text)

    def test_scan_import_and_frozen_build_resume_without_model_calls(self):
        scanned = self.post("/api/scan", {"path": str(self.materials)})
        self.assertEqual([file["name"] for file in scanned], ["栈.md"])
        with patch.object(self.app.state.service, "process_source", side_effect=AssertionError("must not run media processing in HTTP request")):
            job = self.queue()
        self.assertEqual(job["status"], "queued")
        self.assertEqual(len(job["source_ids"]), 1)
        self.assertNotIn("lease_token", job)
        old_count = len(self.app.state.service.store.read(self.cid)["sources"])
        new_source = self.materials / "新增.md"
        new_source.write_text("# 队列\n先进先出。", encoding="utf-8")
        reused = self.post("/api/jobs", {"course_id": self.cid, "files": [str(new_source)]})
        self.assertEqual(reused["id"], job["id"])
        self.assertTrue(reused["reused"])
        self.assertEqual(len(self.app.state.service.store.read(self.cid)["sources"]), old_count)
        resumed = create_app(self.data, "new-secret", web_dir=self.web, test_mode=True)
        self.assertEqual(resumed.state.jobs.list(self.cid)[0]["id"], job["id"])

    def test_pending_recording_is_queued_without_running_asr(self):
        audio = self.materials / "课堂.wav"
        audio.write_bytes(b"RIFFnot-a-real-wave")
        job = self.post("/api/jobs", {"course_id": self.cid, "files": [str(self.source), str(audio)]})
        state = self.app.state.service.store.read(self.cid)
        self.assertEqual(len(job["source_ids"]), 2)
        recordings = [source for source in state["sources"].values() if source["kind"] == "audio"]
        self.assertEqual(len(recordings), 1)
        self.assertEqual(recordings[0]["status"], "pending")

    def test_native_picker_success_and_cancellation_are_distinct_from_failure(self):
        selected = [str(self.source)]
        with patch("good_student.filepicker.choose", return_value=selected) as choose:
            result = self.post("/api/pick", {"kind": "files"})
            self.assertEqual(result["paths"], selected)
            choose.assert_called_once_with("files")
        with patch("good_student.filepicker.choose", return_value=[]) as choose:
            cancelled = self.post("/api/pick", {"kind": "directory"})
            self.assertEqual(cancelled["paths"], [])
            choose.assert_called_once_with("directory")
        with patch("good_student.filepicker.choose") as choose:
            self.assertEqual(self.client.post("/api/pick", json={"kind": "execute"}).status_code, 400)
            choose.assert_not_called()

    def test_native_picker_backend_failure_preserves_structured_cause(self):
        failure = PickerError("系统文件对话框初始化失败", backend="windows-forms",
                              detail="System.InvalidOperationException: actual backend cause")
        with patch("good_student.filepicker.choose", side_effect=failure):
            response = self.client.post("/api/pick", json={"kind": "audio"})
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"], str(failure))
        self.assertEqual(body["error_details"], failure.details)

    def test_explicit_file_kind_is_applied_and_invalid_kind_is_rejected(self):
        invalid = self.client.post("/api/jobs", json={
            "course_id": self.other, "files": [str(self.source)],
            "settings": {"file_kinds": {str(self.source): "teacher_prediction"}},
        })
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("资料类型", invalid.json()["error"])
        self.assertFalse(self.app.state.service.store.read(self.other)["sources"])
        self.assertFalse(self.app.state.jobs.list(self.other))
        job = self.post("/api/jobs", {
            "course_id": self.cid, "files": [str(self.source)],
            "settings": {"file_kinds": {str(self.source): "exercise"}},
        })
        state = self.app.state.service.store.read(self.cid)
        imported = state["sources"][job["source_ids"][0]]
        self.assertEqual(imported["filename"], "栈.md")
        self.assertEqual(imported["kind"], "exercise")
        self.assertEqual(job["settings"]["file_kinds"][str(self.source)], "exercise")

    def test_explicit_source_selection_keeps_pending_textbook_excluded(self):
        service = self.app.state.service
        selected = service.import_material(self.cid, self.source, "material")["source"]["id"]
        textbook = self.materials / "教材.md"
        textbook.write_text("# 补充教材\n该教材正在等待资料处理。", encoding="utf-8")
        excluded = service.import_material(self.cid, textbook, "material")["source"]["id"]
        with service.store.transaction(self.cid) as state:
            state["sources"][excluded]["status"] = "pending"
            state["sources"][excluded]["pages"] = []
            state["sources"][excluded]["segments"] = []
        # An explicit empty selection must not silently mean every archived file.
        empty = self.client.post("/api/jobs", json={"course_id": self.cid, "files": [], "source_ids": []})
        self.assertEqual(empty.status_code, 400)
        self.assertIn("选择课程资料", empty.json()["error"])
        self.assertFalse(self.app.state.jobs.list(self.cid))
        job = self.post("/api/jobs", {"course_id": self.cid, "files": [], "source_ids": [selected]})
        self.assertEqual(job["source_ids"], [selected])
        self.assertEqual([item["id"] for item in job["input_sources"]], [selected])
        self.assertNotIn(excluded, job["source_ids"])
        archived = service.store.read(self.cid)["sources"]
        self.assertIn(excluded, archived)
        self.assertEqual(archived[excluded]["status"], "pending")

    def test_job_and_course_responses_do_not_disclose_leases_or_raw_source(self):
        job = self.queue()
        claimed = self.app.state.jobs.claim(self.cid, job["id"], "worker")
        listed = self.get("/api/jobs", course_id=self.cid)
        self.assertNotIn("lease_token", listed[0])
        course = self.get("/api/course", course_id=self.cid)
        serialized = json.dumps(course, ensure_ascii=False)
        self.assertNotIn(claimed["lease_token"], serialized)
        self.assertNotIn(self.private_marker, serialized)
        self.assertTrue(course["sources"])
        self.assertTrue(all("pages" not in item and "segments" not in item for item in course["sources"]))
        self.assertTrue(all("text" not in item for item in course["topics"]))

    def test_course_and_job_input_boundaries(self):
        job = self.queue()
        wrong_source = self.client.post("/api/jobs", json={"course_id": self.other,
                                                          "source_ids": job["source_ids"]})
        self.assertEqual(wrong_source.status_code, 400)
        self.assertEqual(self.client.get("/api/course", params={"course_id": "../../outside"}).status_code, 400)
        self.assertEqual(self.client.post("/api/jobs", json={"course_id": self.other, "files": []}).status_code, 400)
        self.assertEqual(self.client.post("/api/jobs", json={"course_id": self.other,
                                                            "files": [str(self.materials / "ignore.exe")]}).status_code, 400)
        self.assertEqual(self.client.post("/api/scan", json={"path": "relative/path"}).status_code, 400)
        self.assertFalse(self.app.state.jobs.list(self.other))

    def test_published_package_search_and_reread_are_local_and_do_not_reveal_answers(self):
        pid, questions = self.prepare_package()
        with patch.object(self.app.state.service, "process_source", side_effect=AssertionError("no reprocessing")):
            for _ in range(2):
                package = self.get("/api/package", course_id=self.cid)
                self.assertEqual(package["manifest"]["id"], pid)
                self.assertEqual(len(package["practice"]), 2)
                results = self.get("/api/search", course_id=self.cid, q="后进先出")
                self.assertEqual(results[0]["chapter_id"], "stack")
        state = self.app.state.service.store.read(self.cid)
        self.assertFalse(state["question_views"])
        self.assertFalse(state["attempts"])
        self.assertEqual(self.client.get("/api/package", params={"course_id": self.other, "package_id": pid}).status_code, 400)

    def test_reading_progress_is_user_report_and_survives_reopen(self):
        pid, _ = self.prepare_package()
        wb = self.post("/api/progress", {"course_id": self.cid, "package_id": pid,
                                         "chapter_id": "stack", "status": "self_assessed"})
        self.assertEqual(wb["reading"]["stack"]["basis"], "user_report")
        self.assertEqual(wb["reading"]["stack"]["status"], "self_assessed")
        self.assertEqual(wb["last_chapter"], "stack")
        for payload in ({"course_id": self.cid, "chapter_id": "unknown", "status": "read"},
                        {"course_id": self.other, "package_id": pid, "chapter_id": "stack", "status": "read"},
                        {"course_id": self.cid, "chapter_id": "stack", "status": "practice_passed"}):
            self.assertEqual(self.client.post("/api/progress", json=payload).status_code, 400)
        recovered = create_app(self.data, "fresh-secret", web_dir=self.web, test_mode=True)
        state = recovered.state.service.store.read(self.cid)
        self.assertEqual(state["workbench"]["last_chapter"], "stack")
        self.assertFalse(state["attempts"])
        self.assertFalse(state["progress"])

    def test_objective_answer_and_reveal_keep_independent_evidence(self):
        pid, questions = self.prepare_package()
        qid = questions[0]["id"]
        right = self.post("/api/answer", {"course_id": self.cid, "package_id": pid,
                                          "question_id": qid, "response": "A"})
        self.assertEqual(right["result"], "right")
        self.assertTrue(right["independent"])
        reference = self.post("/api/reveal", {"course_id": self.cid, "package_id": pid, "question_id": qid})
        self.assertEqual(reference["answer"], "A")
        self.assertTrue(reference["explanation"])
        repeated = self.post("/api/answer", {"course_id": self.cid, "package_id": pid,
                                             "question_id": qid, "response": "A"})
        self.assertFalse(repeated["independent"])
        self.assertTrue(repeated["answer_viewed"])
        self.assertEqual(self.client.post("/api/reveal", json={"course_id": self.other,
                                                              "package_id": pid, "question_id": qid}).status_code, 400)
        self.assertEqual(len(self.app.state.service.store.read(self.cid)["attempts"]), 2)

    def test_original_without_answer_uses_checked_package_reference(self):
        pid, questions = self.prepare_package(original=True)
        qid = questions[0]["id"]
        revealed = self.post("/api/reveal", {"course_id": self.cid, "package_id": pid, "question_id": qid})
        self.assertEqual(revealed["answer"], "A")
        self.assertEqual(revealed["answer_origin"], "agent_generated")
        attempt = self.post("/api/answer", {"course_id": self.cid, "package_id": pid,
                                            "question_id": qid, "response": "A"})
        self.assertEqual(attempt["result"], "right")
        self.assertFalse(attempt["independent"])
        self.assertIsNone(self.app.state.service.store.read(self.cid)["questions"][qid]["answer"])

    def test_original_question_can_request_answer_challenge_without_fake_resolution(self):
        pid, questions = self.prepare_package(original=True)
        qid = questions[0]["id"]
        payload = {"course_id": self.cid, "package_id": pid, "question_id": qid,
                   "reason": "请重新核对选项和课件中的操作原则是否一致。"}
        job = self.post("/api/challenge", payload)
        self.assertEqual(job["kind"], "challenge")
        self.assertEqual(job["status"], "queued")
        self.assertEqual(job["settings"]["package_id"], pid)
        self.assertEqual(job["settings"]["question_id"], qid)
        self.assertEqual(job["settings"]["reason"], payload["reason"])
        self.assertTrue(job["settings"]["reference_version"])
        self.assertNotIn("lease_token", job)
        duplicate = self.post("/api/challenge", payload)
        self.assertEqual(duplicate["id"], job["id"])
        self.assertTrue(duplicate["reused"])
        wrong_course = self.client.post("/api/challenge", json={**payload, "course_id": self.other})
        self.assertEqual(wrong_course.status_code, 400)
        state = self.app.state.service.store.read(self.cid)
        self.assertFalse(state["attempts"])
        self.assertIsNone(state["questions"][qid]["answer"])

    def test_open_answer_creates_real_pending_review_job(self):
        pid, questions = self.prepare_package()
        attempt = self.post("/api/answer", {"course_id": self.cid, "package_id": pid,
                                            "question_id": questions[1]["id"], "response": "我认为和只在栈顶操作有关。"})
        self.assertEqual(attempt["result"], "unsure")
        self.assertEqual(attempt["review_job"]["kind"], "review")
        self.assertEqual(attempt["review_job"]["status"], "queued")
        self.assertEqual(attempt["review_job"]["settings"]["attempt_id"], attempt["id"])

    def test_followup_response_is_saved_and_visible_without_model(self):
        self.queue()
        job = self.post("/api/jobs", {"course_id": self.cid, "kind": "question", "request": "举一个例子"})
        owned = self.app.state.jobs.claim(self.cid, job["id"], "answer-worker")
        response = {"job_id": job["id"], "course_id": self.cid,
                    "answer": "依次把A、B入栈时，第一次出栈得到B。"}
        atomic_json(self.app.state.service.store.contained(self.cid, f"jobs/{job['id']}/response.json"), response)
        self.app.state.jobs.update(self.cid, job["id"], owned["lease_token"],
                                   status="completed", stage="答疑已保存")
        course = self.get("/api/course", course_id=self.cid)
        self.assertEqual(course["responses"], [response])
        self.assertEqual(self.app.state.jobs.read(self.cid, job["id"])["status"], "completed")

    def test_focus_and_mode_changes_preserve_old_package_snapshot(self):
        pid, _ = self.prepare_package()
        focus = self.post("/api/focus", {"course_id": self.cid, "title": "栈", "note": "我指定栈为重点"})
        self.assertEqual(focus["source_type"], "user_designated")
        self.post("/api/mode", {"course_id": self.cid, "mode": "high"})
        self.assertEqual(self.get("/api/course", course_id=self.cid)["course"]["mode"], "high")
        self.assertEqual(self.get("/api/package", course_id=self.cid, package_id=pid)["manifest"]["mode"], "pass")

    def test_agent_focus_is_source_backed_and_deletion_survives_read_and_export(self):
        pid, _ = self.prepare_package()
        course = self.get("/api/course", course_id=self.cid)
        suggestion, = course["focus"].values()
        self.assertEqual(suggestion["source_type"], "agent_inferred")
        self.assertEqual(suggestion["claim_type"], "review_suggestion")
        self.assertEqual(suggestion["topic_title"], "连续入栈")
        self.assertTrue(suggestion["method_steps"])
        self.assertEqual(set(suggestion["question_ids"]), {q["id"] for q in course["package"]["practice"]})
        self.assertEqual(suggestion["evidence"][0]["locator"], {"text_block": 1})
        self.assertEqual(suggestion["evidence"][0]["filename"], self.source.name)
        exported = self.app.state.packages.export(self.cid, pid)
        focus_md = (Path(exported["directory"]) / "exam_focus.md").read_text(encoding="utf-8")
        self.assertIn("Agent 识别", focus_md)
        self.assertIn("practice.md#practice-2", focus_md)
        sid = suggestion["id"]
        self.assertEqual(self.client.post("/api/focus-delete", json={"course_id": self.other, "focus_id": sid}).status_code, 400)
        self.assertEqual(self.post("/api/focus-delete", {"course_id": self.cid, "focus_id": sid})["status"], "retracted")
        refreshed = self.get("/api/course", course_id=self.cid)
        self.assertEqual(refreshed["focus"][sid]["status"], "retracted")
        exported = self.app.state.packages.export(self.cid, pid)
        saved = json.loads((Path(exported["directory"]) / "focus.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, [])

    def test_named_focus_replaces_inference_and_deleted_topic_is_not_inferred_again(self):
        self.queue()
        state = self.app.state.service.store.read(self.cid)
        fallback, = self.get("/api/course", course_id=self.cid)["focus"].values()
        self.assertEqual(fallback["topic_title"], "栈")
        self.assertEqual(self.app.state.service.store.read(self.cid)["revision"], state["revision"])
        user = self.post("/api/focus", {"course_id": self.cid, "title": "栈", "note": "优先练栈"})
        self.assertEqual(list(self.get("/api/course", course_id=self.cid)["focus"]), [user["id"]])
        self.post("/api/focus-delete", {"course_id": self.cid, "focus_id": user["id"]})
        remaining = self.get("/api/course", course_id=self.cid)["focus"]
        self.assertEqual(list(remaining), [user["id"]])
        self.assertEqual(remaining[user["id"]]["status"], "retracted")

    def test_focus_links_require_evidence_and_chapter_marks_have_worked_subtopics(self):
        from good_student.focus_suggestions import focus_cards
        pid, _ = self.prepare_package()
        state = self.app.state.service.store.read(self.cid)
        bundle = self.app.state.packages.read(self.cid, pid)
        chapter = bundle["chapters"][0]
        chapter["title"] = "第10章 栈"
        q = dict(bundle["practice"][0], id="unrelated", focus_title="按需分页与地址映射", question="什么是虚拟内存？",
                 answer="按需分页", explanation="通过地址映射访问所需内存。")
        bundle["practice"].append(q)
        chapter["questions"].append(q)
        emphasized = {"id": "hidden", "source_type": "teacher_explicit", "claim_type": "priority",
                      "topic_title": "缓存", "status": "active"}
        chapter_mark = {"id": "mine", "source_type": "user_designated", "topic_title": "第十章最重要",
                        "status": "active"}
        state["focus"] = {mark["id"]: mark for mark in (emphasized, chapter_mark)}
        cards = focus_cards(state, bundle, state["focus"].values())
        inferred = {f["topic_title"]: f for f in cards.values() if f["source_type"] == "agent_inferred"}
        self.assertNotIn("unrelated", inferred["连续入栈"]["question_ids"])
        self.assertEqual(inferred["按需分页与地址映射"]["question_ids"], ["unrelated"])
        self.assertEqual(len(cards["mine"]["subpoints"]), 3)
        self.assertTrue(all(part["method_steps"] and part["question_ids"] for part in cards["mine"]["subpoints"]))

    def test_deleted_focus_is_hidden_from_workbench_package_copies(self):
        user = self.post("/api/focus", {"course_id": self.cid, "title": "栈", "note": "优先练栈"})
        pid, _ = self.prepare_package()
        initial = self.get("/api/course", course_id=self.cid)
        self.assertEqual([item["id"] for item in initial["package"]["focus"]], [user["id"]])
        self.post("/api/focus-delete", {"course_id": self.cid, "focus_id": user["id"]})
        updated = self.get("/api/course", course_id=self.cid)
        self.assertEqual(updated["package"]["focus"], [])
        self.assertEqual(updated["preview"]["focus"], [])
        self.assertEqual(len(self.get("/api/package", course_id=self.cid, package_id=pid)["focus"]), 1)

    def test_partial_build_resume_from_ui_preserves_package_and_completed_chapter(self):
        old_pid, _ = self.prepare_package()
        manager, jobs = self.app.state.packages, self.app.state.jobs
        old_chapter = manager.read(self.cid, old_pid)["chapters"][0]
        job = self.post("/api/jobs", {"course_id": self.cid})
        sid = job["source_ids"][0]
        manifest = manager.create(self.cid, job, [
            {"id": "stack", "title": "栈", "source_ids": [sid], "question_count": 2},
            {"id": "next", "title": "待补充章节", "source_ids": [sid], "question_count": 1},
        ])
        pid = manifest["id"]
        manager.write_chapter(self.cid, pid, "stack", old_chapter)
        publication = manager.publish(self.cid, pid, partial=True)
        self.assertFalse(publication["review_only"])
        owned = jobs.claim(self.cid, job["id"], "partial-builder")
        jobs.update(self.cid, job["id"], owned["lease_token"], progress={"completed": 1, "total": 2})
        jobs.complete(self.cid, job["id"], owned["lease_token"], pid, partial=True)
        resumed = self.post("/api/jobs", {"course_id": self.cid,
                                         "settings": {"resume_job_id": job["id"]}})
        self.assertEqual(resumed["id"], job["id"])
        self.assertEqual(resumed["status"], "waiting_agent")
        self.assertEqual(resumed["package_id"], pid)
        self.assertEqual(resumed["source_ids"], job["source_ids"])
        self.assertEqual({k: resumed["progress"][k] for k in ("completed", "total")}, {"completed": 1, "total": 2})
        self.assertEqual(resumed["progress"]["percent"], 50)
        self.assertIsNone(resumed["progress"]["eta_seconds"])
        preview = self.get("/api/package", course_id=self.cid, package_id=pid, preview=True)
        self.assertEqual([chapter["id"] for chapter in preview["chapters"]], ["stack"])
        self.assertEqual(self.get("/api/package", course_id=self.cid)["manifest"]["id"], old_pid)

    def test_completed_partial_build_reports_source_review_without_losing_content(self):
        old_pid, _ = self.prepare_package()
        service, manager, jobs = self.app.state.service, self.app.state.packages, self.app.state.jobs
        old_package = manager.read(self.cid, old_pid)
        sid = old_package["chapters"][0]["source_ids"][0]
        with service.store.transaction(self.cid) as state:
            state["sources"][sid].update(status="partial", location_type="slide", filename="旧版课件.ppt")
        job = self.post("/api/jobs", {"course_id": self.cid})
        manifest = manager.create(self.cid, job, [{"id": "stack", "title": "栈", "source_ids": [sid], "question_count": 2}])
        pid = manifest["id"]
        manager.write_chapter(self.cid, pid, "stack", old_package["chapters"][0])
        manager.write_overview(self.cid, pid, old_package["overview"], old_package["mindmap"],
                               comparisons=old_package["comparisons"], comparison_note=old_package["manifest"].get("comparison_note"))
        self.assertTrue(manager.publish(self.cid, pid, partial=True)["review_only"])
        owned = jobs.claim(self.cid, job["id"], "review-builder")
        jobs.complete(self.cid, job["id"], owned["lease_token"], pid, partial=True)

        # A historical package without the persisted flag is classified identically.
        path = service.store.contained(self.cid, f"packages/{pid}/manifest.json")
        historical = manager._manifest(self.cid, pid)
        historical.pop("review_only")
        atomic_json(path, historical)
        course = self.get("/api/course", course_id=self.cid)
        entry = next(item for item in course["jobs"] if item["id"] == job["id"])
        self.assertTrue(entry["review_only"])
        self.assertEqual(entry["status"], "partial")
        self.assertEqual(entry["stage"], "章节已整理 · 资料待核对")
        self.assertEqual(course["preview"]["manifest"]["id"], pid)
        self.assertEqual(course["preview"]["manifest"]["status"], "partial")
        self.assertTrue(course["preview"]["manifest"]["review_only"])
        self.assertTrue(any("旧版课件" in warning for warning in course["preview"]["manifest"]["warnings"]))
        self.assertEqual(len(course["preview"]["practice"]), 2)
        self.assertEqual(course["package"]["manifest"]["id"], old_pid)
        resumed = self.post("/api/jobs", {"course_id": self.cid,
                                         "settings": {"resume_job_id": job["id"]}})
        self.assertTrue(resumed["reused"])
        self.assertTrue(resumed["review_only"])
        self.assertEqual(jobs.read(self.cid, job["id"])["status"], "partial")

    def test_export_download_and_cross_course_file_boundary(self):
        pid, _ = self.prepare_package()
        exported = self.post("/api/export", {"course_id": self.cid, "package_id": pid})
        download = self.client.get(exported["download_url"])
        self.assertEqual(download.status_code, 200)
        with zipfile.ZipFile(BytesIO(download.content)) as archive:
            self.assertIn("overview.md", archive.namelist())
            self.assertIn("chapters/stack.md", archive.namelist())
            self.assertIn("practice.md", archive.namelist())
        relative = Path(exported["directory"]).relative_to(self.app.state.service.store.course_dir(self.cid)).as_posix()
        denied = [
            {"course_id": self.cid, "path": "state.json"},
            {"course_id": self.cid, "path": "exports/../../outside.txt"},
            {"course_id": self.other, "path": f"{relative}/复习资料.zip"},
            {"course_id": self.cid, "path": str(self.source)},
        ]
        for params in denied:
            self.assertEqual(self.client.get("/api/download", params=params).status_code, 400)

    def test_browser_file_selection_archives_only_to_local_workspace(self):
        raw = '这是浏览器选择后保存在本地的课程资料。'.encode('utf-8')
        response = self.client.post('/api/upload', params={'course_id': self.cid, 'filename': '选择的资料.md'},
                                    content=raw, headers={'content-type': 'application/octet-stream'})
        self.assertEqual(response.status_code, 200, response.text)
        saved = response.json()['data']
        self.assertEqual(Path(saved['path']).read_bytes(), raw)
        self.assertTrue(Path(saved['path']).resolve().is_relative_to(self.data.resolve()))
        self.assertFalse(self.app.state.service.store.read(self.cid)['sources'])
        unsupported = self.client.post('/api/upload', params={'course_id': self.cid, 'filename': 'bad.exe'}, content=b'x')
        self.assertEqual(unsupported.status_code, 400)
        empty = self.client.post('/api/upload', params={'course_id': self.cid, 'filename': 'empty.md'}, content=b'')
        self.assertEqual(empty.status_code, 400)


if __name__ == "__main__":
    unittest.main()
