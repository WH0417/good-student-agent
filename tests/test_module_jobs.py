"""Verify that cancelling media invalidates the worker without stopping chapters."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from good_student.book_lookup import lookup_isbn
from good_student.media_jobs import run_media_job
from good_student.storage import DataError
from good_student.workbench import create_app


class ModuleJobsTest(unittest.TestCase):
    def test_cancel_one_running_module_and_keep_partial_progress(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            app = create_app(root / 'data', 'test-token', test_mode=True)
            service, manager = app.state.service, app.state.jobs
            cid = service.store.create('独立课程', 'pass')['course']['id']
            image = root / '示例.jpg'
            image.write_bytes(b'test OCR input')
            sid = service.import_material(cid, image, 'material', auto_process=False)['source']['id']
            reached, proceed, submitted = Event(), Event(), Event()

            def fake_ocr(course_id, source_id, *, on_progress):
                on_progress({'completed': 1, 'total': 5, 'unit': '页'})
                reached.set()
                if not proceed.wait(5):
                    raise DataError('测试超时')
                on_progress({'completed': 2, 'total': 5, 'unit': '页'})
                submitted.set()
                return {'source': {'status': 'complete'}}

            with TestClient(app, headers={'X-Session-Token': 'test-token'}) as client:
                course = {'course_id': cid, 'source_ids': [sid]}
                build = client.post('/api/jobs', json={**course, 'kind': 'build'}).json()['data']
                media = client.post('/api/jobs', json={**course, 'kind': 'media'}).json()['data']
                self.assertFalse(media['authorization_required'])
                with patch.object(service, 'process_source', side_effect=fake_ocr):
                    thread = Thread(target=run_media_job, args=(service, manager, media, Event()), daemon=True)
                    thread.start()
                    try:
                        self.assertTrue(reached.wait(5))
                        result = client.post('/api/jobs/cancel', json={'course_id': cid, 'job_id': media['id']})
                        self.assertEqual(result.status_code, 200, result.text)
                    finally:
                        proceed.set()
                        thread.join(5)
                    self.assertFalse(thread.is_alive())
                stopped = result.json()['data']
                self.assertEqual(stopped['status'], 'cancelled')
                self.assertEqual(stopped['steps'][0]['progress']['completed'], 1)
                self.assertFalse(submitted.is_set())
                self.assertEqual(manager.read(cid, build['id'])['status'], 'queued')

    def test_isbn_lookup_excludes_other_editions_and_only_labels_provider_access(self):
        valid = {'volumeInfo': {'title': 'The Linux Command Line', 'authors': ['William Shotts'],
                               'industryIdentifiers': [{'identifier': '1593279523'}]},
                 'accessInfo': {'viewability': 'PARTIAL', 'webReaderLink': 'https://books.google.com/books?id=demo'}}
        other = {'volumeInfo': {'title': 'Another edition', 'industryIdentifiers': [{'identifier': '9781718504523'}]},
                 'accessInfo': {'viewability': 'ALL_PAGES', 'webReaderLink': 'https://books.google.com/books?id=other'}}
        with patch('good_student.book_lookup._json_from', side_effect=lambda url: (
                {} if 'openlibrary.org' in url else {'items': [valid, other]})):
            result = lookup_isbn('ISBN 978-1-59327-952-3')
        self.assertEqual([(r['title'], r['access']) for r in result['results']], [('The Linux Command Line', '可试读')])
        with self.assertRaises(DataError):
            lookup_isbn('978-1-59327-952-0')
