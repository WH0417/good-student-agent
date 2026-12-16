"""Read-only source code ingestion. Never import, execute or compile submitted programs."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from .storage import DataError

LANGUAGES = {'.py': 'python', '.java': 'java', '.scala': 'scala', '.sql': 'sql', '.hql': 'hive',
             '.c': 'c', '.cc': 'cpp', '.cpp': 'cpp', '.h': 'c', '.hpp': 'cpp',
             '.bash': 'bash', '.sh': 'bash', '.js': 'javascript', '.ts': 'typescript', '.ipynb': 'notebook'}
CODE_EXTENSIONS = frozenset(LANGUAGES)
_DEPENDENCIES = frozenset(('node_modules', 'venv', 'env', 'vendor', 'site-packages', 'bower_components'))
_GENERATED = frozenset(('__pycache__', 'build', 'dist', 'target', 'out', 'bin', 'obj', 'coverage', 'cmakefiles'))
_SENSITIVE = re.compile(r'(^|[._-])(?:secrets?|credentials?|private[-_]?key|api[-_]?keys?|passwords?|'
                        r'tokens?|env|environment|settings|config(?:uration)?|id_rsa|id_ed25519)(?:[._-]|$)', re.I)


def skip_reason(name):
    """Use the same exclusion reasons at discovery, upload and registration."""
    name = name.casefold()
    if name in _DEPENDENCIES:
        return '依赖目录'
    if (name in _GENERATED or name.startswith('cmake-build-')
            or name.endswith(('.min.js', '.bundle.js', '.d.ts', '.class', '.pyc', '.o', '.obj'))):
        return '编译或构建产物'
    if name in ('configs', 'keys') or _SENSITIVE.search(name):
        return '敏感配置文件'
    if name.startswith('.'):
        return '隐藏目录或文件'
    return ''


def skip_entry(name):
    return bool(skip_reason(name))


def upload_name(path):
    for directory in Path(path).parents:
        # Current uploads include a course directory before the random upload ID.
        if (re.fullmatch(r'course_[0-9a-f]{12}', directory.parent.name)
                and directory.parent.parent.name == 'imports'
                and directory.parent.parent.parent.name == '.workbench'):
            return Path(path).relative_to(directory).as_posix()
        if directory.parent.name == 'imports' and directory.parent.parent.name == '.workbench':
            return Path(path).relative_to(directory).as_posix()
    return ''


def path_skip_reason(path):
    # Browser uploads live beneath .workbench. Only inspect the user's relative
    # path in that case, even when a batch mixes native paths and staged files.
    path = Path(upload_name(path) or path)
    return next((reason for part in path.parts if (reason := skip_reason(part))), '')


def file_key(path):
    # Every browser upload has a fresh staging path. Identify it by its display name.
    key = upload_name(path) or str(Path(path).resolve())
    return hashlib.sha256(key.encode('utf-8')).hexdigest()[:24]


def _notebook(text):
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        raise DataError('Notebook 不是有效的 JSON 文件') from None
    if not isinstance(doc, dict) or not isinstance(doc.get('cells'), list):
        raise DataError('Notebook 缺少单元格列表')
    metadata = doc.get('metadata')
    language = 'unknown'
    if isinstance(metadata, dict):
        for key, field in [('language_info', 'name'), ('kernelspec', 'language')]:
            value = metadata.get(key)
            if isinstance(value, dict) and isinstance(value.get(field), str):
                name = value[field].lower()
                if re.fullmatch(r'[a-z][a-z0-9_+#-]{0,30}', name):
                    language = name
                    break
    pages = []
    for cell, section in enumerate(doc['cells'], 1):
        if not isinstance(section, dict):
            raise DataError(f'Notebook 第 {cell} 个单元结构不完整')
        kind = section.get('cell_type')
        if kind not in ('code', 'markdown'):
            continue
        contents = section.get('source')
        if isinstance(contents, list) and all(isinstance(s, str) for s in contents):
            contents = ''.join(contents)
        if not isinstance(contents, str) or re.search(r'[\x00\ud800-\udfff]', contents):
            raise DataError(f'Notebook 第 {cell} 个单元缺少可读原文')
        # Do not retain execution_count, outputs, rich attachments or active display data.
        pages.append({'number': cell, 'text': contents, 'cell_type': kind,
                      'language': language if kind == 'code' else 'markdown'})
    return language, pages


def code_text(source, cell=None):
    if source.get('kind') != 'code':
        raise DataError('当前资料不是代码文件')
    if source.get('notebook'):
        if type(cell) is not int or cell < 1:
            raise DataError('请指定有效的 Notebook 单元格')
    elif cell is not None:
        raise DataError('此文件不是 Notebook')
    for page in source['pages']:
        if page['number'] == (cell or 1):
            return page['text']
    raise DataError('未找到指定代码原文')


def code_excerpt(source, locator):
    if not isinstance(locator, dict):
        raise DataError('请提供代码行号')
    start, end = locator.get('line'), locator.get('line_end')
    lines = code_text(source, locator.get('cell')).splitlines(keepends=True)
    if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
        raise DataError('代码行号超出原文件范围')
    return ''.join(lines[start - 1:end])


# These are navigation hints, not an interpreter. Unrecognized dialects, incomplete
# programs and Notebook magics are still readable and retain every source line.
_CLASS = re.compile(r'^\s*(?:(?:public|private|abstract|final|static|export|sealed|case)\s+)*'
                    r'(?:class|interface|enum|object|trait|struct)\s+(\w+)')
_DEF = re.compile(r'^\s*(?:(?:private|public|async|override|export|final|protected|static)\s+)*'
                  r'(?:def|function)\s+([\w$]+)')
_METHOD = re.compile(r'^\s*(?:[\w<>:?*&,.$\[\]]+\s+){1,14}([A-Za-z_$][\w$]*)\s*\(')
_ARROW = re.compile(r'^\s*(?:export\s+)?(?:const|let|var)\s+([\w$]+)\s*=\s*(?:async\s*)?(?:\(|\w+\s*=>)')
_SHELL = re.compile(r'^\s*(?:function\s+)?([\w-]+)\s*\(\s*\)\s*\{')
_SQL = re.compile(r'^\s*(SELECT|WITH|CREATE|DROP|ALTER|INSERT|UPDATE|DELETE|MERGE|SET|USE|SHOW|LOAD)\b', re.I)
_SQL_MASK = re.compile(r"""--.*$|/\*[\s\S]*?\*/|'(?:''|[^'])*'|"(?:""|[^"])*"|\x60[^\x60]*\x60""", re.M)


