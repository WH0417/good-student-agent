"""Package slide explanations and local page images for the offline reader."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from zipfile import ZIP_STORED

from .chapter_sources import presentation_format
from .slide_analysis import _card, _lesson_content
from .slide_preview import _convert_to_pdf, preview_cache
from .storage import DataError


def _render_pdf(filename, directory, cached):
    """Run only in the preview subprocess. Open the document once per deck."""
    import pypdfium2

    skip = set(cached)
    with closing(pypdfium2.PdfDocument(filename)) as pdf:
        for index in range(len(pdf)):
            number = index + 1
            if number in skip:
                continue
            try:
                with closing(pdf[index]) as page:
                    width, height = page.get_size()
                    scale = min(3, 1440 / max(width, height, 1))
                    with closing(page.render(scale=scale)) as bitmap, bitmap.to_pil() as image:
                        with image.convert('RGB') as rgb:
                            path = Path(directory) / f'p{number:04d}.jpg'
                            rgb.save(path, 'JPEG', quality=88)
            except (OSError, ValueError, pypdfium2.PdfiumError):
                # An unreadable page should not suppress later pages or their text.
                continue


def _images(folder):
    result = {}
    for path in folder.glob('p*.jpg'):
        match = re.fullmatch(r'p([0-9]{4,10})\.jpg', path.name)
        if not match or not int(match[1]) or path.is_symlink() or not path.is_file():
            continue
        try:
            with path.open('rb') as stream:
                if stream.read(2) != b'\xff\xd8':
                    continue
                stream.seek(-2, 2)
                if stream.read(2) == b'\xff\xd9':
                    result[int(match[1])] = path
        except OSError:
            continue
    return result


def _preview_images(path, cache, numbers, work, timed_out):
    previews = _images(cache)
    if 'render' in timed_out or (numbers and numbers <= previews.keys() and len(previews) == max(previews)):
        return previews
    started = monotonic()
    try:
        if path.suffix.lower() == '.pdf':
            pdf = path
        else:
            pdf = cache / 'slides.pdf'
            if pdf.is_symlink() or ('convert' in timed_out and not pdf.is_file()):
                return previews
            if not pdf.is_file():
                pdf = _convert_to_pdf(path, cache)
        # As in source_preview, isolate PDFium from the OCR worker's native
        # calls. One subprocess per deck avoids a Python startup for each page.
        subprocess.run([sys.executable, '-B', '-m', 'good_student.offline_slides'],
                       cwd=Path(__file__).resolve().parents[1],
                       input=json.dumps([str(pdf), str(work), list(previews)]).encode(),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        timed_out.add('render')
    except (DataError, OSError) as exc:
        # Do not block on an unresponsive converter or its lock for every
        # subsequent presentation. Already converted PDFs still work.
        if isinstance(exc.__cause__, subprocess.TimeoutExpired) or monotonic() - started > 100:
            timed_out.add('convert')
    previews.update(_images(work))
    return previews


def _archived(store, course_id, source, fmt):
    """Resolve only the source's own immutable archived file, never its import path."""
    relative = f"sources/{source['id']}.{fmt}"
    if source.get('stored_path') != relative:
        return None
    path = store.course_dir(course_id) / relative
    try:
        if path.resolve() != path or not path.is_file():
            return None
        digest = sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b''):
                digest.update(chunk)
        if digest.hexdigest() == source.get('sha256'):
            return path
    except OSError:
        pass
    return None


def write_slides(archive, service, course_id, source_ids, include_originals=False, *, exclusions=None, update=None):
    """Return decks indexed by allowed source ID. All resource URLs are ZIP-relative."""
    from .workbench import material_kind

    state = service.store.read(course_id)
    if exclusions is None:
        exclusions = state['course'].get('exam_exclusions', '')
    allowed = set(source_ids)
    # Confirming a past paper keeps an older material entry pointing at the
    # same file. That alias must not reintroduce a paper or personal notes.
    restricted = {'exam', 'classroom', 'transcript', 'summary', 'solution'}
    private_hashes = {s['sha256'] for s in state['sources'].values()
                      if s.get('kind') in restricted and s.get('sha256')}
    timed_out = set()
    decks, selected = {}, []
    for sid, source in state['sources'].items():
        if (sid not in allowed or not re.fullmatch(r'[a-zA-Z0-9_-]+', sid)
                or source.get('id') != sid or source.get('kind') != 'material'):
            continue
        filename = PureWindowsPath(source['filename']).name
        if source.get('sha256') in private_hashes or material_kind(filename) in restricted:
            continue
        source = {**source, 'filename': filename}
        try:
            fmt = presentation_format(source, service.store, course_id)
        except (DataError, OSError):
            continue
        if not fmt:
            continue
        selected.append((sid, source, filename, fmt))
    for completed, (sid, source, filename, fmt) in enumerate(selected):
        if update:
            update(stage='slides', completed=completed, total=len(selected), file=filename)
        lessons = _lesson_content(service, course_id, source, exclusions)
        deck = {'source_id': sid, 'filename': filename, 'format': fmt, 'images': {}, 'original': '',
                'guidance_ready': lessons['guidance_ready']}
        for key, keys in [('guided', ('start', 'end', 'title', 'text')), ('skipped', ('start', 'end', 'reason'))]:
            deck[key] = [{name: row[name] for name in keys} for row in lessons[key]]
        pages = {page['number']: page for page in source.get('pages', [])}
        path = _archived(service.store, course_id, source, fmt)
        index = len(decks) + 1
        if path:
            if include_originals:
                deck['original'] = f'originals/{index}.{fmt}'
                archive.write(path, deck['original'])
            cache = service.store.course_dir(course_id) / preview_cache(path, source['sha256'])
            if cache.resolve() == cache:
                with TemporaryDirectory(prefix='gs-slides-') as temporary:
                    images = _preview_images(path, cache, set(pages), Path(temporary), timed_out)
                    for number, image in sorted(images.items()):
                        relative = f'slides/{index}/{number}.jpg'
                        archive.write(image, relative, compress_type=ZIP_STORED)
                        deck['images'][str(number)] = relative
                        pages.setdefault(number, {'number': number})
        deck['pages'] = [_card(source, pages[n]) for n in sorted(pages)]
        decks[sid] = deck
    return decks


if __name__ == '__main__':
    _render_pdf(*json.loads(sys.stdin.buffer.read()))
