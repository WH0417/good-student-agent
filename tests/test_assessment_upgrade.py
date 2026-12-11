"""Regression coverage for evidence and precomputed assessment packs."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from good_student.exam import exam_blueprint, question_evidence
from good_student.packages import PackageManager
from good_student.service import StudentService
from good_student.storage import DataError


class AssessmentUpgradeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.service = StudentService(self.root / 'data')
        self.cid = self.service.store.create('数据结构', 'pass')['course']['id']
        self.manager = PackageManager(self.service)
        self.lesson = self.import_file('栈.md', 'material', '# 栈\n栈只在栈顶插入和删除，实现后进先出。')
        self.prior = self.import_file('2024年期末卷.md', 'material',
            '一、选择题（共2题，共6分）\n第1题：栈的出口位于哪一端？\nA. 栈顶\nB. 栈底\n答案：A\n'
            '第2题：栈最先移除下列哪种元素？\nA. 最早入栈的元素\nB. 最晚入栈的元素\n答案：B\n'
            '二、简答题\n第1题：解释栈采用后进先出原则的原因。\n'
            '答案：栈只允许在一端插入并移除元素，最后进入的元素位于操作端，所以最先移除。')

    def import_file(self, name, kind, text):
        path = self.root / name
        path.write_text(text, encoding='utf-8')
        return self.service.import_material(self.cid, path, kind)['source']['id']

    def create(self, source_ids):
        return self.manager.create(self.cid, {'id': 'job_ba9876543210', 'course_id': self.cid, 'source_ids': source_ids},
                                   [{'id': 'stack', 'title': '栈', 'source_ids': source_ids, 'question_count': 1}])['id']

    def content(self, questions):
        return {
            'summary': '栈只在一端执行入栈和出栈。', 'explanation': '在同一端操作使后入栈的元素遮住先入栈的元素，所以后进先出。',
            'mindmap': 'flowchart TD\nA[栈] --> B[后进先出]', 'pitfalls': ['先检查空栈。'],
            'source_refs': [{'source_id': self.lesson, 'locator': {'text_block': 1}}],
            'examples': [{'question': '先入栈A再入栈B。第一次出栈取出什么？', 'solution': '最后进入的是B，首先取出B。'}],
            'questions': questions,
        }

    def prepare(self):
        alias = self.service.exam_sources(self.cid, [self.prior])[self.prior]
        state = self.service.store.read(self.cid)
        originals = [q for q in state['questions'].values() if q['source_id'] == alias]
        pid = self.create([self.lesson, alias])
        chapter = self.manager.write_chapter(self.cid, pid, 'stack', self.content([
            {'question_id': q['id'], 'explanation': '根据栈在同一端操作的原理，对照题面与资料答案。'} for q in originals
        ]))
        return pid, alias, chapter['questions']

    def test_reclassify_preserves_old_basis_and_original_exam_evidence(self):
        old_pid = self.create([self.lesson, self.prior])
        pid, alias, originals = self.prepare()
        state = self.service.store.read(self.cid)
        previous, current = (state['sources'][sid] for sid in (self.prior, alias))
        self.assertEqual((previous['kind'], current['kind']), ('material', 'exam'))
        self.assertEqual(previous['stored_path'], current['stored_path'])
        self.assertEqual(previous['pages'], current['pages'])
        self.assertEqual(self.manager.read(self.cid, old_pid)['mock_exam_status'], 'missing')
        self.assertEqual(self.manager.read(self.cid, pid)['mock_exam_status'], 'available')
        provenance = originals[0]['question_source']
        self.assertEqual(provenance['label'], '试卷原题')
        self.assertEqual(provenance['refs'][0]['filename'], '2024年期末卷.md')
        self.assertEqual(provenance['refs'][0]['question_label'], '1')

    def test_mock_exam_rejects_half_paper_repeated_ids_and_invented_scores(self):
        pid, alias, originals = self.prepare()
        state = self.service.store.read(self.cid)
        layout = exam_blueprint(state, alias)
        self.assertEqual(layout, [{'title': '选择题', 'question_count': 2, 'exact': True, 'points': 6},
                                  {'title': '简答题', 'question_count': 1, 'exact': False}])
        paper = {'title': '期末仿真卷', 'source_refs': [{'source_id': alias, 'locator': {'text_block': 1}}],
                 'sections': [{'title': '选择题', 'points': 6, 'question_ids': [q['id'] for q in originals[:2]]},
                              {'title': '简答题', 'question_ids': [originals[2]['id']]}]}
        variants = [dict(paper, sections=paper['sections'][:1]), deepcopy(paper), deepcopy(paper), deepcopy(paper)]
        variants[1]['sections'][0]['question_ids'] = [originals[0]['id']]
        variants[2]['sections'][0]['question_ids'] = [originals[0]['id']] * 2
        variants[3]['sections'][1]['points'] = 5
        for rejected in variants:
            with self.assertRaises(DataError):
                self.manager.write_mock_exam(self.cid, pid, rejected)
        self.assertEqual(self.manager.read(self.cid, pid)['mock_exam_status'], 'available')
        stored = self.manager.write_mock_exam(self.cid, pid, paper)
        bundle = self.manager.read(self.cid, pid)
        self.assertEqual(bundle['mock_exam_status'], 'ready')
        self.assertEqual(bundle['mock_exam'], stored)
        self.assertEqual(len(bundle['mock_exam']['sections']), 2)

    def test_five_sections_do_not_block_chapter_publication_without_a_mock(self):
        paper = self.import_file('五类题试卷.md', 'exam',
            '一、选择题（共1题，共2分）\n第1题：栈的出口位于哪一端？\nA. 栈顶\nB. 栈底\n答案：A\n'
            '二、填空（每空1分，共1分）\n第1题：栈采用什么入栈与出栈原则？\n答案：后进先出\n'
            '三、简答题\n第1题：解释栈采用后进先出原则的原因。\n答案：栈只在一端进出。\n'
            '四、应用题\n第1题：分析先入栈甲再入栈乙的出栈顺序。\n答案：先乙后甲。\n'
            '五、综合设计题\n第1题：给出用数组实现栈的基本步骤。\n答案：保存栈顶下标，再更新元素与下标。')
        state = self.service.store.read(self.cid)
        layout = exam_blueprint(state, paper)
        self.assertEqual([section['title'] for section in layout], ['选择题', '填空', '简答题', '应用题', '综合设计题'])
        self.assertEqual([section['question_count'] for section in layout], [1, 1, 1, 1, 1])
        pid = self.create([self.lesson, paper])
        originals = [{'question_id': q['id'], 'explanation': '用栈顶的进出顺序逐步推导。'}
                     for q in state['questions'].values() if q['source_id'] == paper]
        chapter = self.content(originals)
        chapter['source_refs'].append({'source_id': paper, 'locator': {'text_block': 1}})
        self.manager.write_chapter(self.cid, pid, 'stack', chapter)
        self.manager.write_overview(self.cid, pid, '按先理解操作方式，再利用练习复盘顺序的路径学习。',
                                    'mindmap\n root((课程))\n  栈', comparisons=[], comparison_note='本轮资料只说明栈。')
        self.assertEqual(self.manager.publish(self.cid, pid)['status'], 'complete')
        published = self.manager.read(self.cid, pid)
        self.assertEqual(published['mock_exam_status'], 'available')
        self.assertIsNone(published['mock_exam'])

    def test_variant_links_exact_focus_and_updates_after_retraction(self):
        _, alias, originals = self.prepare()
        matching = self.service.add_focus(self.cid, '后进先出', '考试复习时先练这类解题。')
        unrelated = self.service.add_focus(self.cid, '归并排序', '稍后复习。')
        pid = self.create([self.lesson, alias])
        question = {'question': '用后进先出原则推断依次入栈1、2、3后首次取出哪个数？',
                    'answer': '3', 'explanation': '3最后进入，位于栈顶。', 'reference_ids': [originals[0]['id']],
                    'source_ids': [self.lesson, alias], 'focus_ids': [unrelated['id']]}
        with self.assertRaisesRegex(DataError, '匹配题干'):
            self.manager.write_chapter(self.cid, pid, 'stack', self.content([question]))
        question['focus_ids'] = [matching['id']]
        chapter = self.manager.write_chapter(self.cid, pid, 'stack', self.content([question]))
        generated = chapter['questions'][0]
        self.assertEqual(generated['focus_ids'], [matching['id']])
        self.assertEqual(generated['question_source']['label'], 'Agent 变式')
        self.assertEqual(generated['question_source']['reference_ids'], [originals[0]['id']])
        self.service.retract_focus(self.cid, matching['id'], '已取消')
        self.assertEqual(self.manager.read(self.cid, pid)['practice'][0]['focus_ids'], [])

    def test_answer_returns_saved_open_reference_without_waiting(self):
        pid, _, originals = self.prepare()
        expected = dict(originals[-1], reference_package_id=pid)
        result = self.service.answer(self.cid, expected['id'], '由栈顶限制决定。', reference=expected)
        self.assertEqual(result['result'], 'unsure')
        self.assertTrue(result['independent'])
        self.assertEqual(result['reference']['answer'], expected['answer'])
        self.assertEqual(result['reference']['explanation'], expected['explanation'])
        self.assertEqual(result['reference']['reference_version'], expected['reference_version'])
        after = self.service.answer(self.cid, expected['id'], '先从栈顶取出。', reference=expected)
        self.assertFalse(after['independent'])
        self.assertTrue(after['answer_viewed'])
        self.assertNotIn('reference', self.service.store.read(self.cid)['attempts'][0])

    def test_unselected_answer_source_does_not_leak_into_prepared_pack(self):
        exam = self.import_file('孤立题.md', 'exam', '第1题：为什么在栈顶执行两种操作能保证顺序？')
        solution = self.import_file('孤立题答案.md', 'solution', '第1题：同一端进出导致后来的先离开。')
        state = self.service.store.read(self.cid)
        question = next(q for q in state['questions'].values() if q['source_id'] == exam)
        self.assertEqual(question['answer_source_id'], solution)
        self.assertTrue(question['answer'])
        pid = self.create([self.lesson, exam])
        self.manager.write_chapter(self.cid, pid, 'stack', self.content([{'question_id': question['id']}]))
        presented = self.manager.read(self.cid, pid)['practice'][0]
        self.assertIsNone(presented['answer'])
        self.assertEqual(presented['answer_status'], 'needs_support')
        self.assertNotIn(solution, presented['source_ids'])
        self.assertEqual(question_evidence(question, state)['question_source']['refs'][0]['source_id'], exam)
