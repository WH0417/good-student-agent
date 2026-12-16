"""Share immutable course-local archives, never the files picked by the user."""
import hashlib
import os
from pathlib import Path
import re
import uuid

from .storage import resolved_path


def _archive(folder, record):
    # Metadata is not an authority to link arbitrary files, even within the course.
    if not isinstance(record.get('stored_path'), str):
        return None
    relative = Path(record['stored_path'])
    if relative.parent != Path('sources') or not re.fullmatch(r'src_[0-9a-f]{20}\.[a-z0-9]+', relative.name):
        return None
    path = folder / relative
    if not path.is_file() or path.is_symlink() or resolved_path(path) != path:
        return None
    return path


def _matches(path, digest):
    h = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest() == digest


def link_existing(folder, source, previous, destination):
    """Fall back to an independent archive if the filesystem has no hard links."""
    if destination.parent != folder / 'sources':
        return False
    def candidates():
        for record in previous:
            if record.get('sha256') == source['sha256']:
                yield folder, record
        # Stable source IDs give a direct lookup without reading another course's notes.
        for other in folder.parent.glob('course_*'):
            if (other != folder and re.fullmatch(r'course_[0-9a-f]{12}', other.name)
                    and (other / 'state.json').is_file() and not (other / '.deleted.json').exists()):
                yield other, source

    for owner, record in candidates():
        try:
            existing = _archive(owner, record)
            if existing and _matches(existing, source['sha256']):
                os.link(existing, destination)
                return True
        except OSError:
            return False
    return False


def duplicate_sizes(store, *, merge_course=None):
    """One canonical allocation per digest. Replace names in the selected course only."""
    groups = {}
    for course in store.list_courses():
        cid = course['id']
        if course.get('error'):
            continue
        try:
            folder = store.course_dir(cid)
            records = store.read(cid)['sources'].values()
        except (ValueError, OSError):
            continue
        for record in records:
            if not isinstance(record, dict) or not isinstance(record.get('sha256'), str):
                continue
            path = _archive(folder, record)
            if path:
                groups.setdefault(record['sha256'], {})[path] = cid
    saved = {}
    for digest, candidates in groups.items():
        if len(candidates) < 2 or (merge_course and merge_course not in candidates.values()):
            continue
        first = None
        # Prefer an allocation already shared with another archive or backup.
        for path in sorted(candidates, key=lambda p: (p.stat().st_nlink == 1, candidates[p])):
            cid = candidates[path]
            if first and (first.samefile(path) or (merge_course and cid != merge_course)):
                continue
            if not _matches(path, digest):
                continue
            if first is None:
                first = path
                continue
            info = path.stat()
            if info.st_nlink != 1:
                continue  # Another name (e.g. a preserved backup) still needs this allocation.
            if merge_course:
                temp = path.with_name('.link-' + uuid.uuid4().hex)
                try:
                    os.link(first, temp)
                    try:
                        os.replace(temp, path)
                    finally:
                        temp.unlink(missing_ok=True)
                except OSError:
                    continue
            saved[cid] = saved.get(cid, 0) + info.st_size
    return saved
