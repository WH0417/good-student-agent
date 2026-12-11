from pathlib import Path
import json
import tempfile
import unittest
import zipfile

from good_student.localized_export import write_study_archive


class LocalizedExportTest(unittest.TestCase):
    def test_reading_files_use_preferred_language_and_preserve_source_and_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            markdown = '# 重点\n[练习](practice.md#practice-1)\n<a id="practice-1"></a>\n来源：课件.ppt\n```sh\necho 你好\n```\n'
            markdown += '\n| ▶ 步骤 | 结果 |\n| --- | --- |\n| 入队 | A |\n| 出队 | 空 |\n'
            (root / 'overview.md').write_text(markdown, encoding='utf-8')
            (root / 'mindmap.mmd').write_text('mindmap\n  root((重点))\n    练习\n', encoding='utf-8')
            (root / 'export_manifest.json').write_text('{}', encoding='utf-8')
            terms = {'重点': 'Focus', '练习': 'Practice', '来源：': 'Source: ', '步骤': 'Step',
                     '结果': 'Result', '入队': 'Enqueue', '出队': 'Dequeue', '空': 'Empty'}
            def translate(items, target):
                self.assertEqual(target, 'en')
                return [item.replace(item.strip(), terms.get(item.strip(), item.strip())) for item in items]
            archive = write_study_archive(root, 'en', translate, ['课件.ppt'])
            with zipfile.ZipFile(archive) as package:
                view = package.read('overview.md').decode()
                self.assertIn('# Focus\n[Practice](practice.md#practice-1)', view)
                self.assertIn('<a id="practice-1"></a>', view)
                self.assertIn('Source: 课件.ppt', view)
                self.assertIn('echo 你好', view)
                self.assertIn('| ▶ Step | Result |\n| --- | --- |\n| Enqueue | A |\n| Dequeue | Empty |', view)
                self.assertEqual(package.read('original/overview.md'), (root / 'overview.md').read_bytes())
                self.assertEqual(package.read('mindmap.mmd').decode(), 'mindmap\n  root((Focus))\n    Practice\n')
                self.assertEqual(json.loads(package.read('export_manifest.json'))['study_locale'], 'en')
