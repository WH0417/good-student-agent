import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from good_student.workbench import create_app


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
