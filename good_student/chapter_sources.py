"""Build the chapter directory from the course's frozen teaching materials."""
from functools import lru_cache
from pathlib import Path
import re

from .storage import DataError
from .vendor.coach.chapters import _heading_in_line, number_from_name
from .vendor.coach.text import tokenize


_PRESENTATION = re.compile(r'powerpoint|wps\s*(?:演示|presentation)|keynote|libreoffice\s+impress|google\s+slides|beamer', re.I)
_ANCILLARY = re.compile(r'试卷|试题|真题|习题|自测|参考答案|考试说明|复习资料[-_ ]*(?:题目|答案)|\b(?:exam|quiz|solutions?)\b', re.I)
_TITLE_MARK = re.compile(r'\bchapter\s*\d+\b|第\s*[\d一二三四五六七八九十百]+\s*章', re.I)


@lru_cache(maxsize=256)
def _pdf_presentation(path, size, modified):
    # Cache only a boolean; no open document or course text survives this read.
    try:
        from pypdf import PdfReader
        with path.open('rb') as stream:
            metadata = PdfReader(stream, strict=False).metadata or {}
            return any(_PRESENTATION.search(str(metadata.get(k, ''))) for k in ('/Creator', '/Producer'))
    except Exception:
        # The media-only installation may use PDFium instead of pypdf.
        try:
            import pypdfium2
            from contextlib import closing
            with closing(pypdfium2.PdfDocument(str(path))) as doc:
                metadata = doc.get_metadata_dict()
                return any(_PRESENTATION.search(metadata.get(k, '') or '') for k in ('Creator', 'Producer'))
        except Exception:
            return False


def presentation_format(source, store=None, cid=None):
    name = source.get('filename') or source.get('stored_path') or ''
    suffix = Path(name).suffix.lower()
    if suffix in ('.ppt', '.pptx'):
        return suffix[1:]
    if suffix != '.pdf' or source.get('kind') != 'material' or _ANCILLARY.search(name):
        return None
    if re.search(r'课件|幻灯片|\bslides?\b', Path(name).stem, re.I):
        return 'pdf'
    if store and cid and source.get('stored_path'):
        path = store.contained(cid, source['stored_path'])
        if path.parent == store.contained(cid, 'sources') and path.is_file():
            stat = path.stat()
            if _pdf_presentation(path, stat.st_size, stat.st_mtime_ns):
                return 'pdf'
    return None


def _book_sections(source):
    """Require headings on separate real pages; never split a table of contents."""
    headings = []
    pages = source.get('pages') or []
    for page in pages:
        lines = [line.strip() for line in (page.get('text') or '').splitlines() if line.strip()]
        if not lines or re.search(r'目\s*录|table of contents', ' '.join(lines[:2]), re.I):
            continue
        hits = [(line, _heading_in_line(line)) for line in lines[:12]
                if _TITLE_MARK.match(line.lstrip('# ')) and not re.search(r'章(?:中|已经|介绍了|提到|所述)', line)]
        if len(hits) != 1 or hits[0][0] not in lines[:3] or not hits[0][1]:
            continue
        line, (number, _) = hits[0]
        if re.search(r'(?:\.{2,}|…|·{2,})\s*\d+\s*$', line):
            continue
        if headings and number <= headings[-1][0]:
            continue
        if _TITLE_MARK.fullmatch(line) and lines.index(line) + 1 < len(lines):
            title = lines[lines.index(line) + 1]
            if len(title) <= 60:
                line += ' ' + title
        headings.append((number, page['number'], line))
    if len(headings) < 2:
        return []
    last = max(p['number'] for p in pages)
    return [(name, first, headings[i+1][1]-1 if i+1 < len(headings) else last)
            for i, (_, first, name) in enumerate(headings)]


def _key(title):
    return ''.join(c for c in title.casefold() if c.isalnum())


def deck_sections(source):
    """Return (title, first page, last page) for an identified multi-chapter deck."""
    if number_from_name(source.get('filename') or '') is not None:
        return []
    sections = _book_sections(source)
    if sections:
        # Keep the cover and introductory slides accessible in the first chapter.
        title, _, end = sections[0]
        sections[0] = (title, min(p['number'] for p in source['pages']), end)
    return sections


