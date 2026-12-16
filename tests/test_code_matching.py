"""Directory precedence, precise lab references and local, bounded fallback."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from good_student.code_library import register, view
from good_student.code_matching import Matcher, chapter_number, structured_path
from good_student.service import StudentService


def chapter(cid, title):
    return {'id':cid, 'title':title, 'primary_source_id':'slides_' + cid}


def slides(*texts):
    return {'kind':'material', 'filename':'deck.pptx', 'location_type':'slide',
            'pages':[{'number':i, 'text':text} for i, text in enumerate(texts, 1)]}


class DirectoryMatchingTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = StudentService(self.root / 'data').store
        self.cid = self.store.create('Course','pass')['course']['id']
        self.bundle = {'chapters':[chapter('a','03-面向对象'),chapter('b','第十二章 输入输出')]}
        self.decks = {'slides_a':slides('练习3.1','练习3.10','实践练习3.11-1','实践练习3.11-2',
                                        '实践练习3.12-3.14','实践练习3.15-2 至 3.15-6'),
                      'slides_b':slides('实践练习12.1\n读取文件','程序12.1', '练习3.1')}

    def test_numbers_and_ancestor_folders(self):
        for title, num in [('第十部分-专题', 10), ('第二十一章',21), ('第2讲',2),
                           ('第〇三单元',3), ('Chapter 04',4), ('10-编程',10)]:
            self.assertEqual(chapter_number(title),num)
        self.assertIsNone(chapter_number('2.10'))
        self.assertEqual(structured_path(r'Java\第三部分-错别字\3.11\02\src\Main.java')[:2], (3,[(3,11,2)]))
        self.assertEqual(structured_path('第十二章/实践练习12.1-12.3/src/IO.java')[:2],
                         (12,[(12,1,0),(12,2,0),(12,3,0)]))

    def test_directory_overrides_filename_and_numbered_subfolders(self):
        check = Mock(side_effect=AssertionError('do not open'))
        matcher = Matcher(self.bundle, self.decks, check)
        for lab, page in [('3.1',1),('3.10',2),('3.11/01',3),('3.11/02',4),('3.13',5),('3.15/04',6)]:
            result = matcher.match({'name':'java/第三部分-错别字/' + lab + '/src/输入输出.java'})
            self.assertEqual(result['chapter_ids'],['a'])
            self.assertEqual(result['page_refs'],[{'source_id':'slides_a','page':page,'basis':'exercise'}])
        check.assert_not_called()

    def test_single_native_file_does_not_lose_folder_structure(self):
        path = self.root / '第三部分-错别字' / '3.11' / '02' / 'src' / 'Main.java'
        path.parent.mkdir(parents=True)
        path.write_text('class Main {}')
        register(self.store, self.cid, [path], 'on_demand')
        row = view(self.store, self.cid, [], self.bundle, sources=self.decks)['files'][0]
        self.assertEqual(row['page_refs'][0]['page'],4)
        self.assertNotIn(str(self.root),str(row))

    def test_ambiguous_exercise_does_not_invent_a_page(self):
        self.decks['slides_a'] = slides('实践练习3.1\n一', '实践练习3.1\n二')
        matcher = Matcher(self.bundle, self.decks, Mock(side_effect=FileNotFoundError()))
        result = matcher.match({'name':'第三部分/3.1/Main.java'})
        self.assertEqual(result['chapter_ids'],['a'])
        self.assertEqual(result['page_refs'],[])

    def test_filename_then_symbol_only_for_unresolved_files(self):
        self.decks['slides_b'] = slides('HelloWorld.java', 'ObjectInputStream 保存对象',
                                        'writer.flush() 写入', 'System.in 读取')
        path = self.root/'Main.java'
        path.write_text('class Main { ObjectInputStream x; }')
        check = Mock(return_value=path)
        matcher = Matcher(self.bundle, self.decks, check)
        direct = matcher.match({'name':'Chapter 12/HelloWorld.java'})
        self.assertEqual(direct['page_refs'][0]['basis'], 'filename')
        check.assert_not_called()
        file = {'name':'Chapter 12/Main.java'}
        self.assertEqual(matcher.match(file)['page_refs'][0]['page'],2)
        path.write_text('class Main { void inspect() { System.in.read(); } }')
        self.assertEqual(matcher.match(file)['page_refs'],[{'source_id':'slides_b','basis':'symbol','page':4}])
        path.write_text('class Main {} // ObjectInputStream')
        self.assertFalse(matcher.match(file)['page_refs'])

    def test_other_modes_do_not_inspect_source_or_add_inferred_links(self):
        path = self.root/'Main.java'
        path.write_text('class Main {}')
        for mode in ('reference','full'):
            register(self.store,self.cid,[path],mode)
            with patch('good_student.code_library.Matcher',side_effect=AssertionError):
                row = view(self.store,self.cid,[],self.bundle,sources=self.decks)['files'][0]
                self.assertEqual(row['chapter_ids'],[])
                self.assertFalse(row.get('page_refs'))
