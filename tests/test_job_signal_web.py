"""Exercise progress signals without a runner, course files or network requests."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from urllib.parse import urlsplit

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, 'Requires Playwright')
class JobSignalWebTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        try:
            browser = pw.chromium.launch(channel='chrome')
        except Error:
            browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        self.page = browser.new_page(viewport={'width': 360, 'height': 780})
        self.errors = []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.course = {'id': 'demo', 'name': '测试课程', 'mode': 'high'}
        self.job = {'id': 'build', 'kind': 'build', 'status': 'running', 'stage': '章节整理',
                    'attempt_started_at': self.ago(600), 'last_progress_at': self.ago(12),
                    'heartbeat_at': self.ago(4), 'elapsed_seconds': 600,
                    'progress': {'completed': 1, 'total': 4, 'unit': '章', 'eta_seconds': 100},
                    'steps': [{'status': 'completed', 'title': '基础'}, {'status': 'running', 'title': '索引'}]}
        self.jobs = [self.job]
        self.offline = False
        self.page.route('http://127.0.0.1:9183/**', self.respond)

    def tearDown(self):
        self.assertEqual(self.errors, [])

    @staticmethod
    def ago(seconds):
        return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()

    def respond(self, route):
        path = urlsplit(route.request.url).path
        if not path.startswith('/api/'):
            web = Path(__file__).resolve().parents[1] / 'web'
            return route.fulfill(path=str(web / (path.lstrip('/') or 'index.html')))
        if self.offline and path == '/api/activity':
            return route.abort()
        detail = {'course': self.course, 'jobs': self.jobs, 'runner': {'available': True},
                  'content_version': 'version-1', 'slide_version': 'slides-1'}
        response = {'/api/courses': [self.course], '/api/defaults': {},
                    '/api/course': detail, '/api/activity': detail}.get(path, {})
        route.fulfill(json={'ok': True, 'data': response})

    def refresh(self):
        self.page.evaluate("window.dispatchEvent(new Event('focus'))")

    def test_heartbeat_is_not_progress_and_retry_resets_idle_time(self):
        p = self.page
        p.goto('http://127.0.0.1:9183/?page=materials&course=demo#token=test')
        progress = p.locator('#background-jobs .job-progress')
        expect(progress).to_have_attribute('data-signal', 'live')
        expect(progress).to_contain_text('索引')
        expect(progress).to_contain_text('25%')
        self.job.update(last_progress_at=self.ago(210), heartbeat_at=self.ago(2))
        self.refresh()
        expect(progress).to_have_attribute('data-signal', 'warn')
        expect(p.locator('#navigation [data-task-signal]')).to_have_attribute('data-task-signal', 'warn')
        expect(progress).to_contain_text('执行器仍在线')
        expect(progress.locator('.job-eta')).to_have_count(0)
        self.job.update(heartbeat_at=self.ago(90))
        self.refresh()
        expect(progress).to_contain_text('心跳延迟')
        expect(p.locator('#navigation [data-task-signal]')).to_have_attribute('data-task-signal', 'danger')
        self.job.update(status='waiting_agent', heartbeat_expired=True, last_heartbeat_at=self.ago(310),
                        heartbeat_at=None, last_stage='整理索引', stage='等待 Agent 继续')
        self.refresh()
        expect(progress).to_contain_text('执行器已失联')
        expect(progress).to_contain_text('整理索引')
        self.job.update(status='running', heartbeat_expired=False, last_stage=None,
                        attempt_started_at=self.ago(5), heartbeat_at=self.ago(2))
        self.refresh()
        expect(progress).to_have_attribute('data-signal', 'live')
        expect(progress).to_contain_text('等待本轮首次进展')
        self.offline = True
        self.refresh()
        expect(progress).to_contain_text('进度刷新失败')
        self.offline = False
        self.refresh()
        expect(progress).to_have_attribute('data-signal', 'live')
        self.assertTrue(p.evaluate('document.documentElement.scrollWidth <= innerWidth'))

    def test_queued_work_and_finished_work_have_no_false_heartbeat(self):
        self.job.clear()
        self.job.update(id='pending', kind='build', status='queued', updated_at=self.ago(150))
        p = self.page
        p.goto('http://127.0.0.1:9183/?page=materials&course=demo#token=test')
        progress = p.locator('#background-jobs .job-progress')
        expect(progress).to_contain_text('长时间未接单')
        expect(progress).not_to_contain_text('执行器已失联')
        self.job.update(status='completed', finished_at=self.ago(1))
        self.refresh()
        expect(progress).to_contain_text('100%')
        expect(progress.locator('.job-signal')).to_have_count(0)
        expect(p.locator('#navigation [data-task-signal]')).to_have_count(0)

    def test_banner_prioritizes_warning_and_links_to_the_job(self):
        p = self.page
        p.add_init_script("localStorage.setItem('goodstudent_language', 'en')")
        self.jobs.append({'id': 'deck', 'kind': 'slide_explain', 'status': 'running',
                          'input_sources': [{'filename': 'LongDeckNameWithoutSpaces' * 3 + '.pptx'}],
                          'heartbeat_at': self.ago(80), 'stage': '正在讲解课件第 4–6 页'})
        p.goto('http://127.0.0.1:9183/?page=overview&course=demo#token=test')
        banner = p.locator('.job-banner')
        expect(banner).to_have_attribute('data-job-id', 'deck')
        expect(banner).to_contain_text('Heartbeat overdue')
        expect(banner).to_contain_text('.pptx')
        expect(banner.locator('.spinner')).to_have_count(0)
        self.assertTrue(p.evaluate('document.documentElement.scrollWidth <= innerWidth'))
        banner.locator('button').click()
        target = p.locator('#background-jobs .job-item').first
        expect(target).to_have_attribute('data-job-id', 'deck')
        expect(target).to_be_in_viewport()
        self.job.update(status='waiting_agent', authorization_required=True)
        self.jobs.pop()
        self.refresh()
        expect(target.locator('.job-signal')).to_have_count(0)
        expect(target.locator('button').first).to_be_enabled()
