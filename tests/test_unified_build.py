"""One submission prepares the selected materials and all applicable modules."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from good_student.consents import ConsentManager
from good_student.jobs import JobManager
from good_student.build_workflow import reconcile_build
from good_student.media_jobs import needs_recognition, run_media_job
from good_student.runner import AutoRunner
from good_student.service import StudentService
from good_student.storage import atomic_json
from good_student.workbench import create_job
from good_student.workbench_cli import dispatch, parser


class UnifiedBuildTest(unittest.TestCase):
    def test_each_selected_deck_has_a_job_and_inherits_the_build_authorization(self):
        with TemporaryDirectory() as temp:
            service = StudentService(temp)
            cid = service.store.create('测试', 'pass')['course']['id']
            jobs = JobManager(service)
            ids = ['src_first', 'src_second', 'src_blocked', 'src_excluded']
            with service.store.transaction(cid) as state:
                for sid in ids:
                    pages = [] if sid == 'src_blocked' else [{'number': 1, 'text': '本章示例'}]
                    state['sources'][sid] = {'id': sid, 'filename': sid + '.pptx', 'kind': 'material',
                                             'status': 'complete' if pages else 'failed', 'sha256': sid,
                                             'pages': pages}
            # Simulate an older build that already marked its module schedule
            # complete but never gave the workbench a child for either deck.
            build = jobs.create(cid, ids[:3], kind='build')
            plan = service.store.contained(cid, f"jobs/{build['id']}/modules.json")
            atomic_json(plan, {'media_job_id': None, 'scheduled': True})
            renewed = create_job(service, jobs, {'course_id': cid, 'source_ids': [ids[3]]})
            self.assertEqual(renewed['id'], build['id'])
            self.assertEqual(renewed['source_ids'], ids[:3])
            children = [job for job in jobs.list(cid) if job['kind'] == 'slide_explain']
            self.assertEqual({job['source_ids'][0] for job in children}, set(ids[:2]))
            consents = ConsentManager(service)
            self.assertTrue(all(not consents.check(job) for job in children))
            consents.grant(cid, build['id'])
            self.assertTrue(all(consents.check(job) for job in children))
            self.assertIsNone(reconcile_build(service, jobs, build))
            self.assertEqual(len([job for job in jobs.list(cid) if job['kind'] == 'slide_explain']), 2)

    def test_pass_mode_build_prepares_only_its_frozen_scope_from_one_submission(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            service = StudentService(root / 'data')
            cid = service.store.create('数据结构', 'pass')['course']['id']
            jobs = JobManager(service)

            def source(name, kind, content):
                path = root / name
                path.write_bytes(content.encode('utf-8'))
                return service.import_material(cid, path, kind, auto_process=False)['source']['id']

            deck = source('第1章 课件.pdf', 'material', 'deck')
            notes = source('课堂笔记.jpg', 'material', 'image')
            source('第2章 课件.pdf', 'material', 'excluded deck')
            exam = source('往年卷.md', 'exam', '一、选择题（共1题，共2分）\n'
                          '第1题：栈采用哪种顺序？\nA. 后进先出\nB. 先进先出\n答案：A')
            payload = {'course_id': cid, 'source_ids': [deck, notes, exam], 'study_locale': 'en'}
            with patch('good_student.ocr.process_document') as ocr:
                build = create_job(service, jobs, payload)
                ocr.assert_not_called()
                self.assertEqual(build['mode'], 'pass')
                self.assertEqual(build['generation_mode'], 'high')
                self.assertEqual({j['kind'] for j in jobs.list(cid)}, {'build', 'media'})
                ConsentManager(service).grant(cid, build['id'])
                self.assertIsNone(AutoRunner(service)._pending())

                def recognize(path, work, **kwargs):
                    text = '【重点】后进先出' if path.suffix == '.jpg' else '栈在顶端插入和删除。'
                    return {'status': 'complete', 'pages': [{'number': 1, 'text': text}],
                            'segments': [{'text': text, 'locator': {'page': 1, 'paragraph': 1}}]}

                ocr.side_effect = recognize
                params = ['--data-dir', str(service.store.root)]
                dispatch(parser().parse_args(params + ['claim', '--course', cid, '--job', build['id'],
                                                        '--worker', 'test-agent']))
                self.assertEqual(ocr.call_count, 2)
            children = {j['kind']: j for j in jobs.list(cid) if j['id'] != build['id']}
            self.assertEqual(set(children), {'media', 'slides', 'slide_explain', 'paper'})
            self.assertEqual(children['media']['status'], 'completed')
            self.assertEqual(children['slides']['status'], 'completed')
            self.assertEqual(children['slide_explain']['source_ids'], [deck])
            self.assertEqual(children['slide_explain']['settings']['study_locale'], 'en')
            self.assertEqual(children['paper']['settings']['exam_source_id'], exam)
            self.assertTrue(all(j['settings']['parent_build_id'] == build['id'] for j in children.values()))
            self.assertTrue(all(ConsentManager(service).check(j) for j in children.values()))
            context = dispatch(parser().parse_args(params + ['context', '--course', cid, '--job', build['id'],
                                                              '--compact']))
            self.assertEqual([c['source_id'] for c in context['handwritten_clues']], [notes])
            # Duplicate submissions and changing only the reading view create no additional work.
            snapshot = {j['id'] for j in jobs.list(cid)}
            service.set_mode(cid, 'high')
            self.assertTrue(create_job(service, jobs, payload)['reused'])
            self.assertEqual({j['id'] for j in jobs.list(cid)}, snapshot)

    def test_cli_can_plan_slide_batch_locally_without_granting_codex_consent(self):
        with TemporaryDirectory() as temp:
            service = StudentService(temp)
            cid = service.store.create('测试', 'pass')['course']['id']
            sid = 'src_deck'
            with service.store.transaction(cid) as state:
                state['sources'][sid] = {'id': sid, 'filename': '课件.pptx', 'kind': 'material', 'status': 'complete',
                                         'sha256': 'deck-fixture', 'pages': [{'number': 1, 'text': '本章示例'}]}
            args = ['--data-dir', temp, 'job-create', '--course', cid, '--kind', 'slide_batch', '--source', sid]
            result = dispatch(parser().parse_args(args))
            self.assertEqual(result['status'], 'completed')
            child, = [job for job in JobManager(service).list(cid) if job['kind'] == 'slide_explain']
            self.assertFalse(ConsentManager(service).check(child))
            self.assertEqual(child['source_ids'], [sid])

    def test_partial_text_is_reused_unless_a_page_or_time_range_failed(self):
        source = {'status': 'partial', 'segments': [{'text': '已保存'}],
                  'page_results': [{'page': 1, 'status': 'complete'}, {'page': 2, 'status': 'partial'}]}
        self.assertFalse(needs_recognition(source))
        source['page_results'].append({'page': 3, 'status': 'pending'})
        self.assertTrue(needs_recognition(source))
        self.assertTrue(needs_recognition({'status': 'partial', 'segments': ['saved'], 'failed_ranges': [[2, 4]]}))

    def test_explicit_retry_can_discover_a_deck_after_failed_ocr(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            service = StudentService(root / 'data')
            cid = service.store.create('测试')['course']['id']
            jobs = JobManager(service)
            path = root / '第1章课件.pdf'
            path.write_bytes(b'deck fixture')
            build = create_job(service, jobs, {'course_id': cid, 'files': [str(path)]})
            args = parser().parse_args(['--data-dir', str(service.store.root), 'claim', '--course', cid,
                                        '--job', build['id'], '--worker', 'test-agent'])
            self.assertEqual(build['mode'], 'high')
            with patch('good_student.ocr.process_document', return_value={'status': 'failed',
                       'pages': [], 'segments': [], 'warnings': ['OCR 暂不可用']}):
                claimed = dispatch(args)
            media, = [j for j in jobs.list(cid) if j['kind'] == 'media']
            self.assertEqual(media['status'], 'failed')
            jobs.update(cid, build['id'], claimed['lease_token'], status='failed', error='尚无可用页')
            create_job(service, jobs, {'course_id': cid, 'settings': {'resume_job_id': build['id']}})
            self.assertEqual(jobs.read(cid, media['id'])['status'], 'waiting_agent')
            output = {'status': 'complete', 'pages': [{'number': 1, 'text': '第1章 栈'}],
                      'segments': [{'text': '第1章 栈', 'locator': {'page': 1}}]}
            with patch('good_student.ocr.process_document', return_value=output):
                dispatch(args)
            self.assertEqual(jobs.read(cid, media['id'])['status'], 'completed')
            self.assertEqual({j['kind'] for j in jobs.list(cid)}, {'build', 'media', 'slides', 'slide_explain'})

    def test_cancelling_the_chapter_job_does_not_cancel_selected_slide_modules(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            service = StudentService(root / 'data')
            cid = service.store.create('测试', 'pass')['course']['id']
            jobs = JobManager(service)
            path = root / '课件.pdf'
            path.write_bytes(b'deck fixture')
            build = create_job(service, jobs, {'course_id': cid, 'files': [str(path)]})
            media, = [j for j in jobs.list(cid) if j['kind'] == 'media']
            jobs.cancel(cid, build['id'])
            output = {'status': 'complete', 'pages': [{'number': 1, 'text': '第1页'}],
                      'segments': [{'text': '第1页', 'locator': {'page': 1}}]}
            with patch('good_student.ocr.process_document', return_value=output):
                run_media_job(service, jobs, media, Event())
            reconcile_build(service, jobs, build)
            self.assertEqual(jobs.read(cid, build['id'])['status'], 'cancelled')
            self.assertEqual({j['kind'] for j in jobs.list(cid)}, {'build', 'media', 'slides', 'slide_explain'})
