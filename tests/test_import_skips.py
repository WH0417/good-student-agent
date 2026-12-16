"""Ignored paths must never reach indexing, extraction or task context."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from good_student import code_library, ingest
from good_student.workbench import create_app


class ImportSkipTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.project = self.base / 'project'
        self.app = create_app(self.base / 'data', 'token', test_mode=True)
        self.client = TestClient(self.app, headers={'X-Session-Token': 'token'})
        self.addCleanup(self.client.close)
        self.service = self.app.state.service
        self.store = self.service.store
        self.cid = self.store.create('课程', 'high')['course']['id']
        self.lesson = self.file('课件.md', '# 第一章\n认识进程')
        self.good = self.file('src/Main.java')
        self.blocked = [self.file(name) for name in (
            'node_modules/a.js', '.git/hooks/run.sh', 'target/test.java', 'settings.py',
            'src/.env.py', 'scripts/config/config.py', 'a.min.js')]

    def file(self, name, contents='class Main {}'):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding='utf-8')
        return path

    def post(self, path, **values):
        res = self.client.post(path, json={'course_id': self.cid, **values})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()['data']

    def submit(self, files, **settings):
        return self.post('/api/jobs', files=list(map(str, files)), settings=settings)

    def test_report_paths_without_walking_ignored_trees(self):
        scan = self.client.post(
            '/api/scan', json={'path': str(self.project), 'include_skipped': True}).json()['data']
        self.assertEqual({Path(row['path']) for row in scan['files']}, {self.lesson, self.good})
        omitted = {row['name']: row['reason'] for row in scan['skipped']}
        self.assertEqual(omitted['node_modules/'], '依赖目录')
        self.assertEqual(omitted['.git/'], '隐藏目录或文件')
        self.assertEqual(omitted['target/'], '编译或构建产物')
        self.assertEqual(omitted['settings.py'], '敏感配置文件')
        self.assertEqual(omitted['scripts/config/'], '敏感配置文件')
        self.assertNotIn('node_modules/a.js', omitted)

    def test_full_build_only_validated_inputs_survive(self):
        files = self.blocked + [self.lesson, self.good]
        with patch.object(ingest, 'identify', wraps=ingest.identify) as identify:
            job = self.submit(files, code_mode='full', file_kinds={str(p): 'auto' for p in files})
        self.assertEqual({row.args[0] for row in identify.call_args_list}, {self.lesson, self.good})
        self.assertEqual({entry['path'] for entry in job['skipped']}, set(map(str, self.blocked)))
        stored = self.app.state.jobs.read(self.cid, job['id'])
        self.assertEqual(len(stored['source_ids']), 2)
        self.assertNotIn('skipped', stored)
        self.assertNotIn('settings.py', json.dumps(stored))
        self.assertEqual(len(code_library.read(self.store, self.cid)['files']), 1)

    def test_mixed_native_and_staged_files_and_ignored_upload(self):
        def upload(name):
            r = self.client.post('/api/upload', params={'course_id': self.cid, 'filename': Path(name).name,
                                'relative_path': name}, content=b'print(2)')
            return r.json()['data']
        blocked = upload('demo/keys/private.py')
        self.assertEqual(blocked['skipped'][0]['name'], 'demo/keys/private.py')
        self.assertFalse((self.store.root / '.workbench/imports').exists())
        staged = upload('demo/src/test.py')
        job = self.submit([self.good, Path(staged['path']), self.blocked[0]], code_mode='reference')
        self.assertEqual(job['indexed'], 2)
        self.assertEqual(len(job['skipped']), 1)
        self.assertEqual(self.store.read(self.cid)['sources'], {})

    def test_no_fallback_or_job_when_all_inputs_filtered(self):
        self.service.import_material(self.cid, self.lesson, 'material')
        before = self.store.read(self.cid)
        job = self.submit(self.blocked, code_mode='full')
        self.assertEqual(job['kind'], 'skipped')
        self.assertEqual(len(job['skipped']), len(self.blocked))
        self.assertEqual(self.app.state.jobs.list(self.cid), [])
        self.assertEqual(before, self.store.read(self.cid))
        self.assertFalse((self.store.course_dir(self.cid) / 'code-library.json').exists())

    def test_index_and_reregister_ignore_bad_entries(self):
        missing = self.file('src/other.py', 'print(2)')
        skipped = []
        _, keys = code_library.register(self.store, self.cid, [self.good, missing, *self.blocked],
                                        'on_demand', skipped=skipped)
        self.assertEqual(len(keys), 2)
        self.assertEqual(len(skipped), len(self.blocked))
        missing.unlink()
        job = self.submit([], code_mode='full', code_keys=keys)
        self.assertEqual(len(job['source_ids']), 1)
        self.assertIn('other.py', job['skipped'][0]['name'])
        self.assertEqual(len(self.app.state.jobs.list(self.cid)), 1)

    def test_active_build_does_not_swallow_an_index_only_submission(self):
        existing = self.submit([self.lesson])
        second = self.submit([self.good, self.file('.cache/readme.md')], code_mode='reference')
        self.assertEqual(second['kind'], 'code_index')
        self.assertEqual(second['indexed'], 1)
        self.assertEqual(second['skipped'][0]['reason'], '隐藏目录或文件')
        self.assertEqual([j['id'] for j in self.app.state.jobs.list(self.cid)], [existing['id']])
