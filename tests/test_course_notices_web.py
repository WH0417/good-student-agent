"""Course-wide classroom confirmations and chapter warnings, with no live user data."""
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


WEB = Path(__file__).resolve().parents[1] / 'web'
BASE = 'http://127.0.0.1:9196/'


@unittest.skipUnless(sync_playwright, 'Requires Playwright')
class CourseNoticesWebTest(unittest.TestCase):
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
        self.page.set_default_timeout(4500)
        self.errors, self.decisions = [], []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.course = {'id': 'test', 'name': '数据库', 'mode': 'high'}
        self.other = {'id': 'other', 'name': 'Linux', 'mode': 'high'}
        first = {'id': 'ch1', 'title': '第一章 数据模型', 'status': 'complete'}
        self.plans = [first, {'id': 'ch2', 'title': '第二章 关系代数', 'status': 'pending'},
                      {'id': 'ch3', 'title': '第三章 索引', 'status': 'pending'}]
        self.candidates = [
            {'id': 'a', 'topic': '考试范围', 'text': '可能不考关系代数', 'chapter_ids': ['ch2']},
            {'id': 'b', 'topic': '题型', 'text': '选择题分值待定', 'chapter_ids': []},
        ]
        self.preview = {
            'manifest': {'id': 'draft', 'status': 'partial', 'chapters': self.plans,
                         'excluded_chapter_ids': ['ch3'], 'overview_ready': True},
            'chapters': [dict(first, explanation='实体与属性。')],
            'classroom': {'items': [], 'candidates': self.candidates},
        }
        self.detail = {'course': self.course, 'preview': self.preview}
        self.page.route(BASE + '**', self.respond)
        self.pending = self.page.locator('#classroom-pending')
        self.warning = self.page.locator('#incomplete-chapters')

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def respond(self, route):
        request = route.request
        url = urlsplit(request.url)
        if not url.path.startswith('/api/'):
            return route.fulfill(path=str(WEB / (url.path.lstrip('/') or 'index.html')))
        data = {}
        if url.path == '/api/courses':
            data = [self.course, self.other]
        elif url.path in ('/api/course', '/api/activity'):
            cid = parse_qs(url.query)['course_id'][0]
            data = self.detail if cid == self.course['id'] else {'course': self.other}
        elif url.path == '/api/chapter-insights':
            data = {'slides': {'status': 'ready', 'decks': []}, 'focus': {'text': '课程摘要'}}
        elif url.path == '/api/classroom/decision':
            body = request.post_data_json
            self.decisions.append(body)
            self.candidates[:] = [item for item in self.candidates if item['id'] != body['candidate_id']]
        return route.fulfill(json={'ok': True, 'data': data})

    def open_page(self, module='overview'):
        self.page.goto(BASE + '?page=' + module + '&course=test#token=test')
        expect(self.page.locator('#main .page-heading')).to_be_visible()

    def test_all_seven_modules_show_one_course_panel_before_other_notices(self):
        self.detail['jobs'] = [{'id': 'build', 'kind': 'build', 'status': 'queued'}]
        self.open_page('materials')
        nav = self.page.locator('#navigation .nav-button')
        expect(nav).to_have_count(7)
        for i in range(nav.count()):
            nav.nth(i).click()
            expect(nav.nth(i)).to_have_attribute('aria-current', 'page')
            expect(self.page.locator('#main .classroom-pending')).to_have_count(1)
            expect(self.pending.locator('.supplement-count')).to_have_text('2')
            expect(self.pending.locator('summary').first).to_be_in_viewport()
            self.assertTrue(self.pending.evaluate(
                "panel => !panel.previousElementSibling || panel.previousElementSibling.matches('.page-heading')"))
            expect(self.page.get_by_role('button', name='课堂信息待确认 · 2')).to_have_count(0)

    def test_decision_from_practice_updates_count_and_removes_last_notice(self):
        self.course['mode'] = 'pass'
        self.open_page('practice')
        self.pending.locator(':scope > summary').click()
        self.pending.locator('[data-candidate-id="a"]').get_by_role('button', name='仍需复习').click()
        expect(self.pending.locator('.supplement-count')).to_have_text('1')
        self.assertEqual(self.decisions[0], {'course_id': 'test', 'package_id': 'draft',
                                            'candidate_id': 'a', 'action': 'keep'})
        self.page.locator('#navigation .nav-button').filter(has_text='重点清单').click()
        expect(self.pending.locator('.supplement-count')).to_have_text('1')
        if not self.pending.evaluate('panel => panel.open'):
            self.pending.locator(':scope > summary').click()
        self.pending.locator('[data-candidate-id="b"]').get_by_role('button', name='忽略').click()
        expect(self.pending).to_have_count(0)
        self.page.locator('#navigation .nav-button').filter(has_text='复习总览').click()
        expect(self.page.get_by_text('课堂信息待确认')).to_have_count(0)
        self.assertEqual([entry['action'] for entry in self.decisions], ['keep', 'dismiss'])

    def test_english_mobile_and_switch_to_course_with_no_candidates(self):
        self.page.set_viewport_size({'width': 375, 'height': 760})
        self.page.add_init_script("localStorage.setItem('goodstudent_language', 'en')")
        self.open_page('records')
        expect(self.pending).to_contain_text('Class details to verify')
        self.pending.locator(':scope > summary').click()
        expect(self.pending.get_by_role('button', name='Keep for review').first).to_be_visible()
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
        self.page.locator('#course-select').select_option('other')
        expect(self.page.locator('#breadcrumb-course')).to_have_text('Linux')
        expect(self.pending).to_have_count(0)
        self.assertEqual(self.decisions, [])

    def test_published_course_link_opens_the_matching_chapter_without_deciding(self):
        self.detail['package'] = self.detail.pop('preview')
        self.plans[1]['status'] = 'complete'
        self.preview['manifest']['status'] = 'complete'
        self.preview['chapters'].append(dict(self.plans[1], explanation='投影与选择。'))
        self.open_page('map')
        self.pending.locator(':scope > summary').click()
        self.pending.get_by_role('button', name='第二章 关系代数').click()
        expect(self.page.locator('#chapter-index [aria-current="page"]')).to_contain_text('第二章 关系代数')
        expect(self.pending.locator('.supplement-count')).to_have_text('2')
        self.assertEqual(self.decisions, [])

    def test_finished_preview_with_excluded_chapter_is_not_incomplete(self):
        self.plans[1]['status'] = 'complete'
        self.preview['chapters'].append(dict(self.plans[1], explanation='投影与选择。'))
        self.plans.append({'id': 'lecture', 'title': '补充课件', 'chapter_kind': 'material', 'status': 'source'})
        self.preview['manifest']['warnings'] = ['尚无章节覆盖：in.txt']
        self.open_page()
        expect(self.warning).to_have_count(0)
        expect(self.page.get_by_text('章节尚未全部整理完成。')).to_have_count(0)
        expect(self.page.get_by_role('button', name='查看资料与任务')).to_have_count(0)
        expect(self.pending).to_be_visible()

    def test_missing_chapter_links_to_its_own_entry(self):
        self.open_page()
        expect(self.warning).to_be_visible()
        expect(self.warning.locator(':scope > summary')).to_contain_text('1 章')
        expect(self.warning).not_to_contain_text('第一章 数据模型')
        expect(self.warning).not_to_contain_text('第三章 索引')
        self.warning.get_by_role('button', name='第二章 关系代数').click()
        expect(self.page.locator('#chapter-index [aria-current="page"]')).to_contain_text('第二章 关系代数')
        expect(self.page.locator('#main .page-heading')).to_contain_text('章节讲解')
        expect(self.page.locator('#chapter-work-status')).to_be_in_viewport()
        self.assertEqual(self.decisions, [])

    def test_pass_mode_cancelled_chapter_is_not_running(self):
        self.course['mode'] = 'pass'
        self.detail['jobs'] = [{'id': 'stopped', 'kind': 'build', 'package_id': 'draft', 'status': 'cancelled'}]
        self.open_page()
        self.warning.get_by_role('button', name='第二章 关系代数').click()
        status = self.page.locator('#chapter-work-status')
        expect(status).to_be_in_viewport()
        expect(status).to_contain_text('已取消')
        expect(status).not_to_contain_text('正在整理')
        expect(status.get_by_role('button', name='选择资料')).to_be_visible()

    def test_notes_link_to_right_duplicate_source_and_question(self):
        self.plans[1]['status'] = 'complete'
        self.preview['chapters'].append(dict(self.plans[1], explanation='投影与选择。'))
        self.detail['sources'] = [{'id': sid, 'filename': 'out.txt', 'kind': 'material', 'status': 'complete'}
                                  for sid in ('first', 'second')]
        self.preview['source_issues'] = [{'source_id': 'second', 'filename': 'out.txt', 'kind': 'unlinked'}]
        self.preview['practice'] = [
            {'id': 'q1', 'question': '数据模型的组成', 'answer_status': 'needs_support', 'chapter_id': 'ch1'},
            {'id': 'q2', 'question': '已排除的问题', 'answer_status': 'needs_support', 'chapter_id': 'ch1'},
        ]
        self.preview['manifest']['excluded_question_ids'] = ['q2']
        self.preview['manifest']['warnings'] = ['章节未完成：第二章 关系代数']
        self.open_page()
        expect(self.warning).to_have_count(0)
        notes = self.page.locator('.processing-notes')
        notes.locator('summary').click()
        expect(notes).not_to_contain_text('已排除的问题')
        notes.get_by_role('button', name='#2 out.txt').click()
        expect(self.page.locator('.source-table tr:focus [data-source-id]')).to_have_attribute('data-source-id', 'second')
        expect(self.page.locator('#main')).not_to_contain_text('章节未完成：第二章 关系代数')
        if not notes.evaluate('el => el.open'):
            notes.locator('summary').click()
        notes.get_by_role('button', name='数据模型的组成').click()
        expect(self.page.locator('[data-practice-question="q1"]')).to_be_focused()
        expect(self.page.locator('[data-practice-question="q1"]')).to_be_in_viewport()
        self.assertEqual(self.decisions, [])

    def test_partial_slide_points_at_the_exact_page_and_reading_note(self):
        self.plans[1]['status'] = 'complete'
        self.detail['sources'] = [
            {'id': 'slide-a', 'filename': '分析.pptx', 'status': 'complete', 'kind': 'material'},
            {'id': 'slide-b', 'filename': '分析.pptx', 'status': 'partial', 'kind': 'material',
             'review_details': [{'source_id': 'slide-b', 'filename': '分析.pptx', 'ranges': [[7, 7]],
                                 'message': '第7页未提取到文字，请查看原页。'}]},
        ]
        self.preview['source_issues'] = [{'source_id': 'slide-b', 'filename': '分析.pptx', 'kind': 'review'}]
        self.open_page()
        notes = self.page.locator('.processing-notes')
        notes.locator('summary').click()
        expect(notes).to_contain_text('第 7 页待核对')
        notes.get_by_role('button', name='#2 分析.pptx').click()
        target = self.page.locator('[data-reading-id="slide-b"]')
        expect(target).to_be_focused()
        expect(target).to_be_in_viewport()
        expect(target).to_contain_text('第7页未提取到文字')
        expect(self.warning).to_have_count(0)

    def test_saved_chapter_wins_over_old_pending_flag(self):
        self.preview['chapters'].append({'id': 'ch2', 'title': '第二章 关系代数', 'explanation': '投影与选择。'})
        self.preview['manifest']['warnings'] = ['章节未完成：第二章 关系代数']
        self.open_page()
        expect(self.warning).to_have_count(0)
        expect(self.page.locator('.chapter-row').filter(has_text='第二章 关系代数')).not_to_contain_text('待整理')
        expect(self.page.get_by_text('章节尚未全部整理完成。')).to_have_count(0)

    def test_many_missing_chapters_can_expand_and_open_last_in_english(self):
        self.page.add_init_script("localStorage.setItem('goodstudent_language', 'en')")
        self.plans.extend({'id': 'ch' + str(i), 'title': 'Unit ' + str(i), 'status': 'pending'}
                          for i in range(4, 7))
        self.open_page()
        target = self.warning.get_by_role('button', name='Unit 6')
        expect(self.warning).to_be_visible()
        expect(target).to_be_hidden()
        self.warning.locator(':scope > summary').click()
        target.click()
        expect(self.page.locator('#chapter-index [aria-current="page"]')).to_contain_text('Unit 6')