def _deck_title(source, stem):
    # A numbered cover is evidence even when the file was renamed with an
    # incorrect chapter number. Keep the filename separately for citations.
    stem = re.sub(r'^\d+\s*(?=第\s*[\d一二三四五六七八九十百]+\s*章)', '', stem)
    filename_number = number_from_name(stem + '.ppt')
    for page in (source.get('pages') or [])[:1]:
        lines = [line.strip() for line in (page.get('text') or '').splitlines() if line.strip()]
        candidates = [line for line in lines[:4] if _TITLE_MARK.match(line) and _heading_in_line(line)]
        if len(candidates) == 1:
            number, topic = _heading_in_line(candidates[0])
            if topic and number != filename_number:
                return candidates[0]
    return stem


def material_chapters(store, cid, state, ids):
    chapters = []
    by_title = {}
    for sid in ids:
        source = state['sources'].get(sid, {})
        filename = source.get('filename') or ''
        if source.get('kind') != 'material' or not filename or _ANCILLARY.search(filename):
            continue
        fmt = presentation_format(source, store, cid)
        stem = _deck_title(source, Path(filename).stem) if fmt else Path(filename).stem
        sections = []
        if fmt:
            sections = deck_sections(source)
        elif not fmt and Path(filename).suffix.lower() in ('.pdf', '.docx'):
            sections = _book_sections(source)
            if not sections and not (number_from_name(filename) or re.search(r'教材|课本|教科书|textbook', stem, re.I)):
                continue
        elif not fmt:
            continue
        for title, start, end in sections or [(stem, None, None)]:
            binding = {'source_id': sid, 'format': fmt or 'book'}
            if start is not None:
                binding.update(start_page=start, end_page=end)
            key = _key(title)
            existing = by_title.get(key)
            # A numbered chapter may have multiple versions. An unnumbered title
            # needs distinct formats to identify a companion source.
            if existing and (number_from_name(title + '.txt') is not None or
                             all(b['format'] != binding['format'] for b in existing['material_bindings'])):
                if sid not in existing['source_ids']:
                    existing['source_ids'].append(sid)
                existing['material_bindings'].append(binding)
                if fmt and not any(b['format'] != 'book' for b in existing['material_bindings'][:-1]):
                    existing['primary_source_id'] = sid
                continue
            identifier = 'material_' + sid + (f'_p{start}' if start is not None else '')
            chapter = {'id': identifier, 'title': title, 'primary_source_id': sid,
                       'source_ids': [sid], 'material_bindings': [binding]}
            by_title[key] = chapter
            chapters.append(chapter)
    # Respect chapter numbers when all sources supply them. Mixed, unnumbered sets
    # keep the user's import order rather than fabricating a sequence.
    numbers = [number_from_name(ch['title'] + '.txt') for ch in chapters]
    if chapters and all(n is not None for n in numbers):
        chapters = [ch for _, ch in sorted(zip(numbers, chapters), key=lambda pair: pair[0])]
    return chapters


def _matches(material, plan):
    return set(material['source_ids']).issubset(plan['source_ids']) and (
        material['id'] == plan['id'] or _key(material['title']) == _key(plan['title']))


def bind_plan(plans, materials):
    """Validate new plans before publishing any files or setting a job pointer."""
    if not materials:
        return
    order = {}
    for index, material in enumerate(materials):
        matches = [p for p in plans if p['id'] not in order and _matches(material, p)]
        if not matches and len(plans) == len(materials) == 1 and set(material['source_ids']).issubset(plans[0]['source_ids']):
            matches = plans
        if len(matches) != 1:
            raise DataError(f"章节计划必须按 material_chapters 收录原资料章节：{material['title']}（{material['id']}）")
        plan = matches[0]
        order[plan['id']] = index
        plan.update(chapter_kind='material', material_bindings=material['material_bindings'],
                    primary_source_id=material['primary_source_id'], title=material['title'])
    if len(order) != len(plans):
        raise DataError('章节计划包含与课件或教材目录无关的章节；请将补充资料作为章节来源')
    plans.sort(key=lambda p: order[p['id']])


