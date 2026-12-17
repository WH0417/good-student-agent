"""Read one exam PDF in page/column order and keep answer evidence with the original.

The caller isolates PDFium in a separate process, as for source previews. A stored
OCR page is used where there is no usable text layer.  Nothing is written back
to the original document or its OCR cache.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
import re
import unicodedata

from .vendor.coach.text import chinese_numeral
from .watermarks import is_stamp


# Internal underline delimiters never become part of a question or answer.
_OPEN, _CLOSE = '\ue002', '\ue003'
_BLANK = re.compile(_OPEN + '([^\n]*?)' + _CLOSE)
# Legacy Symbol font codes commonly emitted in Word equations.
_SYMBOL = str.maketrans('\uf0ae\uf0c7\uf0ce\uf0d9\uf0cd\uf0b4\uf0b8\uf0d5\uf070\uf073\uf072\uf0a5',
                        '→∩∈∧⊆×÷∏πσρ∞')


def _plain(text):
    return text.replace(_OPEN, '').replace(_CLOSE, '')


def _gutter(xs, width):
    """Locate whitespace between columns, not the physical midpoint of a spread."""
    if len(xs) < 45:
        return None
    xs.sort()
    margin = max(12, len(xs) // 10)
    gaps = [(b - a, (a + b) / 2) for a, b in pairwise(xs[margin - 1:len(xs) - margin + 1])
            if .39 * width < (a + b) / 2 < .61 * width]
    gap, split = max(gaps, default=(0, None))
    return split if gap >= width * .013 else None


def _pdf_columns(sheet, text):
    size = text.count_chars()
    if size > 60000:
        return []
    raw = text.get_text_range()
    if len(raw) != size:
        # Generated spaces, ligatures and missing glyphs can make Python and
        # PDFium string offsets disagree.  Keep indices tied to PDFium.
        import pypdfium2.raw as pdfium
        raw = ''.join(chr(pdfium.FPDFText_GetUnicode(text, i)) for i in range(size))
    w, h = sheet.get_size()
    boxes = {}
    xs = []
    for i, char in enumerate(raw):
        if not char.strip():
            continue
        left, bottom, right, top = text.get_charbox(i)
        x, y = (left + right) / 2, (bottom + top) / 2
        boxes[i] = x, y, bottom
        if .07 * h < y < .91 * h and char not in '○…┄─':
            xs.append(x)
    cut = _gutter(xs, w)
    # In marked copies the filled-in answer can be black just like the stem.
    # Test the glyph centre against actual short horizontal rules below it.
    rules = {}
    for obj in sheet.get_objects(filter=[2]):
        left, bottom, right, top = obj.get_bounds()
        if 0 <= top - bottom <= 2.5 and 3 < right - left < w * .42:
            for row in range(int(bottom), int(bottom + 12) + 1):
                rules.setdefault(row, []).append((left, right, bottom))
    # A blank may be made of two short rules bracketing a quoted answer
    # instead of a continuous underline. Require both boundaries to agree.
    quotes = [(x, y, raw[i]) for i, (x, y, _) in boxes.items() if raw[i] in '“”"‘’']
    for row, row_rules in rules.items():
        for (_, end, y), (start, _, y2) in pairwise(sorted(row_rules)):
            if abs(y2 - y) > .5 or not 8 < start - end < w * .28:
                continue
            if row != int(y):
                continue
            if _quoted_span(quotes, end, start, y):
                for target in range(int(y), int(y + 12) + 1):
                    rules[target].append((end, start, y))
    out = [[], []] if cut else [[]]
    last = None
    pending = ''
    for i, char in enumerate(raw):
        if i not in boxes:
            pending += char
            continue
        x, y, base = boxes[i]
        col = int(cut is not None and x > cut)
        attr = any(a <= x <= b and 0 < y - v < 11 and base > v - 2.5
                   for a, b, v in rules.get(int(y), ()))
        newline = last and (last[0] != col or '\n' in pending or '\r' in pending
                            or (abs(last[1] - y) > 10 and x < last[2] - 10))
        if last and last[3] and (newline or not attr):
            out[last[0]].append(_CLOSE)
        if newline:
            out[col].append('\n')
        elif pending:
            out[col].append(' ')
        if attr and (not last or not last[3] or newline):
            out[col].append(_OPEN)
        out[col].append(char.translate(_SYMBOL))
        pending = ''
        last = col, y, x, attr
    if last and last[3]:
        out[last[0]].append(_CLOSE)
    return [''.join(parts) for parts in out]


def _quoted_span(quotes, left, right, bottom):
    chars = [(x, c) for x, y, c in quotes if left <= x <= right and 0 < y - bottom < 11]
    if not chars:
        return False
    first, last = min(chars), max(chars)
    return (first[0] - left < 6 and right - last[0] < 6 and first[1] + last[1] in ('“”', '""', '‘’'))


def _read_pdf(path, selected=None):
    import pypdfium2 as pdfium

    result = {}
    with closing(pdfium.PdfDocument(path)) as pdf:
        for index in range(len(pdf)):
            if selected is not None and index + 1 not in selected:
                continue
            with closing(pdf[index]) as sheet, closing(sheet.get_textpage()) as text:
                result[index + 1] = _pdf_columns(sheet, text)
    return result


@dataclass(frozen=True)
class _Line:
    text: str
    page: int
    column: int | None


_NOISE = re.compile(
    r'^(?:得分?:?|分|(?:姓名)?[.○密封线┄─]+(?:得分:?)?|学院|班级|学号|姓名|\.*[学院班级号姓名页]|总分?[一二三四五六七八九十]*'
    r'|分?[一二三四五六七八九十]{3,}|共\d+|(?:本试卷)?(?:[共第页,\d-]+页)'
    r'|.{1,24}(?:大学|学院).{0,20}(?:样卷|试卷)\d*)$'
)


def _lines(source, path, issues):
    archived = {p['number']: p.get('text') or '' for p in source.get('pages', [])}
    native = {}
    if path and Path(path).suffix.lower() == '.pdf':
        try:
            native = _read_pdf(path, source.get('exam_page_range'))
        except (ImportError, OSError, RuntimeError, ValueError):
            native = {}
        if not native:
            issues.append('PDF 版面读取失败，已改用归档文字')
    for n in sorted(archived.keys() | native.keys()):
        cols = native.get(n) or []
        saved = archived.get(n, '')
        if not cols or len(''.join(cols).strip()) < min(30, len(saved.strip())):
            cols = [saved.replace(_OPEN, '').replace(_CLOSE, '')]
        for k, col in enumerate(cols):
            for line in col.splitlines():
                text = line.strip()
                plain = unicodedata.normalize('NFKC', _plain(text))
                if plain and not _NOISE.fullmatch(re.sub(r'\s+', '', plain)) and not is_stamp(plain):
                    yield _Line(text, n, k if len(cols) == 2 else None)


_ZH = r'[一二三四五六七八九十百]+'
_HEADING = re.compile(
    rf'^(?:得\s*分\s*:?\s*)?(?:第\s*)?({_ZH})\s*(?:[.、:]\s*|题\s*|(?=\())(.+)')
_CONVENTIONAL = re.compile(
    r'^(?:[\u3400-\u9fff]{1,15}题|填空|(?:单项|多项)?选择|判断|简答|问答|综合|计算|论述)(?=\s|[(:，,]|$)')
_SCORE = re.compile(r'(?:共|合计|总分|满分|计|\()\s*:?\s*(\d+(?:\.\d+)?)\s*(?:分|points?|marks?)', re.I)
_COUNT = re.compile(r'共\s*(\d+)\s*(?:道|小)?题|(\d+)\s+questions?\b', re.I)
_ITEM = re.compile(r'每\s*(?:小)?题\s*(\d+(?:\.\d+)?)\s*分')
_SIMPLE = re.compile(r'选择|单选|多选|判断|填空|简答|名词解释|问答|论述|计算题|multiple choice|true or false', re.I)
_LABEL = re.compile(r'^(?:第\s*([0-9一二三四五六七八九十]+)\s*题[:：]?|([0-9]{1,3})[.．、)）](?!\d)|'
                    r'[（(](\d{1,3})[)）]|(?:question|problem|q)\s*[.#]?\s*(\d{1,3})[.:]?)\s*(.+)', re.I)
_ANSWER = re.compile(r'^(?:参考答案(?:及解析)?|答案(?:及解析)?|标准答案|解答|answer key|solutions?)\s*(?:[：:]\s*|$)', re.I)
_FIGURE = re.compile(r'图示|[如上下]图|[如上下]表|如[图表]所示|语法树|时间点|时间序列|画出|E-?R\s*图|表格|下划线|图中', re.I)


def _heading(line):
    plain = unicodedata.normalize('NFKC', _plain(line.text))
    if match := re.match(r'^(part|section)\s+[a-z0-9]+\b', plain, re.I):
        title, caption, ordinal = match[0], plain, None
    elif match := _HEADING.match(plain):
        ordinal, caption = match.groups()
        score = _SCORE.search(caption[:60])
        if not (_CONVENTIONAL.search(caption) or score or _ITEM.search(caption[:60])):
            return None
        title = re.sub(r'^\([^)]*分[^)]*\)\s*', '', caption)
        title = re.split(r'\s*[\(（](?=[^(]*分)', title, 1)[0].strip()
        if not title or len(title) > 22 or re.search(r'[，,:。]|^(?:设|已知|有如下|下图|假设|设计一个)', title):
            title = f'第{ordinal}题'
            body = re.sub(r'^\([^)]*分[^)]*\)\s*', '', caption)
            if body:
                # A question may begin on the score line itself.
                original = _plain(line.text)
                tail = original[len(plain) - len(body):] if len(plain) == len(original) else body
                line = _Line(tail, line.page, line.column)
            else:
                line = None
        else:
            line = None
    else:
        return None
    section = {'title': title, 'questions': []}
    if points := _SCORE.search(caption[:60]):
        value = float(points[1])
        if value > 0:
            section['points'] = int(value) if value.is_integer() else value
    if count := _COUNT.search(caption[:60]):
        section['expected'] = int(count[1] or count[2])
    elif _SIMPLE.search(title) and 'points' in section and (per := _ITEM.search(caption[:60])):
        value = float(per[1])
        if value and (section['points'] / value).is_integer():
            section['expected'] = int(section['points'] / value)
    return section, ordinal, line if ordinal else None


_OPTION = re.compile(r'(?<!\S)[（(]?([A-H])(?:[)）.．、]|(?<=A)(?=[\u3400-\u9fff]))\s*')
_BARE = re.compile(r'(?<!\S)([A-H])(?=[ \t\u3400-\u9fff])[ \t]*')
_BRACKET_KEY = re.compile(r'(?<![A-Za-z0-9])[(（\[【]\s*([A-H](?:[\s,、，]*[A-H])*)\s*[]）)】]')
_INLINE = re.compile(r'(?:^|\s|(?<=[。?？]))(?:参考答案|标准答案|答案|答|解|Answer)[：:]\s*', re.I)


def _choices(body):
    for pattern in (_OPTION, _BARE):
        matches = list(pattern.finditer(body))
        for i, first in enumerate(matches):
            if first[1] != 'A' or not body[:first.start()].strip():
                continue
            marks = matches[i:]
            if len(marks) >= 2 and 'ABCDEFGH'.startswith(''.join(m[1] for m in marks)):
                opts = [m[1] + '. ' + body[m.end():end].strip() for m, end in
                        zip(marks, [x.start() for x in marks[1:]] + [len(body)])]
                if all(o[3:] for o in opts):
                    return body[:first.start()].strip(), opts
    return body, []


def _text(lines):
    return '\n'.join(line.text for line in lines).strip()


def _card(lines, label, title, body, key='', answer_page=None):
    issues = []
    opts = []
    kind = 'subjective'
    if _SIMPLE.search(title) and (match := _INLINE.search(body)):
        local_key = _plain(body[match.end():]).strip()
        answer_page = lines[min(body[:match.end()].count('\n'), len(lines)-1)].page
        if key and key != local_key:
            issues.append('题内答案与卷后答案不一致')
        key, body = local_key, body[:match.start()].strip()
    if re.search('选择|单选|多选|multiple choice', title, re.I):
        kind = 'choice'
        head, opts = _choices(_plain(body))
        if not opts:
            issues.append('未完整识别选项')
        else:
            match = _BRACKET_KEY.search(head)
            if match:
                found = match[1]
                blank = '' if match.start() == 0 and match[0].startswith(('[', '【')) else '（  ）'
                head = (head[:match.start()] + blank + head[match.end():]).strip()
            elif ((match := re.search(r'(?<!\S)([A-H](?:[ \t]*[A-H])*)\s*[。.]?$', head))
                  and (_OPEN + match[1] + _CLOSE in body or re.search(r'[是为选有指：:]\s*$', head[:match.start()]))):
                found = match[1]
                head = head[:match.start()] + '____' + head[match.end(1):]
            else:
                found = ''
            if found:
                if key and key.replace(' ', '') != found.replace(' ', ''):
                    issues.append('题内答案与卷后答案不一致')
                else:
                    key = found
        body = head
        if key and re.fullmatch(r'[A-H、,\s，]+', key) and any(
                ord(c) - 65 >= len(opts) for c in re.findall('[A-H]', key)):
            issues.append('答案超出选项范围')
    elif re.search('填空', title):
        kind = 'fill_blank'
        blanks = _BLANK.findall(body)
        if blanks:
            body = _BLANK.sub('____', body)
            if not key:
                key = '；'.join(blanks)
        elif not key and not re.search(r'_{2,}|[（(]\s*[)）]', body):
            issues.append('填空位置不清晰，请核对原卷')
    elif re.search('判断|true or false', title, re.I):
        kind = 'true_false'
        if match := re.search(r'[（(]\s*([√×✓✗对错])\s*[)）]', body):
            key = key or match[1]
            body = body[:match.start()] + '（  ）' + body[match.end():]
    card = {'label': str(label), 'question': _plain(body).strip(), 'raw': _plain(_text(lines)),
            'type': kind, 'options': opts, 'issues': issues,
            'page': lines[0].page, 'end_page': lines[-1].page, 'column': lines[0].column}
    if key:
        card.update(answer=_plain(key), answer_page=answer_page or lines[0].page)
    if _FIGURE.search(card['raw']):
        card['requires_original_page'] = True
    return card


def _compound(title, ordinal, lines):
    """A common prompt, its table, sub-questions and joint answer form one card."""
    answer_page = None
    key = ''
    body = lines
    for i, line in enumerate(lines):
        if match := _ANSWER.match(_plain(line.text)):
            answer_page = line.page
            key = _plain(_text(lines[i:]))[match.end():].strip()
            body = lines[:i]
            break
    if not key and answer_page is None:
        # Unlabelled solutions can repeat a previous numbered question list,
        # or show the requested relation schema with underlined keys.
        has_second = schema_requested = False
        for i, line in enumerate(lines):
            if ((has_second and re.search(r'^[（(]1[)）]\s*(?:[∏Ππ]|select\b)', line.text, re.I))
                    or (schema_requested and (_plain(line.text) == '关系模式'
                                              or re.match(r'^\w+[（(]' + _OPEN, line.text)))):
                answer_page = line.page
                key, body = _plain(_text(lines[i:])), lines[:i]
                break
            has_second = has_second or bool(re.match(r'^[（(]2[)）]', line.text))
            schema_requested = schema_requested or '转换为关系模式' in _plain(line.text)
    card = _card(lines, ordinal or '1', title, _text(body), key, answer_page)
    if answer_page and not key:
        card['issues'].append('原卷答案区域无可提取文字，请查看原页图示')
        card['requires_original_page'] = True
    return [card]


def _label(match):
    return next(v for v in match.groups()[:4] if v)


def _answer_rows(lines, groups):
    """Accept a shared answer block only when its labels/count match the group."""
    first = lines[0]
    marker = _ANSWER.match(_plain(first.text))
    rows = [_Line(_plain(first.text)[marker.end():].strip(), first.page, first.column), *lines[1:]]
    compact = re.sub(r'\s+', '', _plain(_text(rows)))
    if len(groups) > 1 and len(compact) == len(groups) and re.fullmatch('[A-H√×✓✗对错]+', compact):
        return {g[0]: (a, first.page) for g, a in zip(groups, compact)}
    answers = {}
    last = None
    for row in rows:
        if not row.text:
            continue
        if match := _LABEL.match(_plain(row.text)):
            last = _label(match)
            if last in answers:
                return {}
            answers[last] = (match[5], row.page)
        elif last:
            value, page = answers[last]
            answers[last] = (value + '\n' + _plain(row.text), page)
        else:
            return {}
    return answers if list(answers) == [g[0] for g in groups] else {}


def _questions(section, ordinal, lines):
    title = section['title']
    if not lines:
        return []
    if not _SIMPLE.search(title) and not title.lower().startswith(('part ', 'section ')):
        return _compound(title, ordinal, lines)

    answers = {}
    groups = []
    last_marker = next((i for i in range(len(lines) - 1, -1, -1)
                        if _ANSWER.match(_plain(lines[i].text))), None)
    for i, line in enumerate(lines):
        if i == last_marker and groups:
            answers = _answer_rows(lines[i:], groups)
            if answers:
                break
        text = line.text
        if text.startswith(_OPEN) and _LABEL.match(_plain(text)):
            # Table borders sometimes run beneath the question number.
            text = _plain(text)
        if groups and groups[-1][0].isdigit() and re.search(r'选择|单选|多选', title):
            # Some PDFs join the next stem to option D on a single text line.
            n = int(groups[-1][0]) + 1
            merged = re.search(rf'(?<=\s){n}[.．、](?!\d)\s*\S', text)
            if merged and _choices(_plain(_text(groups[-1][1]) + '\n' + text[:merged.start()]))[1]:
                groups[-1][1].append(_Line(text[:merged.start()].strip(), line.page, line.column))
                line = _Line(text[merged.start():], line.page, line.column)
                text = line.text
        if match := _LABEL.match(text):
            groups.append((_label(match), [line], match[5]))
        elif groups:
            groups[-1][1].append(line)
    if not groups:
        if any(re.search(r'[?？]|请[求说写]', row.text) for row in lines):
            return _compound(title, ordinal, lines)
        return []
    cards = []
    for label, group, first in groups:
        text = '\n'.join((first, _text(group[1:]))).strip()
        card = _card(group, label, title, text, *answers.get(label, ('', None)))
        cards.append(card)
    return cards


def parse_exam(source, path=None):
    """Return ordered sections and questions without modifying archived sources."""
    issues, sections, group = [], [], []
    ordinal = None
    multicolumn = False
    section = None
    for line in _lines(source, path, issues):
        if line.column is not None:
            multicolumn = True
        heading = _heading(line)
        if not heading:
            if section:
                group.append(line)
            continue
        next_section, number, lead = heading
        if section:
            section['questions'] = _questions(section, ordinal, group)
        section, ordinal = next_section, number
        if ordinal and chinese_numeral(ordinal) != len(sections) + 1:
            issues.append(f'第 {line.page} 页大题编号「{ordinal}」与顺序不一致，保留原卷顺序')
        title = section['title']
        if any(s['title'] == title for s in sections):
            section['title'] = f'{title}（第{line.page}页第{len(sections)+1}部分）'
        sections.append(section)
        group = [lead] if lead else []
    if section:
        section['questions'] = _questions(section, ordinal, group)
    for part in sections:
        if re.search(r'单(?:项)?选(?:择)?题', part['title']):
            multiple = [q['label'] for q in part['questions']
                        if re.fullmatch(r'[A-H](?:[\s、,，]*[A-H])+', q.get('answer', ''))]
            if multiple:
                issues.append(f"{part['title']}第 {'、'.join(multiple)} 题的原卷答案含多个选项，已按原文保留")
    return {'sections': sections, 'issues': issues, 'multicolumn': multicolumn}
