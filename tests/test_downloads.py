"""ZIP destination settings and exports, always using isolated course data."""
from concurrent.futures import ThreadPoolExecutor
import errno
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient

from good_student import downloads, filepicker
from good_student.workbench import create_app
from tests import test_offline_data


class DownloadDirectoryTest(TestCase):
    def setUp(self):
        fixture = test_offline_data.OfflineCourseTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.root = fixture.service.store.root.parent
        self.store = fixture.service.store
        self.cid = fixture.cid
        self.pid = fixture.prepare()
        fixture.manager.publish(self.cid, self.pid)
        self.request = {'course_id': self.cid, 'package_id': self.pid, 'save_local': True}
        self.client = self.new_client()

    def new_client(self):
        app = create_app(self.store.root, 'only-in-tests', test_mode=True)
        client = TestClient(app, headers={'X-Session-Token': 'only-in-tests'})
        self.addCleanup(client.close)
        return client

    def post(self, url, payload):
        response = self.client.post(url, json=payload)
        self.assertEqual(response.status_code, 200, response.text[:400])
        return response.json()['data']

    def test_both_zips_default_to_project_and_remain_downloadable(self):
        self.assertEqual(self.client.get('/api/download-directory').json()['data'],
                         {'directory': str(self.root), 'default_directory': str(self.root)})
        for endpoint, name in [('/api/export', '数据结构_复习资料.zip'), ('/api/export-offline', '数据结构_离线复习.zip')]:
            result = self.post(endpoint, self.request)
            self.assertFalse(result['save_error'])
            saved = self.root / name
            self.assertEqual(str(saved), result['saved_path'])
            self.assertEqual(saved.read_bytes(), self.client.get(result['download_url']).content)
            with ZipFile(saved) as z:
                self.assertIsNone(z.testzip())
                self.assertNotIn('download-directory.json', z.namelist())
        no_copy = self.post('/api/export-offline', dict(self.request, save_local=False))
        self.assertNotIn('saved_path', no_copy)
        self.assertEqual(len(list(self.root.glob('*.zip'))), 2)

    def test_persistent_across_restart_and_courses_and_reset(self):
        custom = self.root / '分享 目录' / '子文件夹'
        configured = self.post('/api/download-directory', {'directory': f'"{custom}"'})
        self.assertEqual(configured['directory'], str(custom))
        self.assertTrue(custom.is_dir())
        self.store.create('第二门课程')
        self.client = self.new_client()
        defaults = self.client.get('/api/defaults').json()['data']
        self.assertEqual(defaults['download_directory'], str(custom))
        self.assertEqual(defaults['default_download_directory'], str(self.root))
        for endpoint in ('/api/export', '/api/export-offline'):
            result = self.post(endpoint, self.request)
            self.assertEqual(Path(result['saved_path']).parent, custom)
        self.assertEqual(len(list(custom.glob('*.zip'))), 2)
        reset = self.post('/api/download-directory', {'directory': ''})
        self.assertEqual(reset['directory'], str(self.root))
        self.assertEqual(downloads.settings(self.store)['directory'], str(self.root))

    def test_unreadable_folder_preference_can_be_reset_without_losing_workbench_defaults(self):
        self.post('/api/download-directory', {'directory': str(self.root / 'new')})
        (self.store.root / '.workbench/download-directory.json').write_text('{', encoding='utf-8')
        values = self.client.get('/api/defaults').json()['data']
        self.assertTrue(values['build_id'])
        self.assertEqual(values['download_directory'], '')
        self.assertEqual(values['default_download_directory'], str(self.root))
        self.assertEqual(self.client.post('/api/export', json=self.request).status_code, 400)
        self.assertFalse(list(self.root.glob('*.zip')))
        self.assertEqual(self.post('/api/download-directory', {'directory': ''})['directory'], str(self.root))

    def test_relocated_folder_and_retry_without_regenerating(self):
        temporary = self.root / '移动前'
        self.post('/api/download-directory', {'directory': str(temporary)})
        temporary.rename(self.root / '移动后')
        result = self.post('/api/export-offline', self.request)
        self.assertEqual(result['saved_path'], '')
        self.assertIn('目录', result['save_error'])
        self.assertFalse(temporary.exists())
        self.post('/api/download-directory', {'directory': str(self.root / '新建')})
        payload = {'course_id': self.cid, 'archive_id': result['archive_id']}
        with patch('good_student.offline_export.export_offline', side_effect=AssertionError):
            retry = self.post('/api/save-export', payload)
        self.assertEqual(Path(retry['saved_path']).read_bytes(), self.client.get(result['download_url']).content)

    def test_unique_names_and_no_partial_copies(self):
        existing = self.root / '数据结构_复习资料.zip'
        existing.write_bytes(b'original file')
        failed = OSError(errno.ENOSPC, 'out of disk space')
        export = self.post('/api/export', dict(self.request, save_local=False))

        def save(_=None):
            return downloads.save_archive(self.store, self.cid, export['archive_id'], str(self.root))

        with patch('good_student.downloads.shutil.copyfileobj', side_effect=failed):
            self.assertIn('磁盘空间', save()['save_error'])
        self.assertFalse(list(self.root.glob('*.tmp')))
        with ThreadPoolExecutor(max_workers=3) as executor:
            paths = [Path(row['saved_path']) for row in executor.map(save, range(3))]
        self.assertEqual(len(set(paths)), 3)
        self.assertEqual(existing.read_bytes(), b'original file')
        self.assertTrue(all(path.parent == self.root and path.is_file() for path in paths))

    def test_invalid_directory_and_consent_never_replace_preference(self):
        self.post('/api/download-directory', {'directory': str(self.root / 'safe')})
        invalid = [None, 0, '../escape', r'\\server\user', str(self.root / '栈.md'),
                   str(self.store.root / 'courses'), str(self.root / 'web'), str(self.root / '..' / 'outside')]
        for raw in invalid:
            response = self.client.post('/api/download-directory', json={'directory': raw})
            self.assertEqual(response.status_code, 400, raw)
        self.assertEqual(downloads.settings(self.store)['directory'], str(self.root / 'safe'))
        for endpoint in ('/api/export', '/api/export-offline'):
            self.assertEqual(self.client.post(endpoint, json=dict(self.request, save_local="true")).status_code, 400)
        self.assertFalse(list((self.root / 'safe').iterdir()))

    def test_retry_does_not_accept_arbitrary_paths_or_cross_course_ids(self):
        export = self.post('/api/export', dict(self.request, save_local=False))
        other = self.store.create('其他课程')['course']['id']
        for pid in ['state.json', '../../x', 'exports/' + export['archive_id'], str(self.root / '栈.md')]:
            response = self.client.post('/api/save-export', json={'course_id': self.cid, 'archive_id': pid})
            self.assertEqual(response.status_code, 400)
        response = self.client.post('/api/save-export', json={'course_id': other, 'archive_id': export['archive_id']})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(list(self.root.glob('*.zip')))
        del self.client.headers['X-Session-Token']
        self.assertEqual(self.client.get('/api/download-directory').status_code, 401)
        self.assertEqual(self.client.post('/api/save-export', json={}).status_code, 401)

    def test_folder_picker_can_create_directories(self):
        native = filepicker._windows_script('download')
        self.assertIn('FolderBrowserDialog', native)
        self.assertIn('ShowNewFolderButton = $true', native)
        self.assertIn('下载', native)
        self.assertIn('$dialog.SelectedPath = $env:GOOD_STUDENT_PICKER_START', native)
        initial = str(self.root / '上次选择')
        self.post('/api/download-directory', {'directory': initial})
        with patch('good_student.filepicker.choose', return_value=[str(self.root)]) as choose:
            result = self.post('/api/pick', {'kind': 'download'})
        choose.assert_called_once_with('download', initial=initial)
        self.assertEqual(result['paths'], [str(self.root)])
