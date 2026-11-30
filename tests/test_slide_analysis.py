"""Verify scope, local card caching and reversible presentation modes."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from good_student.packages import PackageManager
from good_student.service import StudentService
from good_student.slide_analysis import (
    analyze_deck, chapter_insights, deck_identity, guidance_path, has_cached_deck, slide_sources,
)
from good_student.storage import DataError, atomic_json


class SlideAnalysisTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.service = StudentService(self.root / 'data')
        self.cid = self.service.store.create('Linux 复习', 'pass')['course']['id']

    def add_deck(self):
        sid = 'src_fixture'
        source = {'id': sid, 'filename': '文件权限.ppt', 'stored_path': 'sources/示例.ppt', 'sha256': 'example-hash',
                  'kind': 'material', 'status': 'partial', 'location_type': 'slide', 'segments': [],
                  'pages': [
                      {'number': 2, 'text': '权限\n概念：属主、属组和其他人三组权限。\n步骤：先换算各组权限。\n示例：执行 `chmod 640 notes.txt`。\n注意：首字符是文件类型。\n' + '其他细节' * 100},
                      {'number': 3, 'text': ''},
                  ]}
        with self.service.store.transaction(self.cid) as state:
            state['sources'][sid] = source
            state['topics']['topic_fixture'] = {'id': 'topic_fixture', 'title': '权限',
                                                'source_refs': [{'source_id': sid, 'locator': {'slide': 2}}]}
        return sid, source

    def test_mode_hides_cached_cards_and_keeps_summary(self):
        sid, source = self.add_deck()
        self.assertEqual(slide_sources(self.service.store.read(self.cid)), [sid])
        package = PackageManager(self.service)
        pid = package.create(self.cid, {'course_id': self.cid, 'source_ids': [sid]},
                             [{'id': 'files', 'title': '权限', 'source_ids': [sid], 'question_count': 1}])['id']
        package.write_chapter(self.cid, pid, 'files', {
            'summary': '掌握属主、属组与其他人的权限表达。', 'explanation': '属主与属组权限分别设定。先根据场景拆分三组权限，再选择符号或八进制表示。',
            'examples': [{'question': '项目笔记应由属主写、属组读，该如何设置权限？', 'solution': '采用 640：属主 6、属组 4、其他人 0。'}],
            'pitfalls': ['权限串的第一个字符表示文件类型。'], 'mindmap': 'flowchart TD\n A[权限] --> B[三组]',
            'source_refs': [{'source_id': sid, 'locator': {'slide': 2}}],
            'questions': [{'question': '640 的属组能做什么？', 'answer': '读', 'explanation': '中间一位 4 代表读。'}],
        })
        quick = chapter_insights(self.service, self.cid, pid, 'files')
        self.assertEqual(quick['slides'], {'status': 'hidden', 'decks': []})
        self.assertIn('掌握属主', quick['focus']['text'])
        self.assertNotIn('项目笔记', quick['focus']['text'])
        self.assertIn('易混点', quick['focus']['text'])
        self.assertIn({'heading': '易混点', 'text': '- 权限串的第一个字符表示文件类型。'}, quick['focus']['sections'])
        self.assertEqual(quick['focus']['refs'][0]['locator'], {'slide': 2})
        self.service.set_mode(self.cid, 'high')
        full = chapter_insights(self.service, self.cid, pid, 'files')
        self.assertEqual(full['slides']['status'], 'ready')
        self.assertEqual(full['slides']['decks'][0]['pages'][0]['ref']['locator'], {'slide': 2})
        self.assertIn('项目笔记', full['focus']['text'])
        self.assertTrue(any(part.get('heading') == '典型例子' for part in full['focus']['sections']))
        deck = analyze_deck(self.service, self.cid, sid)
        self.assertEqual([p['number'] for p in deck['pages']], [2, 3])
        self.assertEqual(deck['pages'][0]['commands'], ['chmod 640 notes.txt'])
        self.assertEqual(deck['pages'][0]['source_text'], source['pages'][0]['text'])
        self.assertNotIn('points', deck['pages'][0])
        self.assertEqual(deck['pages'][1]['source_text'], '')
        guided = [{'start': 2, 'end': 3, 'title': '一起理解三组权限', 'text': '以共享笔记为例讲解。'}]
        atomic_json(guidance_path(self.service, self.cid, sid), {'identity': deck_identity(source), 'guided': guided})
        self.assertEqual(chapter_insights(self.service, self.cid, pid, 'files')['slides']['decks'][0]['guided'], guided)
        self.service.set_mode(self.cid, 'pass')
        self.assertEqual(chapter_insights(self.service, self.cid, pid, 'files')['focus'], quick['focus'])
        self.assertTrue(has_cached_deck(self.service, self.cid, source))
        self.service.set_mode(self.cid, 'high')
        self.assertEqual(chapter_insights(self.service, self.cid, pid, 'files')['slides']['status'], 'ready')

    def test_pdf_or_notes_have_a_focus_summary_and_an_empty_ppt_module(self):
        note = self.root / '清单.md'
        note.write_text('重点：通过例子掌握文件权限和用户管理。', encoding='utf-8')
        sid = self.service.import_material(self.cid, note, 'course_focus', auto_process=False)['source']['id']
        self.service.set_mode(self.cid, 'high')
        result = chapter_insights(self.service, self.cid)
        self.assertEqual(result['slides']['status'], 'missing')
        self.assertEqual(result['slides']['decks'], [])
        self.assertIn('文件权限', result['focus']['text'])
        self.assertTrue(any(part.get('heading') == '资料中的复习线索' for part in result['focus']['sections']))
        self.assertEqual(result['focus']['refs'][0]['source_id'], sid)

    def test_legacy_four_line_cache_recovers_the_whole_source_page(self):
        sid, source = self.add_deck()
        self.service.set_mode(self.cid, 'high')
        path = self.service.store.contained(self.cid, f'processing/{sid}/slide_analysis.json')
        atomic_json(path, {'identity': deck_identity(source), 'deck': {
            'source_id': sid, 'filename': source['filename'],
            'pages': [{'number': 2, 'points': ['步骤 · 截断的短句']}, {'number': 3, 'points': []}]}})
        deck = chapter_insights(self.service, self.cid)['slides']['decks'][0]
        self.assertEqual(deck['pages'][0]['source_text'], source['pages'][0]['text'])
        self.assertNotIn('points', deck['pages'][0])
        self.assertFalse(deck['guided'])

    def test_cancellation_and_changed_text_decouple_cached_analysis(self):
        sid, source = self.add_deck()
        other_course = self.service.store.create('其他科目', 'high')['course']['id']
        with self.assertRaisesRegex(DataError, '本课'):
            analyze_deck(self.service, other_course, sid)
        def cancel_before_publication(progress):
            if progress['completed'] == progress['total']:
                raise DataError('任务已取消')
        with self.assertRaisesRegex(DataError, '已取消'):
            analyze_deck(self.service, self.cid, sid, cancel_before_publication)
        self.assertFalse(has_cached_deck(self.service, self.cid, source))
        analyze_deck(self.service, self.cid, sid)
        with self.service.store.transaction(self.cid) as state:
            state['sources'][sid]['pages'][0]['text'] = '更新的页文字。'
        changed = self.service.store.read(self.cid)['sources'][sid]
        self.assertFalse(has_cached_deck(self.service, self.cid, changed))
