"""Classroom evidence, speaker authority, selective updates and matching."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from good_student.classroom import analyze_classroom
from good_student.service import StudentService


class ClassroomTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.service = StudentService(self.directory / 'store')
        self.store = self.service.store
        self.cid = self.store.create('大数据批处理', mode='pass')['course']['id']
        self.ids = []
        self.chapters = []
        self.comparisons = []

    def add(self, name, text, kind='classroom'):
        path = self.directory / name
        path.write_text(text, encoding='utf-8')
        result = self.service.import_material(self.cid, path, kind, auto_process=False)['source']
        self.ids.append(result['id'])
        return result

    def analyze(self):
        state = self.store.read(self.cid)
        original = deepcopy(state)
        result = analyze_classroom(self.store, self.cid, state, self.ids, self.chapters,
                                   comparisons=self.comparisons)
        self.assertEqual(state, original, 'analysis should not change source evidence')
        return result

    def test_confident_assertions_and_untrusted_ones(self):
        self.add('课堂逐字稿.txt', '''[08:33] 老师：HDFS 读写流程一定会考。
学生：我觉得 Hive 肯定考。
老师：这块肯定会考。
老师：今年不考安装配置。
老师：Spark 可能会考。
老师：去年考过 Kafka。
老师：考试会考 Shuffle。
老师：这里很重要。
老师：不要以为 Datastore 一定会考。
老师：签到是重点。
老师：WordCount 这道题考试会让你们补全 Mapper，重点看输出的键值对。
老师：考试题型有选择题和简答题。''')
        self.add('豆包纪要.txt', '''老师：Hive 分桶建表语法不考。
老师强调 Flink 必考。''')
        self.add('个人笔记.txt', '老师：数据分析一定会考。')
        report = self.analyze()
        priorities = {i['topic'] for i in report['items'] if i['teacher_explicit'] and i['kind'] == 'priority'}
        self.assertEqual(priorities, {'HDFS 读写流程', 'Shuffle', 'WordCount 补全 Mapper'})
        self.assertEqual(report['excluded_topics'], ['安装配置'])
        self.assertIn('history', {i['kind'] for i in report['items']})
        self.assertIn('exam_info', {i['kind'] for i in report['items']})
        self.assertTrue(all(not i['teacher_explicit'] for i in report['candidates']))
        self.assertTrue({'Flink', 'Hive 分桶建表语法', '数据分析', 'Spark'}.issubset(i['topic'] for i in report['candidates']))
        self.assertNotIn('签到', str(report))
        self.assertNotIn('我觉得', str(report))
        self.assertEqual(report['items'][0]['source_refs'][0]['locator']['timestamp'], '08:33')
        self.assertFalse(self.store.read(self.cid)['focus'])

    def test_conflicts_unresolved_user_overrides(self):
        self.add('第一课逐字稿.txt', '老师：二叉树一定会考。')
        self.add('第二课逐字稿.txt', '老师：今年不考二叉树。')
        report = self.analyze()
        self.assertFalse(report['items'])
        self.assertFalse(report['excluded_topics'])
        conflict, = report['candidates']
        self.assertEqual(conflict['reason'], '考试范围说法冲突')
        self.assertEqual(len(conflict['source_refs']), 2)
        self.service.add_focus(self.cid, '二叉树', '我仍需复习')
        self.assertFalse(self.analyze()['excluded_topics'])

    def test_transcript_supersedes_duplicate_paraphrase_without_relabelling(self):
        transcript = self.add('第1讲逐字稿.txt', '老师：HDFS 读写必考，Hive 分桶不考。')
        note = self.add('第1讲纪要.txt', '老师强调HDFS读写必考。')
        report = self.analyze()
        self.assertFalse(report['candidates'])
        self.assertEqual(report['excluded_topics'], ['Hive 分桶'])
        item = next(row for row in report['items'] if row['kind'] == 'priority')
        self.assertTrue(item['teacher_explicit'])
        self.assertEqual([r['source_id'] for r in item['source_refs']], [transcript['id']])
        self.assertEqual([r['source_id'] for r in item['corroborating_refs']], [note['id']])

    def test_course_specific_pronunciation_and_ambiguous_mapping(self):
        self.add('课程.md', 'Kudu（读作库杜）是存储引擎。\nAlpha（音译阿尔法）\nAlfa（音译阿尔法）', 'material')
        self.add('上课笔记.md', '库杜的存储引擎适合快速查询。\n阿尔法的数据存储。')
        report = self.analyze()
        self.assertEqual(report['items'][0]['text'], 'Kudu的存储引擎适合快速查询。')
        self.assertIn('库杜', report['items'][0]['source_refs'][0]['quote'])
        self.assertIn('歧义', report['candidates'][0]['reason'])
        self.assertIn('阿尔法', report['candidates'][0]['text'])

    def test_selected_material_controls_aliases_without_subject_shortcuts(self):
        self.add('文学理论.md', 'Hamlet（读作哈姆雷特）的独白与戏剧冲突。', 'material')
        self.add('课堂笔记.txt', '哈姆雷特的独白体现了作品中的戏剧冲突。\n卡夫卡的小说被录入馆藏数据库。')
        self.add('信息系统.md', 'Kafka 消息队列与订阅者。', 'material')
        report = self.analyze()
        self.assertEqual(report['stats']['corrected_count'], 1)
        self.assertIn('Hamlet的独白', report['items'][0]['text'])
        self.assertIn('哈姆雷特', report['items'][0]['source_refs'][0]['quote'])
        self.assertIn('卡夫卡的小说', report['candidates'][0]['text'])

    def test_lecture_filter_uses_selected_course_and_invalidates_cache(self):
        self.add('课堂笔记.txt', '请假的合同条件包括书面申请。\n下周开班会。\n老师：签到是重点。')
        self.assertFalse(self.analyze()['items'])
        self.add('劳动法.md', '合同条件与书面申请。', 'material')
        report = self.analyze()
        self.assertEqual(report['stats']['cache_hits'], 0)
        self.assertEqual([i['text'] for i in report['items']], ['请假的合同条件包括书面申请。'])
        self.assertFalse(report['candidates'])
        self.assertEqual(self.analyze()['stats']['cache_hits'], 1)

    def test_duplicate_lecture_cache_and_correction_by_selected_terms(self):
        book = self.add('教材.md', 'Hadoop Hive HDFS NameNode Kafka', 'material')
        first = self.add('第3次课堂逐字稿.txt', '''老师：哈杜普是分布式框架。
老师：海夫支持分区。
学生：为什么要分区？
老师：这样查询时可以跳过无关的文件。''')
        second = self.add('第3次课堂纪要.txt', '''哈杜普是分布式框架。
海夫支持分区。
内姆诺德不保存文件正文。
卡夫卡的小说包括《变形记》。''')
        self.assertEqual(first['lecture_id'], second['lecture_id'])
        report = self.analyze()
        self.assertEqual(report['stats']['duplicate_count'], 2)
        self.assertEqual(report['stats']['corrected_count'], 5)
        self.assertEqual(report['stats']['cache_hits'], 0)
        target = next(i for i in report['items'] if 'Hadoop' in i['text'])
        self.assertEqual(len(target['source_refs']), 2)
        self.assertTrue(all('哈杜普' in ref['quote'] for ref in target['source_refs']))
        self.assertTrue(any('问：为什么要分区' in i['text'] and '答：' in i['text'] for i in report['items']))
        self.assertFalse(any('Kafka' in i['text'] for i in report['items']))
        cached = self.analyze()
        self.assertEqual(cached['stats']['cache_hits'], 2)
        self.assertEqual(report['items'], cached['items'])
        self.ids.remove(book['id'])
        self.assertEqual(self.analyze()['stats']['corrected_count'], 0)

    def test_twelve_chapters_two_teaching_notes_only(self):
        hdfs = self.add('HDFS.txt', 'HDFS 概念', 'material')
        hive = self.add('Hive.txt', 'Hive 分区', 'material')
        with self.store.transaction(self.cid) as state:
            source = state['sources'][hdfs['id']]
            source.update(location_type='slide', pages=[{'number': 1, 'text': 'HDFS 教学目标'},
                                                        {'number': 9, 'text': 'HDFS 读写流程 NameNode DataNode'}])
        self.chapters = [
            {'id': 'd', 'title': 'HDFS', 'source_ids': [hdfs['id']],
             'material_bindings': [{'source_id': hdfs['id'], 'format': 'ppt'}],
             'questions': [{'id': 'q', 'question': '解释 HDFS 读写流程。'}]},
            {'id': 'h', 'title': 'Hive', 'source_ids': [hive['id']]},
            *[{'id': str(n), 'title': f'其他章节{n}'} for n in range(10)]]
        self.comparisons = [{'id': 'pair', 'title': 'Hive 分区与分桶的区别'}]
        self.add('第1次逐字稿.txt', '''老师：嗯，那个，然后然后。
老师：今天签到码是1234。
老师：HDFS 读写流程，需要区分 NameNode 和 DataNode。
老师：大家中午吃什么？
老师：下周开班会。''')
        self.add('第2次纪要.txt', 'Hive 分区减少扫描。')
        report = self.analyze()
        self.assertEqual(len(report['items']), 2)
        self.assertEqual(report['stats']['filtered_count'], 4)
        first, second = report['items']
        self.assertEqual(first['chapter_ids'], ['d'])
        self.assertEqual(first['question_ids'], ['q'])
        self.assertEqual(first['page_refs'], [{'source_id': hdfs['id'], 'page': 9}])
        self.assertEqual(second['chapter_ids'], ['h'])
        self.assertEqual(second['comparison_ids'], ['pair'])
        self.assertFalse(second['page_refs'])

    def test_technical_example_not_confused_with_admin_message(self):
        self.add('上课笔记.md', '例如用 SQL 统计签到表中的签到人数。\n今天签到码是1111，做题先看主键。\n')
        report = self.analyze()
        self.assertEqual([i['kind'] for i in report['items']], ['example', 'tip'])
        self.assertNotIn('1111', str(report))

    def test_legacy_shared_pdf_and_opposite_operations(self):
        # Old snapshots predate material_bindings and list the same deck as a
        # supporting citation in a different chapter.
        source_ids = []
        for name, pages in [
            ('HDFS.pdf', ['内容回顾\nHDFS 客户端的读写', 'HDFS 文件操作\n读操作\nNameNode 和 DataNode',
                          'HDFS 文件操作\n写操作\nNameNode 和 DataNode 和位置']),
            ('HBase.pdf', ['HBase 表结构']),
        ]:
            row = self.add(name, 'fixture-' + name, 'material')
            with self.store.transaction(self.cid) as state:
                state['sources'][row['id']].update(status='complete', location_type='page',
                    pages=[{'number': n, 'text': page} for n, page in enumerate(pages, 1)])
            source_ids.append(row['id'])
        self.chapters = [{'id': 'a', 'title': 'HDFS 文件存储', 'source_ids': source_ids[:1]},
                         {'id': 'b', 'title': 'HBase 列式存储', 'source_ids': source_ids}]
        self.add('课堂记录.txt', '老师：读 HDFS 文件先向 NameNode 查询块位置，再从 DataNode 读数据。')
        report = self.analyze()
        item, = report['items']
        self.assertEqual(item['chapter_ids'], ['a'])
        self.assertEqual(item['page_refs'], [{'source_id': source_ids[0], 'page': 2}])

    def test_handwritten_note_and_audio_do_not_infer_voice_identity(self):
        photo = self.add('手写笔记.png', 'mock-image')
        audio = self.add('课堂.wav', 'mock-audio')
        self.assertEqual(audio['kind'], 'audio')
        for source, method, fields in [(photo, 'good_student.ocr.process_document', {'paragraph': 1, 'page': 1}),
                                       (audio, 'good_student.audio.transcribe_audio', {'paragraph': 1, 'start': 7, 'end': 9})]:
            output = {'status': 'complete', 'pages': [{'number': 1, 'text': '老师：Python 必考。'}],
                      'segments': [{'text': '老师：Python 必考。', 'speaker': 'unknown', 'locator': fields}]}
            with patch(method, return_value=output):
                self.service.process_source(self.cid, source['id'])
        report = self.analyze()
        self.assertFalse(report['items'])
        self.assertEqual(len(report['candidates']), 1)
        self.assertEqual(len(report['candidates'][0]['source_refs']), 2)

    def test_link_record_with_code_and_selective_diff(self):
        code = self.add('WordCount.java', 'class WordCount {\n  public void Mapper(String text) { split(text); }\n}\n', 'code')
        self.add('第3课逐字稿.txt', '老师：WordCount 这道题考试会让你们补全 Mapper，重点看输出的键值对。')
        self.chapters = [{'id': 'lab', 'title': '统计实验', 'source_ids': [code['id']]}]
        report = self.analyze()
        lesson = next(row for row in report['items'] if row['kind'] == 'priority')
        mapper = next(row for row in report['items'] if row.get('symbol') == 'Mapper')
        self.assertIn(mapper['id'], lesson['code_ids'])
        self.assertEqual(lesson['chapter_ids'], ['lab'])
        self.assertEqual(lesson['topic'], 'WordCount 补全 Mapper')

