"""Independent simulation assembly with a scoped, reusable question bank."""

from pathlib import Path
import tempfile
import unittest

from good_student.jobs import JobManager
from good_student.paper_jobs import finish_paper, is_original_paper, prepare_paper
from good_student.service import StudentService
from good_student.storage import DataError


class PaperJobsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = StudentService(self.root / 'data')
        self.cid = self.service.store.create('数据结构', 'pass')['course']['id']
        self.exam = self.add_file('样卷.md', 'exam',
                                 '一、选择题（共2题，共6分）\n'
                                 '第1题：栈采用哪种顺序？\nA. 后进先出\nB. 先进先出\n答案：A\n'
                                 '第2题：在哪一端执行出栈？\nA. 栈底\nB. 栈顶\n答案：B')
        self.lesson = self.add_file('讲义.md', 'material',
                                    '# 栈\n栈采用后进先出。入栈和出栈均在栈顶完成。')
        self.scope = [self.exam, self.lesson]
        self.state = self.service.store.read(self.cid)
        self.ids = [qid for qid, q in self.state['questions'].items() if q.get('source_id') == self.exam]

    def add_file(self, name, kind, text):
        path = self.root / name
        path.write_text(text, encoding='utf-8')
        return self.service.import_material(self.cid, path, kind)['source']['id']

    def job(self, exam=None, scope=None):
        return JobManager(self.service).create(self.cid, scope or self.scope, kind='paper',
                                               settings={'exam_source_id': exam or self.exam})

    def test_build_uses_only_selected_exams_and_does_not_restart_cancelled_paper(self):
        from good_student.paper_workflow import queue_build_paper

        jobs = JobManager(self.service)
        build = jobs.create(self.cid, [self.lesson])
        self.assertIsNone(queue_build_paper(self.service, jobs, build))
        jobs.cancel(self.cid, build['id'])
        build = jobs.create(self.cid, self.scope)
        paper = queue_build_paper(self.service, jobs, build)
        self.assertEqual(paper['settings']['exam_source_id'], self.exam)
        self.assertEqual(paper['settings']['parent_build_id'], build['id'])
        self.assertEqual(paper['source_ids'], self.scope)
        jobs.cancel(self.cid, paper['id'])
        again = queue_build_paper(self.service, jobs, build)
        self.assertEqual((again['id'], again['status']), (paper['id'], 'cancelled'))

    def test_repairs_only_the_missing_explanations_without_a_chapter_package(self):
        job = self.job()
        draft = prepare_paper(self.service, job)
        self.assertIsNone(draft['base_package_id'])
        self.assertEqual([part['count'] for part in draft['missing']], [2])
        self.assertEqual(draft['missing'][0]['original_question_ids'], self.ids)
        before = self.service.store.read(self.cid)
        additions = [{'section': '选择题', 'questions': [
            {'question_id': self.ids[0], 'explanation': '栈顶取出最后入栈的元素。'},
            {'question_id': self.ids[1], 'explanation': '栈只允许在一端操作。'},
        ]}]
        result = finish_paper(self.service, job, draft, additions)
        self.assertEqual(result['metrics'], {'reused': 0, 'generated': 0, 'added': 2, 'repaired': 2})
        self.assertEqual(result['paper']['total_points'], 6)
        self.assertEqual([q['answer'] for q in result['questions']], ['A', 'B'])
        self.assertEqual(result['paper']['sections'][0]['points'], 6)
        self.assertEqual([q['points'] for q in result['questions']], [None, None])
        self.assertTrue(is_original_paper(result))
        self.assertEqual(self.service.store.read(self.cid), before)

    def test_reassembles_saved_paper_without_regeneration(self):
        first = self.job()
        draft = prepare_paper(self.service, first)
        first_paper = finish_paper(self.service, first, draft, [{'section': '选择题', 'questions': [
            {'question_id': qid, 'explanation': '根据栈的操作规则选择。'} for qid in self.ids
        ]}])
        path = self.service.store.contained(self.cid, f"jobs/{first['id']}/paper.json")
        from good_student.storage import atomic_json
        atomic_json(path, first_paper)
        next_job = self.job()
        next_draft = prepare_paper(self.service, next_job)
        self.assertFalse(next_draft['missing'])
        fresh = finish_paper(self.service, next_job, next_draft)
        self.assertNotEqual(fresh['id'], first_paper['id'])
        self.assertEqual(fresh['paper'], first_paper['paper'])
        self.assertEqual(fresh['metrics']['reused'], 2)
        self.assertEqual(fresh['metrics']['added'], 0)

    def test_rejects_supplement_answer_outside_frozen_scope(self):
        outside = self.add_file('未选笔记.md', 'material', '# 参考\n此文件未选入。')
        job = self.job()
        draft = prepare_paper(self.service, job)
        additions = [{'section': '选择题', 'questions': [
            {'question_id': self.ids[0], 'explanation': '栈后进先出。',
             'answer_source_refs': [{'source_id': outside, 'locator': {'text_block': 1}}]},
            {'question_id': self.ids[1], 'explanation': '栈只允许在一端操作。'},
        ]}]
        with self.assertRaises(DataError):
            finish_paper(self.service, job, draft, additions)

    def test_rejects_filling_a_gap_with_a_new_question(self):
        job = self.job()
        draft = prepare_paper(self.service, job)
        additions = [{'section': '选择题', 'questions': [
            {'question': '最后入栈的元素何时离开？', 'answer': 'A', 'options': ['最先', '最后'],
             'explanation': '栈后进先出。', 'reference_ids': [self.ids[0]],
             'answer_source_refs': [{'source_id': self.lesson, 'locator': {'text_block': 1}}]},
            {'question_id': self.ids[1], 'explanation': '栈只允许在一端操作。'},
        ]}]
        before = self.service.store.read(self.cid)['questions']
        with self.assertRaisesRegex(DataError, '往年卷原题'):
            finish_paper(self.service, job, draft, additions)
        self.assertEqual(self.service.store.read(self.cid)['questions'], before)

    def test_selected_sample_gaps_are_not_filled_with_other_exam_questions(self):
        incomplete = self.add_file('缺页样卷.md', 'exam', '一、选择题（共2题，共4分）\n'
                                   '第1题：以下哪个是栈的入口？\nA. 栈顶\nB. 栈底\n答案：A')
        job = self.job(incomplete, [incomplete, *self.scope])
        with self.assertRaisesRegex(DataError, '可定位 1 / 2 道原题'):
            prepare_paper(self.service, job)

    def test_cannot_replace_printed_answer_or_options(self):
        job = self.job()
        draft = prepare_paper(self.service, job)
        items = [{'question_id': self.ids[0], 'answer': 'B', 'explanation': '测试覆盖。'},
                 {'question_id': self.ids[1], 'explanation': '栈只在栈顶操作。'}]
        with self.assertRaisesRegex(DataError, '答案不可改写'):
            finish_paper(self.service, job, draft, [{'section': '选择题', 'questions': items}])
        items[0].pop('answer')
        items[0]['options'] = ['不同选项甲', '不同选项乙']
        with self.assertRaisesRegex(DataError, '不能换题或改写题目'):
            finish_paper(self.service, job, draft, [{'section': '选择题', 'questions': items}])

    def test_visible_answer_keeps_original_stem_and_marks_practice_limit(self):
        marked = self.add_file('题面带选项答案.md', 'exam', '一、选择题（共1题，共2分）\n'
                               '第1题：以下哪个是栈的出口（A）？\nA. 栈顶\nB. 栈底\n答案：A')
        job = self.job(marked, [marked, self.lesson])
        draft = prepare_paper(self.service, job)
        qid = draft['missing'][0]['original_question_ids'][0]
        paper = finish_paper(self.service, job, draft, [{'section': '选择题', 'questions': [
            {'question_id': qid, 'explanation': '出口与入口都在栈顶。'}]}])
        self.assertIn('（A）', paper['questions'][0]['question'])
        self.assertFalse(paper['questions'][0]['independent_eligible'])
        self.assertIn('题干含答案提示', paper['questions'][0]['practice_note'])
        self.assertTrue(is_original_paper(paper))
        paper['questions'][0]['origin'] = 'ai_generated'
        self.assertFalse(is_original_paper(paper))
