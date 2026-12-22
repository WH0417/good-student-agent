"""Grounded chapter and course summaries without chapter subtree expansion."""
from copy import deepcopy
from unittest import TestCase

from good_student.knowledge import make_mindmap
from good_student.study_map import as_mermaid, project_maps


def chapter(code, title, body, explanation=''):
    return dict(id=code, title=title, explanation=explanation,
                mindmap='mindmap\n  root((' + title + '))\n' + body)


def package(overview, chapters, focus=()):
    return dict(manifest=dict(course_name='导论'), mindmap='mindmap\n  root((导论))\n' + overview,
                chapters=chapters, focus=focus)


class StudyMapTests(TestCase):
    def test_reuse_without_grafting_extra_chapters_or_mutating_raw_text(self):
        ch = chapter('a', '第1章 运输', '    净流量\n      变化量等于流入减流出\n    计算步骤\n      例题：120公斤\n')
        other = chapter('b', '附录', '    插图\n')
        b = package('    从局部到整体\n      运输\n', [ch, other])
        original = deepcopy(b)
        project_maps(b)
        tree = b['mindmap_nodes']
        link, = tree['children'][0]['children']
        self.assertEqual(link['chapter_id'], 'a')
        self.assertFalse(link['children'])
        self.assertNotIn('附录', as_mermaid(tree))
        self.assertEqual(ch['mindmap_nodes']['children'][0]['takeaway'], '变化量等于流入减流出')
        self.assertNotIn('公斤', as_mermaid(ch['mindmap_nodes']))
        self.assertEqual(original['chapters'][0]['mindmap'], ch['mindmap'])
        first = deepcopy(b)
        project_maps(b)
        self.assertEqual(first, b)

    def test_conditions_and_operators_round_trip(self):
        ch = chapter('b', 'Balance', '    a["Net movement｜If rate A > rate B, the stock increases"]\n')
        b = package('    Dynamics\n      Balance\n', [ch])
        project_maps(b)
        result = ch['mindmap_nodes']
        self.assertEqual(result['children'][0]['takeaway'], 'If rate A > rate B, the stock increases')
        self.assertIn('&#62;', as_mermaid(result))
        ch['mindmap'] = as_mermaid(result)
        project_maps(b)
        self.assertEqual(result, ch['mindmap_nodes'])

    def test_select_related_rule_instead_of_incidental_keyword(self):
        ch = chapter('x', '仓储', '    分工\n      调度员 分派货物\n      运输员 配送货物\n',
                     '调度员的货物清单越大越容易出错。调度员负责分派货物，运输员负责配送货物。')
        project_maps(package('    仓储\n', [ch]))
        self.assertEqual(ch['mindmap_nodes']['children'][0]['takeaway'], '调度员负责分派货物，运输员负责配送货物')

    def test_no_cross_chapter_guess_when_names_are_ambiguous(self):
        chapters = [chapter(str(n), '第%d章 实验' % n, '    设置\n      温度\n      时间\n') for n in (1, 2)]
        b = package('    实验\n', chapters)
        project_maps(b)
        self.assertNotIn('chapter_id', b['mindmap_nodes']['children'][0])
        self.assertNotIn('takeaway', b['mindmap_nodes']['children'][0])

    def test_focus_survives_dense_branch(self):
        ch = chapter('a', '测量', ''.join(f'    方法{i}\n      第{i}页\n' for i in range(20))+
                     '    界限\n      作图\n        0 < x < 8\n')
        project_maps(package('    测量\n', [ch], [dict(topic_title='0 < x < 8', source_type='user_designated')]))
        text = as_mermaid(ch['mindmap_nodes'])
        self.assertIn('0 &#60; x &#60; 8', text)
        self.assertNotIn('第1页', text)
        self.assertLess(len(text.splitlines()), 12)

    def test_never_reduce_a_graph_to_a_tree(self):
        ch = chapter('c', '阶段', '')
        ch['mindmap'] = 'flowchart TD\nA --> B\nB --> A'
        b = package('', [ch])
        b['mindmap'] = ch['mindmap']
        project_maps(b)
        self.assertNotIn('mindmap_nodes', b)
        self.assertNotIn('mindmap_nodes', ch)

    def test_dense_index_keeps_focus_and_principle(self):
        ref = dict(source_id='d', filename='图表.pdf')
        topics = {str(i): dict(title='编号%d' % i, text='', source_refs=[ref]) for i in range(28)}
        topics['principle'] = dict(title='投入产出', text='投入产出之间的差额决定库存变化。', source_refs=[ref])
        result = make_mindmap(topics, {'one': dict(topic_id='27', source_type='user_designated')})
        self.assertIn('编号27 — 用户重点', result)
        self.assertIn('投入产出之间的差额决定库存变化', result)
        self.assertLess(len(result.splitlines()), 12)
