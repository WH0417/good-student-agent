"""Local links from course code folders to chapters and numbered slide exercises."""
from collections import defaultdict
from functools import lru_cache
from pathlib import PurePosixPath
import re
import unicodedata

from .code_sources import _notebook
from .ingest import decode_text
from .storage import DataError


_CHINESE = '零一二三四五六七八九'
_CHAPTER = re.compile(
    r'^(?:第\s*([零〇一二两三四五六七八九十百\d]+)\s*(?:章|部分|单元|讲|节|课)'
    r'|(?:ch(?:apter)?|unit|lesson|part|module)[\s._-]*(\d{1,3})(?!\d)'
    r'|(\d{1,3})(?=$|[-_、\s:]|\.(?!\d)))', re.I)
_LAB = re.compile(r'(?:实践练习|练习|实验|例题|案例|习题|实训|实战|程序|lab|exercise|example)\s*[:#-]?\s*', re.I)
_NUMBER = re.compile(r'(\d{1,3})\s*\.\s*(\d{1,3})(?!\d)(?:\s*-\s*(\d{1,3})(?!\d|\.\d))?')
_RANGE = re.compile(r'\s*(?:至|到|[-~–—])\s*(?:程序\s*)?')
_PLAIN = {'main', 'demo', 'src', 'test', 'tests', 'code', 'java', 'python', 'lab', 'index', 'app',
          'scala', 'data', 'example', 'examples', 'utils', 'class', 'sql', 'scripts', '实验', '代码', '程序'}
_TOKEN = re.compile(r'[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*', re.ASCII)
_SYNTAX = re.compile(r'\b(?:synchronized|instanceof|implements|extends|volatile|finally|'
                     r'group\s+by|order\s+by|left\s+join|partition\s+by|yield\s+from)\b', re.I | re.ASCII)


def _syntax(text):
    return {' '.join(m[0].casefold().split()) for m in _SYNTAX.finditer(text)}


def norm(text):
    return unicodedata.normalize('NFKC', text).strip()


def _words(text):
    return re.sub(r'[\W_]+', '', text).casefold()


def chapter_number(part):
    match = _CHAPTER.match(norm(part))
    if not match:
        return None
    digits = next(g for g in match.groups() if g).replace('两', '二').replace('〇', '零')
    if digits.isdecimal():
        return int(digits)
    value = digit = 0
    for char in digits:
        if char in '十百':
            value += (digit or 1) * (10 if char == '十' else 100)
            digit = 0
        elif char in _CHINESE:
            digit = digit * 10 + _CHINESE.index(char)
        else:
            return None
    return value + digit


def _numbers(text, start):
    """Keep 3.1, 3.10 and 3.11-1 distinct, including ranges like 5.5-2 至 5.5-6."""
    first = _NUMBER.match(text, start)
    if not first:
        return []
    a, b, c = (int(v or 0) for v in first.groups())
    sep = _RANGE.match(text, first.end())
    last = _NUMBER.match(text, sep.end()) if sep else None
    if last and int(last[1]) == a:
        end, variant = int(last[2]), int(last[3] or 0)
        if b == end and 0 < c <= variant <= c + 50:
            return [(a, b, i) for i in range(c, variant + 1)]
        if not c and not variant and b < end <= b + 50:
            return [(a, i, 0) for i in range(b, end + 1)]
    return [(a, b, c)]


def structured_path(name):
    path = PurePosixPath(name.replace('\\', '/'))
    parts = [norm(p) for p in path.parts[:-1]]
    number = None
    labs = []
    for idx, part in enumerate(parts):
        prefix = _LAB.match(part)
        labs = _numbers(part, prefix.end() if prefix else 0)
        if labs:
            if len(labs) == 1 and not labs[0][2] and idx + 1 < len(parts) and re.fullmatch(r'\d{1,2}', parts[idx+1]):
                labs = [(*labs[0][:2], int(parts[idx+1]))]
            break
        if not part.isdecimal() and chapter_number(part):
            number = chapter_number(part)
    if not number and not labs:
        number = next((int(p) for p in parts if re.fullmatch(r'\d{1,2}', p)), None)
    if not labs:
        prefix = _LAB.match(norm(path.stem))
        if prefix:
            labs = _numbers(norm(path.stem), prefix.end())
    return number, labs, parts, path


