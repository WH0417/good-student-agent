"""Bounded evidence for an Agent reading a frozen workbench task."""

from hashlib import sha256
import json

from .storage import DataError, atomic_json
from .vendor.coach.index import BM25
from .vendor.coach.text import pack, tokenize


def _blocks(source):
    location = source.get('location_type', 'page')
    pages = source.get('pages', [])
    segments = source.get('segments', [])
    if pages and location in ('page', 'slide'):
        return [(p['text'], {location: p['number']}) for p in pages if p.get('text', '').strip()]
    if segments:
        return [(s['text'], {k: v for k, v in s.get('locator', {}).items()
                            if k in ('page', 'slide', 'text_block', 'paragraph', 'timestamp', 'start',
                                     'end', 'line', 'line_end', 'cell')})
                for s in segments if s.get('text', '').strip()]
    return [(p['text'], {'page': p['number']}) for p in pages if p.get('text', '').strip()]


def _chunks(store, cid, source):
    blocks = _blocks(source)
    version = sha256(json.dumps(blocks, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    path = store.contained(cid, f"processing/{source['id']}/context-v1.json")
    try:
        cache = json.loads(path.read_text(encoding='utf-8'))
        if cache['version'] == version and isinstance(cache['chunks'], list):
            return cache['chunks'], True
    except (OSError, ValueError, KeyError, TypeError):
        pass
    chunks = []
    for original, locator in blocks:
        if source.get('kind') == 'code':
            # Preserve indentation, line boundaries and the exact cell. A line is
            # indivisible, even if it must be inspected through the source viewer.
            line = locator['line']
            group = ''
            for part in original.splitlines(keepends=True):
                if group and len(group) + len(part) > 650:
                    end = line + len(group.splitlines()) - 1
                    chunks.append({'text': group, 'locator': {**locator, 'line': line, 'line_end': end},
                                   'tokens': tokenize(group)})
                    line, group = end + 1, ''
                group += part
            if group.strip():
                chunks.append({'text': group, 'locator': {**locator, 'line': line}, 'tokens': tokenize(group)})
            continue
        for piece in pack(original, 650):
            for start in range(0, len(piece), 950):
                text = piece[start:start + 950]
                if locator and text.strip():
                    chunks.append({'text': text, 'locator': locator, 'tokens': tokenize(text)})
    try:
        atomic_json(path, {'version': version, 'chunks': chunks})
    except OSError:
        pass  # Evidence remains usable if another local reader has the cache open.
    return chunks, False


def retrieve_context(store, cid, state, source_ids, query, budget):
    """Return bounded original excerpts plus a coverage signal, never a summary."""
    if not isinstance(query, str) or not query.strip() or len(query) > 300:
        raise DataError('检索词需为1到300字')
    if not 1000 <= budget <= 30_000:
        raise DataError('证据字符上限应在1000到30000之间')
    indexed = []
    hits = 0
    for sid in source_ids:
        source = state['sources'][sid]
        chunks, cached = _chunks(store, cid, source)
        hits += cached
        indexed.extend((source, chunk) for chunk in chunks)
    scores = BM25([chunk['tokens'] for _, chunk in indexed]).scores(tokenize(query))
    # Small precedence for study notes and exam material without hiding stronger matches.
    for i, (source, _) in enumerate(indexed):
        if source.get('kind') in ('course_focus', 'exam', 'exercise'):
            scores[i] *= 1.1
    ranked = [i for i in sorted(range(len(scores)), key=scores.__getitem__, reverse=True) if scores[i] > 0]
    result = []
    seen = set()
    used = 2  # JSON list brackets
    for i in ranked:
        source, chunk = indexed[i]
        signature = (source['id'], chunk['text'])
        if signature in seen:
            continue
        seen.add(signature)
        row = {'source_id': source['id'], 'filename': source['filename'],
               'locator': chunk['locator'], 'text': chunk['text']}
        size = len(json.dumps(row, ensure_ascii=False, separators=(',', ':'))) + 1
        if used + size > budget:
            continue
        result.append(row)
        used += size
    return {'evidence': result, 'matched_blocks': len(ranked), 'used_chars': used, 'budget_chars': budget,
            'cached_sources': hits, 'scope_count': len(source_ids),
            'coverage': '检索片段，未覆盖全文' if result else '未匹配，请缩小查询或查看原文'}


def source_summary(source):
    return {'id': source['id'], 'filename': source['filename'], 'kind': source['kind'],
            'status': source['status'], 'page_count': len(source.get('pages', [])),
            'segment_count': len(source.get('segments', [])), 'media_task': source.get('media_task'),
            'warnings': [str(warning)[:180] for warning in source.get('warnings', [])[:3]]}
