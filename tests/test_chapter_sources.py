from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from good_student.chapter_sources import bind_plan, chapter_directory, deck_sections, material_chapters, verify_chapter_refs
from good_student.packages import PackageManager
from good_student.service import StudentService
from good_student.slide_analysis import chapter_insights, slide_sources
from good_student.storage import DataError, atomic_json


class ChapterSourcesTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.svc = StudentService(Path(temp.name) / 'data')
        self.cid = self.svc.store.create('课程', 'high')['course']['id']

    def add(self, sid, filename, texts, kind='material'):
        path = 'sources/' + sid + Path(filename).suffix
        with self.svc.store.transaction(self.cid) as state:
            state['sources'][sid] = {'id': sid, 'kind': kind, 'filename': filename, 'stored_path': path,
                'location_type': 'page' if filename.endswith('.pdf') else 'slide', 'status': 'complete',
                'pages': [{'number': i, 'text': text} for i, text in enumerate(texts, 1)]}
        return self.svc.store.contained(self.cid, path)

    def test_old_topic_citations_do_not_become_its_decks(self):
        self.add('src_a', '文件系统.pdf', ['文件系统', '数据块'], kind='material')
        # Use actual exporter metadata, without relying on the filename or geometry.
        try:
            from pypdf import PdfWriter
        except ImportError:
            self.skipTest('pypdf fixture unavailable')
        writer = PdfWriter()
        for i in range(2):
            writer.add_blank_page(960, 540)
        writer.add_metadata({'/Creator': 'WPS 演示'})
        archive = self.svc.store.contained(self.cid, 'sources/src_a.pdf')
        archive.parent.mkdir(parents=True, exist_ok=True)
        writer.write(archive)
        self.add('src_b', '存储简介.pptx', ['简介', '示例'])
        self.add('src_c', '考试说明.pdf', ['考试说明'], kind='material')
        self.add('src_d', '其他课程.pptx', ['另外一门课'])
        s = self.svc.store.read(self.cid)
        manifest = {'id': 'pkg_000000000001', 'course_id': self.cid, 'source_ids': ['src_a','src_b','src_c'],
                    'chapters': [{'id': 'theme', 'title': '复习主题', 'status': 'pending',
                                  'source_ids': ['src_a','src_b','src_c']}]}
        path = self.svc.store.contained(self.cid, 'packages/' + manifest['id'] + '/manifest.json')
        atomic_json(path, manifest)
        original = path.read_bytes()
        plans = chapter_directory(self.svc.store, self.cid, s, manifest)
        self.assertEqual([(ch['title'], ch['chapter_kind']) for ch in plans],
                         [('文件系统', 'material'), ('存储简介', 'material'), ('复习主题', 'topic')])
        self.assertIn('src_a', slide_sources(s, self.svc.store))
        result = chapter_insights(self.svc, self.cid, manifest['id'], plans[0]['id'])
        self.assertEqual([(d['source_id'], d['format']) for d in result['slides']['decks']], [('src_a', 'pdf')])
        self.assertEqual(result['slides']['decks'][0]['pages'][1]['ref']['locator'], {'page': 2})
        self.assertEqual(chapter_insights(self.svc, self.cid, manifest['id'], 'theme')['slides']['decks'], [])
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaises(DataError):
            chapter_insights(self.svc, self.cid, manifest['id'], 'material_src_d')

    def test_book_chapters_bind_to_decks_by_title_and_range(self):
        self.add('src_book', '教材.pdf', ['目录\n第1章 文件\n第2章 网络', '第1章 文件\n内容',
                 '第一章的例子', '第2章 网络\n内容', '第二章的例子'])
        self.add('src_ppt', '3第1章 网络.pptx', ['课程\n第2章 网络'])
        self.add('src_wrong', '第2章 权限.ppt', ['第2章 权限'])
        state = self.svc.store.read(self.cid)
        materials = material_chapters(self.svc.store, self.cid, state, state['sources'])
        self.assertEqual([m['title'] for m in materials], ['第1章 文件', '第2章 网络', '第2章 权限'])
        self.assertEqual(materials[0]['material_bindings'], [
            {'source_id': 'src_book', 'format': 'book', 'start_page': 2, 'end_page': 3}])
        self.assertEqual(materials[1]['source_ids'], ['src_book', 'src_ppt'])
        self.assertEqual(materials[1]['primary_source_id'], 'src_ppt')
        verify_chapter_refs(materials[1], state['sources'], [{'source_id':'src_book', 'locator':{'page':4}}])
        with self.assertRaisesRegex(DataError, '本章'):
            verify_chapter_refs(materials[1], state['sources'], [{'source_id':'src_book', 'locator':{'page':2}}])
        plans = [{**ch, 'status': 'pending'} for ch in reversed(materials)]
        bind_plan(plans, materials)
        self.assertEqual([p['id'] for p in plans], [m['id'] for m in materials])
        with self.assertRaisesRegex(DataError, 'material_chapters'):
            bind_plan(plans[:-1], materials)

    def test_legacy_lessons_link_only_to_cited_material_pages_and_preserve_the_originals(self):
        self.add('book', '教材.pdf', ['第1章 ZooKeeper 客户端', '客户端实例', '第2章 ZooKeeper 服务端', '服务端实例'])
        self.add('other', '日志简介.pptx', ['日志', '分类'])
        self.add('exam', '考试说明.pdf', ['ZooKeeper 客户端'], kind='exam')
        sources = ['book', 'other', 'exam']
        package_id = 'pkg_000000000002'
        root = self.svc.store.contained(self.cid, f'packages/{package_id}')
        manifest = {'id': package_id, 'course_id': self.cid, 'source_ids': sources, 'status': 'complete',
                    'chapters': []}
        saved_paths = []
        def legacy(cid, title, citations):
            refs = [{'source_id': sid, 'locator': {loc: n}} for sid, loc, n in citations]
            plan = {'id': cid, 'title': title, 'status': 'complete', 'source_ids': sources}
            manifest['chapters'].append(plan)
            chapter = {**plan, 'explanation': '原来的知识讲解', 'examples': [{'question': 'Q', 'solution': 'S'}],
                       'pitfalls': ['原来的易错点'], 'mindmap': 'mindmap\n  root((主题))',
                       'source_refs': refs, 'questions': [], 'summary': '原来保存的总结'}
            target = root / 'chapters' / (cid + '.json')
            atomic_json(target, chapter)
            saved_paths.append(target)
        legacy('broad', 'ZooKeeper 应用', [('book', 'page', 1), ('book', 'page', 2), ('other', 'slide', 1)])
        legacy('one', 'ZooKeeper 连接', [('book', 'page', 1)])
        legacy('unrelated', 'ZooKeeper 试题', [('exam', 'page', 1), ('book', 'page', 99)])
        legacy('duplicate', '试卷时间安排', [('other', 'slide', 2), ('other', 'slide', 2)])
        atomic_json(root / 'manifest.json', manifest)
        saved_paths.append(root / 'manifest.json')
        before = {p: p.read_bytes() for p in saved_paths}
        pack = PackageManager(self.svc).read(self.cid, package_id)
        by_title = {row['title']: row for row in pack['manifest']['chapters']}
        first = by_title['第1章 ZooKeeper 客户端']
        self.assertEqual(first['related_chapter_ids'], ['broad', 'one'])
        self.assertEqual(by_title['第2章 ZooKeeper 服务端']['related_chapter_ids'], [])
        self.assertEqual(by_title['日志简介']['related_chapter_ids'], [])
        self.assertEqual([row['id'] for row in pack['chapters']], ['broad', 'one', 'unrelated', 'duplicate'])
        self.assertEqual(first['status'], 'source')
        self.assertEqual(pack['chapters'][0]['examples'][0]['solution'], 'S')
        result = chapter_insights(self.svc, self.cid, package_id, first['id'])
        self.assertEqual(result['related_chapter_ids'], first['related_chapter_ids'])
        self.assertEqual(before, {p: p.read_bytes() for p in saved_paths})

    def test_scoped_package_keeps_only_included_material_chapters_with_original_pages(self):
        self.add('book', '教材.pdf', ['第1章 文件系统', '存储示例', '第2章 网络', '路由示例'])
        state = self.svc.store.read(self.cid)
        materials = material_chapters(self.svc.store, self.cid, state, ['book'])
        keep, omit = materials
        manager = PackageManager(self.svc)
        job = {'course_id': self.cid, 'source_ids': ['book'], 'settings': {'exam_exclusions': '第2章不考'}}
        scope = manager.create(self.cid, job, [keep], excluded_chapter_ids=[omit['id']])
        directory = manager.chapter_directory(self.cid, state, scope)
        self.assertEqual([ch['id'] for ch in directory], [keep['id']])
        self.assertEqual(directory[0]['material_bindings'], keep['material_bindings'])
        self.assertEqual(scope['excluded_source_ids'], [])  # The same original also contains the retained chapter.
        with self.assertRaises(DataError):
            manager.create(self.cid, job, [keep, omit], excluded_chapter_ids=[omit['id']])

    def test_combined_deck_uses_original_slide_ranges(self):
        self.add('src_all', '课程合订课件.pptx', ['课程封面', '第1章 原理', '原理示例',
                                       '第2章 实践', '实践示例'])
        manifest = {'id': 'pkg_000000000001', 'course_id': self.cid, 'source_ids': ['src_all'],
                    'chapters': [{'id': 'old', 'title': '综合复习', 'status': 'pending', 'source_ids': ['src_all']}]}
        atomic_json(self.svc.store.contained(self.cid, 'packages/' + manifest['id'] + '/manifest.json'), manifest)
        state = self.svc.store.read(self.cid)
        self.assertEqual(deck_sections(state['sources']['src_all']), [('第1章 原理', 1, 3), ('第2章 实践', 4, 5)])
        from good_student.jobs import JobManager
        from good_student.slide_guidance import deck_context, save_guided_deck
        job = JobManager(self.svc).create(self.cid, ['src_all'], kind='slide_explain')
        self.assertEqual([item['start'] for item in deck_context(self.svc, job)['chapter_ranges']], [1, 4])
        with self.assertRaisesRegex(ValueError, '跨章节'):
            save_guided_deck(self.svc, job, {'guided': [{'start': 1, 'end': 5, 'title': '综合',
                                                       'text': '先看原理，然后结合实际例子讲解实践中的具体步骤。'}]})
        plan = material_chapters(self.svc.store, self.cid, state, ['src_all'])[1]
        result = chapter_insights(self.svc, self.cid, manifest['id'], plan['id'])
        self.assertEqual([p['number'] for p in result['slides']['decks'][0]['pages']], [4,5])
