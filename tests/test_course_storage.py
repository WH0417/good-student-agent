"""Exercise lifecycle/cleanup APIs against fresh, isolated data directories."""
from pathlib import Path
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from good_student.storage import atomic_json
from good_student.workbench import create_app


class CourseStorageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / 'data'
        self.app = create_app(self.root, 'secret', test_mode=True)
        self.client = self.connect(self.app)
        self.service = self.app.state.service
        self.store = self.service.store
        self.cid, self.other = [self.store.create('操作系统', 'high')['course']['id'] for _ in range(2)]
        self.directory = self.store.course_dir(self.cid)
        self.original = self.base / '课件.md'
        self.raw = '# 操作系统\n进程调度和内存管理'.encode()
        self.original.write_bytes(self.raw)
        self.source = self.service.import_material(self.cid, self.original, 'material')['source']
        self.archive = self.directory / self.source['stored_path']
        self.cache = self.directory / 'processing' / self.source['id'] / 'context-v1.json'
        self.cache.parent.mkdir(parents=True)
        self.cache.write_bytes(b'cached')
        self.pack = self.directory / 'packages' / 'pkg_example' / 'study.json'
        self.pack.parent.mkdir(parents=True)
        self.pack.write_bytes(b'lesson')
        with self.store.transaction(self.cid) as state:
            state['progress']['lesson'] = {'status': 'read'}
            state['notes'].append({'text': '调度算法'})
        self.backup = self.root / 'reset-backups' / ('20261201-113355-' + self.cid)

    def connect(self, app):
        client = TestClient(app, headers={'X-Session-Token': 'secret'})
        self.addCleanup(client.close)
        return client

    def stage(self, cid, content):
        response = self.client.post('/api/upload', params={'course_id': cid, 'filename': self.original.name},
                                    content=content)
        self.assertEqual(response.status_code, 200, response.text)
        return Path(response.json()['data']['path'])

    def delete(self):
        payload = {'course_id': self.cid, 'name': '操作系统'}
        response = self.client.post('/api/courses/delete', json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        return {**payload, 'deleted_at': response.json()['data']['deleted_at']}

    def stats(self):
        response = self.client.get('/api/storage')
        self.assertEqual(response.status_code, 200, response.text)
        return next(item for item in response.json()['data']['courses'] if item['id'] == self.cid)

    def clean(self, *kinds):
        response = self.client.post('/api/storage/clean', json={'course_id': self.cid, 'kinds': kinds})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['data']['freed']

    def test_scoped_cleanup_protects_lessons_originals_progress_and_unsubmitted_files(self):
        other = self.stage(self.other, self.raw)
        staged = self.stage(self.cid, self.raw)
        pending = self.stage(self.cid, b'new lesson')
        saved = (self.directory / 'state.json').read_bytes()
        shutil.copytree(self.directory, self.backup)
        stats = self.stats()
        self.assertEqual(stats['staging'], len(self.raw))
        self.assertEqual(stats['cache'], 6)
        self.assertEqual(stats['packages'], 6)
        self.assertGreater(stats['backups'], 0)
        freed = self.clean('backups', 'cache', 'staging', 'duplicates')
        self.assertFalse(self.backup.exists())
        self.assertFalse(self.cache.exists())
        self.assertFalse(staged.exists())
        self.assertEqual(other.read_bytes(), self.raw)
        self.assertTrue(pending.exists())
        self.assertEqual(self.pack.read_bytes(), b'lesson')
        self.assertEqual(self.archive.read_bytes(), self.raw)
        self.assertEqual(self.original.read_bytes(), self.raw)
        self.assertEqual((self.directory / 'state.json').read_bytes(), saved)
        self.assertEqual(self.clean('cache', 'staging', 'backups', 'duplicates'), 0)
        self.assertGreaterEqual(freed, len(self.raw) + 6)
        self.assertLess(self.stats()['total'], stats['total'])

    def test_same_content_dedup_keeps_distinct_records_and_external_file_independent(self):
        duplicate = self.service.import_material(self.cid, self.original, 'summary')['source']
        second = self.directory / duplicate['stored_path']
        self.assertNotEqual(self.archive, second)
        self.assertTrue(self.archive.samefile(second))
        self.assertFalse(self.archive.samefile(self.original))
        self.assertEqual(self.stats()['sources'], len(self.raw))
        self.assertEqual(self.stats()['duplicates'], 0)
        # Emulate a course imported by an older release.
        second.unlink()
        second.write_bytes(self.raw)
        self.assertEqual(self.stats()['duplicates'], len(self.raw))
        self.assertEqual(self.clean('duplicates'), len(self.raw))
        self.assertTrue(self.archive.samefile(second))
        self.original.write_bytes(b'edited elsewhere')
        self.assertEqual(second.read_bytes(), self.raw)
        self.assertEqual(len(self.store.read(self.cid)['sources']), 2)
        second.unlink()
        second.write_bytes(b'mismatched archive')
        self.assertEqual(self.clean('duplicates'), 0)
        self.assertEqual(second.read_bytes(), b'mismatched archive')

    def test_shared_copy_counts_once_and_survives_deletion_of_either_course(self):
        other = self.service.import_material(self.other, self.original, 'material')['source']
        path = self.store.course_dir(self.other) / other['stored_path']
        self.assertTrue(path.samefile(self.archive))
        rows = self.client.get('/api/storage').json()['data']['courses']
        self.assertEqual(sum(row.get('shared', 0) for row in rows), len(self.raw))
        self.assertEqual(sum(row['duplicates'] for row in rows), 0)
        path.unlink()
        path.write_bytes(self.raw)
        rows = self.client.get('/api/storage').json()['data']['courses']
        self.assertEqual(sum(row['duplicates'] for row in rows), len(self.raw))
        target = next(row['id'] for row in rows if row['duplicates'])
        result = self.client.post('/api/storage/clean', json={'course_id': target, 'kinds': ['duplicates']})
        self.assertEqual(result.json()['data']['freed'], len(self.raw))
        self.assertTrue(path.samefile(self.archive))
        self.assertEqual(self.client.post('/api/courses/purge', json=self.delete()).status_code, 200)
        self.assertEqual(path.read_bytes(), self.raw)
        self.assertEqual(self.original.read_bytes(), self.raw)

    def test_no_hardlink_falls_back_to_copy(self):
        with patch.object(os, 'link', side_effect=OSError('unsupported')):
            duplicate = self.service.import_material(self.cid, self.original, 'summary')['source']
            self.assertEqual(self.clean('duplicates'), 0)
        self.assertEqual((self.directory / duplicate['stored_path']).read_bytes(), self.raw)

    def test_bad_requests_and_active_tasks_cannot_clean(self):
        for kinds in ([], ['cache', 'sources'], 'cache', ['packages'], ['../cache'], None):
            resp = self.client.post('/api/storage/clean', json={'course_id': self.cid, 'kinds': kinds})
            self.assertEqual(resp.status_code, 400)
        job = self.app.state.jobs.create(self.cid, [self.source['id']], kind='question')
        self.assertTrue(self.stats()['busy'])
        resp = self.client.post('/api/storage/clean', json={'course_id': self.cid, 'kinds': ['cache']})
        self.assertEqual(resp.status_code, 400)
        self.app.state.jobs.cancel(self.cid, job['id'])
        self.delete()
        self.assertTrue(self.stats()['deleted'])
        resp = self.client.post('/api/storage/clean', json={'course_id': self.cid, 'kinds': ['cache']})
        self.assertEqual(resp.status_code, 410)
        self.assertTrue(self.cache.exists())

    def test_purge_only_the_confirmed_deleted_course_and_owned_data(self):
        other = self.stage(self.other, self.raw)
        staged = self.stage(self.cid, b'no archive yet')
        shutil.copytree(self.directory, self.backup)
        defaults = self.root / '.workbench/defaults.json'
        atomic_json(defaults, {'course_id': self.cid, 'material_directory': str(self.base), 'mode': 'pass'})
        payload = self.delete()
        path = '/api/courses/purge'
        for bad in ({'course_id': self.cid}, {**payload, 'name': '别的课'},
                    {**payload, 'course_id': self.other}, {**payload, 'course_id': '../' + self.cid}):
            self.assertEqual(self.client.post(path, json=bad).status_code, 400)
        self.assertEqual(self.client.post(path, json=payload, headers={'X-Session-Token': 'invalid'}).status_code, 401)
        self.store.restore_course(self.cid)
        self.assertEqual(self.client.post(path, json=payload).status_code, 400)
        current = self.delete()
        self.assertEqual(self.client.post(path, json=payload).status_code, 400)
        self.assertTrue(self.pack.exists())
        reply = self.client.post(path, json=current)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertFalse(self.directory.exists())
        self.assertFalse(self.backup.exists())
        self.assertFalse(staged.exists())
        self.assertTrue(other.exists())
        self.assertEqual(self.original.read_bytes(), self.raw)
        self.assertNotIn(self.cid, defaults.read_text(encoding='utf-8'))
        self.assertEqual(self.store.deleted_courses(), [])
        self.assertEqual([c['id'] for c in self.store.list_courses()], [self.other])
        self.assertEqual(self.client.post('/api/courses/restore', json=current).status_code, 400)
        self.assertEqual(self.client.post(path, json=current).status_code, 400)

    def test_interrupted_purge_is_retryable_after_restart_and_cannot_restore(self):
        payload = self.delete()
        with patch('good_student.course_storage.shutil.rmtree', side_effect=PermissionError('locked')):
            self.assertEqual(self.client.post('/api/courses/purge', json=payload).status_code, 400)
        client = self.connect(create_app(self.root, 'secret', test_mode=True))
        self.assertTrue(client.get('/api/courses/deleted').json()['data'][0]['purging'])
        self.assertEqual(client.post('/api/courses/restore', json=payload).status_code, 400)
        self.assertEqual(client.post('/api/courses/purge', json=payload).status_code, 200)
        self.assertFalse(list((self.root / 'courses').glob('.purging-*')))
        self.assertEqual(self.store.deleted_courses(), [])
