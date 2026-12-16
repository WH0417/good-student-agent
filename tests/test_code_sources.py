"""Source files stay inert, precise and versioned through ingestion and retrieval."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from good_student.classroom import analyze_classroom
from good_student.code_sources import CODE_EXTENSIONS, code_excerpt, code_text
from good_student.material_context import retrieve_context
from good_student.service import StudentService
from good_student.storage import DataError
from good_student.workbench import material_kind, scan_directory


class CodeSourceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.project = self.base / 'project'
        self.project.mkdir()
        self.service = StudentService(self.base / 'store')
        self.store = self.service.store
        self.cid = self.store.create('大数据批处理', mode='pass')['course']['id']

    def source(self, name, text):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
        row = self.service.import_material(self.cid, path, material_kind(path))['source']
        return self.store.read(self.cid)['sources'][row['id']]

    def test_all_languages_and_ignored_dependencies(self):
        for extension in CODE_EXTENSIONS:
            (self.project / ('课堂作业' + extension)).write_text('test')
        for name in ['.hidden.py', 'config.py', 'credentials.js', 'env.py', 'private_key.py',
                     'password.py', 'vendor/v.java', 'node_modules/tmp.js', '.git/hooks/a.sh',
                     'dist/scripts.js', 'target/ignore.c', 'nested/.env.py', 'keys/key.ts', 'app.min.js']:
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('ignored')
        found = scan_directory(self.project)
        self.assertEqual({entry['name'] for entry in found}, {'课堂作业' + ext for ext in CODE_EXTENSIONS})
        self.assertEqual({entry['kind'] for entry in found}, {'code'})

    def test_program_is_inert_and_preserves_lines(self):
        flag = self.base / 'never-executed'
        raw = (f'open({str(flag)!r}, "w").close()\r\n# 老师：文件创建必考。\r\n'
               '\r\ndef count(x):\r\n    # 缩进不动\r\n    return sum(x)\r\n')
        source = self.source('期末真题.py', raw)
        self.assertFalse(flag.exists())
        self.assertEqual(code_text(source), raw)
        block = source['segments'][1]
        self.assertEqual(block['symbol'], 'count')
        self.assertEqual(block['locator'], {'line': 4, 'line_end': 6})
        self.assertEqual(code_excerpt(source, block['locator']), block['text'])
        state = self.store.read(self.cid)
        self.assertFalse(state['focus'])
        self.assertFalse(state['questions'])
        report = analyze_classroom(self.store, self.cid, state, [source['id']],
                                   [{'id': 'lab', 'title': '统计', 'source_ids': [source['id']]}])
        for item in report['items']:
            self.assertEqual(item['chapter_ids'], ['lab'])
            self.assertEqual(item['kind'], 'code')
            self.assertFalse(item['teacher_explicit'])
            self.assertIn(item['topic_ids'][0], state['topics'])
        evidence = retrieve_context(self.store, self.cid, state, [source['id']], 'count', 3000)['evidence'][0]
        self.assertEqual(evidence['locator'], block['locator'])
        self.assertEqual(evidence['text'], block['text'])
        with self.assertRaises(DataError):
            self.service.exam_sources(self.cid, [source['id']])
        for loc in [{'line': 0, 'line_end': 2}, {'line': True, 'line_end': 2},
                    {'line': 3, 'line_end': 9}, {'line': 3, 'line_end': 2}, {'line': 1}]:
            with self.subTest(loc=loc), self.assertRaises(DataError):
                code_excerpt(source, loc)

    def test_filter_notebook_attachments_and_outputs(self):
        doc = {'metadata': {'kernelspec': {'language': 'python'}}, 'cells': [
            {'cell_type': 'markdown', 'source': '# 统计\n示例', 'attachments': {'img': 'not for the model'}},
            {'cell_type': 'raw', 'source': ['RAW']},
            {'cell_type': 'code', 'source': ['if valid:\n', '    total += 1\n'],
             'outputs': [{'text': 'old output'}]},
        ]}
        source = self.source('demo.ipynb', json.dumps(doc))
        self.assertEqual(source['language'], 'python')
        self.assertEqual(code_text(source, 1), '# 统计\n示例')
        self.assertEqual(code_text(source, 3), 'if valid:\n    total += 1\n')
        self.assertEqual(code_excerpt(source, {'cell': 3, 'line': 2, 'line_end': 2}), '    total += 1\n')
        for word in ('old output', 'not for the model', 'RAW'):
            self.assertNotIn(word, json.dumps(self.store.read(self.cid)))
        for cell in (2, -2, False, None, 4):
            with self.subTest(cell=cell), self.assertRaises(DataError):
                code_text(source, cell)
        with self.assertRaises(DataError):
            self.source('broken.ipynb', '{"cells":[{"cell_type":"code","source":9}]}')

    def test_edit_only_changes_one_fragment_even_after_line_shift(self):
        old = self.source('calc.py', 'def square(x):\n    return x*x\n\ndef add(a,b):\n    return a+b\n')
        new = self.source('calc.py', 'def square(x):\n\n        return x*x\n\ndef add(a,b):\n    return a+b\n')
        self.assertEqual(old['code_key'], new['code_key'])
        self.assertNotEqual(old['id'], new['id'])
        self.assertNotEqual(old['segments'][0]['block_id'], new['segments'][0]['block_id'])
        self.assertEqual(old['segments'][1]['block_id'], new['segments'][1]['block_id'])
        self.assertNotEqual(old['segments'][1]['locator'], new['segments'][1]['locator'])
        other = self.source('lab2/calc.py', code_text(new))
        self.assertNotEqual(other['code_key'], new['code_key'])
        self.assertNotEqual(other['id'], new['id'])
        a = self.source('.workbench/imports/run1/lab/calc.py', code_text(new))
        b = self.source('.workbench/imports/run2/lab/calc.py', code_text(new))
        self.assertEqual(a['code_key'], b['code_key'])
        self.assertEqual(a['relative_path'], 'lab/calc.py')

    def test_java_sql_shell_scala_and_js_structures(self):
        examples = {
            'demo.java': ('public class Demo {\n  public static void count(String a) {\n  }\n}\n', ['Demo', 'count']),
            'demo.sql': ("SELECT 'a;b' as x; -- not a boundary ;\nINSERT INTO demo VALUES(1);\n", ['SELECT', 'INSERT']),
            'demo.sh': ('build() {\n  echo example\n}\n', ['build']),
            'demo.scala': ('object Start {\n  def main(args: Array[String]) = {}\n}\n', ['Start', 'main']),
            'demo.js': ('function add(a,b) {return a+b;}\nconst f = (x) => 2*x;\n', ['add', 'f']),
            'demo.c': ('int square(int x){return x*x;}\n', ['square']),
        }
        for name, (text, symbols) in examples.items():
            with self.subTest(file=name):
                source = self.source(name, text)
                self.assertEqual([s['symbol'] for s in source['segments']], symbols)
                self.assertEqual(''.join(s['text'] for s in source['segments']), text)

    def test_long_retrieval_preserves_line_boundaries(self):
        source = self.source('calc.py', 'def work():\n' + ('    n = n + 123\n' * 125) + '    return specialResult\n')
        hits = retrieve_context(self.store, self.cid, self.store.read(self.cid), [source['id']], 'specialResult', 1000)
        self.assertTrue(hits['evidence'])
        for row in hits['evidence']:
            self.assertEqual(code_excerpt(source, row['locator']), row['text'])

    def test_dependency_revision_cross_file_and_mutual_recursion(self):
        helpers = self.source('helpers.py', 'def step(x):\n    return x - 1\n')
        calls = self.source('program.py', '''def odd(x):
    return x != 0 and even(step(x))

def even(x):
    return x == 0 or odd(step(x))

def check(x):
    return even(x)

def independent(x):
    # even(x) and step(x) are just comments.
    return "step(x)"
''')

        def analyze(files):
            result = analyze_classroom(self.store, self.cid, self.store.read(self.cid),
                                       [src['id'] for src in files], [])
            return {row['symbol']: row for row in result['items']}

        old = analyze([calls, helpers])
        self.assertEqual(old, analyze([helpers, calls]))
        self.assertEqual(set(old['odd']['code_ids']), {old['even']['id'], old['step']['id']})
        self.assertEqual(old['independent']['code_ids'], [])
        changed = self.source('helpers.py', 'def step(x):\n    return x - 2\n')
        new = analyze([calls, changed])
        self.assertEqual({name for name in old if old[name]['id'] != new[name]['id']},
                         {'step', 'odd', 'even', 'check'})

    def test_long_dependency_chain_does_not_use_python_call_stack(self):
        from good_student.classroom_match import _dependency_versions
        chain = {str(i): {str(i+1)} for i in range(1800)}
        chain['1800'] = set()
        versions = _dependency_versions(chain)
        self.assertEqual(versions['1800'], '1800')
        self.assertEqual(len(set(versions.values())), 1801)

