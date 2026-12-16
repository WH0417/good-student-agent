"""Course-local code catalogue. Discovery never opens a source file."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re

from . import ingest
from .code_sources import CODE_EXTENSIONS, file_key, path_skip_reason, upload_name
from .code_matching import Matcher, structured_path
from .storage import atomic_json, DataError

MODES = ('reference', 'on_demand', 'full')
MAX_LINKS = 3
ACTIVE = ('queued', 'running', 'waiting_agent')


def _path(store, cid):
    return store.contained(cid, 'code-library.json')


def read(store, cid):
    path = _path(store, cid)
    if not path.exists():
        return {'mode': 'reference', 'files': {}}
    return json.loads(path.read_text(encoding='utf-8'))


def _stamp(path):
    info = path.stat()
    return [info.st_size, str(info.st_mtime_ns)]


def _check(entry):
    path = Path(entry['path'])
    reason = path_skip_reason(path)
    if reason:
        raise DataError(reason)
    if (not path.is_file() or path.is_symlink() or path.resolve() != path or
            path.suffix.lower() not in CODE_EXTENSIONS):
        raise DataError('找不到已登记的代码文件，请重新选择文件')
    return path


def register(store, cid, paths, mode, *, skipped=None):
    """Caller holds the intake lock. Keep native paths local to this catalogue."""
    catalogue = read(store, cid)
    if mode is None:
        mode = catalogue['mode']
    if mode not in MODES:
        raise DataError('代码处理方式无效')
    prior = catalogue['mode']
    catalogue['mode'] = mode
    roots, accepted = {}, []
    for path in paths:
        reason = path_skip_reason(path)
        if not reason and path.suffix.lower() not in CODE_EXTENSIONS:
            reason = '不支持的文件格式'
        if reason:
            if skipped is not None:
                skipped.append({'name': upload_name(path) or str(path), 'path': str(path), 'reason': reason})
            continue
        accepted.append(path)
        roots.setdefault(path.anchor, []).append(str(path.parent))
    roots = {drive: Path(os.path.commonpath(group)) for drive, group in roots.items()}
    # Native selections may share a root at or below the chapter folder. Retain
    # its structural labels locally without returning absolute paths to the UI.
    prefixes = {}
    for drive, root in roots.items():
        parts = root.parts[1:]
        prefix = root.name
        for i in reversed(range(len(parts))):
            number, labs, _, _ = structured_path(parts[i] + '/file')
            if (number and not parts[i].isdecimal()) or labs:
                prefix = '/'.join(parts[i:])
                if number:
                    break
        prefixes[drive] = prefix
    keys = []
    for path in accepted:
        uploaded = upload_name(path)
        relative = uploaded or path.relative_to(roots[path.anchor]).as_posix()
        key = file_key(path)
        keys.append(key)
        previous = catalogue['files'].get(key)
        if previous and '/' not in relative:
            relative = previous['name']
        catalogue['files'][key] = {**(previous or {}), 'path': str(path), 'name': relative, 'stamp': _stamp(path)}
        if not uploaded:
            catalogue['files'][key]['match_path'] = '/'.join(
                [prefixes[path.anchor], path.relative_to(roots[path.anchor]).as_posix()])
    if accepted or (not paths and mode != prior):
        atomic_json(_path(store, cid), catalogue)
    return mode, keys


def _entry(library, key):
    if not isinstance(key, str) or key not in library['files']:
        raise DataError('此课程未登记该代码文件')
    return library['files'][key]


def selected_paths(store, cid, keys, *, skipped=None):
    if not isinstance(keys, list) or len(keys) > 5000:
        raise DataError('请选择已登记的代码文件')
    library = read(store, cid)
    paths = []
    for key in keys:
        entry = _entry(library, key)
        try:
            paths.append(_check(entry))
        except (DataError, OSError):
            # A targeted lesson must keep its primary file and dependency positions.
            if skipped is None:
                raise
            skipped.append({'name': entry['name'], 'reason': path_skip_reason(entry['path']) or '文件不存在或无法读取'})
    return paths


def _related(library, key, pages):
    # Only explicit import/include targets. Never follow arbitrary paths from a program.
    targets = set()
    for page in pages:
        if page.get('cell_type', 'code') != 'code':
            continue
        for name in re.findall(r"""(?m)^\s*(?:from\s+|import\s+(?:[^\n;]*?\s+from\s+)?|#\s*include\s*|source\s+|(?:\w+\s+)*\w+\s*=\s*require\(\s*)["'<]?([\w./-]+)""", page['text']):
            stem = Path(name).name
            targets.add((Path(stem).stem if Path(stem).suffix.lower() in CODE_EXTENSIONS
                         else stem.split('.')[-1]).casefold())
    matches = {}
    for k, item in library['files'].items():
        stem = Path(item['name']).stem.casefold()
        if k != key and stem in targets:
            matches.setdefault(stem, []).append(k)
    return [k for group in matches.values() if len(group) == 1 for k in group]


def preview(store, cid, key):
    library = read(store, cid)
    path = _check(_entry(library, key))
    source, raw = ingest.identify(path, 'code')
    ingest.extract_content(path, source, raw)
    dependencies = _related(library, key, source['pages'])
    return {'pages': source['pages'], 'filename': path.name, 'language': source['language'],
            'source_id': source['id'], 'dependencies': dependencies}


def queue(service, jobs, cid, settings):
    key = settings.get('code_key')
    deps = settings.get('dependencies', [])
    if not isinstance(deps, list) or len(deps) > MAX_LINKS or not all(isinstance(k, str) for k in deps):
        raise DataError('每次最多附带 3 个直接依赖，请缩小范围')
    keys = [key, *deps]
    paths = selected_paths(service.store, cid, keys)
    if deps:
        check = preview(service.store, cid, key)
        if not set(deps).issubset(check['dependencies']) or len(set(keys)) != len(keys):
            raise DataError('只能选择已识别的直接依赖')
    if not service.store.course_header(cid).get('mode'):
        service.set_mode(cid, 'high')
    stamps = {k: _stamp(path) for k, path in zip(keys, paths)}
    records = service.import_materials(cid, [(p, 'code') for p in paths])
    ids = [r['source']['id'] for r in records]
    if any(_stamp(p) != stamps[k] for k, p in zip(keys, paths)) or (deps and ids[0] != check['source_id']):
        raise DataError('读取期间代码已变更，请重试')
    locale = settings.get('study_locale') or 'zh-CN'
    exclusions = service.store.course_header(cid).get('exam_exclusions', '')
    version = sha256(json.dumps([ids[0], sorted(ids[1:]), locale, exclusions]).encode()).hexdigest()
    cached = None
    for job in jobs.list(cid):
        if job['kind'] != 'code_lesson' or job['settings'].get('code_key') != key:
            continue
        same = job['settings'].get('code_version') == version
        if job['status'] in ACTIVE and not same:
            raise DataError('此文件正在生成讲解，请先取消旧任务或等待完成')
        if same and job['status'] in ACTIVE:
            return dict(job, reused=True)
        if same and job['status'] == 'completed':
            cached = job
    result = dict(cached, reused=True) if cached else jobs.create(cid, ids, kind='code_lesson', settings={
        'code_key': key, 'code_version': version, 'code_stamps': stamps,
        'classroom_enabled': True, 'classroom_new_ids': ids, 'study_locale': locale,
        'exam_exclusions': exclusions,
    })
    # Reverting a file or changing back to an earlier scope can select an older cached lesson.
    library = read(service.store, cid)
    library['files'][key].update(preferred=result['id'], checked_stamps=stamps)
    atomic_json(_path(service.store, cid), library)
    return result


def finish(packages, job, plan, path):
    from .classroom_package import _prepare_practice, _validate_items
    cid = job['course_id']
    report = plan['report']
    state = packages.store.read(cid)
    manifest = {'source_ids': job['source_ids'], 'chapters': []}
    if not any(i['kind'] == 'code' and any(r['source_id'] == job['source_ids'][0]
               for r in i['source_refs']) for i in report['items']):
        raise DataError('所选文件没有可讲解的代码片段')
    _validate_items(packages, state, manifest, report)
    _prepare_practice(packages, state, manifest, report)
    atomic_json(path, plan)
    job.update(status='completed', stage='代码讲解已保存',
               progress={'phase': '保存代码讲解', 'completed': 1, 'total': 1})
    return {'remaining': 0, 'saved': True, 'status': 'completed', 'stats': report['stats']}


def _lesson(store, cid, job):
    path = store.contained(cid, 'jobs/' + job['id'] + '/classroom-plan.json')
    return json.loads(path.read_text(encoding='utf-8'))['report']


def question_item(store, cid, settings, selected):
    from .jobs import JobManager
    for job in JobManager(store).list(cid):
        if job['kind'] == 'code_lesson' and job['status'] == 'completed' and set(selected).issubset(job['source_ids']):
            for item in _lesson(store, cid, job)['items']:
                if item['id'] == settings['code_id'] and all(r['source_id'] in selected for r in item['source_refs']):
                    return item
    raise DataError('未找到该课程的代码讲解')


def view(store, cid, jobs, bundle, *, sources=None):
    library = read(store, cid)
    matcher = (Matcher(bundle, sources or {}, _check) if bundle and library['files']
               and library['mode'] == 'on_demand' else None)
    done, active = {}, {}
    for job in jobs:
        if job['kind'] != 'code_lesson':
            continue
        key = job['settings']['code_key']
        if job['status'] == 'completed' and library['files'].get(key, {}).get('preferred') == job['id']:
            done[key] = job
        elif job['status'] == 'completed':
            done.setdefault(key, job)
        if job['status'] in ACTIVE:
            active[key] = job['id']
    files = []
    for key, entry in library['files'].items():
        row = {'key': key, 'name': entry['name'], 'size': entry['stamp'][0],
               'active_job': active.get(key), 'chapter_ids': []}
        if matcher:
            row.update(matcher.match(entry))
        if key in done:
            job = done[key]
            row['lesson'] = _lesson(store, cid, job)
            row['lesson_job'] = job['id']
            try:
                stamps = (entry.get('checked_stamps') if entry.get('preferred') == job['id']
                          else job['settings']['code_stamps'])
                row['stale'] = any(_stamp(_check(_entry(library, k))) != stamp for k, stamp in stamps.items())
            except (OSError, DataError):
                row['missing'] = True
        files.append(row)
    return {'mode': library['mode'], 'files': files}
