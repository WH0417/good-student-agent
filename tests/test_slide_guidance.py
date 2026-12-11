"""Topic-based slide lessons, omissions and migration of earlier notes."""

import json
from tempfile import TemporaryDirectory
import unittest

from good_student.jobs import JobManager
from good_student.service import StudentService
from good_student.slide_analysis import _lesson_content, deck_identity, guidance_path
from good_student.slide_guidance import deck_context, queue_slide_explanation, save_guided_deck
from good_student.storage import DataError, atomic_json


class SlideGuidanceTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.svc = StudentService(temp.name)
        self.cid = self.svc.store.create('采集', 'high')['course']['id']
        self.jobs = JobManager(self.svc)
        self.sid = 'src_input'
        self.source = {'id': self.sid, 'sha256': 'fixture', 'filename': '采集.pptx',
                       'kind': 'material', 'status': 'complete', 'pages': [
                           {'number': 1, 'text': '采集课程封面'},
                           {'number': 2, 'text': '采集器主动\n请求数据源。'},
                           {'number': 3, 'text': '数据源主动发送给采集器。'}]}
        with self.svc.store.transaction(self.cid) as state:
            state['sources'][self.sid] = self.source
        self.job = self.jobs.create(self.cid, [self.sid], kind='slide_explain')
        self.skip = {'start': 1, 'end': 1, 'reason': '课程封面，原页只有标题。'}
        self.lesson = {'start': 2, 'end': 3, 'title': '谁先开口？',
                       'text': '让气象站每分钟询问温度计一次，是拉。若温度计在读数变化时主动报告，就是推；判断只看谁发起通信。'}

    def save(self, guided, skipped=()):
        return save_guided_deck(self.svc, self.job, {'guided': guided, 'skipped': list(skipped)})

    def test_exam_scope_keeps_separate_completed_lessons_and_drafts(self):
        from good_student.slide_generation import batch_prompt, remaining_source
        from good_student.slide_guidance import slide_coverage

        self.save([self.lesson], [self.skip])
        rule = '采集器推拉模式不考'
        with self.svc.store.transaction(self.cid) as state:
            state['course']['exam_exclusions'] = rule
        scoped = queue_slide_explanation(self.svc, self.jobs, self.cid, [self.sid])
        self.assertNotEqual(scoped.get('status'), 'completed')
        self.assertEqual(scoped['settings']['exam_exclusions'], rule)
        self.assertEqual(remaining_source(self.svc, scoped)[1], set())
        self.assertIn(rule, batch_prompt('采集.pptx', '简体中文', [(2, '测试')], rule))
        save_guided_deck(self.svc, scoped, {'guided': [], 'skipped': [self.skip]}, partial=True)
        self.assertEqual(remaining_source(self.svc, scoped)[1], {1})
        self.assertEqual(deck_context(self.svc, self.job)['remaining_pages'], [])
        omitted = {'start': 2, 'end': 3, 'reason': '本次不考推拉模式。'}
        save_guided_deck(self.svc, scoped, {'guided': [], 'skipped': [omitted]}, partial=True)
        self.assertEqual(_lesson_content(self.svc, self.cid, self.source, rule)['skipped'], [self.skip, omitted])
        self.assertEqual(_lesson_content(self.svc, self.cid, self.source)['guided'], [self.lesson])
        self.assertEqual(slide_coverage(self.svc, self.svc.store.read(self.cid), self.jobs.list(self.cid))['completed'], 1)

    def test_consecutive_pages_share_a_lesson_and_the_cover_is_accounted_for(self):
        self.assertEqual(self.save([self.lesson], [self.skip])['skipped_pages'], 1)
        view = _lesson_content(self.svc, self.cid, self.source)
        self.assertEqual(view, {'guided': [self.lesson], 'skipped': [self.skip], 'guidance_ready': True})
        with self.assertRaisesRegex(DataError, '缺少去向'):
            self.save([self.lesson])
        with self.assertRaisesRegex(DataError, '重叠'):
            self.save([self.lesson], [{**self.skip, 'end': 2}])
        self.assertEqual(_lesson_content(self.svc, self.cid, self.source), view)

    def test_wrapped_copies_are_rejected_but_explanations_can_quote_a_definition(self):
        copied = {**self.lesson, 'text': '- 要点 · 采集器主动请求数据源。\n- 步骤 · 数据源主动发送给采集器。'}
        with self.assertRaisesRegex(DataError, '课件摘录'):
            self.save([copied], [self.skip])
        quoting = {**self.lesson, 'text': '“采集器主动请求数据源。”\n' + self.lesson['text']}
        self.save([quoting], [self.skip])
        path = guidance_path(self.svc, self.cid, self.sid)
        previous = {'identity': deck_identity(self.source), 'guided': [copied, self.lesson]}
        atomic_json(path, previous)
        view = _lesson_content(self.svc, self.cid, self.source)
        self.assertFalse(view['guidance_ready'])
        self.assertEqual(view['guided'], [self.lesson])
        self.jobs.cancel(self.cid, self.job['id'])
        replacement = queue_slide_explanation(self.svc, self.jobs, self.cid, [self.sid])
        self.assertEqual(replacement['status'], 'queued')
        save_guided_deck(self.svc, replacement, {'guided': [self.lesson], 'skipped': [self.skip]})
        self.assertEqual(json.loads(path.with_name('slide_guidance_legacy.json').read_text('utf-8')), previous)

    def test_context_continues_at_a_character_offset_without_losing_the_tail(self):
        with self.svc.store.transaction(self.cid) as state:
            state['sources'][self.sid]['pages'][1]['text'] = 'A' * 1300 + '读数由设备推送'
        page = deck_context(self.svc, self.job, 1, 1)['pages'][0]
        self.assertTrue(page['truncated'])
        tail = deck_context(self.svc, self.job, 1, 1, page['next_offset'])['pages'][0]
        self.assertEqual((tail['number'], tail['text'], tail['truncated']), (2, '读数由设备推送', False))

    def test_code_fence_label_does_not_turn_copied_code_into_an_explanation(self):
        command = 'SELECT COUNT(*)\nFROM readings;'
        with self.svc.store.transaction(self.cid) as state:
            state['sources'][self.sid]['pages'][1]['text'] = command
        block = f'```sql\n{command}\n```'
        code_only = {**self.lesson, 'text': block}
        with self.assertRaisesRegex(DataError, '课件摘录'):
            self.save([code_only], [self.skip])
        worked = {**self.lesson, 'text': '1. 每次测温保存一条记录。\n2. 统计表中的行数。\n\n'
                                         + block + '\n\n示例中连续测温三次，所以结果是 3。'}
        self.save([worked], [self.skip])
        source = self.svc.store.read(self.cid)['sources'][self.sid]
        self.assertEqual(_lesson_content(self.svc, self.cid, source)['guided'], [worked])

    def test_partial_save_survives_failed_execution_and_only_requires_remaining_pages(self):
        from pathlib import Path
        from good_student.workbench_cli import dispatch, parser

        path = Path(self.svc.store.root) / 'batch.json'
        args = ['--data-dir', str(self.svc.store.root), 'slide-save', '--course', self.cid,
                '--job', self.job['id'], '--file', str(path), '--partial']
        def save_batch(lease, guided, skipped=()):
            atomic_json(path, {'guided': guided, 'skipped': list(skipped)})
            return dispatch(parser().parse_args([*args, '--lease', lease]))

        lease = self.jobs.claim(self.cid, self.job['id'], 'worker-1')['lease_token']
        first = save_batch(lease, [self.lesson])
        self.assertEqual(first['completed_pages'], 2)
        self.assertFalse(first['guidance_ready'])
        self.assertEqual(self.jobs.read(self.cid, self.job['id'])['status'], 'running')
        self.jobs.update(self.cid, self.job['id'], lease, status='failed', error='测试执行中断')
        self.assertEqual(_lesson_content(self.svc, self.cid, self.source)['guided'], [self.lesson])
        self.assertEqual(deck_context(self.svc, self.job)['remaining_pages'], [1])
        self.jobs.resume(self.cid, self.job['id'])
        retry = self.jobs.claim(self.cid, self.job['id'], 'worker-2')['lease_token']
        final = save_batch(retry, [], [self.skip])
        self.assertTrue(final['guidance_ready'])
        self.assertEqual(self.jobs.read(self.cid, self.job['id'])['status'], 'completed')
        self.assertEqual(deck_context(self.svc, self.job)['remaining_pages'], [])
