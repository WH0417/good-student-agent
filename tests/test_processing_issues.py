"""Source issues are distinct from unfinished chapters and from review notes."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from good_student.packages import PackageManager
from good_student.service import StudentService


class ProcessingIssuesTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = StudentService(self.root / 'data')
        self.cid = self.service.store.create('Java', 'high')['course']['id']
        self.manager = PackageManager(self.service)

    def source(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return self.service.import_material(self.cid, path, 'material')['source']['id']

    def prepare(self, sid, *supplementary):
        job = {'course_id': self.cid, 'source_ids': [sid, *supplementary]}
        chapter = {'id': 'analysis', 'title': '分析', 'source_ids': [sid], 'question_count': 1}
        pid = self.manager.create(self.cid, job, [chapter])['id']
        self.manager.write_chapter(self.cid, pid, 'analysis', {
            'summary': '数组下标从零开始计数。',
            'explanation': '数组下标从零开始计数，最后一个元素的下标等于数组长度减一。',
            'pitfalls': ['下标不能等于数组长度。'],
            'mindmap': 'flowchart TD\n A[数组] --> B[下标]',
            'examples': [{'question': '长度为二的数组有哪些下标？', 'solution': '从零开始，依次为零和一。'}],
            'source_refs': [{'source_id': sid, 'locator': {'text_block': 1}}],
            'questions': [{'question': '数组下标从几开始？', 'answer': '零', 'explanation': '数组的首个元素位于下标零。'}],
        })
        self.manager.write_overview(self.cid, pid, '本章通过数组访问的例子学习下标范围，区分数组长度和最后一个元素的下标。',
                                    'flowchart TD\n A[课程] --> B[数组]', comparisons=[],
                                    comparison_note='当前资料只讲了数组下标。')
        return pid

    def test_preview_keeps_distinct_same_name_sources_and_preserves_current_package(self):
        sid = self.source('课件.md', '数组下标从零开始，长度为二的数组有下标零和一。')
        current = self.prepare(sid)
        self.manager.publish(self.cid, current)
        extra = [self.source(f'实验{i}/out.txt', f'实验{i}输出结果') for i in (1, 2)]
        self.assertNotEqual(*extra)
        pid = self.prepare(sid, *extra)
        self.assertNotIn('source_issues', self.manager.read(self.cid, pid))
        published = self.manager.publish(self.cid, pid, partial=True)
        self.assertFalse(published['review_only'])
        self.assertEqual(published['warnings'], ['尚无章节覆盖：out.txt'])
        preview = self.manager.read(self.cid, preview=True)
        self.assertEqual(preview['manifest']['id'], pid)
        self.assertEqual(preview['chapters'][0]['status'], 'complete')
        self.assertEqual(preview['source_issues'], [
            {'source_id': key, 'filename': 'out.txt', 'kind': 'unlinked', 'message': '尚无章节覆盖：out.txt'}
            for key in extra
        ])
        complete = self.manager.read(self.cid)
        self.assertEqual(complete['manifest']['id'], current)
        self.assertNotIn('source_issues', complete)

    def test_partial_deck_with_readable_text_only_requires_review(self):
        sid = self.source('课件.md', '数组下标从零开始，长度为二的数组有下标零和一。')
        with self.service.store.transaction(self.cid) as state:
            state['sources'][sid].update(status='partial', location_type='slide', filename='分析.ppt')
        pid = self.prepare(sid)
        self.assertTrue(self.manager.publish(self.cid, pid, partial=True)['review_only'])
        preview = self.manager.read(self.cid, preview=True)
        self.assertTrue(preview['manifest']['review_only'])
        self.assertEqual(preview['source_issues'], [
            {'source_id': sid, 'filename': '分析.ppt', 'kind': 'review', 'message': '资料未完整处理：分析.ppt（partial）'}
        ])

    def test_exclusions_and_processed_supplements_do_not_produce_unlinked_issues(self):
        manifest = {'input_sources': [{'id': sid, 'sha256': sid} for sid in ('omitted', 'chapter', 'reused')],
                    'excluded_source_ids': ['omitted'], 'processed_source_ids': ['reused']}
        chapters = [{'source_refs': [{'source_id': 'chapter'}]}]
        state = {'sources': {sid: {'status': 'complete', 'sha256': sid} for sid in ('chapter', 'reused')}}
        self.assertEqual(list(self.manager._source_issues(manifest, chapters, state)), [])
        state['sources']['reused']['sha256'] = 'new-version'
        self.assertEqual(list(self.manager._source_issues(manifest, chapters, state)), [
            {'source_id': 'reused', 'filename': 'reused', 'kind': 'changed', 'message': '资料版本已变化：reused'}
        ])

    def test_publication_keeps_blockers_first_and_review_notes_last(self):
        manifest = {
            'input_sources': [{'id': sid, 'filename': sid, 'sha256': sid}
                              for sid in ('旧.ppt', '缺失.txt', '空.ppt')],
            'chapters': [{'title': '数组', 'status': 'complete'}, {'title': '集合', 'status': 'pending'}],
            'original_question_ids': ['q1', 'q2'], 'overview_ready': False, 'comparisons_ready': False,
        }
        chapters = [{'title': '数组', 'source_refs': [{'source_id': '旧.ppt'}],
                     'questions': [{'id': 'q1', 'answer_status': 'needs_support'}], 'warnings': ['查看原图']}]
        state = {'sources': {sid: {'filename': sid, 'sha256': sid, 'status': 'partial', 'location_type': 'slide',
                                   'segments': [{'text': '数组'}] if sid == '旧.ppt' else []}
                             for sid in ('旧.ppt', '空.ppt')}}
        warnings, review_only = self.manager._publication_gaps(self.cid, manifest, chapters, state)
        self.assertFalse(review_only)
        self.assertEqual(warnings, [
            '资料版本已变化：缺失.txt', '尚无章节覆盖：缺失.txt',
            '资料未完整处理：空.ppt（partial）', '尚无章节覆盖：空.ppt',
            '章节未完成：集合', '尚有1道原题未整理答案与解析', '全科概览或总导图未完成', '重点对比总结未完成',
            '数组：部分答案缺少课程资料依据，尚未确认', '资料未完整处理：旧.ppt（partial）', '数组：查看原图',
        ])
