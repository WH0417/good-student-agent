"""Bulk cancellation must stop work, including late scheduling, in one course only."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from good_student.build_workflow import reconcile_build
from good_student.runner import AutoRunner
from good_student.slide_guidance import plan_slide_batch
from good_student.storage import DataError
from good_student.workbench import create_app, create_job


class CancelAllTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        app = create_app(self.root / 'data', 'test-token', test_mode=True)
        self.client = TestClient(app, base_url='http://127.0.0.1:8765',
                                 headers={'x-session-token': 'test-token'})
        self.addCleanup(self.client.close)
        self.jobs, self.service = app.state.jobs, app.state.service
        self.cid = self.service.store.create('数据库', 'pass')['course']['id']

    def cancel_all(self):
        response = self.client.post('/api/jobs/cancel-all', json={'course_id': self.cid})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['data']['cancelled']

    def test_running_waiting_queued_and_finished_in_two_courses(self):
        jobs, cid = self.jobs, self.cid
        other = self.service.store.create('Linux', 'high')['course']['id']
        untouched = jobs.create(other, kind='build')
        running = jobs.create(cid, kind='build', initial_worker='worker')
        job_id, lease = running['id'], running['lease_token']
        with jobs.owned_commit(cid, job_id, lease) as job:
            job['steps'] = [{'id': str(i), 'status': status}
                            for i, status in enumerate(['completed', 'running', 'queued'])]
            job['progress'] = {'completed': 1, 'total': 3}
            job['package_id'] = 'pkg_saved'
        queued = jobs.create(cid, kind='paper')
        waiting = jobs.create(cid, kind='review', initial_worker='reviewer')
        jobs.release(cid, waiting['id'], waiting['lease_token'])
        history = {}
        for status in ('completed', 'failed', 'partial', 'cancelled'):
            prev = jobs.create(cid, kind='question', initial_worker='worker')
            jobs.update(cid, prev['id'], prev['lease_token'], status=status)
            history[prev['id']] = jobs.read(cid, prev['id'])
        before = self.service.store.read(cid)
        self.assertEqual(self.cancel_all(), 3)
        self.assertEqual(self.cancel_all(), 0)
        self.assertEqual(self.service.store.read(cid), before)
        self.assertEqual(jobs.read(other, untouched['id'])['status'], 'queued')
        for jid, prior in history.items():
            self.assertEqual(jobs.read(cid, jid), prior)
        for item in (running, waiting, queued):
            self.assertEqual(jobs.read(cid, item['id'])['status'], 'cancelled')
        stopped = jobs.read(cid, job_id)
        self.assertEqual([step['status'] for step in stopped['steps']], ['completed', 'cancelled', 'cancelled'])
        self.assertEqual(stopped['progress']['completed'], 1)
        self.assertEqual(stopped['package_id'], 'pkg_saved')
        with self.assertRaises(DataError):
            jobs.heartbeat(cid, job_id, lease)
        with self.assertRaises(DataError):
            with jobs.owned_commit(cid, job_id, lease):
                self.fail('Cancelled worker acquired a write lease')
        fresh = jobs.create(cid, kind='build')
        self.assertNotEqual(fresh['id'], job_id)
        self.assertEqual(jobs.claim(cid, fresh['id'], 'next')['status'], 'running')

    def test_late_media_callback_cannot_create_slide_or_paper_jobs(self):
        for already_cancelled in (False, True):
            with self.subTest(already_cancelled=already_cancelled):
                path = self.root / '课件.pdf'
                path.write_bytes(b'deck fixture')
                build = create_job(self.service, self.jobs, {'course_id': self.cid, 'files': [str(path)]})
                media, = [j for j in self.jobs.list(self.cid) if j['kind'] == 'media'
                          and j['settings'].get('parent_build_id') == build['id']]
                self.jobs.claim(self.cid, media['id'], 'recognition-worker')
                if already_cancelled:
                    self.jobs.cancel(self.cid, build['id'])
                self.assertEqual(self.cancel_all(), 1 if already_cancelled else 2)
                with patch('good_student.slide_guidance.queue_build_slides') as slides, \
                     patch('good_student.paper_workflow.queue_build_paper') as paper:
                    self.assertIsNone(reconcile_build(self.service, self.jobs, build))
                    slides.assert_not_called()
                    paper.assert_not_called()
                self.assertEqual(self.jobs.read(self.cid, media['id'])['status'], 'cancelled')

    def test_delayed_slide_planner_and_model_start(self):
        batch = self.jobs.create(self.cid, kind='slide_batch')
        owned = self.jobs.create(self.cid, kind='question', initial_worker='agent')
        self.assertEqual(self.cancel_all(), 2)
        result = plan_slide_batch(self.service, self.jobs, batch, require_consent=False)
        self.assertEqual(result['status'], 'cancelled')
        runner = AutoRunner(self.service)
        with patch.object(runner, 'is_authorized', return_value=True), \
             patch('good_student.runner.subprocess.Popen') as start, self.assertRaises(DataError):
            runner._execute(owned, self.root / 'model.log', ['unused'], 'prompt', float('inf'))
        start.assert_not_called()

    def test_requires_session_and_valid_course(self):
        job = self.jobs.create(self.cid, kind='question')
        response = self.client.post('/api/jobs/cancel-all', json={'course_id': self.cid},
                                    headers={'x-session-token': 'incorrect'})
        self.assertIn(response.status_code, (401, 403))
        response = self.client.post('/api/jobs/cancel-all', json={'course_id': '../invalid'})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.jobs.read(self.cid, job['id'])['status'], 'queued')
