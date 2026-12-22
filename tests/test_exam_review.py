"""Exam transcripts share the same validation in the list, reader and generator."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from good_student.exam import exam_originals, exam_blueprint, marked_exam_evidence
from good_student.exam_reread import context, suggest
from good_student.exam_review import report
from good_student.paper_workflow import queue_paper, read_draft, save_paper
from good_student.practice import grade_answer
from good_student.service import StudentService
from good_student.storage import DataError
from good_student.workbench import create_app


class ExamReviewTest(unittest.TestCase):
    def test_english_section_types_match_the_imported_question_bank(self):
        sid = self.add('paper.txt', 'Section A: Multiple-choice Questions (2 marks)\n'
                       '1. Which is a square?\nA. 2\nB. 4\nAnswer: B\n'
                       'Part B: True or False [1 point]\n2. Four is even. (√)')
        state = self.service.store.read(self.cid)
        layout = exam_blueprint(state, sid)
        self.assertEqual([(p['title'], p['points']) for p in layout],
                         [('Section A: Multiple-choice Questions', 2), ('Part B: True or False', 1)])
        first, second = exam_originals(state, sid, layout).values()
        self.assertEqual(first[0]['type'], 'choice')
        self.assertNotIn('Answer:', first[0]['question'])
        self.assertEqual(first[0]['answer'], 'B')
        self.assertEqual(second[0]['type'], 'true_false')

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = StudentService(self.root / 'data')
        self.cid = self.service.store.create('示例', 'high')['course']['id']
        self.sid = self.add('原卷.txt', '得分：一. 多选题（共1题，共4分）\n1. 哪些是协议？（AC） A. TCP B. 队列 C. UDP\n'
                            '得分：二. 判断题（共1题，共2分）\n2. IP 是网络层协议。（√）')
        app = create_app(self.root / 'data', 'test', test_mode=True)
        self.jobs = app.state.jobs
        self.client = TestClient(app, base_url='http://127.0.0.1:8765', headers={'x-session-token': 'test'})
        self.addCleanup(self.client.close)

    def add(self, name, text, kind='exam'):
        path = self.root / name
        path.write_text(text, encoding='utf-8')
        return self.service.import_material(self.cid, path, kind)['source']['id']

    def get(self):
        return self.client.get('/api/exam-review', params={'course_id': self.cid, 'source_id': self.sid}).json()['data']

    def post(self, action, revision, **data):
        return self.client.post('/api/exam-review', json=dict(course_id=self.cid, source_id=self.sid,
                                                              revision=revision, action=action, **data))

    def test_partial_status_and_other_paper(self):
        bad = self.add('缺一题.txt', '一、简答题（共2题）\n1. 说明文件系统的用途？')
        detail = self.client.get('/api/course', params={'course_id': self.cid}).json()['data']
        by_id = {r['id']: r for r in detail['exam_reports']}
        self.assertFalse(by_id[bad]['can_generate'])
        self.assertIn('1 / 2', str(by_id[bad]['issues']))
        self.assertEqual(by_id[self.sid]['question_count'], 2)
        self.assertTrue(by_id[self.sid]['can_generate'])
        self.assertEqual([s['id'] for s in detail['exam_sources']], [self.sid])
        state = self.service.store.read(self.cid)
        questions = exam_originals(state, self.sid, exam_blueprint(state, self.sid))
        choice = questions['多选题'][0]
        self.assertEqual(grade_answer(choice, 'CA')['result'], 'right')
        self.assertEqual(grade_answer(choice, 'C')['result'], 'wrong')
        self.assertEqual(questions['判断题'][0]['type'], 'true_false')

    def test_correction_is_scoped_and_survives_refresh_retry_and_failed_parse(self):
        old = self.get()
        first = old['sections'][0]['questions'][0]
        form = dict(question_id=first['id'], question=first['question']+'？', options=first['options'], answer='AC')
        bad = self.post('correct', old['revision'], **{**form, 'question': '完全无关的模拟题'})
        self.assertEqual(bad.status_code, 400)
        reply = self.post('correct', old['revision'], **form).json()
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(self.post('correct', old['revision'], **form).status_code, 400)
        current = reply['data']
        row = current['sections'][0]['questions'][0]
        self.assertNotEqual(first['id'], row['id'])
        self.add('资料.md', '# 说明\nIP 协议。', 'material')
        retried = self.post('retry', current['revision'], question_id=row['id']).json()['data']
        self.assertEqual(retried['sections'][1], old['sections'][1])
        self.assertEqual(retried['sections'][0]['questions'][0]['question'], form['question'])
        self.assertEqual(retried['suggestion_count'], 1)
        with patch('good_student.exam_review._extract', side_effect=DataError('坏页')):
            self.assertEqual(self.post('recognize', retried['revision']).status_code, 400)
        self.assertEqual(self.get(), retried)
        self.assertEqual(self.post('recognize', retried['revision']).json()['data']['sections'], retried['sections'])

    def test_agent_may_only_propose_and_review_is_frozen(self):
        old = self.get()
        q = old['sections'][0]['questions'][0]
        job = self.post('agent', old['revision'], question_id=q['id']).json()['data']['job']
        self.assertEqual(job['source_ids'], [self.sid])
        self.assertTrue(job['authorization_required'])
        self.assertEqual(context(self.service, job)['label'], q['label'])
        owned = self.jobs.claim(self.cid, job['id'], 'test')
        with self.jobs.owned_commit(self.cid, job['id'], owned['lease_token']) as edit:
            suggest(self.service, edit, {**q, 'answer': 'B', 'note': '需要复核'})
        result = self.get()
        self.assertEqual(result['suggestion_count'], 1)
        row = result['sections'][0]['questions'][0]
        self.assertEqual(row['suggestion']['answer'], 'B')
        self.assertEqual(row['answer'], 'AC')
        self.assertEqual(old['revision'], result['revision'])

    def test_generate_one_and_reopen_by_id(self):
        job = queue_paper(self.service, self.jobs, self.cid, {'source_ids': [self.sid]}, {'exam_source_id': self.sid})
        self.assertEqual(job['status'], 'waiting_agent', job.get('error'))
        draft = read_draft(self.service, job)
        items = [{'section': m['title'], 'questions': [{'question_id': qid, 'explanation': '对照协议分层说明。'}
                  for qid in m['original_question_ids']]} for m in draft['missing']]
        owned = self.jobs.claim(self.cid, job['id'], 'test')
        with self.jobs.owned_commit(self.cid, job['id'], owned['lease_token']) as edit:
            save_paper(self.service, edit, draft, items)
        self.assertEqual(self.get()['paper_id'], job['id'])
        paper = self.client.get('/api/paper', params={'course_id': self.cid, 'paper_id': job['id']}).json()['data']
        self.assertEqual(paper['paper']['total_points'], 6)
        self.assertEqual(paper['questions'][0]['answer'], 'AC')
        self.assertTrue(all(q['source_id'] == self.sid for q in paper['questions']))
        queued = queue_paper(self.service, self.jobs, self.cid, {'source_ids': [self.sid]}, {'exam_source_id': self.sid})
        self.assertEqual(queued['status'], 'completed')
        self.assertEqual(queued['paper_metrics']['reused'], 2)

    def test_answer_only_file_is_not_a_paper(self):
        page = {'number': 1, 'text': '考试试卷（A卷）一、单选题（共2分）\n1. 示例题干。二、简答题（共4分）'}
        source = dict(filename='考试答案.pdf', id='example', status='complete', kind='solution', pages=[page])
        self.assertIsNotNone(marked_exam_evidence(source))
        page['text'] = '参考答案 一、选择题（共2分）\n1. D 二、简答题（共4分）'
        self.assertIsNone(marked_exam_evidence(source))
