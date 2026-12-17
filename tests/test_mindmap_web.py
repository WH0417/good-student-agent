"""Exercise complete, chapter-only and legacy diagrams in the reader."""
from pathlib import Path
import unittest
from urllib.parse import urlsplit

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, 'Requires Playwright')
class MindmapWebTest(unittest.TestCase):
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
                raise unittest.SkipTest('Requires Chromium')
        cls.addClassCleanup(cls.browser.close)

    def read(self, overview, chapters=None, focus=None):
        web = Path(__file__).resolve().parents[1] / 'web'
        course = {'id': 'net', 'name': '计算机网络', 'mode': 'high'}
        package = {'manifest': {'id': 'm1'}, 'chapters': chapters or [], 'mindmap': overview}
        detail = {'course': course, 'package': package, 'focus': focus or []}
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_default_timeout(4000)
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        self.addCleanup(self.assertEqual, errors, [])

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith('/api/'):
                return route.fulfill(path=str(web / (path.lstrip('/') or 'index.html')))
            data = {'/api/courses': [course], '/api/course': detail, '/api/activity': detail}
            return route.fulfill(json={'ok': True, 'data': data.get(path, {})})

        page.route('**/*', respond)
        page.goto('http://127.0.0.1:9178/?page=map&course=net#token=test')
        page.locator('.map-tree').wait_for()
        return page

    def test_dense_map_preserves_short_terms_and_promotes_useful_descendants(self):
        noisy = ''.join(f'    第{i}页\n      目录\n        IP\n        /24\n' for i in range(1, 90))
        overview = ('mindmap\n  root((网络层))\n' + noisy +
                    '    例题1\n      地址与转发\n        最长前缀匹配\n'
                    '    地址与转发\n      最长前缀匹配。\n      示例：192.168.1.7\n'
                    '    C\n    C++\n    Mb\n    MB\n    0 < x < 8\n    -1\n'
                    '    目录结构\n    谢谢大家！\n    水印：仅供内部交流\n    表3\n')
        page = self.read(overview, focus=[{'id': 'f', 'topic_title': '表3', 'source_type': 'user_designated',
                                           'status': 'active'}])
        labels = page.locator('.map-node > span:first-child').all_text_contents()
        self.assertEqual(labels, ['网络层', 'IP', '/24', '地址与转发', '最长前缀匹配', 'C', 'C++', 'Mb', 'MB',
                                  '0 < x < 8', '-1', '目录结构', '表3'])
        self.assertIn('用户指定', page.locator('.map-node').filter(has_text='表3').inner_text())
        page.locator('.map-tree details summary').click()
        self.assertTrue(page.get_by_text('示例：192.168.1.7', exact=True).is_visible())

    def test_chapter_prefixes_and_details_do_not_duplicate_overview_branches(self):
        overview = 'mindmap\n  root((计算机网络))\n    物理层\n      信道\n    网络层\n      IP\n'
        chapters = [{'id': 'c2', 'title': 'CH2-6ed 物理层', 'mindmap': 'mindmap\n  物理层\n    信道\n      信噪比'},
                    {'id': 'c4', 'title': '第4章 网络层', 'mindmap': 'mindmap\n  网络层\n    IP\n    第25页\n      分片'}]
        page = self.read(overview, chapters)
        labels = page.locator('.map-node > span:first-child')
        self.assertEqual(labels.all_text_contents(), ['计算机网络', '物理层', '信道', '信噪比', '网络层', 'IP', '分片'])
        self.assertEqual(page.locator('.map-navigation').count(), 2)
        page.locator('#map-scope').select_option('c4')
        self.assertEqual(labels.all_text_contents(), ['网络层', 'IP', '分片'])

    def test_ambiguous_chapter_names_stay_separate_and_focus_ids_survive(self):
        overview = {'label': '课程', 'children': [{'label': '实验'}, {'label': '示例1', 'focus_ids': ['f']}]}
        chapters = [{'id': str(n), 'title': f'第{n}章 实验', 'mindmap': f'mindmap\n  实验\n    操作{n}'} for n in (1, 2)]
        page = self.read(overview, chapters, [{'id': 'f', 'topic_title': '实验要求', 'source_type': 'user_designated',
                                               'status': 'active'}])
        self.assertEqual(page.locator('.map-navigation').count(), 2)
        self.assertIn('用户指定', page.locator('.map-node').filter(has_text='示例1').inner_text())
        self.assertEqual(page.locator('.map-node').filter(has_text='操作').count(), 2)

    def test_flowchart_keeps_shared_edges_and_cycles_after_filtering(self):
        source = ('flowchart TD\nA[网络] --> B[概念]\nA --> C[应用]\n'
                  'B --> D[DNS]\nC --> D\nC --> D\nD --> A\nB --> E[第 6 页]\nE --> F[UDP]')
        page = self.read(source)
        labels = page.locator('.map-node > span:first-child').all_text_contents()
        self.assertEqual(labels, ['网络', '概念', 'DNS', 'UDP', '应用'])
        self.assertEqual(len(page.locator('.map-related').all_text_contents()), 2)

    def test_detail_values_remain_available_without_hiding_pinned_values(self):
        overview = ('mindmap\n  root((目录))\n    图\n    表\n    IP 地址\n    IP地址\n'
                    '    Mb\n    MB\n    端口示例\n      80\n      81\n      82\n      83\n      84\n'
                    '    端口上限\n      65535')
        focus = [{'topic_title': text, 'source_type': 'user_designated', 'status': 'active'}
                 for text in ['80', 'MB']]
        page = self.read(overview, focus=focus)
        labels = page.locator('.map-node > span:first-child').all_text_contents()
        self.assertEqual(labels, ['计算机网络', '图', '表', 'IP 地址', 'Mb', 'MB', '端口示例', '80', '端口上限', '65535'])
        self.assertEqual(page.locator('.map-tree .badge').filter(has_text='用户指定').count(), 2)
        page.locator('.map-tree details summary').click()
        self.assertEqual(page.locator('.map-tree details p').all_text_contents(), ['81', '82', '83', '84'])
