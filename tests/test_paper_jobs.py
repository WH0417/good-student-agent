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

    def test_excluding_every_original_keeps_an_empty_result_for_this_scope_only(self):
        from good_student.paper_workflow import queue_paper, read_draft, read_paper, save_paper

        jobs = JobManager(self.service)
        self.service.set_exam_exclusions(self.cid, '栈的操作不考')
        job = queue_paper(self.service, jobs, self.cid, {'source_ids': self.scope}, {'exam_source_id': self.exam})
        self.assertEqual(job['status'], 'waiting_agent')
        lease = jobs.claim(self.cid, job['id'], 'test')['lease_token']
        with jobs.owned_commit(self.cid, job['id'], lease) as owned:
            draft = read_draft(self.service, owned)
            result = save_paper(self.service, owned, draft, {'excluded_question_ids': self.ids, 'sections': []})
        self.assertTrue(result['metrics']['model_required'])
        self.assertTrue(read_paper(self.service, jobs, self.cid)['scope_empty'])
        self.service.set_exam_exclusions(self.cid, '')
        self.assertIsNone(read_paper(self.service, jobs, self.cid))
        self.assertTrue(read_paper(self.service, jobs, self.cid, job['id'])['scope_empty'])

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

    def test_scoped_paper_omits_only_selected_originals_and_never_guesses_the_new_total(self):
        job = self.job()
        job['settings']['exam_exclusions'] = '不考出栈位置'
        draft = prepare_paper(self.service, job)
        self.assertEqual([q['id'] for q in draft['scope_questions']], self.ids)
        kept, omitted = self.ids
        with self.assertRaisesRegex(DataError, 'excluded_question_ids'):
            finish_paper(self.service, job, draft, {})
        payload = {'excluded_question_ids': [omitted], 'sections': [{'section': '选择题', 'questions': [
            {'question_id': kept, 'explanation': '后进入的元素会先取出。'}]}]}
        result = finish_paper(self.service, job, draft, payload)
        self.assertTrue(is_original_paper(result))
        self.assertEqual(result['paper']['sections'], [{'title': '选择题', 'question_ids': [kept]}])
        self.assertNotIn('total_points', result['paper'])
        self.assertEqual(result['questions'][0]['answer'], 'A')
        empty = finish_paper(self.service, job, draft, {'excluded_question_ids': self.ids})
        self.assertTrue(empty['scope_empty'])
        self.assertFalse(empty['questions'])
        with self.assertRaises(DataError):
            finish_paper(self.service, self.job(), draft, payload)

    def test_reassembles_saved_paper_without_regeneration(self):
        first = self.job()
        draft = prepare_paper(self.service, first)
        first_paper = finish_paper(self.service, first, draft, [{'section': '选择题', 'questions': [
            {'question_id': qid, 'explanation': '根据栈的操作规则选择。',
             'explanation_source_refs': [{'source_id': self.lesson, 'locator': {'text_block': 1}}]} for qid in self.ids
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
        for question in fresh['questions']:
            self.assertEqual(question['answer_source_refs'][0]['source_id'], self.exam)
            self.assertEqual(question['explanation_source_refs'], [
                {'source_id': self.lesson, 'locator': {'text_block': 1}, 'filename': '讲义.md'}])

    def test_export_specific_saved_paper_without_chapters(self):
        from fastapi.testclient import TestClient
        from good_student.paper_workflow import queue_paper, read_draft, save_paper
        from good_student.storage import atomic_json
        from good_student.workbench import create_app
        import json
        app = create_app(self.service.store.root, 'test', test_mode=True)
        jobs = app.state.jobs
        plan = lambda: queue_paper(self.service, jobs, self.cid, {'source_ids': self.scope}, {'exam_source_id': self.exam})
        first = plan()
        token = jobs.claim(self.cid, first['id'], 'test')['lease_token']
        with jobs.owned_commit(self.cid, first['id'], token) as owned:
            save_paper(self.service, owned, read_draft(self.service, first), [{'section': '选择题', 'questions': [
                {'question_id': qid, 'explanation': '对照栈顶元素的顺序。'} for qid in self.ids]}])
        second = plan()
        target = self.service.store.contained(self.cid, f'jobs/{second["id"]}/paper.json')
        modified = json.loads(target.read_text(encoding='utf-8'))
        modified['paper']['title'] = '第二份 <B>'
        atomic_json(target, modified)
        with TestClient(app, base_url='http://127.0.0.1:8765', headers={'x-session-token': 'test'}) as client:
            for selected in (first, second):
                response = client.get('/api/paper-export', params={'course_id': self.cid, 'paper_id': selected['id']})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn(selected['id'], response.headers['content-disposition'])
                self.assertEqual('第二份 &lt;B&gt;' in response.text, selected == second)
                self.assertLess(response.text.index('栈采用哪种顺序'), response.text.index('在哪一端执行出栈'))
                self.assertLess(response.text.index('在哪一端执行出栈'), response.text.index('参考答案与解析'))
                self.assertIn('样卷.md', response.text)
                self.assertIn('资料原答案', response.text)
            response = client.get('/api/paper-export', params={'course_id': self.cid, 'paper_id': ''})
            self.assertEqual(response.status_code, 400)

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

    def test_workbench_classifies_dated_papers_and_separates_study_files(self):
        from good_student.workbench import material_kind

        expected = {
            '数据库原理2023年期末试题.pdf': 'exam', '数据库原理2023年期末卷.pdf': 'exam',
            '2023-2024学年数据库原理Ａ卷.pdf': 'exam', '2024年 数据库 B 卷（含答案）.pdf': 'exam',
            '2023年数据库期中 B卷.pdf': 'exam', '数据库期末模拟试题.pdf': 'exercise',
            '数据库期末试题标准答案.pdf': 'solution', '数据库期末试题讲解.pptx': 'material',
            '数据库期末复习资料.pdf': 'material', '2023-2024学年数据库A卷讲评.pdf': 'material',
            '2023年数据库期末考试说明.docx': 'material', '2024年图像A卷积算法.pdf': 'material',
            'A卷.pdf': 'material',
        }
        for name, kind in expected.items():
            with self.subTest(name=name):
                self.assertEqual(material_kind(name), kind)

    def test_ocr_split_options_are_restored_on_initial_and_archived_exam_without_rekeying(self):
        from good_student.storage import atomic_json
        from good_student.workbench import material_kind

        self.assertEqual(material_kind('数据库往年试卷（含答案）.pdf'), 'exam')
        self.assertEqual(material_kind('数据库往年卷参考答案.pdf'), 'solution')
        self.assertEqual(material_kind('数据库模拟试卷.pdf'), 'exercise')
        self.assertEqual(material_kind('SQL Examples.pdf'), 'material')
        stem = '[C]SQL语言是（）的通用语言。'
        raw = stem + '\nA层次数据库\nB. 网状数据库 C.关系数据库\nD.非数据库'
        sample = self.add_file('111.md', 'exam', '一、选择题（共1题，共2分）\n1. ' + raw)
        state = self.service.store.read(self.cid)
        q = next(q for q in state['questions'].values() if q['source_id'] == sample)
        qid = q['id']
        self.assertEqual((q['type'], q['question'], q['answer']), ('choice', stem, 'C'))
        opts = ['A. 层次数据库', 'B. 网状数据库', 'C. 关系数据库', 'D. 非数据库']
        self.assertEqual(q['options'], opts)
        path = self.service.store.course_dir(self.cid) / 'state.json'
        q.update(question=raw, options=[], answer=None, answer_source_id=None, answer_source=None, type='subjective')
        atomic_json(path, state)
        before = path.read_bytes()
        job = self.job(sample, [sample])
        draft = prepare_paper(self.service, job)
        self.assertEqual(draft['paper']['sections'][0]['question_ids'], [qid])
        result = finish_paper(self.service, job, draft, [{'section': '选择题', 'questions': [
            {'question_id': qid, 'explanation': '关系数据库使用 SQL。'}]}])
        self.assertEqual((result['questions'][0]['options'], result['questions'][0]['answer']), (opts, 'C'))
        self.assertFalse(result['questions'][0]['independent_eligible'])
        self.assertEqual(path.read_bytes(), before)
        q.pop('source')
        q.update(options=[None])
        atomic_json(path, state)
        self.assertIsNone(self.service.store.read(self.cid)['questions'][qid]['answer'])
        state['questions'][qid] = None
        atomic_json(path, state)
        damaged = path.read_bytes()
        with self.assertRaisesRegex(DataError, '题目记录.*损坏'):
            self.service.store.read(self.cid)
        self.assertEqual(damaged, path.read_bytes())

    def test_explicit_unreadable_exam_is_reported_instead_of_substituting_another_paper(self):
        from good_student.workbench import create_job

        unmarked = self.add_file('111.md', 'material', '扫描封面：尚未提取到分区和题号。')
        jobs = JobManager(self.service)
        build = create_job(self.service, jobs, {'course_id': self.cid, 'kind': 'build',
                           'source_ids': [self.exam, unmarked], 'settings': {'exam_source_ids': [unmarked]}})
        [explicit] = build['settings']['exam_source_ids']
        self.assertNotEqual(explicit, unmarked)
        self.assertIn(explicit, build['source_ids'])
        child = next(j for j in jobs.list(self.cid) if j['kind'] == 'paper')
        self.assertEqual((child['status'], child['settings']['exam_source_id']), ('failed', explicit))
        self.assertIn('111.md', child['error'])

    def test_review_is_scoped_to_paper_question_and_version_through_http_and_cli(self):
        import json
        from fastapi.testclient import TestClient
        from good_student.challenges import AnswerReviewManager
        from good_student.paper_workflow import queue_paper, read_draft, read_paper, save_paper
        from good_student.workbench import create_app
        from good_student.workbench_cli import parser, dispatch

        jobs = JobManager(self.service)
        def assemble():
            return queue_paper(self.service, jobs, self.cid, {'source_ids': self.scope}, {'exam_source_id': self.exam})
        first = assemble()
        owned = jobs.claim(self.cid, first['id'], 'test')
        with jobs.owned_commit(self.cid, first['id'], owned['lease_token']) as editing:
            save_paper(self.service, editing, read_draft(self.service, editing), [{'section': '选择题', 'questions': [
                {'question_id': qid, 'explanation': '依据原卷答案核对栈的操作规则。'} for qid in self.ids]}])
        second = assemble()
        self.assertEqual(second['status'], 'completed')
        qid = self.ids[0]
        def reference(j):
            return read_paper(self.service, jobs, self.cid, j['id'])['questions'][0]
        q, other = reference(first), reference(second)
        original_path = self.service.store.contained(self.cid, f"jobs/{first['id']}/paper.json")
        original = original_path.read_bytes()
        app = create_app(self.service.store.root, 'test', test_mode=True)
        client = TestClient(app, base_url='http://127.0.0.1:8765', headers={'x-session-token': 'test'})
        payload = {'course_id': self.cid, 'paper_id': first['id'], 'question_id': qid,
                   'reference_version': q['reference_version']}
        self.assertEqual(client.post('/api/answer', json={**payload, 'response': 'A'}).status_code, 200)
        attempts = self.service.store.read(self.cid)['attempts']
        response = client.post('/api/challenge', json={**payload, 'reason': '请解释入栈与出栈的差异'})
        self.assertEqual(response.status_code, 200, response.text)
        job = response.json()['data']
        self.assertEqual(job['settings']['paper_id'], first['id'])
        lease = jobs.claim(self.cid, job['id'], 'test')['lease_token']
        def cli(command, *extra):
            return dispatch(parser().parse_args(['--data-dir', str(self.service.store.root), command, '--course',
                                                self.cid, '--job', job['id'], *extra]))
        self.assertEqual(cli('context')['review_question']['reference_version'], q['reference_version'])
        self.assertEqual(cli('context', '--question-id', qid)['reference_version'], q['reference_version'])
        with self.assertRaisesRegex(DataError, '题目不属于本次答案复核'):
            cli('context', '--question-id', self.ids[1])
        revision = {'decision': 'revise', 'answer': 'B', 'explanation': '栈只能在栈顶操作，最后进入的元素最先取出。',
                    'reason': '重新解释出栈顺序。', 'source_refs': [{'source_id': self.exam, 'locator': {'text_block': 1}}]}
        with self.assertRaisesRegex(DataError, '原卷已提供的答案不可改写'):
            AnswerReviewManager(self.service).resolve(self.cid, job, revision)
        revision.update(answer='A')
        content = self.root / 'review.json'
        content.write_text(json.dumps(revision, ensure_ascii=False), encoding='utf-8')
        cli('challenge-resolve', '--lease', lease, '--file', str(content))
        after = reference(first)
        self.assertEqual(after['explanation'], revision['explanation'])
        self.assertEqual((after['answer'], after['answer_origin']), ('A', 'source'))
        self.assertNotEqual(after['reference_version'], q['reference_version'])
        self.assertEqual(reference(second), other)
        self.assertEqual(original_path.read_bytes(), original)
        self.assertEqual(self.service.store.read(self.cid)['attempts'], attempts)
        self.assertEqual(client.post('/api/challenge', json=payload).status_code, 400)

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
