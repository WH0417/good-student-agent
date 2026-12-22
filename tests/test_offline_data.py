"""Privacy and study coverage checks using temporary courses only."""
import json
from pathlib import Path
import tempfile
import unittest

from good_student.classroom_package import save_classroom
from good_student.jobs import JobManager
from good_student.offline_data import build_offline_course, sanitize
from good_student.packages import PackageManager
from good_student.paper_jobs import prepare_paper
from good_student.paper_workflow import save_paper
from good_student.service import StudentService
from good_student.storage import DataError, atomic_json


class OfflineCourseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.service = StudentService(self.root / 'data')
        self.cid = self.service.store.create('数据结构', 'high')['course']['id']
        self.manager = PackageManager(self.service)
        self.notes = self.source('栈.md', '# 栈\n先插入的元素后取出。', 'material')

    def source(self, name, text, kind):
        file = self.root / name
        file.write_text(text, encoding='utf-8', newline='\n')
        return self.service.import_material(self.cid, file, kind)['source']['id']

    def prepare(self, scope=None, locator=None):
        scope = scope or [self.notes]
        job = {'id': 'job_123456789abc', 'course_id': self.cid, 'source_ids': scope, 'mode': 'high'}
        plan = {'id': 'stack', 'title': '栈', 'source_ids': scope, 'question_count': 1}
        pid = self.manager.create(self.cid, job, [plan])['id']
        ref = {'source_id': scope[0], 'locator': locator or {'text_block': 1},
               'path': 'PRIVATE', 'extra': {'key': 'PRIVATE'}}
        self.manager.write_chapter(self.cid, pid, 'stack', {
            'summary': '栈始终在栈顶插入和删除。记栈顶元素为 $a_n$。',
            'explanation': '把一本书放在书堆最上面，下一次从上面取书时就会先取到这本书。',
            'pitfalls': ['空栈不能出栈。'], 'mindmap': 'flowchart TD\n A[栈] --> B[栈顶]',
            'examples': [{'title': '入栈', 'question': '先 A 再 B，先取出谁？', 'solution': 'B 在上面，先取 B。'}],
            'source_refs': [ref],
            'questions': [{'question': '栈的特点？', 'answer': '后进先出', 'explanation': '最后放入的元素先取出。设 n=2。'}],
        })
        self.manager.write_overview(self.cid, pid, '本课程先复习栈的入栈与出栈操作，再做一道练习题。',
                                    'flowchart TD\n A[栈] --> B[操作]', comparisons=[{
                                        'id': 'ops', 'title': '入栈与出栈', 'summary': '两者都在栈顶。',
                                        'concepts': ['入栈', '出栈'], 'source_refs': [ref],
                                        'rows': [{'dimension': '数量变化', 'values': ['增加', '减少']}]}])
        return pid

    def share(self, pid=None, **flags):
        return build_offline_course(self.service, self.manager, self.cid, pid, **flags)

    def test_public_fields_only_no_personal_activity_or_source_paths(self):
        self.service.add_focus(self.cid, '栈的操作', 'PRIVATE 复习计划')
        pid = self.prepare()
        self.manager.publish(self.cid, pid)
        self.source('PRIVATE.md', '# PRIVATE\n私人补充', 'material')
        folder = self.manager._directory(self.cid, pid)
        atomic_json(folder / 'comparison-updates.json', {
            'PRIVATE': {'response': {'request': 'PRIVATE'}, 'comparisons': []}})
        with self.service.store.transaction(self.cid) as state:
            state['workbench'] = {'last_chapter': 'PRIVATE'}
            state['course']['exam_exclusions'] = 'PRIVATE'
            state['attempts'] = [{'answer': 'PRIVATE'}]
            state['sources'][self.notes]['unknown'] = 'PRIVATE'
        before = self.service.store.read(self.cid)
        course = self.share()
        rendered = json.dumps(course, ensure_ascii=False)
        self.assertNotIn('PRIVATE', rendered)
        self.assertNotIn('sha256', rendered)
        self.assertNotIn('job_123456789abc', rendered)
        self.assertEqual(course['attempts'], [])
        self.assertEqual(course['workbench'], {'reading': {}})
        self.assertEqual(course['package']['chapters'][0]['source_refs'][0]['locator'], {'text_block': 1})
        self.assertEqual(course['package']['practice'][0]['answer'], '后进先出')
        self.assertEqual(course['package']['comparisons'][0]['rows'][0]['values'], ['增加', '减少'])
        self.assertEqual(course['focus'][0]['topic_title'], '栈的操作')
        self.assertEqual(before, self.service.store.read(self.cid))

    def test_share_only_published_versions_and_real_booleans(self):
        with self.assertRaises(DataError):
            self.share()
        pid = self.prepare()
        with self.assertRaises(DataError):
            self.share(pid)
        self.manager.publish(self.cid, pid, partial=True)
        self.assertEqual(self.share(pid)['package']['manifest']['id'], pid)
        with self.assertRaises(DataError):
            self.share(pid, include_code='false')
        with self.service.store.transaction(self.cid) as state:
            state['sources'][self.notes]['sha256'] = 'different'
        with self.assertRaisesRegex(DataError, '版本'):
            self.share(pid)

    def test_classroom_only_adopted_supplements_and_exercises_on_opt_in(self):
        sid = self.source('课堂记录.txt', '老师：栈很重要。\n下周班会，PRIVATE', 'classroom')
        pid = self.prepare([self.notes, sid])
        loc = self.service.store.read(self.cid)['sources'][sid]['segments'][0]['locator']
        item = {'id': 'tip', 'kind': 'example', 'topic': '栈的例子', 'text': '可以把栈想成叠起来的书。',
                'chapter_ids': ['stack'], 'source_refs': [{'source_id': sid, 'locator': loc, 'quote': '老师：栈很重要。'}]}
        save_classroom(self.manager, self.cid, pid, {
            'items': [item], 'candidates': [dict(item, id='candidate', text='PRIVATE')], 'discarded': ['PRIVATE'],
            'questions': [{'item_id': 'tip', 'question': '如何模拟书堆？', 'answer': '栈', 'explanation': '取最上面一本。'}]})
        self.manager.publish(self.cid, pid)
        course = self.share()
        raw = json.dumps(course, ensure_ascii=False)
        for text in ('老师：', '课堂记录.txt', '栈的例子', '如何模拟书堆', 'PRIVATE'):
            self.assertNotIn(text, raw)
        shared = self.share(include_classroom=True)
        self.assertNotIn('PRIVATE', json.dumps(shared, ensure_ascii=False))
        self.assertEqual(shared['package']['classroom']['items'][0]['text'], item['text'])
        self.assertEqual(len(shared['package']['practice']), 2)

    def test_code_only_course_has_explanations_with_optional_sources(self):
        code = 'def pop(stack):\n    # PRIVATE_CODE\n    return stack.pop()\n'
        sid = self.source('stack.py', code, 'code')
        raw = {'cells': [{'cell_type': 'code', 'source': ['stack = []\n'], 'outputs': [{'text': 'OLD_OUTPUT'}]}]}
        notebook = self.source('stack.ipynb', json.dumps(raw), 'code')
        loc = {'line': 1, 'line_end': 3}
        pid = self.prepare([sid, notebook], loc)
        save_classroom(self.manager, self.cid, pid, {
            'items': [{'id': 'demo', 'kind': 'code', 'topic': '出栈', 'text': '返回最后一个元素，并缩短列表。',
                       'steps': [{'line': 3, 'label': '弹出 B', 'state': 'stack = [A]'}], 'chapter_ids': ['stack'],
                       'source_refs': [{'source_id': sid, 'locator': loc, 'quote': code}]}],
            'questions': [{'item_id': 'demo', 'question': '哪行代码执行出栈？', 'answer': '3', 'explanation': '调用 pop。'}]})
        self.manager.publish(self.cid, pid, partial=True)
        course = self.share(pid)
        self.assertNotIn('PRIVATE_CODE', json.dumps(course, ensure_ascii=False))
        self.assertEqual(course['code_sources'], {})
        self.assertEqual(course['package']['classroom']['items'][0]['steps'][0]['line'], 3)
        self.assertEqual(len(course['package']['practice']), 2)
        shared = self.share(pid, include_code=True)
        self.assertEqual(shared['code_sources'][sid]['text'], code)
        self.assertEqual(shared['code_sources'][notebook]['cells']['1'], 'stack = []\n')
        self.assertNotIn('OLD_OUTPUT', json.dumps(shared))

    def test_independent_paper_only_for_selected_sources(self):
        exam = self.source('期末卷.md', '一、选择题（共1题，共3分）\n第1题：栈采用哪种顺序？\n'
                          'A. 后进先出\nB. 先进先出\n答案：A', 'exam')
        scope = [self.notes, exam]
        pid = self.prepare(scope)
        self.manager.publish(self.cid, pid, partial=True)
        jobs = JobManager(self.service)
        job = jobs.create(self.cid, scope, kind='paper', settings={'exam_source_id': exam})
        draft = prepare_paper(self.service, job)
        qid = draft['missing'][0]['original_question_ids'][0]
        lease = jobs.claim(self.cid, job['id'], 'test')['lease_token']
        with jobs.owned_commit(self.cid, job['id'], lease) as owned:
            save_paper(self.service, owned, draft, [{'section': '选择题', 'questions': [
                {'question_id': qid, 'explanation': '最后放入的书最先拿到。'}]}])
        course = self.share(pid)
        self.assertEqual(course['paper']['questions'][0]['answer'], 'A')
        self.assertEqual(course['original_questions'][0]['answer'], 'A')
        self.assertNotIn('metrics', course['paper'])
        next_id = self.prepare()
        self.manager.publish(self.cid, next_id)
        self.assertIsNone(self.share()['paper'])
        self.assertEqual(self.share()['original_questions'], [])

    def test_remove_paths_and_common_credential_shapes(self):
        result = sanitize({'filename': r'C:\Users\PRIVATE\book.pdf', 'session_token': 'PRIVATE',
                           'details': ['Bearer PRIVATE', 'authorization: Bearer PRIVATE', 'api_key="PRIVATE"',
                                       r'D:\PRIVATE\study.md', 'file:///Users/PRIVATE/private', '/home/PRIVATE/project'],
                           'text': '进栈 1，出栈 1。'})
        self.assertNotIn('PRIVATE', str(result))
        self.assertEqual(result['filename'], 'book.pdf')
        self.assertEqual(result['text'], '进栈 1，出栈 1。')


if __name__ == '__main__':
    unittest.main()
