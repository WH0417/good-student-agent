"""Local, authenticated slide previews of the archived original presentation."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from .pptx_layout import for_impress
from .storage import DataError, file_lock


PPTX_PREVIEW_VERSION = 'pptx-v2'


def preview_cache(path, digest):
    """Use the same renderer generation for live previews and offline export."""
    base = f'processing/slide-previews/{digest}'
    return f'{base}/{PPTX_PREVIEW_VERSION}' if path.suffix.lower() == '.pptx' else base


def original_deck(service, course_id, source_id, *, allow_pdf=False):
    source = service.store.read(course_id)['sources'].get(source_id)
    if not source or source.get('id') != source_id:
        raise DataError('本课程未找到这份 PPT。')
    path = service.store.contained(course_id, source.get('stored_path', ''))
    archive = service.store.contained(course_id, 'sources')
    formats = ('.ppt', '.pptx', '.pdf') if allow_pdf else ('.ppt', '.pptx')
    if path.parent != archive or path.suffix.lower() not in formats or not path.is_file():
        raise DataError('课程中缺少 PPT 原件。')
    return path, source


def _renderer(name):
    system = shutil.which(name)
    if system:
        if os.name == 'nt' and name == 'soffice' and Path(system).with_suffix('.com').is_file():
            return str(Path(system).with_suffix('.com'))
        return system
    candidates = []
    if name == 'soffice':
        root = Path(__file__).resolve().parents[1]
        candidates = [Path(sys.prefix) / 'render-tools/libreoffice/program/soffice.com',
                      root / '.runtime/render-tools/libreoffice/program/soffice.com']
        candidates.extend(Path(os.environ[key]) / 'LibreOffice/program/soffice.com'
                          for key in ('ProgramFiles', 'ProgramFiles(x86)') if os.environ.get(key))
        candidates.append(Path('/Applications/LibreOffice.app/Contents/MacOS/soffice'))
    elif os.name == 'nt':
        candidates.append(Path.home() / '.cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/Library/bin/pdftoppm.exe')
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise DataError('缺少本地幻灯片渲染工具（LibreOffice 或 Poppler）。')


def _run(args, expected, stage):
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DataError(f'{stage}失败，请下载 PPT 原件。') from exc
    if result.returncode or not expected.is_file() or not expected.stat().st_size:
        raise DataError(f'{stage}失败，请下载 PPT 原件。')


def _convert_to_pdf(path, cache):
    pdf = cache / 'slides.pdf'
    with file_lock(cache / 'deck.lock', timeout=150):
        if pdf.is_file():
            return pdf
        with (tempfile.TemporaryDirectory(dir=cache) as work,
              tempfile.TemporaryDirectory(prefix='ppt-', ignore_cleanup_errors=True) as profile_dir):
            work = Path(work)
            profile = Path(profile_dir)
            user = profile / 'user'
            user.mkdir(parents=True)
            (user / 'registrymodifications.xcu').write_text(
                '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
                '<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
                '<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>'
                '</item></oor:items>', encoding='utf-8')
            options = json.dumps({'ExportHiddenSlides': {'type': 'boolean', 'value': 'true'}})
            path = for_impress(path, work)
            generated = work / (path.stem + '.pdf')
            _run([_renderer('soffice'), f'-env:UserInstallation={profile.as_uri()}',
                  '--headless', '--nologo', '--norestore', '--convert-to', f'pdf:impress_pdf_Export:{options}',
                  '--outdir', str(work), str(path)], generated, '转换 PPT')
            generated.replace(pdf)
    return pdf


def render_slide(service, course_id, source_id, page):
    path, source = original_deck(service, course_id, source_id)
    # Scanned or diagram-only slides may have no entry in the extraction index.
    # The renderer checks the page against the archived presentation itself.
    if not isinstance(page, int) or not 1 <= page <= 2**31 - 1:
        raise DataError('本课件中未找到该页。')
    digest = source.get('sha256', '')
    if not re.fullmatch(r'[0-9a-f]{64}', digest):
        from hashlib import sha256
        with path.open('rb') as stream:
            hasher = sha256()
            for chunk in iter(lambda: stream.read(1 << 20), b''):
                hasher.update(chunk)
        digest = hasher.hexdigest()
    cache = service.store.contained(course_id, preview_cache(path, digest))
    image = cache / f'p{page:04d}.jpg'
    if image.is_file():
        return image
    pdf = _convert_to_pdf(path, cache)
    with file_lock(cache / f'p{page:04d}.lock', timeout=150):
        if not image.is_file():
            with tempfile.TemporaryDirectory(dir=cache) as work:
                target = Path(work) / 'slide'
                generated = target.with_suffix('.jpg')
                _run([_renderer('pdftoppm'), '-f', str(page), '-l', str(page), '-singlefile', '-scale-to', '1440',
                      '-jpeg', '-jpegopt', 'quality=88', str(pdf), str(target)], generated, '读取 PPT 原页')
                generated.replace(image)
    return image
