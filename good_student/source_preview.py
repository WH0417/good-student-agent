"""Read a page or a recorded OCR line from the course's archived PDF or image."""
from contextlib import closing
from io import BytesIO
import json
import math
from pathlib import Path
import subprocess
import sys

from .storage import DataError


IMAGE_TYPES = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'}


def _line_box(source, page, paragraph):
    boxes = []
    for segment in source.get('segments', []):
        location = segment.get('locator') or {}
        box = location.get('box')
        if location.get('page') == page and location.get('paragraph') == paragraph and box and box not in boxes:
            boxes.append(box)
    if len(boxes) != 1:
        raise DataError('该段缺少可确认的图像区域，请查看整页。')
    return boxes[0]


def _png(image, box=None, ratio=1.0):
    from PIL import Image

    if box is not None:
        try:
            if not isinstance(box, list) or len(box) != 4 or any(len(point) != 2 for point in box):
                raise ValueError
            xs, ys = zip(*[(float(x) * ratio, float(y) * ratio) for x, y in box])
            if not all(math.isfinite(n) for n in (*xs, *ys)):
                raise ValueError
            left, top = max(0, math.floor(min(xs))), max(0, math.floor(min(ys)))
            right, bottom = min(image.width, math.ceil(max(xs))), min(image.height, math.ceil(max(ys)))
            if right <= left or bottom <= top:
                raise ValueError
        except (TypeError, ValueError, OverflowError) as exc:
            raise DataError('原图区域无法定位，请查看整页。') from exc
        padding = max(4, round((bottom - top) * 0.3))
        region = (max(0, left - padding), max(0, top - padding),
                  min(image.width, right + padding), min(image.height, bottom + padding))
        with image.crop(region) as part:
            return _png(part)
    image.thumbnail((1600, 1800), Image.Resampling.LANCZOS)
    transparent = 'A' in image.getbands() or 'transparency' in image.info
    with BytesIO() as stream, image.convert('RGBA' if transparent else 'RGB') as output:
        output.save(stream, format='PNG')
        return stream.getvalue()


def _pdf_page(path, page, box):
    import pypdfium2

    with closing(pypdfium2.PdfDocument(str(path))) as doc:
        if not 1 <= page <= len(doc):
            raise DataError('原资料中没有这一页。')
        with closing(doc[page - 1]) as sheet:
            width, height = sheet.get_size()
            # OCR coordinates are based on PDFium's scale=2 bitmap.
            scale = min(2, (3600 if box else 1800) / max(width, height))
            with closing(sheet.render(scale=scale)) as bitmap, bitmap.to_pil() as image:
                return _png(image, box, scale / 2)


def source_page_image(service, course_id, source_id, page, paragraph=None):
    source = service.store.read(course_id)['sources'].get(source_id)
    if not source or source.get('id') != source_id or page < 1 or (paragraph is not None and paragraph < 1):
        raise DataError('资料或页码无效。')
    path = service.store.contained(course_id, source.get('stored_path', ''))
    if path.parent != service.store.contained(course_id, 'sources') or not path.is_file():
        raise DataError('本课程缺少已归档的原文件。')
    box = _line_box(source, page, paragraph) if paragraph is not None else None
    suffix = path.suffix.lower()
    if suffix == '.pdf':
        # PDFium is also used by the OCR worker. Isolate preview renders from concurrent native calls.
        try:
            worker = subprocess.run(
                [sys.executable, '-B', '-m', 'good_student.source_preview'],
                cwd=Path(__file__).resolve().parents[1], input=json.dumps([str(path), page, box]).encode(),
                capture_output=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise DataError('PDF 原页读取失败。') from exc
        if worker.returncode or not worker.stdout.startswith(b'\x89PNG\r\n\x1a\n'):
            raise DataError('无法读取这张 PDF 原页，请核对页码和本地 PDF 读取组件。')
        return worker.stdout
    if suffix not in IMAGE_TYPES:
        raise DataError('此资料类型没有可预览的原图。')
    try:
        from PIL import Image
    except ImportError as exc:
        raise DataError('无法预览原图，本地图像读取组件尚未就绪。') from exc
    try:
        with Image.open(path) as image:
            image.seek(page - 1)
            return _png(image, box)
    except (Image.DecompressionBombError, OSError, EOFError) as exc:
        raise DataError('无法读取原图，请核对文件和页码。') from exc


if __name__ == '__main__':
    filename, page_number, line_box = json.loads(sys.stdin.buffer.read())
    sys.stdout.buffer.write(_pdf_page(filename, page_number, line_box))
