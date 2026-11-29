from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient
from good_student.workbench import create_app

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None


@unittest.skipUnless(Image, 'Previewing scan evidence uses Pillow')
class SourcePageImageTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        app = create_app(Path(temp.name), 'test-key', test_mode=True)
        self.store = app.state.service.store
        self.course = self.store.create('扫描资料')['course']['id']
        self.client = TestClient(app, base_url='http://127.0.0.1:8765')
        self.addCleanup(self.client.close)
        self.box = [[120, 30], [200, 30], [200, 70], [120, 70]]

    def archive(self, suffix):
        name = 'scan' + suffix
        path = self.store.contained(self.course, 'sources/' + name)
        path.parent.mkdir(exist_ok=True)
        with Image.new('RGB', (300, 100), 'blue') as first, Image.new('RGB', (300, 100), 'white') as second:
            ImageDraw.Draw(second).rectangle((120, 30, 200, 70), fill='red')
            first.save(path, save_all=True, append_images=[second], resolution=144)
        with self.store.transaction(self.course) as state:
            state['sources']['sheet'] = {
                'id': 'sheet', 'stored_path': 'sources/' + name, 'filename': '查询练习' + suffix,
                'segments': [{'locator': {'page': 2, 'paragraph': 3, 'box': self.box}, 'text': 'GROUP 8Y'}]}

    def get(self, *, auth=True, **params):
        return self.client.get('/api/source-page-image',
                               params={'course_id': self.course, 'source_id': 'sheet', 'page': 2, **params},
                               headers={'X-Session-Token': 'test-key'} if auth else {})

    def check_images(self):
        full = self.get()
        self.assertEqual(full.status_code, 200, full.text[:100] if full.status_code != 200 else '')
        self.assertEqual(full.headers['content-type'], 'image/png')
        with Image.open(BytesIO(full.content)) as image:
            self.assertEqual(image.size, (300, 100))
        region = self.get(paragraph=3)
        self.assertEqual(region.status_code, 200)
        with Image.open(BytesIO(region.content)) as image:
            self.assertLess(image.width, 150)
            r, g, b = image.getpixel((image.width // 2, image.height // 2))[:3]
            self.assertTrue(r > 200 and g < 50 and b < 50)
        self.assertEqual(self.get(page=1, paragraph=3).status_code, 400)
        self.assertEqual(self.get(page=3).status_code, 400)

    def test_image_frame_and_line_are_source_bound(self):
        self.archive('.tiff')
        self.check_images()
        other = self.store.create('另一课程')['course']['id']
        self.assertEqual(self.get(auth=False).status_code, 401)
        self.assertEqual(self.get(course_id=other).status_code, 400)
        self.assertEqual(self.get(source_id='../sheet').status_code, 400)

    def test_pdf_page_and_crop_use_the_ocr_pixel_scale(self):
        try:
            import pypdfium2
        except ImportError:
            self.skipTest('PDF previews use pypdfium2')
        self.archive('.pdf')
        self.check_images()
