"""Regression coverage for split PDF lines and reviewed classroom headings."""
from collections import Counter
from copy import deepcopy
from unittest import TestCase

from good_student.classroom_flow import _review, _restore_review, apply_decisions
from good_student.classroom import _dictionary, _lessons
from good_student.storage import DataError


def fragment():
    return dict(id='row', kind='knowledge', topic='集', text='没有免费的午餐定理讨论平均表现。',
                brief='算法优劣依赖任务和数据分布。', source_refs=[dict(quote='集，排序算法的选择也要看输入数据。')],
                question_ids=['q'], page_refs=[dict(page=47)])


def pdf_lines(*lines):
    return dict(id='src', kind='classroom', filename='第3次课堂纪要.pdf', segments=[
        dict(text=line, speaker='unknown', locator=dict(page=2, paragraph=i))
        for i, line in enumerate(lines, 61)])


def lessons(source):
    return list(_lessons(source, _dictionary([source]), Counter()))


class KnowledgeTitles(TestCase):
    sample = ('路径搜索方法：小车沿网格找出口，先将起点放入队列，随后逐层访问相邻的格子，典',
              '型实现为BFS算法。')

    def test_new_pdf_keeps_both_original_segments(self):
        source = pdf_lines(*self.sample)
        before = deepcopy(source)
        item, = lessons(source)
        self.assertEqual(item['topic'], '路径搜索方法（BFS）')
        self.assertEqual(item['text'], ''.join(self.sample))
        self.assertEqual([r['locator']['paragraph'] for r in item['source_refs']], [61, 62])
        self.assertEqual([r['quote'] for r in item['source_refs']], list(self.sample))
        self.assertEqual(source, before)
        self.assertEqual(item['id'], lessons(pdf_lines(''.join(self.sample)))[0]['id'])

    def test_existing_review_keeps_identity_body_and_links(self):
        source = pdf_lines(*self.sample)
        state = {'sources': {'src': source}}
        quote = dict(source_id='src', locator=dict(page=2, paragraph=62), quote=self.sample[1])
        item = dict(fragment(), topic=self.sample[1][:-1], source_refs=[quote],
                    brief='逐层搜索可达的格子。', text='从起点依次探查周围的空位。', reviewed=True)
        original = deepcopy(item)
        view = apply_decisions({'items':[item]}, state)['items'][0]
        self.assertEqual(view['topic'], '路径搜索方法（BFS）')
        self.assertEqual(view['source_refs'][0], quote)
        self.assertEqual(view['source_refs'][1]['quote'], self.sample[0])
        for field in ('id','brief','text','page_refs','question_ids'):
            self.assertEqual(view[field], item[field])
        self.assertEqual(original, item)
        self.assertEqual(apply_decisions({'items':[view]}, state)['items'][0], view)
        for update in (dict(topic_reviewed=True), dict(user_confirmed=True), dict(teacher_explicit=True),
                       dict(kind='code'), dict(kind='exclude'), dict(topic='用户命名')):
            protected = dict(item, **update)
            self.assertEqual(apply_decisions({'items':[protected]}, state)['items'][0], protected)

    def test_different_concepts_with_the_same_suffix(self):
        source = pdf_lines('查准率定义：预测为正例的样本中真实正例',
                           '的占比，计算公式为 TP/(TP+FP)，衡量预测', '结果的准确程度。', '▪',
                           '查全率定义：所有真实正例中被成功预测出', '的占比，计算公式为 TP/(TP+FN)。')
        a, b = lessons(source)
        self.assertEqual([a['topic'], b['topic']], ['查准率定义', '查全率定义'])
        self.assertEqual([len(a['source_refs']), len(b['source_refs'])], [3, 2])
        self.assertIn('衡量预测结果的准确程度', a['text'])

    def test_never_join_pages_turns_headings_or_exam_scope(self):
        first, last = self.sample
        for right in ('老师：这是一条新知识。', '欠采样方法：按类别减少多数样本。',
                      '02:09:06 类别不平衡问题', '本章的考试时间是周三。', '▪ 新知识点'):
            with self.subTest(right=right):
                self.assertEqual(len(lessons(pdf_lines(first, right))), 2)
        for field in ('page','paragraph','speaker','timestamp','transcript'):
            source = pdf_lines(first, last)
            if field == 'speaker':
                source['segments'][1]['speaker'] = 'teacher'
            elif field == 'transcript':
                source['kind'] = 'transcript'
            else:
                source['segments'][1]['locator'][field] = 86
            self.assertEqual(len(lessons(source)), 2, field)

    def test_review_and_incremental_reuse(self):
        item = fragment()
        title = '没有免费的午餐定理（NFL）'
        self.assertEqual(_review(item, {'title':title}, set()), 'keep')
        newer = dict(fragment(), source_refs=[dict(quote='新的定位')])
        _restore_review(newer, item)
        self.assertEqual(newer['topic'], title)
        self.assertEqual(newer['source_refs'], [dict(quote='新的定位')])
        self.assertEqual(apply_decisions({'items':[newer]}, {})['items'][0]['topic'], title)

    def test_unlabelled_fallback_uses_the_reviewed_explanation(self):
        item = fragment()
        _review(item, {'brief':'算法的适用条件。'}, set())
        self.assertEqual(item['topic'], '算法的适用条件')

    def test_old_package_is_not_rewritten(self):
        original = fragment()
        view = apply_decisions({'items':[original]}, {})['items'][0]
        self.assertEqual(original, fragment())
        self.assertEqual(view, dict(original, topic='算法优劣依赖任务和数据分布'))

    def test_protect_intentional_titles_and_scope(self):
        for change in (dict(kind='code'), dict(kind='exclude'), dict(user_confirmed=True),
                       dict(teacher_explicit=True), dict(topic='熵'), dict(topic='C'),
                       dict(topic='集', topic_reviewed=True), dict(topic='集合运算')):
            item = dict(fragment(), **change)
            before = deepcopy(item)
            self.assertEqual(apply_decisions({'items':[item]}, {})['items'][0],before)

    def test_invalid_review_titles(self):
        for title in ('', '  ', '第一行\n第二行', '长'*121, 123):
            with self.assertRaises(DataError):
                _review(fragment(), {'title':title}, set())
        for flag in ('teacher_explicit','user_confirmed'):
            item = dict(fragment(), **{flag:True})
            _review(item, {'title':'不应覆盖'}, set())
            self.assertEqual(item['topic'],'集')
