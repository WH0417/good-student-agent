"""Exercise course-scoped bulk cancellation against an in-memory API."""
from pathlib import Path
import re
import unittest
from urllib.parse import parse_qs, urlsplit

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


WEB = Path(__file__).resolve().parents[1] / 'web'
BASE = 'http://127.0.0.1:9195/'
BULK = '/api/jobs/cancel-all'


@unittest.skipUnless(sync_playwright, 'Requires Playwright')
class CancelAllWebTest(unittest.TestCase):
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
        self.page.set_default_timeout(5000)
        self.errors, self.writes = [], []
        self.page.on('pageerror', lambda err: self.errors.append(str(err)))
        self.courses = {cid: {'id': cid, 'name': name, 'mode': 'high'}
                        for cid, name in [('db', '数据库'), ('linux', 'Linux')]}
        self.jobs = {
            'db': [
                {'id': 'chapters', 'kind': 'build', 'status': 'running'},
                {'id': 'slides', 'kind': 'slide_explain', 'status': 'queued'},
                {'id': 'paper', 'kind': 'paper', 'status': 'waiting_agent', 'authorization_required': True},
                {'id': 'done', 'kind': 'slides', 'status': 'completed'},
            ],
            'linux': [{'id': 'other', 'kind': 'media', 'status': 'running'}],
        }
        self.reject_request = self.hold = self.legacy = False
        self.pending = None
        self.page.route(BASE + '**', self.respond)
        self.card = self.page.locator('#background-jobs')
        self.bulk = self.card.locator('#cancel-all-jobs')

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def respond(self, route):
        request = route.request
        url = urlsplit(request.url)
        if not url.path.startswith('/api/'):
            return route.fulfill(path=str(WEB / (url.path.lstrip('/') or 'index.html')))
        data = {}
        if request.method == 'POST' and url.path.startswith('/api/jobs/'):
            body = request.post_data_json
            self.writes.append((url.path, body))
            if url.path == BULK:
                if self.legacy:
                    return route.fulfill(status=405, json={'detail': 'Method Not Allowed'})
                if self.reject_request:
                    return route.fulfill(status=409, json={'ok': False, 'error': '本课程正在更新，请重试'})
                if self.hold:
                    self.pending = route
                    return
                return self.complete_bulk(route)
            if url.path == '/api/jobs/cancel':
                data = next(j for j in self.jobs[body['course_id']] if j['id'] == body['job_id'])
                data.update(status='cancelled', authorization_required=False)
                if self.legacy and data['kind'] == 'media':
                    self.jobs['db'].extend([
                        {'id': 'late', 'kind': 'slide_explain', 'status': 'queued',
                         'settings': {'parent_build_id': 'chapters'}},
                        {'id': 'new', 'kind': 'question', 'status': 'queued'},
                    ])
        elif url.path == '/api/jobs':
            data = self.jobs[parse_qs(url.query)['course_id'][0]]
        elif url.path == '/api/courses':
            data = list(self.courses.values())
        elif url.path in ('/api/course', '/api/activity'):
            cid = parse_qs(url.query)['course_id'][0]
            data = {'course': self.courses[cid], 'jobs': self.jobs[cid],
                    'runner': {'available': True}, 'content_version': 'v1', 'slide_version': 's1'}
        return route.fulfill(json={'ok': True, 'data': data})

    def complete_bulk(self, route):
        cid = route.request.post_data_json['course_id']
        count = 0
        for job in self.jobs[cid]:
            if job['status'] in ('running', 'queued', 'waiting_agent'):
                job.update(status='cancelled', authorization_required=False)
                count += 1
        route.fulfill(json={'ok': True, 'data': {'cancelled': count}})

    def open_materials(self):
        self.page.goto(BASE + '?page=materials&course=db#token=test')
        expect(self.card).to_be_visible()

    def test_one_click_cancels_only_this_course_and_preserves_history(self):
        self.open_materials()
        expect(self.bulk).to_contain_text('全部取消整理')
        self.bulk.click()
        expect(self.bulk).to_be_hidden()
        self.assertEqual(self.writes, [(BULK, {'course_id': 'db'})])
        for jid in ('chapters', 'slides', 'paper'):
            expect(self.card.locator(f'[data-job-id="{jid}"]')).to_contain_text('已取消')
        expect(self.card.locator('[data-job-id="done"]')).to_contain_text('已完成')
        expect(self.card.get_by_text('允许 Codex 处理')).to_have_count(0)
        self.page.locator('#course-select').select_option('linux')
        expect(self.card.locator('[data-job-id="other"]')).to_be_visible()
        expect(self.bulk).to_be_enabled()
        self.assertEqual(self.jobs['linux'][0]['status'], 'running')

    def test_live_upgrade_uses_individual_cancels_and_catches_late_children(self):
        self.legacy = True
        self.jobs['db'].append({'id': 'scan', 'kind': 'media', 'status': 'running',
                                'settings': {'parent_build_id': 'chapters'}})
        self.open_materials()
        self.bulk.click()
        expect(self.card.locator('[data-job-id="late"]')).to_contain_text('已取消')
        expect(self.card.locator('[data-job-id="new"]')).not_to_contain_text('已取消')
        self.assertEqual(self.writes[0], (BULK, {'course_id': 'db'}))
        self.assertCountEqual([body['job_id'] for _, body in self.writes[1:]],
                              ['slides', 'paper', 'chapters', 'scan', 'late'])
        self.assertTrue(all(body['course_id'] == 'db' for _, body in self.writes))
        self.assertEqual(self.jobs['linux'][0]['status'], 'running')

    def test_single_task_cancellation_remains_available(self):
        self.open_materials()
        row = self.card.locator('[data-job-id="slides"]')
        row.get_by_role('button', name=re.compile('^取消')).click()
        expect(row).to_contain_text('已取消')
        expect(self.bulk).to_be_enabled()
        self.assertEqual(self.writes, [('/api/jobs/cancel', {'course_id': 'db', 'job_id': 'slides'})])

    def test_no_button_when_finished_or_empty(self):
        self.jobs['db'] = [self.jobs['db'][-1]]
        self.jobs['linux'] = []
        self.open_materials()
        expect(self.card.locator('[data-job-id="done"]')).to_be_visible()
        expect(self.bulk).to_be_hidden()
        self.page.locator('#course-select').select_option('linux')
        expect(self.card).to_contain_text('暂无后台任务')
        expect(self.bulk).to_be_hidden()
        self.assertEqual(self.writes, [])

    def test_failure_retains_jobs_and_retry_works(self):
        self.reject_request = True
        self.open_materials()
        self.bulk.click()
        expect(self.page.locator('#toast')).to_contain_text('本课程正在更新')
        expect(self.bulk).to_be_enabled()
        expect(self.card.locator('[data-job-id="chapters"]')).not_to_contain_text('已取消')
        self.reject_request = False
        self.bulk.click()
        expect(self.bulk).to_be_hidden()
        self.assertEqual(self.writes, [(BULK, {'course_id': 'db'})] * 2)

    def test_repeated_click_and_course_switch_while_request_is_in_flight(self):
        self.hold = True
        self.open_materials()
        with self.page.expect_request(BASE + 'api/jobs/cancel-all'):
            self.bulk.evaluate('btn => { btn.click(); btn.click(); }')
        expect(self.bulk).to_be_disabled()
        self.page.locator('#course-select').select_option('linux')
        expect(self.card.locator('[data-job-id="other"]')).to_be_visible()
        with self.page.expect_response(BASE + 'api/jobs/cancel-all'):
            self.complete_bulk(self.pending)
        expect(self.bulk).to_be_enabled()
        expect(self.page.locator('#course-select')).to_have_value('linux')
        expect(self.card.locator('[data-job-id="other"]')).not_to_contain_text('已取消')
        self.assertEqual(self.writes, [(BULK, {'course_id': 'db'})])

    def test_mobile_english_and_waiting_for_consent_only(self):
        self.page.set_viewport_size({'width': 350, 'height': 760})
        self.page.add_init_script("localStorage.setItem('goodstudent_language', 'en')")
        self.jobs['db'] = [self.jobs['db'][2]]
        self.open_materials()
        expect(self.bulk).to_contain_text(re.compile('cancel all', re.I))
        self.bulk.scroll_into_view_if_needed()
        expect(self.bulk).to_be_in_viewport(ratio=1)
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
        self.bulk.click()
        expect(self.bulk).to_be_hidden()
        expect(self.card.locator('[data-job-id="paper"]')).to_contain_text(re.compile('cancel', re.I))
        self.assertEqual(self.writes, [(BULK, {'course_id': 'db'})])
