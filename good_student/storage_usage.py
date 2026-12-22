"""Measure course files and prune only regenerable or proven redundant data.

The caller holds the lifecycle and write locks for clean/purge. Never follow a
path supplied by a client, an extracted document, or a backup manifest.
"""
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import uuid

from .slide_preview import PPTX_PREVIEW_VERSION
from .storage import DataError, resolved_path


def _linked(info):
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _identity(info, path):
    return (info.st_dev, info.st_ino) if info.st_ino else path


def _checked(path, original):
    info = path.lstat()
    if (_linked(info) or resolved_path(path) != path or not os.path.samestat(info, original)
            or info.st_size != original.st_size or info.st_mtime_ns != original.st_mtime_ns):
        raise DataError('文件已变更，请刷新存储管理后重试。')
    return info


class _Tree:
    """A read-only inventory. Links and mounts are never followed or removed."""
    def __init__(self, root, cid):
        self.root = root
        self.files = {}
        self.directories = []
        self.skipped = False
        if _linked(root.lstat()) or resolved_path(root) != root:
            raise DataError('课程存储路径异常。')
        device = root.stat().st_dev
        queue = [root]
        while queue:
            folder = queue.pop()
            self.directories.append(folder)
            for path in folder.iterdir():
                try:
                    info = path.lstat()
                except FileNotFoundError:
                    self.skipped = True
                    continue
                if _linked(info) or info.st_dev != device:
                    self.skipped = True
                elif stat.S_ISDIR(info.st_mode):
                    queue.append(path)
                elif stat.S_ISREG(info.st_mode):
                    self.files[path.relative_to(root)] = info
                else:
                    self.skipped = True
        state = Path('state.json')
        if state not in self.files:
            raise DataError('未找到课程记录。')
        _checked(root / state, self.files[state])
        data = json.loads((root / state).read_text(encoding='utf-8'))
        if (not isinstance(data, dict) or not isinstance(data.get('course'), dict)
                or data['course'].get('id') != cid or not isinstance(data.get('sources'), dict)):
            raise DataError('课程存储记录不匹配。')
        self.archives = {}
        self.indexes = set()
        for sid, source in data['sources'].items():
            if not isinstance(source, dict) or not re.fullmatch(r'src_[0-9a-f]{20}', sid):
                continue
            self.indexes.add(Path('processing', sid, 'context-v1.json'))
            stored = source.get('stored_path')
            digest = source.get('sha256')
            if (isinstance(stored, str) and re.fullmatch(r'sources/src_[0-9a-f]{20}\.[a-z0-9]+', stored)
                    and Path(stored) in self.files and isinstance(digest, str)
                    and re.fullmatch(r'[a-f0-9]{64}', digest)):
                self.archives[Path(stored)] = digest

    def caches(self):
        # OCR, ASR, slide explanations and reviewed SQLite translations are
        # durable user content even though they also live under processing/.
        previews = {digest: name for name, digest in self.archives.items()
                    if name.suffix in {'.ppt', '.pptx'} and self.files[name].st_size}
        verified = {}
        for name, info in self.files.items():
            parts = name.parts
            if name in self.indexes:
                yield self.root / name, info
            elif (parts[:2] == ('processing', 'slide-previews') and len(parts) in (4, 5)
                  and parts[2] in previews and re.fullmatch(r'slides\.pdf|p[0-9]{4,10}\.jpg', parts[-1])
                  and (len(parts) == 4 or (parts[3] == PPTX_PREVIEW_VERSION and previews[parts[2]].suffix == '.pptx'))):
                # A missing or damaged original can leave the preview as the
                # only readable copy. Verify each deck at most once per scan.
                digest = parts[2]
                if digest not in verified:
                    source = previews[digest]
                    verified[digest] = _hash(self.root / source, self.files[source]) == digest
                if verified[digest]:
                    yield self.root / name, info

    def remove(self):
        # Leave the authoritative identity until last so a sharing violation or
        # interruption leaves a recognizable, retryable backup.
        for name, info in self.files.items():
            if name != Path('state.json'):
                _checked(self.root / name, info)
                (self.root / name).unlink()
        for folder in reversed(self.directories[1:]):
            if resolved_path(folder) != folder:
                raise DataError('备份目录已变更，请刷新后重试。')
            folder.rmdir()
        _checked(self.root / 'state.json', self.files[Path('state.json')])
        (self.root / 'state.json').unlink()
        self.root.rmdir()


def _backups(store, cid):
    base = store.root / 'reset-backups'
    if not base.is_dir() or _linked(base.lstat()) or resolved_path(base) != base:
        return
    pattern = re.compile(r'[0-9]{8}-[0-9]{6}-' + re.escape(cid))
    for path in sorted(base.iterdir(), reverse=True):
        if pattern.fullmatch(path.name) and not _linked(path.lstat()) and path.is_dir():
            try:
                tree = _Tree(path, cid)
            except (ValueError, FileNotFoundError):
                # An ambiguous backup is never assigned just by its directory name.
                continue
            yield tree


