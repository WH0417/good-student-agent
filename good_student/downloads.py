"""One local destination per workbench, shared by both ZIP exports."""
from __future__ import annotations

import errno
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from zipfile import is_zipfile

from .storage import DataError, atomic_json, resolved_path


def _settings_path(store):
    return store.root / '.workbench' / 'download-directory.json'


def settings(store):
    default = str(store.root.parent)
    path = _settings_path(store)
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))['directory'] if path.is_file() else ''
        if not isinstance(saved, str):
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise DataError('下载目录设置无法读取，请重新选择目录或恢复默认。') from exc
    return {'directory': saved or default, 'default_directory': default}


def _directory(store, value):
    # Avoid UNC shares, device namespaces and Windows alternate data streams.
    if not isinstance(value, str) or value.startswith(('//', '\\\\')) or re.search(r'[\x00-\x1f]', value):
        raise DataError('请选择本机下载文件夹。')
    path = Path(value)
    if not path.is_absolute() or '..' in path.parts:
        raise DataError('请填写下载文件夹的完整绝对路径。')
    if os.name == 'nt' and (not re.fullmatch(r'[A-Za-z]:', path.drive) or any(
            re.search(r'[<>:"|?*]|[. ]$', p) or Path(p).is_reserved() for p in path.parts[1:])):
        raise DataError('下载目录包含无效的文件夹名称。')
    folder = resolved_path(path)
    if (folder.is_relative_to(store.root) or folder.is_relative_to(store.root.parent / 'web')
            or os.name == 'nt' and not re.fullmatch(r'[A-Za-z]:', folder.drive)):
        raise DataError('请在工作台数据和网页目录之外选择本机文件夹。')
    return folder


def configure(store, value):
    if not isinstance(value, str):
        raise DataError('请填写下载文件夹路径。')
    raw = value.strip()
    if raw and raw.startswith('"') and raw.endswith('"'):
        raw = raw[1:-1]
    try:
        directory = _directory(store, raw or str(store.root.parent))
        directory.mkdir(parents=True, exist_ok=True)
        # Check actual write access before committing the preference, including on Windows.
        with tempfile.NamedTemporaryFile(dir=directory, prefix='.gs-write-', suffix='.tmp'):
            pass
    except (FileExistsError, NotADirectoryError) as exc:
        raise DataError('下载路径指向文件，请选择文件夹。') from exc
    except (OSError, RuntimeError) as exc:
        raise DataError('无法创建或写入下载目录，请检查路径和写入权限。') from exc
    atomic_json(_settings_path(store), {'directory': str(directory) if raw else ''})
    return settings(store)


def picker_start(store):
    try:
        current = _directory(store, settings(store)['directory'])
        if current.is_dir():
            return str(current)
    except (DataError, OSError, RuntimeError):
        pass  # The chooser must remain available if the old directory disappeared.
    return str(store.root.parent)


def destination(store, payload):
    """Capture the preference at the start, even if conversion takes several minutes."""
    if type(payload.get('save_local', False)) is not bool:
        raise DataError('下载选项无效。')
    return settings(store)['directory'] if payload.get('save_local') else None


def _archive(store, cid, archive_id):
    # No caller-provided source paths. Only complete workbench ZIPs for this course.
    if isinstance(archive_id, str) and re.fullmatch(r'package_export_[0-9a-f]{12}', archive_id):
        filename, label = '复习资料.zip', '复习资料'
    elif isinstance(archive_id, str) and re.fullmatch(r'offline_[0-9a-f]{16}', archive_id):
        filename, label = 'offline.zip', '离线复习'
    else:
        raise DataError('无效的导出编号。')
    file = store.course_dir(cid) / 'exports' / archive_id / filename
    if (resolved_path(file) != file or not file.is_file() or file.stat().st_nlink != 1
            or not is_zipfile(file)):
        raise DataError('找不到有效的压缩包，请重新导出。')
    name = store.course_header(cid)['name']
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]', '_', name)
    name = name.encode('utf-8')[:180].decode('utf-8', errors='ignore').strip(' .') or '课程'
    if os.name == 'nt' and Path(name).is_reserved():
        name = '_' + name
    return file, f'{name}_{label}'


def _copy(source, folder, stem):
    # Stage inside the target filesystem. Publish atomically without replacing an
    # earlier download, even when two browser tabs save the same item at once.
    fd, temporary = tempfile.mkstemp(dir=folder, prefix='.gs-download-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as output, source.open('rb') as input_file:
            shutil.copyfileobj(input_file, output, length=1024 * 1024)
            output.flush()
            os.fsync(output.fileno())
        for number in range(1, 10001):
            suffix = '' if number == 1 else f' ({number})'
            target = folder / f'{stem}{suffix}.zip'
            try:
                if os.name == 'nt':
                    os.rename(temporary, target)  # Windows fails if the target exists.
                else:
                    os.link(temporary, target)
                return str(target)
            except FileExistsError:
                continue
        raise DataError('目录中同名压缩包过多，请更换下载目录。')
    finally:
        Path(temporary).unlink(missing_ok=True)


def save_archive(store, cid, archive_id, directory):
    source, stem = _archive(store, cid, archive_id)
    result = {'archive_id': archive_id, 'saved_path': '', 'save_error': ''}
    try:
        folder = _directory(store, directory)
        if folder != Path(directory) or not folder.is_dir():
            raise DataError('下载目录已移动或不可用，请重新选择文件夹。')
        result['saved_path'] = _copy(source, folder, stem)
    except DataError as exc:
        result['save_error'] = str(exc)
    except (OSError, RuntimeError) as exc:
        result['save_error'] = ('磁盘空间不足，请清理空间或更换下载目录。'
                                if getattr(exc, 'errno', None) == errno.ENOSPC else
                                '无法保存压缩包，请检查下载目录和写入权限。')
    return result
