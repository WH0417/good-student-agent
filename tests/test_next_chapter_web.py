"""Check chapter navigation in the real UI, using only in-memory course data."""
from pathlib import Path
import unittest
from urllib.parse import urlsplit

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


WEB = Path(__file__).resolve().parents[1] / 'web'
BASE = 'http://127.0.0.1:9243/'


@unittest.skipUnless(sync_playwright, 'Requires Playwright')
class NextChapterWebTest(unittest.TestCase):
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
        self.course = {'id': 'test', 'name': 'Java', 'mode': 'high'}
        self.chapters = [{'id': key, 'title': title, 'status': 'complete',
                          'summary': title + '总结', 'explanation': title + '讲解'}
                         for key, title in [('first', '概述'), ('skip', '选读'), ('last', '继承')]]
        self.plans = self.chapters.copy()
        manifest = {'id': 'pkg', 'chapters': self.plans, 'excluded_chapter_ids': ['skip']}
        detail = {'course': self.course, 'package': {'manifest': manifest, 'chapters': self.chapters}}
        self.responses = {'/api/courses': [self.course], '/api/course': detail, '/api/activity': detail,
                          '/api/chapter-insights': {'slides': {'status': 'ready', 'decks': []}}}
        self.page.route('**/*', self.respond)
        self.active = self.page.locator('#chapter-index [aria-current="page"]')
        self.next = self.page.locator('.reading-toolbar:visible .next-chapter')
        self.nav_next = self.page.locator('.chapter-section-nav .next-chapter')

    def respond(self, route):
        path = urlsplit(route.request.url).path
        if not path.startswith('/api/'):
            return route.fulfill(path=str(WEB / (path.lstrip('/') or 'index.html')))
        if route.request.method != 'GET':
            self.writes.append(path)
        return route.fulfill(json={'ok': True, 'data': self.responses.get(path, {})})

    def tearDown(self):
        self.assertEqual(self.errors, [])
        self.assertEqual(self.writes, [], 'Navigating should not save progress or submit tasks')

    def test_full_mode_skips_excluded_and_stops_at_end(self):
        self.page.goto(BASE + '?page=chapters&course=test#token=test')
        expect(self.active).to_contain_text('概述')
        expect(self.next).to_contain_text('下一章')
        expect(self.nav_next).to_be_visible()
        expect(self.nav_next).to_contain_text('下一章')
        self.assertEqual(self.page.locator('.chapter-section-nav button').all_inner_texts()[-2], '课程答疑')
        self.next.click()
        expect(self.active).to_contain_text('继承')
        expect(self.page.locator('.chapter-content article').first).to_contain_text('继承讲解')
        expect(self.next).to_be_hidden()
        expect(self.nav_next).to_be_hidden()
        self.page.reload()
        expect(self.active).to_contain_text('继承')

    def test_mobile_full_mode_navigates_from_header_in_english(self):
        self.page.set_viewport_size({'width': 375, 'height': 760})
        self.page.add_init_script("localStorage.setItem('goodstudent_language','en')")
        self.page.goto(BASE + '?page=chapters&course=test#token=test')
        expect(self.next).to_be_visible()
        expect(self.nav_next).to_contain_text('Next chapter')
        self.nav_next.scroll_into_view_if_needed()
        expect(self.nav_next).to_be_in_viewport(ratio=1)
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
        self.nav_next.click()
        expect(self.active).to_contain_text('继承')
        expect(self.next).to_be_hidden()
        expect(self.nav_next).to_be_hidden()

    def test_mobile_quick_mode_english(self):
        self.course['mode'] = 'pass'
        self.page.set_viewport_size({'width': 375, 'height': 760})
        self.page.add_init_script("localStorage.setItem('goodstudent_language','en')")
        self.page.goto(BASE + '?page=chapters&course=test#token=test')
        expect(self.next).to_contain_text('Next chapter')
        self.next.scroll_into_view_if_needed()
        expect(self.next).to_be_in_viewport(ratio=1)
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
        self.next.click()
        expect(self.page.locator('.chapter-focus-summary')).to_contain_text('继承总结')
        expect(self.next).to_be_hidden()

    def test_uses_selected_material_even_when_reading_a_linked_topic(self):
        self.plans[0] = {'id': 'deck', 'chapter_kind': 'material', 'status': 'source',
                         'title': '概述课件', 'related_chapter_ids': ['first']}
        # The directory groups earlier topics after all materials.
        self.plans.insert(1, dict(self.chapters[0], chapter_kind='topic'))
        self.page.goto(BASE + '?page=chapters&course=test&chapter=deck#token=test')
        expect(self.active).to_contain_text('概述课件')
        expect(self.page.locator('.chapter-content article').first).to_contain_text('概述讲解')
        self.next.click()
        expect(self.active).to_contain_text('继承')
        self.next.click()
        expect(self.active).to_contain_text('概述')
        expect(self.next).to_be_hidden()

    def test_material_without_a_linked_topic_can_advance(self):
        self.plans[0] = {'id': 'deck', 'chapter_kind': 'material', 'status': 'source', 'title': '课件原页'}
        self.chapters.pop(0)
        self.page.goto(BASE + '?page=chapters&course=test#token=test')
        expect(self.active).to_contain_text('课件原页')
        expect(self.next).to_have_count(1)
        self.next.click()
        expect(self.active).to_contain_text('继承')
        expect(self.next).to_be_hidden()

    def test_single_chapter_has_no_next_button(self):
        del self.plans[1:]
        del self.chapters[1:]
        self.page.goto(BASE + '?page=chapters&course=test#token=test')
        expect(self.page.locator('.reading-toolbar').first).to_be_visible()
        expect(self.next).to_be_hidden()
        expect(self.nav_next).to_be_hidden()
