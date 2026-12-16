"""Exercise the settings form locally without starting a real worker or writing preferences."""
from pathlib import Path
import unittest
from urllib.parse import urlsplit

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, 'Requires Playwright')
class ModelSettingsWebTest(unittest.TestCase):
    def test_settings_routing_persistence_and_cancel(self):
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel='chrome')
            except Error:
                try:
                    browser = pw.chromium.launch()
                except Error:
                    self.skipTest('Chromium unavailable')
            page = browser.new_page(viewport={'width': 1200, 'height': 810})
            web = Path(__file__).resolve().parents[1] / 'web'
            course = {'id': 'demo', 'name': '课程', 'mode': 'high'}
            defaults = {'mode': 'auto', 'profiles': {
                key: {'model': 'sol', 'effort': 'low' if key == 'organize' else 'ultra'}
                for key in ('organize', 'slides', 'analysis', 'fixed')}}
            data = {'defaults': defaults, 'settings': defaults, 'models': {
                'sol': ['low', 'high', 'ultra'], 'small': ['low', 'medium']}}
            writes, errors = [], []
            page.on('pageerror', lambda e: errors.append(str(e)))

            def respond(route):
                path = urlsplit(route.request.url).path
                if not path.startswith('/api/'):
                    return route.fulfill(path=str(web / (path.lstrip('/') or 'index.html')))
                if path == '/api/study-translation':
                    return route.fulfill(json={'ok': True, 'data': {'translations': route.request.post_data_json['texts']}})
                if path == '/api/model-settings' and route.request.method == 'POST':
                    writes.append(path)
                    data['settings'] = route.request.post_data_json
                payload = {'/api/courses': [course], '/api/defaults': {}, '/api/course': {
                    'course': course, 'jobs': [], 'runner': {'available': True}},
                    '/api/model-settings': data}.get(path, {})
                route.fulfill(json={'ok': True, 'data': payload})

            page.route('http://127.0.0.1:9184/**', respond)
            page.goto('http://127.0.0.1:9184/?page=materials&course=demo#token=test')
            open_settings = page.locator('.model-settings-open')
            open_settings.click()
            dialog = page.locator('#model-settings')
            expect(dialog.locator('fieldset')).to_have_count(3)
            expect(dialog.locator('[name=organize-effort]')).to_have_value('low')
            expect(dialog.locator('[name=slides-effort]')).to_have_value('ultra')
            dialog.locator('[name=slides-model]').select_option('small')
            expect(dialog.locator('[name=slides-effort]')).to_have_value('medium')
            expect(dialog.locator('[name=analysis-effort]')).to_have_value('ultra')
            dialog.get_by_text('保存设置', exact=True).click()
            expect(dialog).to_have_count(0)
            self.assertEqual(writes, ['/api/model-settings'])
            self.assertEqual(data['settings']['profiles']['slides'], {'model': 'small', 'effort': 'medium'})
            page.set_viewport_size({'width': 350, 'height': 740})
            page.locator('#language-toggle').click()
            open_settings.click()
            expect(dialog).to_contain_text('Model settings')
            expect(dialog.locator('[name=slides-model]')).to_have_value('small')
            self.assertTrue(dialog.evaluate('node => node.scrollWidth <= node.clientWidth'))
            dialog.locator('[name=policy]').select_option('fixed')
            expect(dialog.locator('fieldset')).to_have_count(1)
            dialog.locator('[name=fixed-effort]').select_option('high')
            dialog.get_by_text('Save settings', exact=True).click()
            expect(dialog).to_have_count(0)
            self.assertEqual(data['settings']['mode'], 'fixed')
            open_settings.click()
            dialog.get_by_text('Reset defaults', exact=True).click()
            expect(dialog.locator('[name=slides-model]')).to_have_value('sol')
            page.keyboard.press('Escape')
            expect(dialog).to_have_count(0)
            self.assertEqual(len(writes), 2)
            codex = dict(data, installed=True)
            codex['settings']['framework'] = 'codex'
            other = {'framework': 'dsh', 'mode': 'auto', 'profiles': {
                key: {'model': 'deepseek-flash' if key == 'organize' else 'deepseek-v4-pro',
                      'effort': 'low' if key == 'organize' else 'high'}
                for key in ('organize', 'slides', 'analysis', 'fixed')}}
            data['frameworks'] = {'codex': codex, 'dsh': {
                'settings': other, 'defaults': other, 'installed': False,
                'models': {'deepseek-flash': ['low', 'high'], 'deepseek-v4-pro': ['high', 'max']}}}
            open_settings.click()
            framework = dialog.locator('[name=framework]')
            framework.select_option('dsh')
            expect(dialog).to_contain_text('CLI not detected')
            expect(dialog.locator('[name=slides-effort]')).to_have_value('high')
            expect(dialog.locator('[name=organize-effort]')).to_have_value('low')
            dialog.locator('[name=slides-effort]').select_option('max')
            framework.select_option('codex')
            expect(dialog.locator('[name=policy]')).to_have_value('fixed')
            framework.select_option('dsh')
            expect(dialog.locator('[name=slides-effort]')).to_have_value('max')
            self.assertTrue(dialog.evaluate('node => node.scrollWidth <= node.clientWidth'))
            dialog.get_by_text('Save settings', exact=True).click()
            expect(dialog).to_have_count(0)
            self.assertEqual(data['settings']['framework'], 'dsh')
            self.assertEqual(data['settings']['profiles']['slides']['effort'], 'max')
            self.assertEqual(errors, [])
            browser.close()
