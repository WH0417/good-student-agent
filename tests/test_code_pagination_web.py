"""Check rendered code pagination with the real workbench styles and a mock course."""
from pathlib import Path
import unittest
from urllib.parse import urlsplit

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


WEB = Path(__file__).resolve().parents[1] / 'web'
BASE = 'http://127.0.0.1:9199/'


@unittest.skipUnless(sync_playwright, 'Requires Playwright')
class CodePaginationWebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        try:
            cls.browser = pw.chromium.launch(channel='chrome')
        except Error:
            try:
                cls.browser = pw.chromium.launch()
            except Error:
                raise unittest.SkipTest('Chrome or Chromium is required')
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.errors, self.writes = [], []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        course = {'id': 'test', 'name': 'Java', 'mode': 'high'}
        chapter = {'id': 'intro', 'title': '概述', 'status': 'complete', 'explanation': '类与方法'}
        self.files = []
        detail = {
            'course': course,
            'package': {'manifest': {'id': 'pack', 'chapters': [chapter]}, 'chapters': [chapter]},
            'code_library': {'mode': 'on_demand', 'files': self.files},
        }
        self.responses = {
            '/api/courses': [course], '/api/course': detail, '/api/activity': detail,
            '/api/chapter-insights': {'slides': {'status': 'ready', 'decks': []}},
            '/api/code-library/preview': {'filename': 'Example001.java', 'language': 'java',
                                          'pages': [{'text': 'class Example001 {}'}], 'dependencies': ['2']},
        }
        self.page.route('**/*', self.respond)
        self.panel = self.page.locator('details.code-library')
        self.rows = self.panel.locator('.library-file')
        self.more = self.panel.locator(':scope > button')

    def respond(self, route):
        path = urlsplit(route.request.url).path
        if not path.startswith('/api/'):
            return route.fulfill(path=str(WEB / (path.lstrip('/') or 'index.html')))
        if route.request.method == 'POST' and path.startswith('/api/jobs'):
            self.writes.append(path)
        return route.fulfill(json={'ok': True, 'data': self.responses.get(path, {})})

    def tearDown(self):
        self.assertEqual(self.errors, [])
        self.assertEqual(self.writes, [])

    def open_library(self, module, count):
        self.files[:] = [{'key': str(i), 'name': f'Example{i:03d}.java', 'chapter_ids': ['intro']}
                         for i in range(1, count + 1)]
        if module == 'chapters':
            # Pagination uses only this chapter's matches, not the entire catalogue.
            self.files.extend({'key': f'other{i}', 'name': f'Other{i}.java', 'chapter_ids': ['other']}
                              for i in range(21))
        self.page.goto(BASE + f'?page={module}&course=test&fixture={count}#token=test')
        expect(self.panel).to_be_visible()
        if not self.panel.evaluate('panel => panel.open'):
            self.panel.locator(':scope > summary').click()
        expect(self.rows.first).to_be_visible()

    def check_page(self, shown, total):
        expect(self.rows).to_have_count(shown)
        expect(self.panel.locator('.library-toolbar [role=status]')).to_have_text(f'{shown} / {total}')
        # The regression had hidden=true but .button overrode the browser's display rule.
        if shown < total:
            expect(self.more).to_be_visible()
            expect(self.more).to_have_text(f'再看 {min(20, total - shown)} 份代码')
        else:
            expect(self.more).to_be_hidden()

    def test_one_file_or_exactly_one_page_has_no_more_button(self):
        for module in ('chapters', 'materials'):
            for count in (1, 20):
                with self.subTest(module=module, count=count):
                    self.open_library(module, count)
                    self.check_page(count, count)

    def test_last_page_hides_button_and_search_resets_pagination(self):
        for module, count in (('chapters', 21), ('materials', 41)):
            with self.subTest(module=module, count=count):
                self.open_library(module, count)
                self.check_page(20, count)
                self.rows.first.get_by_role('button', name='查看原文').click()
                selected = self.rows.first.get_by_role('checkbox', name='Example002.java')
                selected.check()
                for offset in range(20, count, 20):
                    self.more.click()
                    self.check_page(min(offset + 20, count), count)
                    expect(self.rows.first.locator('.source-code')).to_contain_text('class Example001 {}')
                    expect(selected).to_be_checked()
                search = self.panel.locator('input[type=search]')
                search.fill('Example001.java')
                self.check_page(1, 1)
                search.fill('no-match')
                self.check_page(0, 0)
                search.fill('')
                self.check_page(20, count)
                search.fill('Example002.java')
                self.check_page(1, 1)

    def test_english_next_page_count(self):
        self.page.add_init_script("localStorage.setItem('goodstudent_language', 'en')")
        self.open_library('materials', 41)
        expect(self.more).to_have_text('Show 20 more files')
        self.more.click()
        expect(self.more).to_have_text('Show 1 more file')
        self.more.click()
        self.check_page(41, 41)
