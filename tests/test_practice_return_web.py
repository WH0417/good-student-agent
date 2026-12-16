"""Exercise round-trip navigation in the real reader with isolated course data."""
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


WEB = Path(__file__).resolve().parents[1] / 'web'
BASE = 'http://127.0.0.1:9248/'


@unittest.skipUnless(sync_playwright, 'Requires Playwright')
class PracticeReturnWebTest(unittest.TestCase):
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
        self.page = self.browser.new_page(viewport={'width': 1200, 'height': 720})
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(4000)
        self.errors, self.writes = [], []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.courses = [{'id': key, 'name': name, 'mode': 'high'}
                        for key, name in [('java', 'Java'), ('db', '数据库')]]
        chapters = [{'id': key, 'title': title, 'status': 'complete', 'summary': title + '总结',
                     'explanation': '\n\n'.join(f'操作步骤 {i}。' for i in range(36)), 'source_ids': ['deck']}
                    for key, title in [('one', '概述'), ('two', '循环'), ('three', '数组')]]
        questions = [{'id': f'q{i}', 'type': 'open', 'origin': 'ai_generated', 'question': f'推演代码 第{i}题',
                      'chapter_id': 'two' if i > 1 else 'one', 'answer': str(i), 'explanation': '逐步代入。'}
                     for i in range(1, 16)]
        note = {'id': 'tip', 'kind': 'tip', 'topic': '循环次数', 'chapter_ids': ['two'],
                'text': '数清循环终止条件。', 'question_ids': ['q10'],
                'page_refs': [{'source_id': 'deck', 'page': 4}]}
        self.bundle = {'manifest': {'id': 'pkg', 'chapters': chapters}, 'chapters': chapters,
                       'practice': questions, 'classroom': {'items': [note]}}
        self.focus = [{'id': f'f{i}', 'source_type': 'user_designated', 'topic_title': f'循环考点 {i}',
                       'question_ids': [f'q{i}'], 'method_steps': ['判断条件。', '更新变量。']}
                      for i in range(1, 16)]
        self.attempts = []
        self.deck = {'source_id': 'deck', 'filename': '循环.pptx', 'guidance_ready': True,
                     'guided': [{'start': 3, 'end': 4, 'title': '循环次数', 'text': '逐次跟踪循环变量。'}],
                     'pages': [{'number': n, 'source_text': '语法'} for n in (3, 4)]}
        self.page.route('**/*', self.respond)
        self.back = self.page.locator('#practice-return')

    def respond(self, route):
        url = urlsplit(route.request.url)
        if not url.path.startswith('/api/'):
            return route.fulfill(path=str(WEB / (url.path.lstrip('/') or 'index.html')))
        if route.request.method != 'GET':
            self.writes.append(url.path)
        cid = parse_qs(url.query).get('course_id', ['java'])[0]
        course = next(c for c in self.courses if c['id'] == cid)
        detail = {'course': course, 'package': self.bundle, 'focus': self.focus, 'attempts': self.attempts}
        data = {'/api/courses': self.courses, '/api/course': detail, '/api/activity': detail,
                '/api/chapter-insights': {'slides': {'status': 'ready', 'decks': [self.deck]}}}
        return route.fulfill(json={'ok': True, 'data': data.get(url.path, {})})

    def tearDown(self):
        self.assertEqual(self.errors, [])
        self.assertEqual(self.writes, [], 'Round trips should not change learning records')

    def open_page(self, page):
        self.page.goto(BASE + f'?course=java&page={page}&chapter=two#token=test')

    def jump(self, trigger, target='q10'):
        trigger.evaluate("e => e.scrollIntoView({block:'center', behavior:'instant'})")
        expect(trigger).to_be_in_viewport(ratio=1)
        self.source_y = self.page.evaluate('scrollY')
        self.source_top = trigger.bounding_box()['y']
        self.assertGreater(self.source_y, 300)
        trigger.click()
        if target:
            expect(self.page.locator(f'[data-practice-question="{target}"]')).to_be_in_viewport()
        expect(self.back).to_be_in_viewport(ratio=1)
        expect(self.back).to_contain_text('返回阅读位置')

    def return_to(self, trigger):
        self.back.click()
        expect(trigger).to_be_visible()
        expect(trigger).to_be_focused()
        self.page.wait_for_function('y => Math.abs(scrollY - y) < 6', arg=self.source_y)
        self.assertAlmostEqual(trigger.bounding_box()['y'], self.source_top, delta=6)
        expect(self.back).to_be_hidden()

    def test_focus_restores_filtered_list_open_method_and_position(self):
        self.open_page('focus')
        self.page.locator('#focus-query').fill('循环')
        self.page.locator('.filter-chip').filter(has_text='你指定的重点').click()
        card = self.page.locator('[data-focus-key=f10]')
        card.locator('.focus-method > summary').click()
        trigger = card.locator('.focus-question-links button')
        self.jump(trigger)
        self.page.locator('[data-practice-question=q10] textarea').fill('草稿')
        self.return_to(trigger)
        expect(card.locator('.focus-method')).to_have_js_property('open', True)
        expect(self.page.locator('#focus-query')).to_have_value('循环')
        expect(self.page.locator('.filter-chip.active')).to_contain_text('你指定的重点')
        trigger.click()
        expect(self.page.locator('[data-practice-question=q10] textarea')).to_have_value('草稿')

    def test_slide_supplement_restores_nested_disclosures_and_correct_chapter(self):
        self.open_page('chapters')
        self.page.locator('.chapter-slides > summary').click()
        note = self.page.locator('.slide-lesson .classroom-notes')
        note.locator('summary').first.click()
        trigger = note.locator('.supplement-practice button')
        self.jump(trigger)
        self.return_to(trigger)
        expect(self.page.locator('#chapter-index [aria-current=page]')).to_contain_text('循环')
        expect(self.page.locator('.chapter-slides')).to_have_js_property('open', True)
        expect(note).to_have_js_property('open', True)

    def test_chapter_practice_shortcut_returns_to_toolbar_on_mobile(self):
        self.page.set_viewport_size({'width': 375, 'height': 740})
        self.open_page('chapters')
        trigger = self.page.get_by_role('button', name='练习这一章 →', exact=True)
        self.jump(trigger, target=None)
        expect(self.page.locator('[data-practice-question=q2]')).to_have_count(1)
        expect(self.page.locator('[data-practice-question=q1]')).to_have_count(0)
        self.return_to(trigger)
        expect(self.page.locator('.chapter-content article').first).to_contain_text('循环总结')

    def test_return_restores_search_results_and_query(self):
        self.page.set_viewport_size({'width': 375, 'height': 740})
        self.open_page('overview')
        search = self.page.locator('#global-search')
        search.fill('推演代码')
        search.press('Enter')
        result = self.page.locator('.search-result').filter(has_text='第10题')
        self.jump(result)
        self.return_to(result)
        expect(search).to_have_value('推演代码')
        expect(self.page.locator('.search-result')).to_have_count(15)

    def test_return_from_an_open_solution_to_the_right_record(self):
        self.attempts = [{'id': 'a-' + q['id'], 'question_id': q['id'], 'response': '已作答', 'result': 'unsure'}
                         for q in self.bundle['practice']]
        self.open_page('records')
        trigger = self.page.locator('.record-row').filter(has_text='第10题').get_by_role('button', name='回看题目')
        self.jump(trigger)
        question = self.page.locator('[data-practice-question=q10]')
        question.locator('.answer-dropdown > summary').click()
        expect(question.locator('.answer-panel')).to_contain_text('逐步代入。')
        self.return_to(trigger)

    def test_direct_practice_and_course_switch_do_not_reuse_a_return_target(self):
        self.open_page('practice')
        expect(self.page.locator('.practice-question-list')).to_be_visible()
        expect(self.back).to_be_hidden()
        self.page.locator('#navigation').get_by_role('button', name='重点清单').click()
        self.jump(self.page.locator('[data-focus-key=f10] .focus-question-links button'))
        self.page.locator('#course-select').select_option('db')
        expect(self.page.locator('#breadcrumb-course')).to_have_text('数据库')
        expect(self.back).to_be_hidden()
