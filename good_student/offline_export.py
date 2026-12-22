"""Create a self-contained, file://-readable course. Never copy a course directory."""
from __future__ import annotations

from pathlib import Path
import json
import re
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from .offline_data import build_offline_course, sanitize
from .offline_slides import write_slides
from .slide_analysis import _focus_summary
from .storage import DataError


_ASSETS = ('good-student.ico', 'styles.css', 'i18n.js', 'study-language.js',
           'vendor/katex.min.js', 'vendor/KATEX-LICENSE', 'study-math.js',
           'supplements.js', 'code-library.js', 'offline-progress.js', 'offline.js', 'app.js')
_ENTRY = '双击打开.html'
_POLICY = ("default-src 'none'; script-src 'self' file:; style-src 'self' file: 'unsafe-inline'; "
           "img-src 'self' file: data: blob:; connect-src 'none'; base-uri 'none'; "
           "object-src 'none'; form-action 'none'")


def _summary_index(course):
    """Build summaries from the filtered snapshot, not private source pages or notes."""
    bundle = course['package']
    chapters = {c['id']: c for c in bundle['chapters']}
    state = {key: {row['id']: row for row in course.get(key, []) if row.get('id')}
             for key in ('sources', 'topics', 'focus')}
    summaries = {}
    for plan in bundle['manifest']['chapters']:
        cid = plan['id']
        chapter = chapters.get(cid) or plan
        scope = [sid for sid in plan.get('source_ids', []) if sid in state['sources']]
        summaries[cid] = _focus_summary(state, scope, plan, chapter, include_example=False,
                                        use_source_fallback=False)
    return summaries


def _translations(course_dir, snapshot):
    """Only look up strings actually shared. No models or user translation DB in the ZIP."""
    if not (course_dir / 'processing/study-language.sqlite3').is_file():
        return {}
    from .study_translation import _connection, _lookup
    from contextlib import closing
    keys = set()

    def visit(value):
        if isinstance(value, dict):
            for field, child in value.items():
                if field not in ('code_sources', 'snippet', 'images', 'source_text'):
                    visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
        elif isinstance(value, str):
            for line in value.splitlines():
                # The reader translates the surrounding prose as separate text
                # nodes and leaves the contents of formulas untouched.
                for part in [line, *re.split(r'\*\*|[|`]|(?<!\\)\$\$?[^$]+\$\$?|\\\(.*?\\\)|\\\[.*?\\\]', line)]:
                    text = re.sub(r'^\s*(?:#{1,6}\s+|[-*>]\s+|\d+[.)]\s+)', '', part).strip()
                    if 1 < len(text) <= 6000 and re.search('[a-zA-Z\u3400-\u9fff]', text):
                        keys.add(text)
    visit(snapshot)
    with closing(_connection(course_dir)) as db:
        return {language: sanitize(_lookup(db, keys, language)) for language in ('zh-CN', 'en')}


def _entry(web, snapshot):
    # Keep markup in sync with the live workbench. Classic scripts + inert JSON work
    # from an unpacked directory even when fetch(file://...) and ES modules don't.
    html = (web / 'index.html').read_text(encoding='utf-8')
    html = html.replace('<head>', '<head>\n  <meta http-equiv="Content-Security-Policy" content="' + _POLICY + '">')
    html = html.replace('<script src="/dictation.js" defer></script>', '')
    html = html.replace('<script src="/app.js" defer></script>',
                        '<script src="/offline-progress.js" defer></script>\n'
                        '  <script src="/offline.js" defer></script>\n'
                        '  <script src="/app.js" defer></script>')
    html = html.replace('href="/', 'href="assets/').replace('src="/', 'src="assets/')
    html = html.replace('<body>', '<body class="offline-reader">')
    html = html.replace('正在打开学习空间…', '正在打开离线课程… 若未打开，请先完整解压 ZIP，再用浏览器打开本页。')
    data = json.dumps(snapshot, ensure_ascii=False, allow_nan=False, separators=(',', ':')).replace('<', '\\u003c')
    return html.replace('</body>', '<script type="application/json" id="offline-course">' + data + '</script>\n</body>')


def export_offline(service, packages, web, payload, update=None):
    cid = payload['course_id']
    flags = {key: payload.get(key, False) for key in ('include_originals', 'include_classroom', 'include_code')}
    if any(type(flag) is not bool for flag in flags.values()):
        raise DataError('分享选项无效，请重新勾选。')
    manifest = packages.selected_manifest(cid, payload.get('package_id'))
    if not manifest and not payload.get('package_id'):
        manifest = packages.selected_manifest(cid, preview=True)
    if not manifest:
        raise DataError('请先整理课程，再导出离线网页版。')
    course = build_offline_course(service, packages, cid, manifest['id'],
                                  include_classroom=flags['include_classroom'], include_code=flags['include_code'])
    scope = {source['id'] for source in course['sources']}
    export_id = 'offline_' + uuid4().hex[:16]
    target = service.store.contained(cid, f'exports/{export_id}/offline.zip')
    target.parent.mkdir(parents=True, exist_ok=False)
    temporary = target.with_suffix('.tmp')
    try:
        with ZipFile(temporary, 'x', compression=ZIP_DEFLATED, compresslevel=5) as archive:
            for name in _ASSETS:
                archive.write(Path(web) / name, 'assets/' + name)
            decks = write_slides(archive, service, cid, scope, flags['include_originals'],
                                 exclusions=manifest.get('exam_exclusions', ''), update=update)
            if update:
                update(stage='saving')
            decks = sanitize(decks)
            snapshot = dict(course=course, decks=decks, summaries=_summary_index(course))
            snapshot['translations'] = _translations(service.store.course_dir(cid), snapshot)
            archive.writestr(_ENTRY, _entry(Path(web), snapshot))
        temporary.replace(target)
    except Exception:
        temporary.unlink(missing_ok=True)
        if not any(target.parent.iterdir()):
            target.parent.rmdir()
        raise
    return {'archive_id': export_id, 'download_url': f'/api/download?course_id={cid}&path=exports/{export_id}/offline.zip',
            'size': target.stat().st_size, 'entry': _ENTRY, 'chapters': len(snapshot['summaries']),
            'pages': sum(len(d['pages']) for d in decks.values()),
            'images': sum(len(d['images']) for d in decks.values()),
            'originals': sum(bool(d.get('original')) for d in decks.values())}
