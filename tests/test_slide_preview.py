import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from fastapi.testclient import TestClient

from good_student.pptx_layout import for_impress
from good_student.workbench import create_app


class LayoutTest(TestCase):
    slide = (
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<p:txBody><a:bodyPr wrap="none"><a:spAutoFit/></a:bodyPr><a:p>'
        '<a:pPr marL="0" defTabSz="914400"><a:buNone/><a:tabLst>'
        '<a:tab pos="533400" algn="l"/><a:tab pos="571500" algn="l"/></a:tabLst></a:pPr>'
        '<a:r><a:t>\t</a:t></a:r><a:r><a:rPr b="1"/><a:t>\t多层网络</a:t></a:r>'
        '</a:p></p:txBody></p:sld>')

    def test_tab_stops_cross_runs_without_moving_other_pages_or_original(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            deck = folder / 'demo.pptx'
            plain = self.slide.replace('\t', '').encode()
            with ZipFile(deck, 'w') as out:
                out.writestr('ppt/slides/slide4.xml', self.slide)
                out.writestr('ppt/slides/slide5.xml', plain)
                out.writestr('ppt/media/diagram.png', b'diagram')
            archived = deck.read_bytes()
            view = for_impress(deck, folder)
            self.assertNotEqual(view, deck)
            self.assertEqual(deck.read_bytes(), archived)
            with ZipFile(view) as preview:
                self.assertEqual(preview.read('ppt/slides/slide5.xml'), plain)
                self.assertEqual(preview.read('ppt/media/diagram.png'), b'diagram')
                root = ElementTree.fromstring(preview.read('ppt/slides/slide4.xml'))
                self.assertEqual(root.find('.//{*}pPr').get('marL'), '571500')
                self.assertIsNotNone(root.find('.//{*}noAutofit'))
                self.assertEqual(root.find('.//{*}rPr').get('b'), '1')
                self.assertEqual(''.join(root.itertext()), '多层网络')

    def test_unrelated_layouts_pass_through(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            deck = folder / 'plain.pptx'
            with ZipFile(deck, 'w') as out:
                for number, xml in enumerate((
                    self.slide.replace('wrap="none"', 'wrap="square"'),
                    self.slide.replace('algn="l"', 'algn="r"'),
                    self.slide.replace('marL="0"', 'marL="250"'),
                    self.slide.replace('<a:buNone/>', '<a:buChar char="*"/>'),
                    self.slide.replace('多层网络', '多层\t网络'),
                    self.slide.replace('多层网络', '\t多层网络'),
                ), 1):
                    out.writestr(f'ppt/slides/slide{number}.xml', xml)
            self.assertEqual(for_impress(deck, folder), deck)


class SlidePreviewTest(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        app = create_app(Path(temporary.name), 'preview-token', test_mode=True)
        store = app.state.service.store
        self.course = store.create('图像预览')['course']['id']
        self.other_course = store.create('其他课程')['course']['id']
        self.parameters = {'course_id': self.course, 'source_id': 'test_deck'}
        original = store.contained(self.course, 'sources/test_deck.pptx')
        original.parent.mkdir(exist_ok=True)
        original.write_bytes(b'archived deck')
        with store.transaction(self.course) as state:
            state['sources']['test_deck'] = {
                'id': 'test_deck', 'filename': '课堂幻灯片.pptx', 'stored_path': 'sources/test_deck.pptx',
                'sha256': hashlib.sha256(original.read_bytes()).hexdigest(), 'pages': [{'number': 1}, {'number': 2}]}
        self.client = TestClient(app, base_url='http://127.0.0.1:8765')
        self.headers = {'X-Session-Token': 'preview-token'}

    def test_authentication_course_boundary_and_page_bounds(self):
        for endpoint in ('slide-original', 'slide-image'):
            path = '/api/' + endpoint
            params = {**self.parameters, 'page': 1}
            self.assertEqual(self.client.get(path, params=params).status_code, 401)
            params['course_id'] = self.other_course
            self.assertEqual(self.client.get(path, params=params, headers=self.headers).status_code, 400)
        self.assertEqual(self.client.get('/api/slide-original', params=self.parameters,
                                         headers=self.headers).content, b'archived deck')
        for number in (0, 3):
            self.assertEqual(self.client.get('/api/slide-image', params={**self.parameters, 'page': number},
                                             headers=self.headers).status_code, 400)

    def test_one_deck_conversion_and_separate_indexed_images(self):
        store = self.client.app.state.service.store
        digest = hashlib.sha256(b'archived deck').hexdigest()
        old = store.contained(self.course, 'processing/slide-previews/' + digest)
        old.mkdir(parents=True)
        (old / 'slides.pdf').write_bytes(b'stale')
        (old / 'p0002.jpg').write_bytes(b'stale')
        stages = []

        def render(args, target, stage):
            stages.append(stage)
            target.write_bytes(args[args.index('-f') + 1].encode() if '-f' in args else b'pdf')

        with patch('good_student.slide_preview._renderer', side_effect=lambda tool: tool), \
                patch('good_student.slide_preview._run', side_effect=render):
            for number in (2, 1, 2):
                response = self.client.get('/api/slide-image', params={**self.parameters, 'page': number},
                                           headers=self.headers)
                self.assertEqual(response.headers['content-type'], 'image/jpeg')
                self.assertEqual(response.content, str(number).encode())
        self.assertEqual(stages, ['转换 PPT', '读取 PPT 原页', '读取 PPT 原页'])

    def test_original_slide_can_be_previewed_when_its_text_was_not_indexed(self):
        with self.client.app.state.service.store.transaction(self.course) as state:
            state['sources']['test_deck']['pages'] = [{'number': 2, 'text': '第二页'}]
        def render(args, target, stage):
            target.write_bytes(b'pdf' if '-f' not in args else b'first slide with diagrams')
        with patch('good_student.slide_preview._renderer', side_effect=lambda tool: tool), \
                patch('good_student.slide_preview._run', side_effect=render):
            response = self.client.get('/api/slide-image', params={**self.parameters, 'page': 1}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'first slide with diagrams')
