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

    def read(self, overview, chapters=None, focus=None, nodes=None):
        web = Path(__file__).resolve().parents[1] / 'web'
        course = {'id': 'net', 'name': '计算机网络', 'mode': 'high'}
        package = {'manifest': {'id': 'm1'}, 'chapters': chapters or [], 'mindmap': overview}
        if nodes is not None:
            package['mindmap_nodes'] = nodes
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

    def test_distilled_course_and_chapter_display_only_their_own_takeaways(self):
        chapter_nodes = dict(label='热量传递', distilled=True, children=[
            dict(label='方向判断', takeaway='热量自发地由高温处向低温处传递。')])
        chapters = [dict(id='heat', title='第一章 热量传递', mindmap_nodes=chapter_nodes),
                    dict(id='unmatched', title='附录', mindmap="mindmap\n  附录\n    辅助数值")]
        course_nodes = dict(label='能量传递', distilled=True, children=[
            dict(label='温差驱动传热', chapter_id='heat', takeaway='温差越大，传热的驱动力越大。')])
        page = self.read('旧图', chapters, nodes=course_nodes)
        self.assertEqual(page.locator('.map-title').all_text_contents(), ['能量传递', '温差驱动传热'])
        self.assertEqual(page.locator('.map-takeaway').inner_text(), '温差越大，传热的驱动力越大。')
        self.assertEqual(page.locator('.map-navigation').count(), 1)
        self.assertEqual(page.locator('.map-tree .badge').count(), 0)
        self.assertEqual(page.locator('#map-scope option').count(), 3)
        page.locator('#map-scope').select_option('heat')
        self.assertEqual(page.locator('.map-title').all_text_contents(), ['热量传递', '方向判断'])
        self.assertIn('高温处', page.locator('.map-takeaway').inner_text())

    def test_legacy_course_does_not_graft_chapter_trees_onto_topic_outline(self):
        overview = 'mindmap\n  root((世界史))\n    迁徙\n      环境变化\n      资源分布\n    贸易\n      航线'
        chapters = [dict(id=str(i), title=f'第{i}章 资料{i}', mindmap='mindmap\n  资料\n    年份\n    城市')
                    for i in range(1, 20)]
        chapters.append(dict(id='t', title='贸易', mindmap='mindmap\n  贸易\n    港口清单\n    货物种类'))
        page = self.read(overview, chapters)
        self.assertEqual(page.locator('.map-title').all_text_contents(),
                         ['世界史', '迁徙', '环境变化', '资源分布', '贸易', '航线'])
        self.assertEqual(page.locator('.map-navigation').count(), 1)
        self.assertEqual(page.locator('#map-scope option').count(), 21)

    def test_legacy_short_examples_stay_reachable_and_focus_remains_visible(self):
        overview = 'mindmap\n  root((分类))\n    例词表\n' + ''.join(f'      词{i}\n' for i in range(9))
        page = self.read(overview, focus=[dict(topic_title='词2', source_type='user_designated', status='active')])
        self.assertEqual(page.locator('.map-title').all_text_contents(), ['分类', '例词表', '词2'])
        self.assertIn('用户指定', page.locator('.map-node').filter(has_text='词2').inner_text())
        page.locator('.map-details summary').click()
        self.assertEqual(page.locator('.map-details p').count(), 8)

    def test_missing_overview_still_links_available_chapters(self):
        chapters = [dict(id=str(i), title=f'资料{i}', mindmap='') for i in range(3)]
        page = self.read('', chapters)
        self.assertEqual(page.locator('.map-navigation').count(), 3)
        self.assertEqual(page.locator('#map-scope option').count(), 4)

    def test_encoded_labels_are_literal_not_html(self):
        source = ('mindmap\n  root((A &#38; B))\n    a["&#x3c;img src=x&#62;"]\n    graph theory\n    class 继承\n'
                  '    n4["映射｜函数 f&#40;x&#41; 的每个输入只能对应一个输出。"]')
        page = self.read(source)
        self.assertEqual(page.locator('.map-title').all_text_contents(),
                         ['A & B', '<img src=x>', 'graph theory', 'class 继承', '映射'])
        self.assertIn('每个输入只能对应一个输出', page.locator('.map-takeaway').inner_text())
        self.assertEqual(page.locator('.map-tree img').count(), 0)

    def test_dense_takeaways_visible_before_expansion_and_fit_small_viewports(self):
        entries = [dict(label=f'过程{i}', takeaway='应该先区分起点与终点，' + 'veryLongIdentifier' * 6,
                        children=[dict(label='过程判断方法')]) for i in range(15)]
        page = self.read('', nodes=dict(label='过程分析', distilled=True, children=entries))
        page.set_viewport_size({'width': 375, 'height': 800})
        branch = page.locator('.map-tree button.map-node').nth(1)
        self.assertEqual(branch.get_attribute('aria-expanded'), 'false')
        self.assertTrue(branch.locator('.map-takeaway').is_visible())
        self.assertTrue(page.locator('.mindmap').evaluate('e => e.scrollWidth <= e.clientWidth + 1'))
        branch.click()
        self.assertEqual(branch.get_attribute('aria-expanded'), 'true')
        page.get_by_role('button', name='收起分支').click()
        self.assertEqual(branch.get_attribute('aria-expanded'), 'false')
        page.get_by_role('button', name='展开全部').click()
        self.assertEqual(branch.get_attribute('aria-expanded'), 'true')
