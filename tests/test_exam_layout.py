"""Synthetic papers only; no course folders or external services are accessed."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from good_student.exam_layout import parse_exam


def _source(*pages):
    return {'pages': [{'number': i, 'text': text} for i, text in enumerate(pages, 1)]}


class ExamLayoutTest(unittest.TestCase):
    def test_section_type_and_answer_key_survive_english_and_mixed_headings(self):
        result = parse_exam(_source(
            'Section A: Multiple Choice (2 points)\n1. What is 2 + 2?\nA. 3\nB. 4\nAnswer: B\n'
            'Part II – True/False (2 questions)\nQ1. Water is a liquid at 20°C.\nQ2. A cube has five faces.\n'
            'Answer Key: True False\n'
            'Part C - Fill-in-the-blanks [2 marks]\n1. He ____ calm. Answer: is\n'
            'Section D: 选择题（共2分）\n1. 等价写法是哪项？ A. x+x B. x*x 答案：A'))
        a, b, c, d = result['sections']
        self.assertEqual(a['title'], 'Section A: Multiple Choice')
        card = a['questions'][0]
        self.assertEqual((card['type'], card['question'], card['answer']), ('choice', 'What is 2 + 2?', 'B'))
        self.assertEqual(card['options'], ['A. 3', 'B. 4'])
        self.assertEqual([(q['type'], q['answer']) for q in b['questions']], [('true_false', 'True'), ('true_false', 'False')])
        self.assertEqual((c['points'], c['questions'][0]['type'], c['questions'][0]['answer']), (2, 'fill_blank', 'is'))
        self.assertEqual((d['questions'][0]['type'], d['questions'][0]['answer']), ('choice', 'A'))

    def test_section_prose_code_and_numbered_steps_stay_in_their_original_question(self):
        result = parse_exam(_source(
            'Part of the document is bilingual.\nSection A illustrates an example.\n'
            'Part I: Short Answer\nQ1. Explain the following script.\n'
            '```text\nSection B: True or False\n1. Example\nAnswer: code\n```\n'
            'Part B is a literal in the example.\n请解释上面代码。\n',
            'Answer:\n1. Read the input.\n2. Print the output.\n'
            'Question 2. What is its cost?\nAnswer: linear.\nIt reads each row once.'))
        section, = result['sections']
        one, two = section['questions']
        self.assertIn('Section B: True or False\n1. Example\nAnswer: code', one['question'])
        self.assertIn('Part B is a literal', one['question'])
        self.assertEqual(one['answer_page'], 2)
        self.assertEqual(one['answer'], '1. Read the input.\n2. Print the output.')
        self.assertEqual(two['answer'], 'linear.\nIt reads each row once.')

    def test_unlabelled_results_require_a_complete_mirrored_list(self):
        result = parse_exam(_source(
            '一、综合题（共8分）\n已知两条边。\n（1）求面积。\n（2）求周长。\n（1）S=12\n（2）L=14\n'
            '二、综合题（共5分）\n（1）解释第一组资料。\n（2）解释第二组资料。\n（1）select the right example.\n'
            '三、综合题（共8分）\n（1）求面积。\n（2）求周长。\n（1）求 x=2 时的结果。\n（2）求 x=3 时的结果。'))
        first, second, third = (s['questions'][0] for s in result['sections'])
        self.assertEqual(first['answer'], '（1）S=12\n（2）L=14')
        self.assertNotIn('answer', second)
        self.assertNotIn('answer', third)

    def test_requested_underlined_form_uses_layout_not_subject_vocabulary(self):
        for title in ('信息结构', '关系模式'):
            with self.subTest(title=title), patch('good_student.exam_layout._read_pdf', return_value={1: [
                    f'一、综合题（共8分）\n将材料转换为{title}，用下划线标记必要字段。\n{title}\n选手（\ue002编号\ue003，姓名）']}):
                card = parse_exam(_source('旧文'), 'test.pdf')['sections'][0]['questions'][0]
                self.assertEqual(card['answer'], title + '\n选手（编号，姓名）')

    def test_columns_follow_gutter_not_storage_order(self):
        try:
            import pypdfium2
            from reportlab.pdfgen import canvas
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        except ImportError:
            self.skipTest('PDF fixture dependencies unavailable')
        with tempfile.TemporaryDirectory() as folder:
            pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
            file = Path(folder) / 'exam.pdf'
            c = canvas.Canvas(str(file), pagesize=(840, 600))
            c.setFont('STSong-Light', 12)
            # The right-hand stream is stored first. The left text crosses x=420.
            c.drawString(490, 550, '得分：二、单选题（共 2 分）')
            c.drawString(490, 520, '1. 下面哪个属于传输层协议？（ A ）')
            c.drawString(490, 500, 'A. TCP  B. IP  C. ARP  D. DNS')
            c.drawString(95, 550, '一、填空题（共 2 分）')
            c.drawString(95, 520, '1. 客户端请求传输协议')
            c.drawString(245, 520, 'TCP')
            c.line(235, 518, 285, 518)
            c.drawString(295, 520, '，具有面向连接的特性等。')
            c.drawString(425, 520, '续文')
            c.showPage()
            c.save()
            source = _source('错误的全页扁平顺序')
            snapshot = deepcopy(source)
            parsed = parse_exam(source, file)
            self.assertEqual(source, snapshot)
            self.assertTrue(parsed['multicolumn'])
            first, second = parsed['sections']
            left, right = first['questions'][0], second['questions'][0]
            self.assertEqual((left['column'], right['column']), (0, 1))
            self.assertEqual((left['answer'], right['answer']), ('TCP', 'A'))
            self.assertNotIn('TCP', left['question'])
            self.assertIn('TCP', left['raw'])
            self.assertIn('续文', left['question'])
            self.assertNotIn('续文', right['question'])
            self.assertEqual(len(right['options']), 4)

    def test_mixed_numbering_and_interleaved_answers(self):
        result = parse_exam(_source(
            '一、单项选择题（每小题 2 分，共 4 分）\n'
            '1. 哪种协议属于传输层？ A. TCP B. IP C. ARP D. DNS\n答案：A\n'
            '第2题 哪种协议属于网络层？ A. TCP B. IP C. ARP D. DNS\n答案：B\n'
            '二、判断题（共1题）\n3. TCP 是面向连接的协议。',
            '参考答案：正确\n三、简答题\n4. 请说明原因？ 答案：需要建立连接。'))
        one, two, three = result['sections']
        self.assertEqual((one['points'], one['expected']), (4, 2))
        self.assertEqual([q['answer'] for q in one['questions']], ['A', 'B'])
        self.assertEqual([len(q['options']) for q in one['questions']], [4, 4])
        q = two['questions'][0]
        self.assertEqual((q['label'], q['type']), ('3', 'true_false'))
        self.assertEqual((q['page'], q['answer_page'], q['end_page']), (1, 2, 2))
        self.assertEqual(three['questions'][0]['answer'], '需要建立连接。')

    def test_bare_and_punctuated_options_and_merged_stems(self):
        result = parse_exam(_source(
            '得 分：一. 选择（单选或多选题）（每题1分，共2分）\n'
            '1. [AC]选择符合条件的项\nA甲 B 乙\nC 丙 D 丁 2. 后一题？（ B ）\n'
            'A甲 B. 乙 C. 丙 D. 丁'))
        q1, q2 = result['sections'][0]['questions']
        self.assertEqual(q1['options'], ['A. 甲', 'B. 乙', 'C. 丙', 'D. 丁'])
        self.assertEqual(q2['options'], q1['options'])
        self.assertEqual((q1['answer'], q2['answer']), ('AC', 'B'))
        self.assertEqual(q1['question'], '选择符合条件的项')
        self.assertNotIn('（ B ）', q2['question'])

    def test_shared_answer_key_cross_page_and_numbered_free_response(self):
        result = parse_exam(_source('一、单选题\n1. 首题？\nA. X B. Y',
                                    '2. 次题？\nA. Y B. X\n答案：A B\n'
                                    '二、简答题\n1. 首项？\n2. 次项？\n参考答案：\n1. 甲\n补充\n2. 乙'))
        one, two = result['sections']
        self.assertEqual([(q['answer'], q['answer_page']) for q in one['questions']], [('A', 2), ('B', 2)])
        self.assertEqual([q['answer'] for q in two['questions']], ['甲\n补充', '乙'])

    def test_compound_preserves_context_and_duplicate_section_numbers(self):
        result = parse_exam(_source(
            '一、填空题（每空 1 分，共 2 分）\n1. 两空____和____。\n'
            '二（8分）下图展示一组数据。\n1. 请读图。\n2. 请说明。\n参考答案：\n1. 甲\n2. 乙\n'
            '二.（共8分）判断一组数据是否符合条件，说明理由。\n参考答案：'))
        one, two, three = result['sections']
        self.assertNotIn('expected', one)
        self.assertTrue(result['issues'])
        self.assertNotEqual(two['title'], three['title'])
        self.assertEqual(two['points'], 8)
        self.assertEqual(len(two['questions']), 1)
        card = two['questions'][0]
        self.assertTrue(card['requires_original_page'])
        self.assertIn('下图展示', card['question'])
        self.assertIn('2. 请说明。', card['question'])
        self.assertEqual(card['answer'], '1. 甲\n2. 乙')
        self.assertNotIn('参考答案', card['question'])
        image_only = three['questions'][0]
        self.assertNotIn('answer', image_only)
        self.assertTrue(image_only['issues'])
        self.assertTrue(image_only['requires_original_page'])

    def test_ocr_page_fallback_and_conflicting_single_choice(self):
        with patch('good_student.exam_layout._read_pdf', return_value={1: ['一. 单选题\n1. 题干（ AD ）'], 2: ['']}):
            result = parse_exam(_source('旧版扁平原文', 'A. 甲 B. 乙 C. 丙 D. 丁\n扫描全能王'), 'test.pdf')
        card = result['sections'][0]['questions'][0]
        self.assertEqual((card['page'], card['end_page']), (1, 2))
        self.assertEqual(card['answer'], 'AD')
        self.assertEqual(card['options'][-1], 'D. 丁')
        self.assertTrue(result['issues'])

    def test_no_guessed_answers_or_made_up_options(self):
        result = parse_exam(_source('一、选择题\n1. 比较集合 R(A) 和 S(A)\nA. 甲 B. 乙\n2. 缺选项？\nA. 甲 C. 丙'))
        one, two = result['sections'][0]['questions']
        self.assertNotIn('answer', one)
        self.assertIn('R(A)', one['question'])
        self.assertTrue(two['issues'])
        self.assertIn('C. 丙', two['raw'])
        self.assertEqual(two['options'], [])
