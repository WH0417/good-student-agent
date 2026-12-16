"""Browser upload staging. Never remove an unarchived upload during ordinary cleanup."""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import uuid

from .storage import DataError, resolved_path


def _plain_stat(path):
    """Do not follow symlinks or Windows directory junctions into user data."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return None
    return info


def _root(store, cid):
    folder = store.root / '.workbench' / 'imports'
    if cid is not None:
        store._course_path(cid)  # Check the course ID even after a purge has moved its directory.
        folder /= cid
    if resolved_path(folder) != folder or folder.is_symlink() or os.path.ismount(folder):
        raise DataError('导入暂存目录异常，未进行清理。')
    return folder


def new_folder(store, cid):
    store.course_header(cid)
    return _root(store, cid) / uuid.uuid4().hex


def _uploads(root):
    if not root.is_dir():
        return
    device = root.stat().st_dev
    for folder in root.iterdir():
        if not re.fullmatch('[0-9a-f]{32}', folder.name):
            continue
        info = _plain_stat(folder)
        if not info or not stat.S_ISDIR(info.st_mode) or info.st_dev != device:
            continue
        for current, dirs, names in os.walk(folder, followlinks=False):
            path = Path(current)
            dirs[:] = [name for name in dirs if (info := _plain_stat(path / name)) and info.st_dev == device]
            for name in names:
                item = path / name
                info = _plain_stat(item)
                if info and stat.S_ISREG(info.st_mode) and info.st_dev == device:
                    yield item, info


def _archives(store, cid):
    # Older UUID-only uploads never recorded course ownership. Count those separately
    # and only match against verified originals in active (not deleted) courses.
    ids = [cid] if cid is not None else [c['id'] for c in store.list_courses() if not c.get('error')]
    index = defaultdict(list)
    for owner in ids:
        try:
            directory = store.course_dir(owner) / 'sources'
            if not _plain_stat(directory):
                continue
            sources = store.read(owner)['sources']
        except DataError:
            if cid is not None:
                raise
            continue
        for source in sources.values():
            if not isinstance(source, dict):
                continue
            stored = source.get('stored_path')
            name, digest = source.get('filename'), source.get('sha256')
            if (not isinstance(name, str) or not isinstance(digest, str) or not isinstance(stored, str)
                    or not re.fullmatch(r'sources/src_[0-9a-f]{20}\.[a-z0-9]+', stored)):
                continue
            archive = directory / stored.split('/')[1]
            info = _plain_stat(archive)
            if info and stat.S_ISREG(info.st_mode):
                index[name, info.st_size].append((archive, digest))
    return index


def _fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@lru_cache(maxsize=2048)
def _digest(path, fingerprint):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _verified(path, info, archives, *, remove):
    # A size or name match is never proof. Bypass the display cache before deletion.
    digest = _digest.__wrapped__ if remove else _digest
    before = _fingerprint(info)
    try:
        key = digest(path, before)
        for archive, expected in archives:
            saved = _plain_stat(archive)
            if key != expected or not saved or not stat.S_ISREG(saved.st_mode):
                continue
            stamp = _fingerprint(saved)
            if digest(archive, stamp) == key:
                current, original = _plain_stat(path), _plain_stat(archive)
                if (current and original and _fingerprint(current) == before
                        and _fingerprint(original) == stamp):
                    return True
    except OSError:
        pass  # The upload or archive was unavailable. Keep the staged file.
    return False


def _catalogue_paths(store):
    """An upload still referenced by the code library is not a disposable copy."""
    protected = set()
    for path in (store.root / 'courses').glob('course_*/code-library.json'):
        if not _plain_stat(path) or resolved_path(path) != path:
            raise DataError('代码目录异常，未清理导入暂存。')
        try:
            records = json.loads(path.read_text(encoding='utf-8'))['files']
            protected.update(Path(item['path']) for item in records.values())
        except (ValueError, AttributeError, KeyError, TypeError) as exc:
            raise DataError('代码目录异常，未清理导入暂存。') from exc
    return protected


def _scan(store, cid, *, remove=False):
    root = _root(store, cid)
    total = reclaimable = 0
    index = None
    for path, info in _uploads(root):
        total += info.st_size
        if index is None:
            index = _archives(store, cid)
            protected = _catalogue_paths(store)
        if path in protected:
            continue
        matches = index.get((path.name, info.st_size))
        if info.st_nlink != 1 or not matches or not _verified(path, info, matches, remove=remove):
            continue
        if remove:
            if resolved_path(path) != path or not path.is_relative_to(root):
                continue
            path.unlink()
            for parent in path.parents:
                if parent == root:
                    break
                try:
                    parent.rmdir()
                except OSError:
                    break  # Upload directory still contains other files.
        reclaimable += info.st_size
    return {'staging': reclaimable, 'staging_total': total}


def measure(store, cid):
    store.course_header(cid)
    return _scan(store, cid)


def measure_deleted(store, cid):
    store.deletion_record(cid)
    size = sum(info.st_size for _, info in _uploads(_root(store, cid)))
    return {'staging': 0, 'staging_total': size}


def clean(store, cid):
    store.course_header(cid)
    return _scan(store, cid, remove=True)['staging']


def measure_legacy(store):
    return _scan(store, None)


def clean_legacy(store):
    return _scan(store, None, remove=True)['staging']


def purge(store, cid):
    """Called only after the separate irreversible course deletion confirmation."""
    if store._course_path(cid).exists() or not store.deletion_record(cid).get('purging'):
        raise DataError('请先确认彻底删除课程。')
    folder = _root(store, cid)
    if not folder.exists():
        return
    if not folder.is_dir() or folder.parent != store.root / '.workbench' / 'imports':
        raise DataError('导入暂存目录异常，未进行清理。')
    # Do not visit mounted paths or Windows junctions during recursive removal.
    device = folder.stat().st_dev
    for current, dirs, names in os.walk(folder, followlinks=False):
        for name in dirs + names:
            info = _plain_stat(Path(current) / name)
            if not info or info.st_dev != device:
                raise DataError('导入暂存目录异常，未进行清理。')
    if resolved_path(folder) != folder:
        raise DataError('导入暂存目录异常，未进行清理。')
    shutil.rmtree(folder)