def _keywords(part):
    for token in [part, *re.split(r'[\W_]+', part)]:
        word = _words(token)
        if not word or word in _PLAIN or re.fullmatch(r'(?:lab|demo|test|实验|第)?\d+(?:章)?', word):
            continue
        if len(word) >= 4 or len(word) >= 2 and re.search(r'[\u4e00-\u9fff]', word):
            yield word


@lru_cache(maxsize=512)
def _read_symbols(path, size, modified):
    # Store identifiers only, bounded per local file version. Never run or import code.
    limit = 65536
    if path.suffix.lower() == '.ipynb' and size > limit:
        return frozenset()
    with path.open('rb') as stream:
        raw = stream.read(limit)
    text = decode_text(raw)
    if '\0' in text:
        return frozenset()
    if path.suffix.lower() == '.ipynb':
        _, pages = _notebook(text)
        text = '\n'.join(p['text'] for p in pages if p.get('cell_type') == 'code')
    text = re.sub(r'/\*.*?\*/|//[^\n]*|#[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', ' ', text, flags=re.S)
    # Import lists often occur in every lab. Score actual usage, not package names.
    text = re.sub(r'(?m)^[ \t]*(?:package|import|from)\s+[^;\n]*;?', ' ', text)
    names = _syntax(text)
    for match in _TOKEN.finditer(text):
        value = match.group()
        if len(value) > 100:
            continue
        # Class, method or qualified API, excluding boilerplate declarations.
        if '.' in value:
            parts = value.split('.')
            names.update('.'.join(parts[:n]).casefold() for n in range(2, min(4, len(parts)+1)))
            value = parts[-1]
        if (len(value) >= 5 and value.casefold() not in _PLAIN | {'string', 'system', 'object', 'print', 'println', 'input', 'output'}
                and (value[0].isupper() or text[match.end():match.end()+1] == '(')):
            names.add(value.casefold())
        if len(names) >= 96:
            break
    return frozenset(names)


def symbols(entry, check):
    try:
        path = check(entry)
        info = path.stat()
        return _read_symbols(path, info.st_size, info.st_mtime_ns)
    except (OSError, UnicodeError, DataError, ValueError, RecursionError):
        return frozenset()


def _best(scores):
    if not scores:
        return None
    peak = max(scores.values())
    if peak and sum(v == peak for v in scores.values()) == 1:
        return next(k for k, v in scores.items() if v == peak)
    return None


