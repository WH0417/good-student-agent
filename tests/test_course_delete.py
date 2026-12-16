"""Course lifecycle tests run against an isolated workbench and real files."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from good_student.consents import ConsentManager
from good_student.storage import CourseDeleted
from good_student.workbench import create_app


class CourseDeletionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = create_app(self.root / 'data', 'secret', test_mode=True)
        self.client = self.connect(self.app)
        self.service = self.app.state.service
        self.store = self.service.store
        self.jobs = self.app.state.jobs
        self.consent = ConsentManager(self.service)
        self.cid = self.store.create('数据库', 'pass')['course']['id']
        self.other = self.store.create('数据库', 'high')['course']['id']
        self.payload = {'course_id': self.cid, 'name': '数据库'}
        self.folder = self.store.course_dir(self.cid)

    def connect(self, app):
        client = TestClient(app, headers={'X-Session-Token': 'secret'})
        self.addCleanup(client.close)
        return client

    def delete(self):
        return self.client.post('/api/courses/delete', json=self.payload)

    def restore(self, client):
        return client.post('/api/courses/restore', json={'course_id': self.cid})

    def add_material(self, cid):
        path = self.root / '课件.md'
        path.write_text('# 数据库\n主键不能为空。', encoding='utf-8')
        return self.service.import_material(cid, path, 'material')['source']['id']

    def authorized_job(self, cid):
        job = self.jobs.create(cid, [self.add_material(cid)], kind='question')
        self.consent.grant(cid, job['id'])
        return job

    def test_reopen_and_restore_same_name_progress_files_and_defaults(self):
        self.add_material(self.cid)
        with self.store.transaction(self.cid) as state:
            state['progress']['ch1'] = {'status': 'read'}
            state['notes'].append({'text': '复习主键'})
        defaults = {'course_id': self.cid, 'material_directory': str(self.root),
                    'recording_paths': ['a.wav'], 'mode': 'pass'}
        self.app.state.defaults = defaults
        saved = {p: p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}
        other = self.store.read(self.other)
        response = self.delete()
        self.assertEqual(response.status_code, 200, response.text)
        record = response.json()['data']
        self.assertEqual(record['id'], self.cid)
        self.assertTrue(record['deleted_at'])
        self.assertEqual([c['id'] for c in self.store.list_courses()], [self.other])
        self.assertEqual(self.store.read(self.other), other)
        self.assertEqual(self.delete().status_code, 410)
        for endpoint in ('course', 'jobs', 'activity'):
            res = self.client.get('/api/' + endpoint, params={'course_id': self.cid})
            self.assertEqual(res.status_code, 410, res.text)
            self.assertEqual(res.json()['code'], 'course_deleted')
        with self.assertRaises(CourseDeleted):
            self.store.contained(self.cid, 'state.json')
        with self.assertRaises(CourseDeleted):
            self.jobs.create(self.cid, [], kind='question')
        app = create_app(self.root / 'data', 'secret', test_mode=True, defaults=defaults)
        client = self.connect(app)
        self.assertEqual(client.get('/api/courses/deleted').json()['data'], [record])
        listed = client.get('/api/courses').json()['data']
        self.assertEqual([c['id'] for c in listed], [self.other])
        filtered = client.get('/api/defaults').json()['data']
        self.assertFalse({'course_id', 'material_directory', 'recording_paths'} & filtered.keys())
        self.assertEqual(filtered['mode'], 'pass')
        restored = self.restore(client)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()['data']['id'], self.cid)
        self.assertEqual(self.restore(client).status_code, 400)
        self.assertEqual(client.get('/api/courses/deleted').json()['data'], [])
        self.assertEqual(client.get('/api/defaults').json()['data']['course_id'], self.cid)
        self.assertEqual(len(self.store.list_courses()), 2)
        self.assertEqual(saved, {p: p.read_bytes() for p in saved})
        self.assertEqual((self.root / '课件.md').read_text(encoding='utf-8'), '# 数据库\n主键不能为空。')

    def test_pending_jobs_block_deletion_and_only_this_grant_is_revoked(self):
        job = self.authorized_job(self.cid)
        other = self.authorized_job(self.other)
        for expected in ('queued', 'running', 'waiting_agent'):
            if expected == 'running':
                owned = self.jobs.claim(self.cid, job['id'], 'test')
            if expected == 'waiting_agent':
                self.jobs.release(self.cid, job['id'], owned['lease_token'])
            self.assertEqual(self.jobs.read(self.cid, job['id'])['status'], expected)
            result = self.delete()
            self.assertEqual(result.status_code, 400, result.text)
            self.assertIn('未结束', result.json()['error'])
            self.assertTrue(self.consent.check(job))
        self.jobs.cancel(self.cid, job['id'])
        self.assertEqual(self.delete().status_code, 200)
        self.assertFalse(self.consent.check(job))
        self.assertTrue(self.consent.check(other))
        with self.assertRaises(CourseDeleted):
            self.consent.grant(self.cid, job['id'])
        self.assertEqual(self.restore(self.client).status_code, 200)
        self.assertFalse(self.consent.describe(self.cid)['allowed'])
        self.assertTrue(self.consent.check(other))

    def test_missing_confirmation_invalid_paths_and_session_cannot_delete(self):
        for payload in ({}, {'course_id': self.cid}, {**self.payload, 'name': '不同'},
                        {**self.payload, 'course_id': '../courses/' + self.cid}):
            self.assertEqual(self.client.post('/api/courses/delete', json=payload).status_code, 400)
        for endpoint in ('delete', 'restore'):
            response = self.client.post('/api/courses/' + endpoint, json=self.payload,
                                        headers={'X-Session-Token': 'wrong'})
            self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get('/api/courses/deleted', headers={'X-Session-Token': ''}).status_code, 401)
        self.assertEqual(len(self.store.list_courses()), 2)
        self.assertEqual(self.store.deleted_courses(), [])

    def test_write_failure_preserves_course_and_authorization(self):
        job = self.authorized_job(self.cid)
        self.jobs.cancel(self.cid, job['id'])
        with patch.object(self.store, 'mark_deleted', side_effect=OSError('disk error')):
            self.assertEqual(self.delete().status_code, 400)
        self.assertTrue(self.consent.check(job))
        self.assertEqual(len(self.store.list_courses()), 2)

    def test_invalid_course_state_is_not_restored(self):
        self.assertEqual(self.delete().status_code, 200)
        (self.folder / 'state.json').write_text('{}', encoding='utf-8')
        self.assertEqual(self.restore(self.client).status_code, 400)
        self.assertEqual([c['id'] for c in self.store.deleted_courses()], [self.cid])
        self.assertEqual([c['id'] for c in self.store.list_courses()], [self.other])
