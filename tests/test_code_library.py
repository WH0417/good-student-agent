"""The catalogue and a lesson use isolated data and no live model."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from good_student import code_library, ingest
from good_student.consents import ConsentManager
from good_student.jobs import JobManager
from good_student.packages import PackageManager
from good_student.service import StudentService
from good_student.storage import DataError
from good_student.workbench import create_job, scan_directory
from good_student.workbench_cli import dispatch, parser


class LibraryTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / 'data'
        self.service = StudentService(self.data)
        self.store = self.service.store
        self.cid = self.store.create('代码测试', 'pass')['course']['id']
        self.jobs = JobManager(self.service)
        self.source = self.root / 'word_count.py'
        self.source.write_text('from utils import twice\n\ndef count(x):\n    return twice(x)\n', encoding='utf8')
        self.helper = self.root / 'utils.py'
        self.helper.write_text('def twice(x):\n    return 2 * x\n', encoding='utf8')

    def submit(self, *files, kind='build', **settings):
        return create_job(self.service, self.jobs, dict(course_id=self.cid, files=list(map(str, files)),
                                                       kind=kind, settings=settings))

    def run_cli(self, command, *options):
        args = ['--data-dir', self.data, command, '--course', self.cid, '--job', self.job['id'], *options]
        return dispatch(parser().parse_args(list(map(str, args))))

    def view(self, bundle=None):
        return code_library.view(self.store, self.cid, self.jobs.list(self.cid), bundle)

    def test_index_and_matching_do_not_open_any_code(self):
        root = self.root / 'project'
        root.mkdir()
        for i in range(213):
            (root / f'lab_{i}.py').write_bytes(b'not python')
        (root / 'settings.py').write_bytes(b'private')
        with patch.object(ingest, 'identify', side_effect=AssertionError):
            paths = [row['path'] for row in scan_directory(root)]
            job = self.submit(*paths)
            self.assertEqual(job['kind'], 'code_index')
            self.assertEqual(job['indexed'], 213)
            self.assertEqual(self.view()['mode'], 'reference')
            self.submit(self.source, code_mode='on_demand')
            result = self.view({'chapters': [{'id':'c1','title':'WordCount 案例'}, {'id':'c2','title':'Hive'}]})
            self.assertEqual(result['files'][-1]['chapter_ids'], ['c1'])
        self.assertEqual(self.jobs.list(self.cid), [])
        self.assertFalse(self.store.read(self.cid)['sources'])

    def test_mixed_no_code_in_build(self):
        material = self.root / 'lecture.md'
        material.write_text('# 课件\n词频统计依靠键值对求和。', encoding='utf8')
        job = self.submit(self.source, material, code_mode='on_demand',
                          file_kinds={str(self.source):'code', str(material):'material'})
        self.assertEqual(len(job['source_ids']), 1)
        self.assertNotIn(self.source.name, json.dumps(job))
        self.assertNotIn('classroom_enabled', job['settings'])
        other = self.submit(self.helper)
        self.assertEqual(other['kind'], 'code_index')
        self.assertEqual(len(self.view()['files']), 2)
        self.assertEqual(self.view()['mode'], 'on_demand')

    def test_notebook_preview_and_scope(self):
        notebook = self.root / 'demo.ipynb'
        notebook.write_text(json.dumps({'cells':[{'cell_type':'markdown','source':'Intro'},
                                      {'cell_type':'code','source':'print(1)','outputs':['SENSITIVE']}]}))
        key = self.submit(notebook)['code_keys'][0]
        doc = code_library.preview(self.store, self.cid, key)
        self.assertEqual(doc['pages'][1]['number'], 2)
        self.assertNotIn('SENSITIVE', json.dumps(doc))
        with self.assertRaises(DataError):
            code_library.preview(self.store, self.cid, str(self.source))
        with self.assertRaises(DataError):
            self.submit(kind='code_lesson', code_key=key, dependencies=['x'] * 4)
        with self.assertRaises(DataError):
            self.submit(kind='code_lesson', code_key=key, dependencies=[key])
        notebook.unlink()
        with self.assertRaises(DataError):
            code_library.preview(self.store, self.cid, key)

    def test_on_request_only_and_reuse(self):
        key, dep = self.submit(self.source, self.helper, code_mode='on_demand')['code_keys']
        self.assertEqual(code_library.preview(self.store, self.cid, key)['dependencies'], [dep])
        self.assertFalse(self.store.read(self.cid)['sources'])
        self.job = self.submit(kind='code_lesson', code_key=key)
        consents = ConsentManager(self.service)
        self.assertFalse(consents.check(self.job))
        consents.grant(self.cid, self.job['id'])
        self.assertTrue(consents.check(self.job))
        self.assertEqual(len(self.job['source_ids']), 1)
        self.assertTrue(self.submit(kind='code_lesson', code_key=key)['reused'])
        self.assertEqual(self.view()['files'][0]['active_job'], self.job['id'])
        lease = self.run_cli('claim', '--worker', 'test')['lease_token']
        batch = self.run_cli('context', '--compact')['classroom']
        self.assertTrue(batch['incremental'])
        self.assertNotIn('return 2 * x', json.dumps(batch))
        rows = [{'id': i['id'], 'action': 'keep', 'text':'调用 twice 返回两倍。', 'brief':'取两倍',
                 'conditions':'假定 twice 已定义', 'pitfall':'注意返回值'} for i in batch['reviews_needed']]
        f = self.root / 'lesson.json'
        f.write_text(json.dumps({'reviews':rows,'questions':[{'item_id':rows[-1]['id'],
            'question':'若 twice 将输入翻倍，输入 3 返回什么？','answer':'6','explanation':'3 乘以 2。','code_type':'output'}]}))
        result = self.run_cli('classroom-save', '--lease', lease, '--file', f)
        self.assertEqual(result['status'], 'completed')
        self.assertFalse(PackageManager(self.service).selected_manifest(self.cid))
        lesson = self.view()['files'][0]
        self.assertEqual(lesson['lesson']['questions'][0]['answer'], '6')
        self.assertEqual(code_library.question_item(self.store, self.cid, {'code_id':rows[-1]['id']},
                                                   self.job['source_ids'])['brief'], '取两倍')
        self.assertTrue(self.submit(kind='code_lesson', code_key=key)['reused'])
        self.source.write_text('def other(x):\n    return x\n', encoding='utf8')
        self.assertTrue(self.view()['files'][0]['stale'])
        changed = self.submit(kind='code_lesson', code_key=key)
        self.assertFalse(consents.check(changed))
        self.assertNotEqual(changed['source_ids'], self.job['source_ids'])
        self.jobs.cancel(self.cid, changed['id'])
        self.assertTrue(self.view()['files'][0]['lesson'])
        self.source.write_text('from utils import twice\n\ndef count(x):\n    return twice(x)\n', encoding='utf8')
        self.assertTrue(self.submit(kind='code_lesson', code_key=key)['reused'])
        self.assertFalse(self.view()['files'][0]['stale'])
        self.source.unlink()
        self.assertTrue(self.view()['files'][0]['missing'])

    def test_explicit_dependency_and_full(self):
        key, dep = self.submit(self.source, self.helper)['code_keys']
        job = self.submit(kind='code_lesson', code_key=key, dependencies=[dep])
        self.assertEqual(len(job['source_ids']), 2)
        self.jobs.cancel(self.cid, job['id'])
        job = self.submit(code_mode='full', code_keys=[key])
        self.assertEqual(len(job['source_ids']), 1)
        self.assertTrue(job['settings']['classroom_enabled'])
        self.assertEqual(self.view()['mode'], 'full')
