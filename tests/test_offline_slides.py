from hashlib import sha256
from importlib.util import find_spec
from io import BytesIO
import json
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from zipfile import ZipFile

from good_student.offline_slides import write_slides
from good_student.service import StudentService
from good_student.slide_analysis import deck_identity, guidance_path
from good_student.slide_guidance import GUIDANCE_VERSION
from good_student.slide_preview import PPTX_PREVIEW_VERSION
from good_student.storage import DataError, atomic_json


class OfflineSlidesTest(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.service = StudentService(temporary.name)
        self.store = self.service.store
        self.cid = self.store.create('操作系统')['course']['id']

    def add_source(self, sid, filename, raw, *, pages=(1, 2), kind='material'):
        suffix = filename.rsplit('.', 1)[1]
        source = {
            'id': sid, 'filename': filename, 'kind': kind, 'status': 'complete',
            'pages': [{'number': n, 'text': f'{sid} 第{n}页内容'} for n in pages],
            'stored_path': f'sources/{sid}.{suffix}', 'sha256': sha256(raw).hexdigest(),
            'location_type': 'page' if suffix == 'pdf' else 'slide',
        }
        path = self.store.contained(self.cid, source['stored_path'])
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(raw)
        with self.store.transaction(self.cid) as state:
            state['sources'][sid] = source
        return source

    def export(self, ids, **kwargs):
        memory = BytesIO()
        with ZipFile(memory, 'w') as archive:
            result = write_slides(archive, self.service, self.cid, ids, **kwargs)
        with ZipFile(memory) as archive:
            contents = {name: archive.read(name) for name in archive.namelist()}
        return result, contents

    def test_cache_scope_guidance_and_explicit_original_download(self):
        source = self.add_source('deck', r'C:\private\用户\课件.pptx', b'original')
        self.add_source('discard', '私密课件.pptx', b'never share')
        self.add_source('not_slides', '课堂笔记.pptx', b'notes', kind='classroom')
        self.add_source('paper', '去年的试卷.pdf', b'paper', kind='exam')
        cache = self.store.contained(self.cid, 'processing/slide-previews/' + source['sha256'])
        cache.mkdir(parents=True)
        (cache / 'p0001.jpg').write_bytes(b'\xff\xd8stale\xff\xd9')
        cache = cache / PPTX_PREVIEW_VERSION
        cache.mkdir(parents=True)
        for number in (1, 2):
            (cache / f'p{number:04d}.jpg').write_bytes(b'\xff\xd8cache\xff\xd9')
        atomic_json(guidance_path(self.service, self.cid, 'deck', '不考网络'), {
            'identity': deck_identity(source), 'guidance_version': GUIDANCE_VERSION,
            'guided': [{'title': '示例', 'start': 1, 'end': 2, 'text': '讲解正文', 'unused': 'secret'}],
        })
        with patch('good_student.offline_slides.subprocess.run') as run, \
                patch.object(self.store, 'read', wraps=self.store.read) as read:
            decks, files = self.export(['deck', 'paper', 'not_slides'], exclusions='不考网络')
            read.assert_called_once_with(self.cid)
            run.assert_not_called()
        self.assertEqual(list(decks), ['deck'])
        deck = decks['deck']
        self.assertTrue(deck['guidance_ready'])
        self.assertEqual(deck['guided'][0]['text'], '讲解正文')
        self.assertEqual(deck['filename'], '课件.pptx')
        self.assertNotRegex(json.dumps(deck), 'private|secret|discard|stored_path')
        self.assertEqual(deck['original'], '')
        self.assertEqual(set(files), set(deck['images'].values()))
        self.assertEqual(set(deck['images']), {'1', '2'})
        self.assertEqual(files[deck['images']['1']], b'\xff\xd8cache\xff\xd9')
        decks, files = self.export({'deck'}, include_originals=True)
        self.assertEqual(files[decks['deck']['original']], b'original')
        self.assertEqual(decks['deck']['guided'], [])

    def test_unavailable_or_changed_original_preserves_text(self):
        source = self.add_source('deck', '演示.ppt', b'original')
        with patch('good_student.offline_slides._convert_to_pdf', side_effect=DataError('missing')):
            decks, files = self.export(['deck'])
        self.assertEqual(files, {})
        self.assertEqual(decks['deck']['pages'][1]['source_text'], 'deck 第2页内容')
        self.store.contained(self.cid, source['stored_path']).write_bytes(b'unknown')
        decks, files = self.export(['deck'], include_originals=True)
        self.assertEqual(files, {})
        self.assertEqual(decks['deck']['original'], '')
        self.assertEqual(decks['deck']['images'], {})

    def test_renamed_exam_and_classroom_materials_are_not_decks(self):
        self.add_source('alias', '第2份课件.pdf', b'paper')
        self.add_source('exam', '期末试卷.pdf', b'paper', kind='exam')
        self.add_source('classroom', '课堂笔记课件.pdf', b'private notes')
        self.add_source('old', '期末A卷.pptx', b'old exam')
        self.add_source('lecture', '教师纪要课件.pdf', b'summary', kind='classroom')
        decks, files = self.export(['alias', 'classroom', 'old', 'lecture'], include_originals=True)
        self.assertEqual(decks, {})
        self.assertEqual(files, {})

    def test_unresponsive_renderer_does_not_repeat_for_each_deck(self):
        self.add_source('one', '第1课课件.pdf', b'first')
        self.add_source('two', '第2课课件.pdf', b'second')
        with patch('good_student.offline_slides.subprocess.run', side_effect=TimeoutExpired('tool', 180)) as run:
            decks, files = self.export(['one', 'two'])
        run.assert_called_once()
        self.assertEqual(files, {})
        self.assertEqual([deck['pages'][0]['number'] for deck in decks.values()], [1, 1])

    @skipUnless(find_spec('PIL') and find_spec('pypdfium2'), 'requires web dependencies')
    def test_pdf_original_page_without_text_and_later_text_page(self):
        from PIL import Image
        pdf = BytesIO()
        with Image.new('RGB', (50, 30), 'white') as first, Image.new('RGB', (60, 40), 'blue') as second:
            first.save(pdf, format='PDF', save_all=True, append_images=[second])
        self.add_source('pdf', '操作系统课件.pdf', pdf.getvalue(), pages=(2,))
        decks, files = self.export(['pdf'])
        deck = decks['pdf']
        self.assertEqual(set(deck['images']), {'1', '2'})
        self.assertEqual([p['number'] for p in deck['pages']], [1, 2])
        self.assertEqual([p['source_text'] for p in deck['pages']], ['', 'pdf 第2页内容'])
        for path in deck['images'].values():
            with Image.open(BytesIO(files[path])) as image:
                self.assertEqual(image.format, 'JPEG')
                image.verify()