class Matcher:
    def __init__(self, bundle, sources, check):
        self.check = check
        self.titles, self.mentions, self.decks = {}, {}, {}
        self.numbered = defaultdict(list)
        self.slides = defaultdict(dict)
        self.exercises = defaultdict(lambda: defaultdict(dict))
        self.identifiers = defaultdict(set)
        for chapter in bundle.get('chapters', []):
            cid, title = chapter['id'], chapter['title']
            number = chapter_number(title)
            if number:
                self.numbered[number].append(cid)
            self.titles[cid] = _words(title)
            self.mentions[cid] = ' '.join(_words(str(t)) for t in (title, chapter.get('summary', ''),
                *[v for v in chapter.get('knowledge_points') or [] if isinstance(v, str)]))
            primary = chapter.get('primary_source_id')
            ids = [primary] if primary else chapter.get('source_ids', [])
            self.decks[cid] = list(dict.fromkeys(ids))
            for sid in self.decks[cid]:
                source = sources.get(sid, {})
                if not source or sid in self.slides or source.get('kind') not in (None, 'material'):
                    continue
                if source.get('location_type') not in ('slide','page') and not str(source.get('filename','')).lower().endswith(('.ppt','.pptx','.pdf')):
                    continue
                for page in source.get('pages', []):
                    text = norm(page.get('text') or '')
                    if text and type(page.get('number')) is int:
                        self._index(sid, page['number'], text)
        for focus in bundle.get('focus', []):
            if focus.get('chapter_id') in self.mentions:
                self.mentions[focus['chapter_id']] += ' ' + _words(focus.get('topic_title') or focus.get('title') or '')
        for item in bundle.get('classroom', {}).get('items', []):
            if item.get('teacher_explicit'):
                for cid in item.get('chapter_ids', []):
                    if cid in self.mentions:
                        self.mentions[cid] += ' ' + _words(item['text'])

    def _index(self, sid, page, text):
        self.slides[sid][page] = text.casefold()
        ref = (sid, page)
        for term in _syntax(text):
            self.identifiers[term].add(ref)
        for name in _TOKEN.findall(text):
            if len(name) >= 4:
                self.identifiers[name.casefold()].add(ref)
        for label in _LAB.finditer(text):
            if label.start() and text[label.start()-1].isascii() and text[label.start()-1].isalpha():
                continue
            for number in _numbers(text, label.end()):
                score = 1 if label[0].startswith('程序') else 3
                # A slide heading is stronger evidence than a later "refer back to exercise..." mention.
                if not text[text.rfind('\n', 0, label.start()) + 1:label.start()].strip():
                    score += 1
                    heading = text[label.end():].split('\n', 1)[0].strip()
                    if _NUMBER.fullmatch(heading):
                        score += 1
                if label.start() == 0:
                    score += 1
                scores = self.exercises[sid][number]
                scores[ref] = max(score, scores.get(ref, 0))

    def _topic(self, parts, within):
        titles = {}
        for part in reversed(parts):
            terms = set(_keywords(part))
            for cid in within:
                titles[cid] = max((len(t) for t in terms if t in self.titles[cid]), default=0)
            chosen = _best(titles)
            if chosen:
                return chosen
        terms = {term for part in parts for term in _keywords(part)}
        return _best({cid:sum(len(t) for t in terms if t in self.mentions[cid]) for cid in within})

    def _exercise(self, decks, lab):
        a, b, v = lab
        scores = {}
        for sid in decks:
            index = self.exercises.get(sid, {})
            exact = index.get(lab, {}) if v else {}
            # A numbered subfolder is only a variant when the slides identify that variant.
            refs = exact or index.get((a, b, 0), {})
            if not refs and not v:
                refs = {r:score for number, by_page in index.items() if number[:2] == (a, b)
                        for r,score in by_page.items()}
            scores.update(refs)
        return _best(scores)

    def match(self, entry):
        result = {'chapter_ids': [], 'page_refs': []}
        if not self.titles:
            return result
        number, labs, parts, path = structured_path(entry.get('match_path') or entry['name'])
        if number and labs and number != labs[0][0]:
            # A cross-reference to a different chapter isn't a slide number here.
            labs = []
        chapter_no = number or (labs[0][0] if labs else None)
        ids = self.numbered.get(chapter_no, [])
        chapter = ids[0] if len(ids) == 1 else None
        basis = 'directory' if number else 'exercise'
        if not chapter:
            chapter = self._topic(parts, ids or self.titles)
            basis = 'directory'
        if not chapter:
            chapter = self._topic([path.stem], ids or self.titles)
            basis = 'filename'
        if not chapter and not self.slides:
            return result
        decks = self.decks[chapter] if chapter else list(self.slides)
        refs = {}
        for lab in labs:
            match = self._exercise(decks, lab)
            if match:
                refs[match] = 'exercise'
        if not refs and path.stem.casefold() not in _PLAIN:
            exact = self.identifiers.get(path.name.casefold()) or self.identifiers.get(path.stem.casefold(), ())
            scoped = sorted(ref for ref in exact if ref[0] in decks)
            if scoped and len({sid for sid, page in scoped}) == 1:
                refs[scoped[0]] = 'filename'
        if not refs and any(sid in self.slides for sid in decks):
            scores = defaultdict(int)
            for token in symbols(entry, self.check):
                locations = [r for r in self.identifiers.get(token, ()) if r[0] in decks]
                if 0 < len(locations) <= 3:
                    for ref in locations:
                        scores[ref] += 4 - len(locations)
            best = _best(scores)
            if best and scores[best] >= 3:
                refs[best] = 'symbol'
        if refs and not chapter:
            candidates = [cid for cid in (ids or self.titles)
                          if all(sid in self.decks[cid] for sid, page in refs)]
            if len(candidates) == 1:
                chapter, basis = candidates[0], next(iter(refs.values()))
        if chapter:
            result.update(chapter_ids=[chapter], match_basis=basis, page_refs=[
                {'source_id': sid, 'page': page, 'basis': evidence} for (sid, page), evidence in sorted(refs.items())])
        return result
