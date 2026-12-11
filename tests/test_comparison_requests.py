import json
from pathlib import Path
import tempfile
import unittest

from good_student.comparison_requests import comparison_items
from good_student.jobs import JobManager
from good_student.packages import PackageManager
from good_student.service import StudentService
from good_student.storage import DataError, atomic_json
from good_student.workbench import create_job
from good_student.workbench_cli import dispatch, parser


class ComparisonRequestsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = StudentService(self.root)
        self.cid = self.service.store.create('期末课', 'pass')['course']['id']
        self.jobs = JobManager(self.service)
        self.packages = PackageManager(self.service)
        lesson = self.root / '课件.md'
        lesson.write_text('栈后进先出，队列先进先出。', encoding='utf-8')
        self.sid = self.service.import_material(self.cid, lesson, 'material')['source']['id']
        self.pack = self.packages.create(self.cid, {'course_id': self.cid, 'source_ids': [self.sid],
            'settings': {'exam_exclusions': '链表实现'}}, [{'id': 'ch1', 'title': '顺序', 'source_ids': [self.sid]}])
        self.row = {'id': 'order', 'title': '取出次序', 'summary': '同样先放入甲再放入乙，取出顺序不同。',
                    'concepts': ['栈', '队列'], 'rows': [{'dimension': '第一次取出', 'values': ['乙', '甲']}],
                    'source_refs': [{'source_id': self.sid, 'locator': {'text_block': 1}}]}

    def queue(self, action, request, target=None):
        settings = {'package_id': self.pack['id'], 'comparison_action': action}
        if target is not None:
            settings['comparison_id'] = target
        return create_job(self.service, self.jobs,
                          {'course_id': self.cid, 'kind': 'question', 'request': request, 'settings': settings})

    def run_cli(self, job, command, *args):
        return dispatch(parser().parse_args(['--data-dir', str(self.root), command,
            '--course', self.cid, '--job', job['id'], *args]))

    def respond(self, job, token, result):
        path = self.root / 'reply.txt'
        path.write_text(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False), encoding='utf-8')
        return self.run_cli(job, 'respond', '--lease', token, '--file', str(path))

    def test_scoped_generate_ask_and_revision_with_stale_writer(self):
        with self.assertRaisesRegex(DataError, '首轮'):
            self.queue('generate', '补一张对比表')
        # Older published packages have neither a comparison readiness field nor a base list.
        manifest = dict(self.pack, status='complete')
        del manifest['comparisons_ready']
        directory = self.packages._directory(self.cid, self.pack['id'])
        atomic_json(directory / 'manifest.json', manifest)
        extra = self.root / '其他班.md'
        extra.write_text('另一门课的内容', encoding='utf-8')
        self.service.import_material(self.cid, extra, 'material')
        build = self.queue('generate', '补一张对比表')
        self.assertEqual(build['source_ids'], [self.sid])
        self.assertEqual(self.queue('generate', '补一张对比表')['id'], build['id'])
        claim = lambda job: self.jobs.claim(self.cid, job['id'], 'worker')['lease_token']
        self.respond(build, claim(build), {'text': '已补取出次序对比。', 'comparisons': [self.row]})
        ask = self.queue('ask', '如果先后放入两个元素？', 'order')
        context = self.run_cli(ask, 'context', '--compact')
        self.assertEqual(context['target']['id'], 'order')
        self.assertEqual(context['exam_exclusions'], '链表实现')
        reply = self.respond(ask, claim(ask), '先放入的元素在队列中先被取出。')
        self.assertEqual(reply['comparison_id'], 'order')
        edit = self.queue('revise', '把例子补到表下', 'order')
        stale = self.queue('revise', '加一道辨析题', 'order')
        old = self.run_cli(stale, 'context')['base_version']
        current = self.run_cli(edit, 'context')
        self.assertIn(reply['text'], [note['text'] for note in current['previous']])
        self.respond(edit, claim(edit), {'text': '已补例子。', 'base_version': old,
            'comparisons': [{**self.row, 'example': '甲先排队，甲先出队。'}]})
        stale_token = claim(stale)
        with self.assertRaisesRegex(DataError, '版本已变化'):
            self.respond(stale, stale_token, {'text': '修改表格。', 'base_version': old, 'comparisons': [self.row]})
        self.assertEqual(comparison_items(self.packages, self.cid, self.pack)[0]['example'], '甲先排队，甲先出队。')
        self.assertEqual(self.packages.read(self.cid, self.pack['id'])['comparisons'][0]['example'], '甲先排队，甲先出队。')
        self.assertEqual(self.jobs.read(self.cid, stale['id'])['status'], 'running')
        with self.assertRaises(DataError):
            self.queue('ask', '问另一包的条目', 'missing')
        no_evidence = self.queue('generate', '对比本章与课程外的例子')
        event = self.respond(no_evidence, claim(no_evidence), {
            'text': '选中的资料只给出了本章定义，没有第二个例子。', 'insufficient_evidence': True, 'comparisons': []})
        self.assertEqual(event['updated_comparison_ids'], [])
        self.assertEqual(len(self.packages.read(self.cid, self.pack['id'])['comparisons']), 1)
