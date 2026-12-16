"""Storage operations scoped to a course. Ordinary cleanup cannot enter the purge path."""
from __future__ import annotations

import json
import os
import shutil
import stat

from . import archive_dedup, import_staging, storage_usage
from .jobs import ACTIVE_STATUSES
from .storage import DataError, atomic_json, file_lock, resolved_path


def _busy(jobs, cid):
    return any(job['status'] in ACTIVE_STATUSES for job in jobs.list(cid))


def report(store, jobs):
    courses = []
    shared_files = set()
    duplicates = archive_dedup.duplicate_sizes(store)
    for course in [*store.list_courses(), *store.deleted_courses()]:
        cid = course['id']
        deleted = bool(course.get('deleted_at'))
        row = {'id': cid, 'name': course.get('name', cid), 'deleted': deleted}
        try:
            if course.get('purging') or course.get('error'):
                raise DataError('暂时无法统计这门课程。')
            row.update(storage_usage.measure(store, cid, shared_files=shared_files))
            if deleted:
                row.update(import_staging.measure_deleted(store, cid))
            else:
                row.update(import_staging.measure(store, cid))
                row.update(duplicates=duplicates.get(cid, 0), busy=_busy(jobs, cid))
            row['total'] += row['staging_total']
        except (OSError, ValueError):
            row['error'] = '暂时无法统计这门课程。'
        courses.append(row)
    return {'courses': courses, 'legacy': import_staging.measure_legacy(store)}


def clean(store, jobs, cid, kinds):
    if not isinstance(kinds, list) or not kinds or any(
            kind not in ('cache', 'backups', 'staging', 'duplicates') for kind in kinds):
        raise DataError('请选择要清理的项目。')
    selected = set(kinds)
    with store.lifecycle_lock():
        if cid == 'legacy' and selected == {'staging'}:
            return {'freed': import_staging.clean_legacy(store)}
        store.course_header(cid)
        with file_lock(store.contained(cid, 'jobs/.intake.lock'), timeout=15), jobs._lock(cid):
            if _busy(jobs, cid):
                raise DataError('本课程有未结束的任务，请先完成或取消任务。')
            with file_lock(store.contained(cid, '.write.lock')):
                freed = 0
                if 'staging' in selected:
                    freed += import_staging.clean(store, cid)
                if 'duplicates' in selected:
                    freed += archive_dedup.duplicate_sizes(store, merge_course=cid).get(cid, 0)
                managed = selected & {'cache', 'backups'}
                if managed:
                    freed += storage_usage.clean(store, cid, managed)
                return {'freed': freed}


def _forget_defaults(values, cid):
    if values.get('course_id') == cid:
        for key in ('course_id', 'recording_paths', 'material_directory'):
            values.pop(key, None)
        return True
    return False


def _forget_course(store, consents, defaults, cid):
    folder = store.root / '.workbench'
    with file_lock(folder / 'launch.lock', timeout=15):
        path = folder / 'defaults.json'
        if path.is_file():
            values = json.loads(path.read_text(encoding='utf-8'))
            if _forget_defaults(values, cid):
                atomic_json(path, values)
        _forget_defaults(defaults, cid)
    with file_lock(consents.path.with_suffix('.lock')):
        grants = consents._read()
        if cid in grants:
            del grants[cid]
            atomic_json(consents.path, grants)


def _validate_tree(folder):
    """Reject junctions, mounts and redirected paths before detaching or removing anything."""
    if resolved_path(folder) != folder or folder.is_symlink() or os.path.ismount(folder):
        raise DataError('清理目录异常，未删除课程。')
    device = folder.stat().st_dev
    def fail(error):
        raise error
    for directory, subdirs, files in os.walk(folder, onerror=fail, followlinks=False):
        for name in subdirs + files:
            info = os.lstat(os.path.join(directory, name))
            if (info.st_dev != device or stat.S_ISLNK(info.st_mode)
                    or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise DataError('清理目录异常，未删除课程。')


def purge(store, consents, defaults, payload):
    """A separate journal survives partial removal, including loss of state.json."""
    cid = payload.get('course_id')
    folder = store._course_path(cid)
    pending = folder.with_name('.purging-' + cid)
    journal = store.root / '.workbench' / ('purge-' + cid + '.json')
    with store.lifecycle_lock():
        record = store.deletion_record(cid)
        retry = record.pop('purging', False)
        if payload.get('name') != record['name'] or payload.get('deleted_at') != record['deleted_at']:
            raise DataError('课程已变更，请刷新后重试。')
        if (resolved_path(pending) != pending or pending.is_symlink() or
                resolved_path(journal) != journal or journal.is_symlink() or
                (pending.exists() and (not retry or folder.exists()))):
            raise DataError('清理目录异常，未删除课程。')
        if folder.exists():
            _validate_tree(folder)
            marker = folder / '.deleted.json'
            if (marker.is_symlink() or not marker.is_file() or
                    json.loads(marker.read_text(encoding='utf-8')) != record):
                raise DataError('课程已变更，请刷新后重试。')
            state = store._read_state(folder, cid)
            if state['course']['name'] != record['name']:
                raise DataError('课程已变更，请刷新后重试。')
            del state
            if not retry:
                atomic_json(journal, record)
            # Never walk a live course. The runner cannot enumerate this private name.
            try:
                folder.rename(pending)
            except OSError:
                journal.unlink(missing_ok=True)
                raise DataError('课程文件正在使用，请关闭相关文件后重试。') from None
        elif not retry:
            raise DataError('未找到已删除的课程，请刷新列表。')
        store._headers.pop(cid, None)
        try:
            if pending.exists():
                _validate_tree(pending)
            _forget_course(store, consents, defaults, cid)
            import_staging.purge(store, cid)
            storage_usage.purge_backups(store, cid)
            if pending.exists():
                if (resolved_path(pending) != pending or pending.parent != store.root / 'courses'
                        or not pending.is_dir() or pending.is_symlink() or os.path.ismount(pending)):
                    raise DataError('清理目录异常，未删除课程。')
                shutil.rmtree(pending)
            journal.unlink()
        except (OSError, ValueError) as exc:
            raise DataError('清理尚未完成，请关闭占用的文件，再到「已删除课程」重试。') from exc
        return {'id': cid, 'name': record['name']}