def _title_terms(title):
    title = _TITLE_MARK.sub(' ', title.casefold())
    # Common headings such as “第1章 大数据简介” cannot identify a topic.
    title = re.sub(r'大数据|复习|概论|概述|课程|简介|基础|入门', ' ', title)
    english = ' '.join(re.findall(r'[a-z][a-z0-9+#]*', title))
    terms = set(tokenize(english)) - {'chapter', 'introduction', 'overview', 'basics', 'course', 'review'}
    for part in re.findall(r'[\u3400-\u9fff]{2,}', title):
        if len(part) == 2:
            terms.add(part)
        else:
            terms.update(part[i:i+3] for i in range(len(part)-2))
    return terms


def _link_saved_topics(directory, topics, saved_chapters, sources):
    """Link teaching notes to a material only with in-range, verifiable citations."""
    pending = {row['id']: row for row in directory if row.get('status') == 'source'}
    if not pending or not topics:
        return
    by_page = {}
    for row in directory:
        for binding in row.get('material_bindings', []):
            sid = binding['source_id']
            for page in sources[sid].get('pages', []):
                number = page['number']
                if 'start_page' not in binding or binding['start_page'] <= number <= binding['end_page']:
                    by_page[(sid, number)] = row['id']
    ranked = {key: [] for key in pending}
    titles = {key: _title_terms(row['title']) for key, row in pending.items()}
    plans = {plan['id']: plan for plan in topics if plan['status'] == 'complete'}
    for chapter in saved_chapters:
        plan = plans.get(chapter.get('id'))
        if not plan or not chapter.get('explanation'):
            continue
        cited = {}
        for ref in chapter.get('source_refs', []):
            sid = ref.get('source_id')
            if sid not in plan['source_ids'] or sid not in sources:
                continue
            locator = ref.get('locator') or {}
            number = locator.get(sources[sid].get('location_type') or 'page')
            if type(number) is not int:
                continue
            mid = by_page.get((sid, number))
            if mid is not None:
                cited.setdefault(mid, set()).add((sid, number))
        total = sum(map(len, cited.values()))
        terms = _title_terms(plan['title'])
        for mid, evidence in cited.items():
            if mid not in pending:
                continue
            count = len(evidence)
            named = bool(terms & titles[mid])
            # A clearly shared topic name plus an actual page, or multiple
            # distinct pages making up the majority of its teaching citations.
            if named or (count >= 2 and count * 2 > total):
                ranked[mid].append((named, count, count / total, plan['id']))
    for mid, matches in ranked.items():
        matches.sort(key=lambda m: (-int(m[0]), -m[1], -m[2], m[3]))
        pending[mid]['related_chapter_ids'] = [m[3] for m in matches]


def chapter_directory(store, cid, state, manifest, saved_chapters=()):
    plans = manifest['chapters']
    if all(p.get('material_bindings') for p in plans):
        return plans
    materials = material_chapters(store, cid, state, manifest['source_ids'])
    if not materials:
        return plans
    result = []
    used = set()
    for material in materials:
        matches = [p for p in plans if p['id'] not in used and _matches(material, p)]
        if len(matches) == 1:
            plan = matches[0]
            result.append({**material, **plan, 'chapter_kind': 'material',
                           'material_bindings': material['material_bindings']})
            used.add(plan['id'])
        else:
            result.append({**material, 'chapter_kind': 'material', 'status': 'source', 'question_count': 0,
                           'related_chapter_ids': []})
    topics = [{**p, 'chapter_kind': 'topic', 'material_bindings': []} for p in plans if p['id'] not in used]
    _link_saved_topics(result, topics, saved_chapters, state['sources'])
    return result + topics


def verify_chapter_refs(plan, sources, refs):
    """A source-based explanation needs evidence in its own readable chapter."""
    readable = {}
    for binding in plan.get('material_bindings', []):
        sid = binding['source_id']
        if sources[sid].get('status') not in ('complete', 'partial'):
            continue
        pages = {p['number'] for p in sources[sid].get('pages', []) if (p.get('text') or '').strip()}
        if 'start_page' in binding:
            pages = {p for p in pages if binding['start_page'] <= p <= binding['end_page']}
        if pages:
            readable.setdefault(sid, set()).update(pages)
    if readable and not any(ref['locator'].get(key) in readable.get(ref['source_id'], ())
                            for ref in refs for key in ('slide', 'page', 'text_block')):
        raise DataError('章节讲解须引用本章主讲课件或教材范围内至少一处实际可读页码')
