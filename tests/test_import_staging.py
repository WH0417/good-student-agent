"""Only verified browser uploads can be reclaimed without a permanent deletion."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from good_student import import_staging as staging
from good_student.code_sources import file_key, upload_name
from good_student.service import StudentService
from good_student.storage import DataError, atomic_json


class ImportStagingTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = StudentService(Path(temp.name) / 'data')
        self.store = self.service.store
        self.cid = self.store.create('课程甲', 'pass')['course']['id']
        self.other = self.store.create('课程乙', 'high')['course']['id']
        self.uploads = self.store.root / '.workbench/imports'

    def stage(self, cid, name='slides.md', contents=b'lesson one'):
        folder = (staging.new_folder(self.store, cid) if cid is not None
                  else self.uploads / uuid.uuid4().hex)
        path = folder / name
        path.parent.mkdir(parents=True)
        path.write_bytes(contents)
        return path

    def archive(self, path, kind='material'):
        source = self.service.import_material(self.cid, path, kind)['source']
        return self.store.contained(self.cid, source['stored_path'])

    def test_code_identity_and_cleanup_are_course_scoped(self):
        name, content = '实验一/square.py', b'def square(n):\n    return n*n\n'
        current = self.stage(self.cid, name, content)
        previous = self.stage(None, name, content)
        other = self.stage(self.other, name, content)
        self.assertEqual(current.relative_to(self.uploads).parts[0], self.cid)
        self.assertEqual(upload_name(current), name)
        self.assertEqual(file_key(current), file_key(previous))
        archived = self.archive(current, 'code')
        state = self.store.read(self.cid)
        self.assertEqual(staging.measure(self.store, self.cid),
                         {'staging': len(content), 'staging_total': len(content)})
        self.assertEqual(staging.clean(self.store, self.cid), len(content))
        self.assertFalse(current.parent.parent.exists())
        self.assertEqual(staging.clean(self.store, self.cid), 0)
        self.assertEqual(staging.clean(self.store, self.other), 0)
        self.assertEqual(self.store.read(self.cid), state)
        for path in [previous, other, archived]:
            self.assertEqual(path.read_bytes(), content)

    def test_only_an_intact_verified_archive_allows_cleanup(self):
        staged = self.stage(self.cid)
        unsubmitted = self.stage(self.cid, contents=b'lesson two')
        copy = self.archive(staged)
        self.assertEqual(staging.measure(self.store, self.cid), {'staging': 10, 'staging_total': 20})
        # An archive can disappear or be overwritten between the preview and cleanup.
        copy.write_bytes(b'lesson two')
        self.assertEqual(staging.clean(self.store, self.cid), 0)
        copy.unlink()
        self.assertEqual(staging.clean(self.store, self.cid), 0)
        self.assertTrue(staged.exists())
        copy.write_bytes(b'lesson one')
        self.assertEqual(staging.clean(self.store, self.cid), 10)
        self.assertFalse(staged.exists())
        self.assertEqual(unsubmitted.read_bytes(), b'lesson two')
        self.assertEqual(copy.read_bytes(), b'lesson one')

    def test_catalogued_upload_is_not_disposable_even_with_a_matching_archive(self):
        current = self.stage(self.cid, 'task.py', b'print(42)')
        legacy = self.stage(None, 'task.py', b'print(42)')
        self.archive(current, 'code')
        atomic_json(self.store.course_dir(self.cid) / 'code-library.json', {'files': {
            'task': {'path': str(current)}, 'legacy': {'path': str(legacy)}}})
        self.assertEqual(staging.clean(self.store, self.cid), 0)
        self.assertEqual(staging.clean_legacy(self.store), 0)
        self.assertTrue(current.is_file())
        self.assertTrue(legacy.is_file())

    def test_legacy_scope_is_separate_and_requires_a_real_matching_active_source(self):
        original = self.store.root.parent / 'slides.md'
        original.write_bytes(b'lesson one')
        copy = self.archive(original)
        matching = self.stage(None, '2026/slides.md')
        changed = self.stage(None, 'slides.md', b'lesson two')
        unrelated = self.stage(None, 'other.md')
        current = self.stage(self.cid)
        self.assertEqual(staging.measure_legacy(self.store), {'staging': 10, 'staging_total': 30})
        self.store.mark_deleted(self.cid, '课程甲')
        self.assertEqual(staging.clean_legacy(self.store), 0)
        self.store.restore_course(self.cid)
        self.assertEqual(staging.clean_legacy(self.store), 10)
        self.assertFalse(matching.exists())
        for path in [original, copy, current, changed, unrelated]:
            self.assertTrue(path.exists())

    def test_only_confirmed_detached_course_can_purge_unarchived_uploads(self):
        staged = self.stage(self.cid)
        other, legacy = self.stage(self.other), self.stage(None)
        with self.assertRaises(DataError):
            staging.purge(self.store, self.cid)
        marker = self.store.mark_deleted(self.cid, '课程甲')
        self.assertEqual(staging.measure_deleted(self.store, self.cid), {'staging_total': 10, 'staging': 0})
        with self.assertRaises(DataError):
            staging.purge(self.store, self.cid)
        atomic_json(self.store.root / '.workbench' / f'purge-{self.cid}.json', marker)
        self.store._course_path(self.cid).rename(self.store.root / 'detached-test-course')
        staging.purge(self.store, self.cid)
        self.assertFalse(staged.exists())
        self.assertFalse((self.uploads / self.cid).exists())
        self.assertTrue(other.exists())
        self.assertTrue(legacy.exists())
        staging.purge(self.store, self.cid)  # Idempotent while retrying a failed cleanup.

    def test_invalid_ids_and_linked_roots_never_trigger_deletion(self):
        staged = self.stage(self.cid)
        self.archive(staged)
        for invalid in [None, '', '../imports', self.cid + '/../' + self.other]:
            with self.assertRaises(DataError):
                staging.clean(self.store, invalid)
            with self.assertRaises(DataError):
                staging.purge(self.store, invalid)
        with patch.object(staging, 'resolved_path', return_value=self.store.root.parent):
            with self.assertRaises(DataError):
                staging.clean(self.store, self.cid)
        self.assertTrue(staged.exists())