def _starts(lines, language):
    """Return zero-based semantic boundaries; comments and blank lines stay intact."""
    if language in ('sql', 'hive', 'hql'):
        masked = _SQL_MASK.sub(lambda m: re.sub(r'[^\n\r]', ' ', m[0]), ''.join(lines))
        pending = True
        for index, line in enumerate(masked.splitlines()):
            if not line.strip():
                continue
            keyword = _SQL.match(line)
            if pending and keyword:
                yield index, keyword[1].upper()
            pending = line.rstrip().endswith(';')
        return
    for index, line in enumerate(lines):
        if language == 'markdown':
            if line.startswith('#'):
                yield index, line.lstrip('# ').strip()[:80]
            continue
        if line.lstrip().startswith(('#', '*', '/', '"', "'")):
            continue
        match = _CLASS.match(line) or _DEF.match(line)
        if not match and language in ('java', 'c', 'cpp', 'javascript', 'typescript'):
            if not re.match(r'^\s*(return|throw|new|if|while|else|for|switch|catch|case)\b', line):
                match = _METHOD.match(line) or _ARROW.match(line)
        if not match and language in ('bash', 'shell'):
            match = _SHELL.match(line)
        if match:
            yield index, match[1]


def _split_page(page, notebook, name):
    lines = page['text'].splitlines(keepends=True)
    language = page['language']
    starts = list(_starts(lines, language))
    if not starts or starts[0][0]:
        starts.insert(0, (0, ''))
    for i, (first, symbol) in enumerate(starts):
        stop = starts[i+1][0] if i+1 < len(starts) else len(lines)
        cursor = first
        while cursor < stop:
            end = cursor + 1
            length = len(lines[cursor])
            while end < stop and end - cursor < 120 and length + len(lines[end]) <= 6000:
                length += len(lines[end])
                end += 1
            text = ''.join(lines[cursor:end])
            locator = {'line': cursor + 1, 'line_end': end}
            if notebook:
                locator['cell'] = page['number']
            if text.strip():
                yield {'text': text, 'locator': locator, 'symbol': symbol, 'language': language,
                       'topic_title': name + (' · ' + symbol if symbol else '')}
            cursor = end


def extract_code(source, text):
    """Build a stable, line-preserving index. Content IDs survive preceding edits."""
    if '\x00' in text:
        raise DataError('无法将二进制内容作为源代码读取')
    suffix = Path(source['filename']).suffix.lower()
    notebook = suffix == '.ipynb'
    language = LANGUAGES[suffix]
    if notebook:
        language, pages = _notebook(text)
    else:
        pages = [{'number': 1, 'text': text, 'language': language}]
    segments = []
    counts = Counter()
    for page in pages:
        for segment in _split_page(page, notebook, source['filename']):
            fragment = segment['language'] + '\0' + segment['text']
            digest = hashlib.sha256(fragment.encode('utf-8')).hexdigest()
            occurrence = counts[digest]
            counts[digest] += 1
            seed = f"{source['code_key']}:{digest}:{occurrence}"
            segment.update(content_hash=digest, block_id='code_' + hashlib.sha256(
                seed.encode('utf-8')).hexdigest()[:24])
            segments.append(segment)
    source.update(language=language, notebook=notebook, pages=pages, location_type='code',
                  segments=segments, parser_version=1)

