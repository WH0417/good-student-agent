"""Run all destructive checks against a private temporary data directory."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from good_student.slide_preview import PPTX_PREVIEW_VERSION
from good_student.storage import DataError, Store, file_lock
from good_student.storage_usage import clean, measure, purge_backups


class StorageUsageTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = Store(temporary.name)
        self.cid = self.store.create('课件课', 'high')['course']['id']
        self.root = self.store.course_dir(self.cid)
        self.sid = 'src_' + 'b' * 20
        self.source = self.put('sources/' + self.sid + '.ppt', b'archived deck')
        self.digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        with self.store.transaction(self.cid) as state:
            state['sources'][self.sid] = {
                'id': self.sid, 'stored_path': self.source.relative_to(self.root).as_posix(),
                'sha256': self.digest, 'filename': '完整课件.ppt',
            }
            state['notes'].append({'text': '个人的笔记'})
            state['progress']['ch1'] = {'read': True}
        self.preview = 'processing/slide-previews/' + self.digest + '/'
        self.folder = 'processing/' + self.sid + '/'

    def put(self, name, data=b'test'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def backup(self, stamp='20261215-123456'):
        path = self.store.root / 'reset-backups' / (stamp + '-' + self.cid)
        shutil.copytree(self.root, path)
        return path

    def test_cache_is_a_strict_allowlist_and_does_not_change_progress(self):
        generated = [self.put(self.preview + 'slides.pdf'), self.put(self.preview + 'p0001.jpg'),
                     self.put(self.folder + 'context-v1.json')]
        durable = [self.root / 'state.json', self.source]
        for name in (self.folder + 'slide_analysis.json', self.folder + 'slide_guidance.json',
                     self.folder + 'classroom-v1.json', self.folder + 'pages/00001.json',
                     self.folder + 'transcript.json', 'processing/study-language.sqlite3',
                     self.preview + 'custom.jpg', 'exports/习题.zip', 'jobs/response.json',
                     'packages/pkg_one/practice.json', 'packages/pkg_two/chapter.json'):
            durable.append(self.put(name))
        contents = {path: path.read_bytes() for path in durable}
        before = measure(self.store, self.cid)
        expected = sum(path.stat().st_size for path in generated)
        self.assertEqual(before['cache'], expected)
        self.assertEqual(before['packages'], 8)
        self.assertEqual(clean(self.store, self.cid, {'cache'}), expected)
        self.assertEqual(measure(self.store, self.cid)['total'], before['total'] - expected)
        self.assertFalse(any(path.exists() for path in generated))
        self.assertEqual(contents, {path: path.read_bytes() for path in durable})
        self.assertEqual(clean(self.store, self.cid, {'cache'}), 0)

    def test_only_verified_pptx_preview_generation_is_removable(self):
        source = self.source.with_suffix('.pptx')
        self.source.rename(source)
        with self.store.transaction(self.cid) as state:
            state['sources'][self.sid]['stored_path'] = source.relative_to(self.root).as_posix()
        folder = self.preview + PPTX_PREVIEW_VERSION + '/'
        generated = self.put(folder + 'p0001.jpg')
        protected = [self.put(folder + 'notes.jpg'), self.put(self.preview + 'other/p0001.jpg')]
        self.assertEqual(generated.stat().st_size, clean(self.store, self.cid, {'cache'}))
        self.assertFalse(generated.exists())
        self.assertTrue(all(file.exists() for file in protected))

    def test_distinct_record_is_preserved_and_only_verified_archive_bytes_shared(self):
        cache = self.put(self.folder + 'context-v1.json')
        old = self.backup()
        old_source = old / self.source.relative_to(self.root)
        old_state = old / 'state.json'
        old_state_bytes = old_state.read_bytes()
        (old / 'review-draft.json').write_text('old answer')
        with self.store.transaction(self.cid) as state:
            state['notes'] = []
        before = measure(self.store, self.cid)
        expected = cache.stat().st_size + self.source.stat().st_size
        self.assertEqual(before['backups'], expected)
        self.assertGreater(before['backups_total'], expected)
        self.assertEqual(clean(self.store, self.cid, {'backups'}), expected)
        self.assertTrue(cache.exists())
        self.assertEqual(old_state.read_bytes(), old_state_bytes)
        self.assertEqual((old / 'review-draft.json').read_text(), 'old answer')
        self.assertTrue(old_source.samefile(self.source))
        after = measure(self.store, self.cid)
        self.assertEqual(after['total'], before['total'] - expected)
        self.assertEqual(after['backups'], 0)
        self.assertEqual(after['backups_total'], before['backups_total'] - expected)
        self.assertEqual(after['sources'], self.source.stat().st_size)

    def test_same_metadata_different_archived_bytes_never_replaced(self):
        old = self.backup()
        old_source = old / self.source.relative_to(self.root)
        different = b'X' * old_source.stat().st_size
        old_source.write_bytes(different)
        self.assertEqual(measure(self.store, self.cid)['backups'], 0)
        self.assertEqual(clean(self.store, self.cid, {'backups'}), 0)
        self.assertEqual(old_source.read_bytes(), different)
        self.assertNotEqual(self.source.read_bytes(), different)

    def test_bad_or_missing_archived_deck_keeps_cached_readable_copy(self):
        preview = self.put(self.preview + 'p0012.jpg')
        self.source.write_bytes(b'corrupt deck')
        self.assertEqual(measure(self.store, self.cid)['cache'], 0)
        self.assertEqual(clean(self.store, self.cid, {'cache'}), 0)
        self.source.unlink()
        self.assertEqual(clean(self.store, self.cid, {'cache'}), 0)
        self.assertEqual(preview.read_bytes(), b'test')

    def test_complete_duplicate_removed_without_touching_another_course(self):
        old = self.backup()
        protected = self.backup('20261101-111111')
        other = self.store.create('同名课')['course']['id']
        shutil.copyfile(self.store.course_dir(other) / 'state.json', protected / 'state.json')
        before = measure(self.store, self.cid)
        self.assertEqual(before['backups_total'], before['backups'])
        self.assertGreater(before['backups'], 0)
        with file_lock(self.root / '.write.lock'):
            self.assertEqual(clean(self.store, self.cid, {'backups'}), before['backups_total'])
        self.assertFalse(old.exists())
        self.assertTrue(protected.exists())
        self.assertEqual(measure(self.store, self.cid)['backups_total'], 0)
        self.assertTrue(self.source.is_file())

    def test_hardlinked_files_count_once_and_link_failure_preserves_original(self):
        extra = self.source.with_name('same.ppt')
        os.link(self.source, extra)
        self.assertEqual(measure(self.store, self.cid)['sources'], self.source.stat().st_size)
        extra.unlink()
        old = self.backup()
        (old / 'unique.md').write_text('unique')
        with patch('good_student.storage_usage.os.replace', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                clean(self.store, self.cid, {'backups'})
        self.assertEqual([p.name for p in (old / 'sources').iterdir()], [self.source.name])
        self.assertEqual((old / 'sources' / self.source.name).read_bytes(), self.source.read_bytes())

    def test_purge_requires_detached_course_and_preserves_other_or_mismatched_backup(self):
        old = self.backup()
        unknown = self.backup('20261213-123456')
        other = self.store.create('其他课')['course']['id']
        shutil.copyfile(self.store.course_dir(other) / 'state.json', unknown / 'state.json')
        wrong = self.backup('not-a-reset')
        with self.assertRaises(DataError):
            purge_backups(self.store, self.cid)
        self.root.rename(self.store.root / 'quarantine')
        actual_unlink = Path.unlink

        def deny(path):
            if path.name == self.source.name:
                raise PermissionError
            actual_unlink(path)

        with patch.object(Path, 'unlink', deny):
            with self.assertRaises(PermissionError):
                purge_backups(self.store, self.cid)
        self.assertTrue((old / 'state.json').is_file())
        purge_backups(self.store, self.cid)
        purge_backups(self.store, self.cid)
        self.assertFalse(old.exists())
        self.assertTrue(wrong.exists())
        self.assertTrue(unknown.exists())
        self.assertEqual(json.loads((unknown / 'state.json').read_text(encoding='utf-8'))['course']['id'], other)

    def test_rejects_bad_scope_and_deleted_course(self):
        cached = self.put(self.folder + 'context-v1.json')
        with self.assertRaises(DataError):
            clean(self.store, self.cid, {'cache', '../sources'})
        self.store.mark_deleted(self.cid, '课件课')
        self.assertEqual(measure(self.store, self.cid)['cache'], cached.stat().st_size)
        with self.assertRaises(DataError):
            clean(self.store, self.cid, {'cache'})
        self.assertTrue(cached.exists())

    def test_links_cannot_route_cache_cleanup_outside_course(self):
        external = self.store.root / 'elsewhere'
        external.mkdir()
        protected = external / 'context-v1.json'
        protected.write_text('outside')
        link = self.root / self.folder
        link.parent.mkdir(exist_ok=True)
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(external), str(link))
        else:
            link.symlink_to(external, target_is_directory=True)
        self.assertEqual(clean(self.store, self.cid, {'cache'}), 0)
        self.assertEqual(protected.read_text(), 'outside')
