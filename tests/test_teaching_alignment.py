"""Regression coverage for old packages with stale classroom associations."""
from copy import deepcopy
import unittest

from good_student.classroom_match import link_items, realign_teaching


def remark(text, **extras):
    item = dict(id='a', kind='knowledge', topic='神经网络', text=text, brief='',
                source_refs=[dict(source_id='notes', quote=text)],
                chapter_ids=['network'], page_refs=[dict(source_id='slides', page=4)],
                question_ids=['stale'], comparison_ids=['stale'], code_ids=[])
    item.update(extras)
    return item


class TeachingAlignment(unittest.TestCase):
    def setUp(self):
        self.sources = {
            'slides': dict(id='slides', kind='material', location_type='slide', pages=[
                dict(number=3, text='激活函数\n阶跃函数与 Sigmoid 的区别'),
                dict(number=4, text='多层前馈网络结构\n多层网络包含隐层，层间单向连接。')]),
            'model': dict(id='model', kind='material', location_type='slide', pages=[
                dict(number=8, text='目录页\n过采样方法 SMOTE'),
                dict(number=27, text='类别不平衡\n过采样 (SMOTE) 和欠采样')])}
        self.chapters = [
            dict(id='network', title='神经网络', material_bindings=[dict(source_id='slides')],
                 questions=[dict(id='n', question='为什么使用阶跃函数代替 Sigmoid？')]),
            dict(id='sampling', title='线性模型', material_bindings=[dict(source_id='model')],
                 questions=[dict(id='s', question='为什么要对少数类过采样？'),
                            dict(id='generic', question='线性模型的输入怎样表示？')])]
        self.pairs = [dict(id='sample', title='过采样与欠采样'), dict(id='net', title='神经网络')]

    def align(self, *items):
        records = list(items)
        self.assertIs(realign_teaching(records, self.sources, self.chapters, self.pairs), records)
        return records[0]

    def test_review_pages_are_bounded_to_selected_material(self):
        from good_student.lesson_alignment import slide_evidence
        refs = [dict(source_id=s, page=n) for s,n in
                [('other', 1), ('notes', 1), ('slides', 4), ('model', 27), ('slides', 3)]]
        self.sources['notes'] = dict(kind='transcript', pages=[dict(number=1, text='private')])
        context = slide_evidence(remark('隐层', page_refs=refs), self.sources)
        self.assertEqual([r['page'] for r in context], [4, 27])
        self.assertIn('前馈', context[0]['excerpt'])

    def test_package_link_cache_does_not_reuse_edits_or_stale_ocr(self):
        from good_student.lesson_alignment import project_teaching
        state = dict(sources=self.sources)
        template = dict(manifest=dict(id='pack', source_ids=list(self.sources), chapters=self.chapters),
                        classroom=dict(items=[remark('多层前馈网络包含隐层。')]), chapters=[], comparisons=self.pairs)
        def read():
            bundle = deepcopy(template)
            project_teaching(bundle, state)
            return bundle['classroom']['items'][0]
        first = read()
        self.assertEqual(first['alignment'], 'page')
        first['page_refs'].clear()
        self.assertEqual(read()['page_refs'], [dict(source_id='slides', page=4)])
        self.sources['slides']['pages'][1]['text'] = '课堂签到'
        self.assertFalse(read()['page_refs'])
        self.sources['slides']['pages'][1]['text'] = '多层前馈网络包含隐层'
        template['manifest']['input_sources'] = [dict(id='slides', sha256='old')]
        self.assertFalse(read()['page_refs'])
        self.assertNotIn('alignment', template['classroom']['items'][0])

    def test_context_is_chapter_balanced_and_excludes_bad_matches(self):
        from good_student.classroom_flow import _adopted
        rows = [remark('网络', id=str(i), reviewed=True, brief=str(i)) for i in range(75)]
        rows += [remark('错误解释', alignment='unverified', id='bad', reviewed=True, brief='bad'),
                 remark('过采样', id='second', reviewed=True, chapter_ids=['sampling'], brief='过采样')]
        result = _adopted(rows)
        self.assertEqual(len(result), 60)
        self.assertEqual(result[1]['id'], 'second')
        self.assertNotIn('bad', [r['id'] for r in result])

    def test_stale_topic_does_not_override_explanation_and_two_original_segments(self):
        item = remark('过采样可在少数类近邻间插值，欠采样会损失信息。',
                      brief='过采样与欠采样', manual_match=True,
                      source_refs=[dict(source_id='notes', quote='方法之一是 SMOTE。'),
                                   dict(source_id='notes', quote='过采样增加稀有样本，这类插值')])
        evidence = deepcopy(item['source_refs'])
        self.align(item)
        self.assertEqual(item['chapter_ids'], ['sampling'])
        self.assertEqual(item['page_refs'], [dict(source_id='model', page=27)])
        self.assertEqual(item['question_ids'], ['s'])
        self.assertEqual(item['comparison_ids'], ['sample'])
        self.assertEqual(item['alignment'], 'page')
        self.assertEqual(item['source_refs'], evidence)
        before = deepcopy(item)
        self.align(item)
        self.assertEqual(item, before)

    def test_brief_and_title_cannot_replace_unrelated_speech(self):
        item = remark('过采样可在少数类近邻间插值。', brief='多层前馈网络结构',
                      source_refs=[dict(source_id='notes', quote='多层前馈网络结构包含隐层。')])
        self.chapters[0]['questions'].append(dict(id='owned', item_id='a', question='老师说了什么？'))
        self.align(item)
        self.assertEqual(item['alignment'], 'unverified')
        for field in ('chapter_ids', 'page_refs', 'comparison_ids'):
            self.assertEqual(item[field], [])
        self.assertEqual(item['question_ids'], ['owned'])
        self.assertEqual(item['text'], '过采样可在少数类近邻间插值。')

    def test_ambiguous_page_downgrades_but_supported_manual_page_survives(self):
        text = '多层前馈网络包含隐层。'
        self.sources['slides']['pages'].append(dict(number=5, text=self.sources['slides']['pages'][1]['text']))
        guessed = remark(text)
        manual = remark(text, id='m', manual_match=True)
        self.align(guessed, manual)
        self.assertEqual(guessed['chapter_ids'], ['network'])
        self.assertEqual(guessed['alignment'], 'chapter')
        self.assertEqual(guessed['page_refs'], [])
        self.assertEqual(manual['page_refs'], [dict(source_id='slides', page=4)])

    def test_unknown_topic_and_only_generic_matches_stay_at_course_level(self):
        item = self.align(remark('地理围栏应校验定位精度。'))
        self.assertEqual(item['alignment'], 'course')
        self.assertFalse(item['chapter_ids'])
        ungrounded = self.align(remark('需要注意模型的输入。', source_refs=[]))
        self.assertEqual(ungrounded['alignment'], 'unverified')
        self.assertFalse(ungrounded['page_refs'])

    def test_repeated_deck_term_alone_cannot_select_page(self):
        self.sources['slides']['pages'] = [dict(number=n, text=f'HDFS {n} 章内容') for n in range(1, 9)]
        self.chapters[0]['title'] = 'HDFS'
        item = self.align(remark('HDFS 要看存储副本的位置。'))
        self.assertEqual(item['alignment'], 'chapter')
        self.assertFalse(item['page_refs'])

    def test_recheck_skips_exam_claims_and_code_programs(self):
        records = [remark('过采样方法', **flag) for flag in
                   (dict(kind='code'), dict(kind='priority'), dict(teacher_explicit=True),
                    dict(claim_type='exclude'), dict(user_confirmed=True), dict(reason='范围不明'))]
        original = deepcopy(records)
        self.align(*records, remark('线性模型的过采样方法。', id='other'))
        self.assertEqual(records, original)

    def test_do_not_reverse_operations_or_infer_page_from_program_dependency(self):
        backwards = remark('上传 HDFS 文件需要分块。', source_refs=[
            dict(source_id='notes', quote='下载 HDFS 文件需要分块。')])
        lesson = remark('WordCount 合并计数。', id='count', code_ids=['program'])
        program = dict(id='program', kind='code', chapter_ids=['lab'], code_ids=['helper'])
        self.chapters.append(dict(id='lab', title='实验一'))
        self.align(backwards, lesson, program)
        self.assertEqual(backwards['alignment'], 'unverified')
        self.assertEqual(lesson['chapter_ids'], ['lab'])
        self.assertEqual(lesson['code_ids'], ['program'])
        self.assertEqual(lesson['page_refs'], [])
        self.assertEqual(program['code_ids'], ['helper'])

    def test_new_and_existing_packages_share_grounding_and_correction_rules(self):
        item = remark('阶跃函数与 Sigmoid 的区别。', corrections=[{'from': '西格莫德', 'to': 'Sigmoid'}],
                      source_refs=[dict(source_id='notes', quote='阶跃函数与西格莫德的区别。')])
        link_items([item], list(self.sources.values()), self.chapters, {'net': self.pairs[1]})
        self.assertEqual(item['page_refs'], [dict(source_id='slides', page=3)])
        self.assertEqual(item['question_ids'], ['n'])
        self.assertIn('西格莫德', item['source_refs'][0]['quote'])
        before = deepcopy(item)
        self.align(item)
        self.assertEqual(item, before)