def _hash(path, info):
    _checked(path, info)
    digest = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    _checked(path, info)
    return digest.hexdigest()


def _fully_repeated(old, active):
    if old.skipped or not old.files.keys() <= active.files.keys():
        return False
    for name in sorted(old.files, key=lambda p: p != Path('state.json')):
        a, b = old.files[name], active.files[name]
        # Windows locks make the sentinel unreadable while this very cleanup
        # owns it. This single byte is coordination, not a course record.
        if (name.name in {'.write.lock', '.intake.lock', '.packages.lock', '.processing.lock'}
                and a.st_size == b.st_size == 1 and (old.root / name).read_bytes() == b'0'):
            continue
        if (a.st_size != b.st_size or (not os.path.samestat(a, b)
                and _hash(old.root / name, a) != _hash(active.root / name, b))):
            return False
    return True


def _replace_with_link(path, info, original, other):
    # Only the immutable archived bytes are shared. No state or study files.
    temporary = path.with_name('.shared-' + uuid.uuid4().hex)
    _checked(original, other)
    _checked(path, info)
    os.link(original, temporary)
    try:
        _checked(path, info)
        _checked(temporary, other)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _reclaimable(entries):
    """Only the last link to an inode releases its bytes."""
    counts = Counter(_identity(info, path) for path, info in entries)
    return sum(size for key, (size, links) in {
        _identity(info, path): (info.st_size, info.st_nlink) for path, info in entries
    }.items() if counts[key] == links)


def _inventory(store, cid, clean_kinds=(), shared_files=None):
    root = store._course_path(cid)
    active = _Tree(root, cid)
    counts = dict(total=0, backups_total=0, sources=0, packages=0, backups=0, cache=0)
    seen = set()

    def count(tree, backup=False):
        for name, info in tree.files.items():
            identity = _identity(info, tree.root / name)
            if identity in seen:
                continue
            seen.add(identity)
            counts['total'] += info.st_size
            if shared_files is not None and info.st_nlink > 1:
                if identity in shared_files:
                    counts['shared'] = counts.get('shared', 0) + info.st_size
                shared_files.add(identity)
            if backup:
                counts['backups_total'] += info.st_size
            elif name.parts[0] in ('sources', 'packages'):
                counts[name.parts[0]] += info.st_size

    count(active)
    caches = list(active.caches())
    counts['cache'] = _reclaimable(caches)
    backup_entries = []
    originals = {digest: name for name, digest in active.archives.items()}
    verified = {}
    if not clean_kinds or 'backups' in clean_kinds:
        for old in _backups(store, cid):
            count(old, backup=True)
            if _fully_repeated(old, active):
                backup_entries.extend((old.root / name, info) for name, info in old.files.items())
                if 'backups' in clean_kinds:
                    old.remove()
                continue
            # A single answer, note or unknown file makes this a distinct
            # snapshot. Keep its full structure, sharing only verified sources.
            for name, digest in old.archives.items():
                other = originals.get(digest)
                if other is None:
                    continue
                path, original = old.root / name, root / other
                info, live = old.files[name], active.files[other]
                if info.st_size != live.st_size or os.path.samestat(info, live) or info.st_dev != live.st_dev:
                    continue
                if digest not in verified:
                    verified[digest] = _hash(original, live) == digest
                if verified[digest] and _hash(path, info) == digest:
                    backup_entries.append((path, info))
                    if 'backups' in clean_kinds:
                        _replace_with_link(path, info, original, live)
            for path, info in old.caches():
                backup_entries.append((path, info))
                if 'backups' in clean_kinds:
                    _checked(path, info)
                    path.unlink()
    counts['backups'] = _reclaimable(backup_entries)
    if 'cache' in clean_kinds:
        for path, info in caches:
            _checked(path, info)
            path.unlink()
    return counts


def measure(store, cid, *, shared_files=None):
    """Total includes historical backups, counted once per physical file."""
    return _inventory(store, cid, shared_files=shared_files)


def clean(store, cid, kinds):
    if not kinds or not set(kinds) <= {'cache', 'backups'}:
        raise DataError('清理类型无效。')
    store.course_dir(cid)  # Deleted courses must be restored before routine cleanup.
    counts = _inventory(store, cid, set(kinds))
    return sum(counts[kind] for kind in set(kinds))


def purge_backups(store, cid):
    """Only called while purging an already detached, confirmed course."""
    if store._course_path(cid).exists():
        raise DataError('请先确认彻底删除课程。')
    for old in _backups(store, cid):
        if old.skipped:
            raise DataError('历史备份含有链接或特殊文件，请检查后重试。')
        old.remove()
