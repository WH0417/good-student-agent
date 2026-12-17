"""Exercise paper selection, local correction and targeted review against an isolated API."""
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


WEB = Path(__file__).resolve().parents[1] / 'web'
BASE = 'http://127.0.0.1:9276/'


@unittest.skipUnless(sync_playwright, 'Requires Playwright')
class ExamReviewWebTest(unittest.TestCase):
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
        self.page = self.browser.new_page(viewport={'width': 1280, 'height': 720})
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(4000)
        self.errors, self.writes = [], []
        self.page.on('pageerror', lambda e: self.errors.append(str(e)))
        self.reports = [{'id': sid, 'filename': f'期末 {sid}.pdf', 'question_count': 2, 'section_count': 1,
                         'status': 'ready' if sid != 'C' else 'review', 'can_generate': sid != 'C',
                         'review_count': int(sid == 'C'), 'page_count': 4, 'revision': 'r1',
                         'paper_id': f'saved-{sid}' if sid != 'C' else None} for sid in 'ABC']
        self.entries = [
            {'id': 'q1', 'label': '1', 'question': '第一题', 'page': 1, 'column': 0, 'issues': []},
            {'id': 'q2', 'label': '2', 'question': '参照下图回答', 'page': 2, 'end_page': 3,
             'column': 1, 'issues': ['选项需核对'], 'options': ['A. foo', 'B. bar'], 'answer': 'A'},
        ]
        self.courses = [{'id': 'demo', 'name': '课程', 'mode': 'high'}]
        self.detail = {'course': self.courses[0], 'paper': self.paper('A'), 'exam_reports': self.reports,
                       'exam_sources': self.reports[:2], 'exam_candidates': [{'id': 'D', 'filename': '候选卷.pdf'}],
                       'sources': [{'id': r['id'], 'filename': r['filename'], 'kind': 'exam'} for r in self.reports] +
                                  [{'id': 'notes', 'kind': 'material'}, {'id': 'D', 'kind': 'material'}]}
        self.page.route(BASE + '**', self.respond)
        self.dialog = self.page.locator('#exam-review')
        self.row = self.page.locator('[data-exam=C]')

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def paper(self, sid):
        ref = {'source_id': sid, 'locator': {'page': 2}}
        return {'id': 'saved-' + sid, 'paper': {'title': '试卷 ' + sid, 'source_refs': [ref],
                'sections': [{'title': '多选', 'question_ids': ['q2']}]}, 'questions': [
                    {'id': 'q2', 'source_id': sid, 'origin': 'original', 'question': '试题 ' + sid,
                     'question_source': {'label': '试卷原题', 'refs': [ref]}, 'multiple_choice': True,
                     'options': ['A. x', 'B. y', 'C. z'], 'requires_original_page': True}]}

    def respond(self, route):
        request = route.request
        url = urlsplit(request.url)
        if not url.path.startswith('/api/'):
            return route.fulfill(path=str(WEB / (url.path.lstrip('/') or 'index.html')))
        if url.path == '/api/source-page-image':
            return route.fulfill(content_type='image/svg+xml', body='<svg width="1200" height="800" xmlns="http://www.w3.org/2000/svg"/>')
        body = request.post_data_json if request.method == 'POST' else {}
        if body:
            self.writes.append((url.path, body))
        data = {'/api/courses': self.courses, '/api/course': self.detail, '/api/activity': self.detail}.get(url.path, {})
        if url.path == '/api/paper':
            data = self.paper(parse_qs(url.query)['paper_id'][0][-1])
        elif url.path == '/api/exam-review':
            report = self.reports[2]
            if body.get('action') == 'retry':
                self.entries[1]['suggestion'] = {'question': '请看图回答', 'answer': 'B'}
                report.update(revision='r2', suggestion_count=1)
            elif body.get('action') == 'correct':
                self.entries[1].update(id='q2-corrected', question=body['question'], issues=[], suggestion=None)
                report.update(revision='r3', status='ready', can_generate=True, review_count=0, suggestion_count=0)
            data = {**report, 'sections': [{'title': '读图题', 'questions': self.entries}]}
            if body.get('action') == 'agent':
                data = {'job': {'id': 'review-1', 'kind': 'question', 'authorization_required': True}}
        return route.fulfill(json={'ok': True, 'data': data})

    def open(self, locale='zh-CN'):
        self.page.goto(BASE + f'?page=practice&course=demo&practice=paper&study_locale={locale}#token=test')
        expect(self.page.locator('.paper-run')).to_be_visible()

    def test_per_file_issues_correction_and_rebuild_scope(self):
        self.open()
        expect(self.page.locator('.exam-record')).to_have_count(3)
        expect(self.page.get_by_text('确认为往年卷并出卷')).to_be_visible()
        self.row.get_by_text('重新识别').click()
        expect(self.page.locator('#toast')).to_contain_text('识别结果已更新')
        self.assertEqual(self.writes[-1][1]['action'], 'recognize')
        self.row.get_by_text('查看问题').click()
        expect(self.dialog.locator('.exam-issues')).to_contain_text('选项需核对')
        self.assertNotIn('undefined', self.dialog.inner_text())
        self.assertNotIn('false', self.dialog.inner_text())
        expect(self.dialog.locator('img')).to_be_visible()
        expect(self.dialog.get_by_label('原卷视图')).to_have_value('2')
        self.dialog.get_by_text('下一页', exact=True).click()
        expect(self.dialog.get_by_label('原卷页码')).to_have_value('3')
        self.dialog.get_by_text('上一题', exact=True).click()
        expect(self.dialog.get_by_label('题干')).to_have_value('第一题')
        self.dialog.get_by_text('下一处待核对').click()
        self.dialog.get_by_text('仅重识别此题').click()
        self.dialog.get_by_text('填入建议，核对后保存').click()
        self.assertEqual(self.writes[-1][1]['question_id'], 'q2')
        expect(self.dialog.get_by_label('题干')).to_have_value('请看图回答')
        self.dialog.get_by_label('题干').fill('按图回答')
        self.dialog.get_by_text('确认并保存').click()
        expect(self.dialog).to_contain_text('校对已保存')
        expect(self.dialog.get_by_label('题干')).to_have_value('按图回答')
        self.assertEqual(self.writes[-1][1], {'course_id': 'demo', 'source_id': 'C', 'question_id': 'q2',
                         'revision': 'r2', 'action': 'correct', 'question': '按图回答',
                         'options': ['A. foo', 'B. bar'], 'answer': 'B'})
        self.dialog.get_by_text('关闭').click()
        self.row.get_by_text('生成仿真卷').click()
        self.page.wait_for_load_state('networkidle')
        self.assertEqual(self.writes[-1][1]['source_ids'], ['notes', 'C'])

    def test_open_saved_papers_and_keep_drafts_separate(self):
        self.open()
        self.page.locator('[data-exam=B]').get_by_text('打开试卷').click()
        expect(self.page.locator('#current-paper')).to_contain_text('试卷 B')
        expect(self.page.locator('.question-card')).to_contain_text('原页可能含答案')
        self.page.get_by_text('查看原卷图表与资料引用', exact=False).click()
        expect(self.page.locator('.question-card img')).to_be_visible()
        boxes = self.page.locator('.question-option input')
        boxes.nth(1).check()
        boxes.nth(2).check()
        self.page.locator('[data-exam=A]').get_by_text('打开试卷').click()
        expect(self.page.locator('#current-paper')).to_contain_text('试卷 A')
        expect(boxes.nth(1)).not_to_be_checked()
        self.page.locator('[data-exam=B]').get_by_text('打开试卷').click()
        expect(boxes.nth(1)).to_be_checked()
        expect(boxes.nth(2)).to_be_checked()
        self.assertEqual(self.writes, [])

    def test_agent_review_is_explicit_and_authorized_on_mobile(self):
        self.page.set_viewport_size({'width': 375, 'height': 740})
        self.open('en')
        self.row.get_by_text('Check issues').click()
        expect(self.dialog.locator('img')).to_be_visible()
        self.assertTrue(self.dialog.evaluate('node => node.scrollWidth <= node.clientWidth + 1'))
        self.dialog.get_by_text('Ask Agent to reread').click()
        expect(self.page.locator('#consent-dialog')).to_be_visible()
        self.assertEqual(self.writes, [('/api/exam-review', {'course_id': 'demo', 'source_id': 'C',
                          'action': 'agent', 'question_id': 'q2', 'revision': 'r1'})])

    def test_legacy_selector_still_works(self):
        del self.detail['exam_reports']
        self.open()
        expect(self.page.locator('.paper-run-actions select')).to_be_visible()
        self.page.locator('.paper-run-actions select').select_option('B')
        self.page.get_by_text('重新出卷', exact=True).click()
        self.page.wait_for_load_state('networkidle')
        self.assertEqual(self.writes[-1][1]['settings']['exam_source_id'], 'B')

    def test_task_on_one_paper_does_not_block_other_rows(self):
        self.detail['jobs'] = [{'id': 'wait', 'kind': 'paper', 'status': 'waiting_agent',
                                'settings': {'exam_source_id': 'B', 'exam_revision': 'r1'}},
                               {'id': 'old', 'kind': 'paper', 'status': 'failed', 'error': 'outdated',
                                'settings': {'exam_source_id': 'A', 'exam_revision': 'r0'}}]
        self.open()
        expect(self.page.locator('[data-exam=B] .paper-run-status')).to_be_visible()
        expect(self.page.locator('[data-exam=A]').get_by_text('重新出卷')).to_be_enabled()
        expect(self.page.locator('.paper-run')).not_to_contain_text('outdated')
