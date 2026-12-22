"""Round-trip the downloadable website, including a browser with networking off."""
from io import BytesIO
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
from zipfile import ZipFile
import json
import re

from good_student.offline_export import export_offline
from good_student.study_translation import save_reviewed_translations
from tests import test_offline_data

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None

WEB = Path(__file__).resolve().parents[1] / 'web'


class OfflineExportTest(TestCase):
    def setUp(self):
        fixture = self.fixture = test_offline_data.OfflineCourseTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.pid = fixture.prepare()
        fixture.manager.publish(fixture.cid, self.pid)
        self.payload = {'course_id': fixture.cid, 'package_id': self.pid}
        self.course = fixture.service.store.course_dir(fixture.cid)

    def extract(self):
        f = self.fixture
        result = export_offline(f.service, f.manager, WEB, self.payload)
        root = f.root / '中文 路径 #1'
        with ZipFile(self.course / result['download_url'].split('path=')[1]) as archive:
            self.assertIsNone(archive.testzip())
            archive.extractall(root)
        return root / result['entry']

    def test_zip_is_portable_and_only_includes_public_text_translations(self):
        save_reviewed_translations(self.course, {'空栈不能出栈。': 'Cannot pop an empty stack.',
                                               '栈始终在栈顶插入和删除。记栈顶元素为': 'Denote the top element by',
                                               '私人问答': 'PRIVATE'}, 'en')
        # A literal HTML end tag in an exercise or lecture must remain data.
        payload = '</script><script>window.injected=true</script>'
        with self.fixture.service.store.transaction(self.fixture.cid) as state:
            state['course']['name'] = payload
            state.setdefault('workbench', {})['last_chapter'] = 'PRIVATE'
        entry = self.extract()
        text = entry.read_text(encoding='utf-8')
        self.assertNotIn('PRIVATE', text)
        self.assertNotIn(payload, text)
        self.assertIn("connect-src 'none'", text)
        data = json.loads(text.split('id="offline-course">')[1].split('</script>')[0])
        self.assertEqual(data['course']['course']['name'], payload)
        self.assertEqual(data['translations']['en']['空栈不能出栈。'], 'Cannot pop an empty stack.')
        self.assertEqual(data['translations']['en']['栈始终在栈顶插入和删除。记栈顶元素为'], 'Denote the top element by')
        for name in re.findall(r'(?:src|href)="([^"#]+)"', text.split('id="offline-course">')[0]):
            self.assertTrue(name.startswith('assets/'), name)
            self.assertTrue((entry.parent / name).is_file(), name)

    def test_failed_export_leaves_no_partial_zip(self):
        with patch('good_student.offline_export.write_slides', side_effect=OSError('unavailable')):
            with self.assertRaises(OSError):
                self.extract()
        self.assertEqual(list((self.course / 'exports').glob('offline_*')), [])

    def test_authenticated_download_and_reject_non_boolean_consent(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:
            self.skipTest('FastAPI required')
        from good_student.workbench import create_app
        app = create_app(self.fixture.root / 'data', 'not-in-zip', test_mode=True)
        with TestClient(app) as client:
            url = '/api/export-offline'
            self.assertEqual(client.post(url, json=self.payload).status_code, 401)
            status = url + '/status?course_id=' + self.fixture.cid
            self.assertEqual(client.get(status).status_code, 401)
            client.headers['X-Session-Token'] = 'not-in-zip'
            for flag in ('include_originals', 'include_code', 'include_classroom'):
                self.assertEqual(client.post(url, json=dict(self.payload, **{flag: 'false'})).status_code, 400)
            def write_pages(*args, update, **kwargs):
                update(stage='slides', completed=1, total=3, file='课件.pptx')
                self.assertEqual(client.get(status).json()['data']['completed'], 1)
                self.assertEqual(client.post(url, json=self.payload).status_code, 400)
                return {}
            with patch('good_student.offline_export.write_slides', side_effect=write_pages):
                result = client.post(url, json=self.payload).json()['data']
            self.assertFalse(client.get(status).json()['data'])
            response = client.get(result['download_url'])
            self.assertEqual(response.status_code, 200)
            with ZipFile(BytesIO(response.content)) as archive:
                self.assertNotIn(b'not-in-zip', archive.read(result['entry']))
            del client.headers['X-Session-Token']
            self.assertEqual(client.get(result['download_url']).status_code, 401)

    @skipUnless(sync_playwright, 'Playwright required')
    def test_file_reader_with_no_network(self):
        entry = self.extract()
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel='chrome')
            except Error:
                try:
                    browser = pw.chromium.launch()
                except Error:
                    self.skipTest('Chrome or Chromium required')
            page = browser.new_page(offline=True)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('request', lambda req: errors.append(req.url) if not req.url.startswith('file:') else None)
            page.goto(entry.as_uri())
            nav = page.locator('#navigation')
            def visit(label):
                nav.get_by_role('button', name=label, exact=True).click()
            expect(page.locator('.hero')).to_contain_text('栈')
            expect(page.locator('.hero math msub')).to_be_visible()
            expect(nav).not_to_contain_text('资料与设置')
            visit('知识总结')
            page.get_by_text('重点对比总结', exact=True).first.click()
            expect(page.locator('#comparison-section')).to_contain_text('入栈与出栈')
            visit('章节讲解')
            page.locator('[data-chapter-mode=pass]').click()
            expect(page.locator('.chapter-focus-summary')).to_contain_text('栈始终')
            page.get_by_role('button', name='标记已读', exact=True).click()
            visit('练习与解析')
            page.locator('.question-card textarea').first.fill('我先自己作答')
            page.get_by_role('button', name='提交作答').first.click()
            expect(page.locator('.answer-panel').first).to_contain_text('最后放入的元素先取出')
            expect(page.locator('.answer-panel math').first).to_be_visible()
            expect(page.get_by_text('质疑答案', exact=True)).to_have_count(0)
            page.reload()
            visit('学习记录')
            expect(page.locator('#main')).to_contain_text('已读')
            expect(page.locator('#main')).to_contain_text('我先自己作答')
            page.locator('#global-search').fill('书堆')
            page.locator('#global-search').press('Enter')
            page.locator('.search-result').first.click()
            expect(page.locator('[data-chapter-mode=pass]')).to_have_attribute('aria-pressed', 'true')
            page.locator('#language-toggle').click()
            expect(nav).to_contain_text('Overview')
            self.assertFalse(errors, errors)
            browser.close()
