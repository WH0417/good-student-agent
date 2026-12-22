"""Derive provisional, source-bound classroom notes from a frozen course selection.

Original recordings, transcripts and source programs never change. Only explicit
teacher assertions may change scope; uncertainty remains available for review.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path
import re
import unicodedata

from . import focus
from .ingest import AUDIO, IMAGES, stable_id
from .storage import atomic_json
from .vendor.coach.text import tokenize

RECORD_KINDS = frozenset({'audio', 'transcript', 'summary', 'classroom'})
_VERSION = 'classroom-v3'
PDF_RECORD_VERSION = 'classroom-pdf-v4'
_NOTE = re.compile(r'笔记|手记|(?:lecture|class)[ _-]?notes?', re.I)
_SUMMARY = re.compile(r'纪要|摘要|小结|总结|summary|minutes', re.I)
_TRANSCRIPT = re.compile(r'逐字|实录|转写|原话|transcript', re.I)
_PREFIX = re.compile(r'(?P<role>老师|教师|教授|teacher|professor|学生|同学|[\u4e00-\u9fff]{1,4}同学|student|'
                     r'(?:讲者|发言人|说话人|speaker)\s*[一二三四五六七八九十\d]+)(?:说)?\s*[:：]', re.I)
_SOFT = re.compile(r'^(?:(?:嗯+|啊+|呃+|哦+|唔+|这个嘛|那个嘛|就是说|然后然后)[，,、\s]*|那个[，,\s]+)+')
_CHAT = re.compile(r'(?:中午|晚上|今天|大家|同学们).{0,6}(?:吃什么|吃啥|吃点|下雨|放假|聚餐)|'
                   r'班会|班干部|收班费|收手机|打扫卫生|谁没来|迟到了|请关门|课间休息|点名|值日|'
                   r'调课|请假|放学|上交材料|听(?:得|不)到(?:声音)?吗|有没有声音|试一下麦克风|'
                   r'^(?:好[的了]?|收到|听见了|知道了|可以[了吧]?|同学们好|开始上课|下课|再见|谢谢(?:老师|大家)?)\s*[。.！!]*$')
_FILLER = re.compile(r'^(?:那个|这个|然后|就是|是吧|对吧|好了|[嗯啊呃唔哦 ，。.!？?、:\s])+$')
_EXAM_INFO = re.compile(r'考试(?:时间|地点|时长|形式|安排|题型|分数)|'
                        r'(?:期末|考试|试卷|选择题|填空题|大题|简答题|编程题|应用题|判断题).{0,35}'
                        r'(?:开卷|闭卷|题型|总分|分值|\d+\s*(?:分|道|点|月|号|日|小时))|'
                        r'(?:周[一二三四五六日天]|\d{1,2}[月日号]).{0,15}考试')
_EXCLUDE = re.compile(r'不(?:会|再)?考|不(?:列入|在|纳入)考试范围|(?:取消|撤回).{0,20}必考|必考.{0,10}取消')
_PROMISE = re.compile(r'必考|一定(?:会|要)?考|肯定(?:会|要)?考|(?:期末|考试)(?:一定|肯定)?(?:会|要)考|'
                      r'(?:期末|考试)(?:会|要)让(?:你们?|大家)?(?:补全|写|画|计算|解释)|会出(?:一道|题)')
_REVIEW = re.compile(r'考试重点|重点复习|是.{0,5}重点|重点是|很重要|必须掌握|可能.{0,5}考|或许.{0,5}考|会考|考过|不一定考')
_TIP = re.compile(r'技巧|得分|解题|做题|答题|写题|先(?:找|画|算|看|判|确|列|标|写)|步骤|画.{1,15}流程图')
_PITFALL = re.compile(r'易错|易混|常错|误区|注意|别把|不要|切忌|不存储|不保存|不能混|千万|陷阱|容易错|容易混')
_EXAMPLE = re.compile(r'比如|例如|好比|举例|比喻|为例|举个|就像|可以把|想象|比作|假设|用.{1,10}解释')
_EXTENSION = re.compile(r'拓展|课外|企业中|实际工作|真实项目|工业界|实际项目|工作中')
# Compatibility spellings are pronunciation hints, never evidence of a subject.
# Only selected material and the words in the current recording justify a correction.
_TERM_ALIASES = {'哈杜普': 'Hadoop', '哈度普': 'Hadoop', '海夫': 'Hive', '卡夫卡': 'Kafka',
                 '麦普瑞丢斯': 'MapReduce', '麦普瑞杜斯': 'MapReduce', '内姆诺德': 'NameNode',
                 '戴塔诺德': 'DataNode', '斯帕克': 'Spark', '弗林克': 'Flink'}
_DEFINITION = re.compile(r'\s*(?:是|指|属于|用于|负责|支持|可以|能|需要|不|表示|代表|提供|包含|由)')
_LESSON_CUE = re.compile(r'概念|定义|原理|步骤|方法|条件|要件|依据|如何|为什么|区别|比较|统计|计算|分析|判断|是指|属于|导致|影响|用于')
_LITERAL = re.compile(r'\x60[^\x60]*\x60|https?://\S+')
_IDENTIFIER = re.compile(r'[A-Za-z][A-Za-z0-9_]{2,48}')
_PRONUNCIATION = re.compile(r'([A-Za-z][A-Za-z0-9_]{2,48})\s*[（(](?:发音|读作|音译|读音)[为：: ]*([\u4e00-\u9fff]{2,12})[）)]')


def classify_record(path):
    """Classify a record by filename only. A summary is never a trusted transcript."""
    path = Path(path)
    if path.suffix.lower() in AUDIO:
        return 'audio'
    if _NOTE.search(path.stem) or _SUMMARY.search(path.stem):
        return 'summary'
    if path.suffix.lower() in ('.srt', '.vtt') or _TRANSCRIPT.search(path.stem):
        return 'transcript'
    return 'summary'


def record_type(source):
    if source.get('kind') != 'classroom':
        return source['kind']
    path = Path(source.get('filename', ''))
    if path.suffix.lower() in IMAGES or '手写' in path.stem:
        return 'handwritten'
    if _NOTE.search(path.stem):
        return 'notes'
    if _SUMMARY.search(path.stem):
        return 'summary'
    if classify_record(path) == 'transcript':
        return 'transcript'
    if '豆包' in path.stem:
        return 'summary'
    sample = source.get('segments', [])[:60]
    if any(_PREFIX.match(seg['text'].strip()) for seg in sample):
        return 'transcript'
    return 'summary'


def lecture_key(source):
    """Associate a lecture's exports only when a distinguishing title survives."""
    title = unicodedata.normalize('NFKC', Path(source.get('filename', '')).stem.casefold())
    title = re.sub(r'录音|音频|豆包|逐字稿?|实录|转写|纪要|听课|上课|课堂|记录|笔记|个人|手写|'
                   r'lecture|recording|audio|transcript|summary|notes?', '', title)
    title = re.sub(r'[\W_]+', '', title)
    if re.search(r'\d|第[一二三四五六七八九十百]+', title) or len(title) >= 4:
        return title
    return ''


def record_title(source):
    return (Path(source.get('filename') or '').stem or '课堂') + ' · 课堂补充'


def _is_noise(text, vocabulary=frozenset()):
    if not text or _FILLER.fullmatch(text) or not re.search(r'[\w\u4e00-\u9fff]', text):
        return True
    administrative = focus.administrative(text)
    if not administrative and not _CHAT.search(text):
        return False
    if not administrative and _EXAMPLE.search(text):
        return False
    # Administrative statements cannot become scope evidence. An explanation
    # can still be about that activity when the actual course teaches it.
    return bool(_PROMISE.search(text) or _EXCLUDE.search(text) or _REVIEW.search(text)
                or not _LESSON_CUE.search(text) or vocabulary.isdisjoint(_terms(_CHAT.sub(' ', text))))


def _clean(text):
    text = re.sub(r'^(?:\s*[-*#•]+\s*)+', '', text).strip()
    return _SOFT.sub('', text).strip()


_NEW_POINT = re.compile(r'^(?:[▪▫◆•◦●○★※▶#*]|[-–—]\s|[（(]?[一二三四五六七八九十0-9]+(?:[)）、]|\.(?!\d))|'
                        r'本章(?:节)?[讲介围主]|第[一二三四五六七八九十0-9]+[章节课])')
_TIME_HEADING = re.compile(r'^\[?\d{1,2}[:：]\d{2}')
_TEACHING = frozenset(('knowledge', 'example', 'tip', 'pitfall', 'extension'))


def _continues(left, right, *, wrapped=False):
    """Only join adjacent physical PDF lines. Keep voices, lists and scope claims separate."""
    a, b = left.get('locator', {}), right.get('locator', {})
    if (not a.get('page') or a['page'] != b.get('page') or not isinstance(a.get('paragraph'), int)
            or b.get('paragraph') != a['paragraph'] + 1
            or left.get('speaker') != right.get('speaker')
            or any(k in loc for loc in (a, b) for k in ('timestamp', 'time_start', 'start'))):
        return False
    first, second = left['text'].strip(), right['text'].strip()
    if (not first or not second or not re.search(r'[\u3400-\u9fff]', first + second)
            or re.search(r'[。！？；!?;：:]\s*$|[.]\s*$', first)
            or _NEW_POINT.match(second) or _TIME_HEADING.match(first) or _TIME_HEADING.match(second)
            or _PREFIX.search(first) or _PREFIX.search(second)
            or (re.match(r'^[^，。；：！？\n]{1,20}：', second) and not first.startswith('本章节'))
            or re.search(r'考试|必考|不考|会考|签到|点名|考勤', first + second)):
        return False
    # A full typeset line, or explicit punctuation showing that a clause continues.
    return (len(first) >= 28 or first.endswith(('，', '、', ','))
            or wrapped and len(first) >= 14 and second.endswith(('。', '；'))
            or len(first) >= 10 and '：' in first and (len(first) >= 17 or second.endswith(('。', '；')))
            or len(first) >= 16 and second.startswith(('的', '且', '并', '而', '被', '于')))


def is_pdf_record(source):
    return (str(source.get('filename', '')).lower().endswith('.pdf')
            and source.get('kind') in RECORD_KINDS
            and record_type(source) in ('summary', 'notes', 'handwritten'))


def _record_blocks(source):
    lines = source.get('segments', [])
    pdf = is_pdf_record(source)
    block = []
    for line in lines:
        if block and (not pdf or len(block) >= 12 or not _continues(block[-1], line, wrapped=len(block) > 1)):
            yield block
            block = []
        block.append(line)
    if block:
        yield block


def _block_text(block):
    # PDF layout breaks are not semantic spaces in Chinese.
    return ''.join(line['text'].strip() for line in block)


def _parts(block, quote):
    """Map the extracted sentence back to exact substrings of the physical lines."""
    start = _block_text(block).index(quote)
    end = start + len(quote)
    offset = 0
    parts = []
    for line in block:
        text = line['text'].strip()
        last = offset + len(text)
        if start < last and offset < end:
            part = text[max(0, start - offset):end - offset]
            parts.append((line['locator'], part))
        offset = last
    return parts


def _heading(text):
    return re.split(r'[，,。；;！!？?\n]', text)[0].strip(' ：:')[:48] or '课堂补充'


def _block_heading(text, brief=''):
    label = re.match(r'^[▪▫◆•◦●○★※▶#*\s]*([^，,。；;：:！？!?]{2,20})[：:]', text)
    if label and not _TIME_HEADING.match(text) and not text.startswith('本章'):
        name = label[1].strip()
        term = re.search(r'(?:典型实现|代表算法|常见实现|典型算法)(?:为|是|有|包括)\s*([A-Za-z][A-Za-z0-9+_-]{1,23})', text)
        if term and term[1].casefold() not in name.casefold():
            return f'{name}（{term[1]}）'
        if not brief or not re.fullmatch(r'(?:问题|训练|预测|算法|模型|基本|核心|方法|计算|具体|整体)?'
                                          r'(?:背景|逻辑|定位|结构|流程|示例|原理|思路|方法|定义|步骤|概念)', name):
            return name
    phrase = re.split(r'[。；;！!？?\n]', brief)[0].strip(' ，,')
    if 2 <= len(phrase) <= 40 and phrase not in text:
        return phrase
    return _heading(text)


def restore_wrapped_topics(items, sources):
    """Repair auto-derived PDF titles on the read copy, never change archived reviews."""
    by_source = {}
    for item in items:
        if (item.get('kind') not in _TEACHING or item.get('topic_reviewed')
                or item.get('teacher_explicit') or item.get('user_confirmed')):
            continue
        for ref in item.get('source_refs', []):
            sid, loc, quote = ref.get('source_id'), ref.get('locator', {}), ref.get('quote', '')
            if not loc.get('page') or not quote or item.get('topic') != _heading(_clean(quote)):
                continue
            source = sources.get(sid)
            if not source:
                continue
            if sid not in by_source:
                if not is_pdf_record(source):
                    by_source[sid] = {}
                    continue
                by_source[sid] = {
                    (line['locator']['page'], line['locator']['paragraph']): (line, block)
                    for block in _record_blocks(source) if len(block) > 1 for line in block
                }
            match = by_source[sid].get((loc['page'], loc.get('paragraph')))
            if not match:
                continue
            line, block = match
            # A later complete sentence on this same physical line owns its title.
            if (not line['text'].strip().startswith(quote.strip())
                    or line is block[0] and line['text'].strip() != quote.strip()):
                continue
            full = _block_text(block)
            item['topic'] = _block_heading(full, item.get('brief', ''))
            if not item.get('reviewed') and item.get('text') == _clean(quote):
                item.update(text=full, brief=full[:160])
            # Keep the original quote at its original locator and include its context.
            for part in block:
                if not any(r.get('source_id') == sid and r.get('locator') == part['locator']
                           for r in item['source_refs']):
                    item['source_refs'].append(dict(source_id=sid, filename=source['filename'],
                                                    locator=deepcopy(part['locator']), quote=part['text'].strip()))
            break


def _fragments(source, vocabulary=frozenset()):
    """Keep each evidence location anchored to its actual utterance, including mixed turns."""
    kind = record_type(source)
    for block in _record_blocks(source):
        segment = block[0]
        raw = _block_text(block) if len(block) > 1 else segment['text']
        speaker = segment.get('speaker')
        if speaker not in ('student', 'teacher'):
            speaker = source.get('declared_speaker', 'unknown')
        boundaries = [m.start() for m in _PREFIX.finditer(raw) if m.start() == 0 or raw[m.start()-1] in '，,。.!！;；\n？? ']
        if not boundaries or boundaries[0]:
            boundaries.insert(0, 0)
        boundaries.append(len(raw))
        for start, end in zip(boundaries, boundaries[1:]):
            turn = raw[start:end].strip()
            role = speaker
            label = _PREFIX.match(turn)
            if label:
                if re.fullmatch('老师|教师|教授|teacher|professor', label['role'], re.I):
                    # Automatic speech recognition does not verify a speaker.
                    role = speaker if kind == 'audio' else 'teacher'
                elif re.match(r'(?:讲者|发言人|说话人|speaker)', label['role'], re.I):
                    role = 'unknown'
                else:
                    role = 'student'
            body = turn[label.end():] if label else turn
            sentences = re.split(r'(?<=[。；;！!？?])|\n', body)
            for sentence in sentences:
                sentence = sentence.strip()
                if not sentence:
                    continue
                pieces = re.split(r'[，,]', sentence)
                # Split out administrative clauses only, keeping technical examples intact.
                separate_claims = len(pieces) > 1 and all(
                    _scope_topic(p) or (_PROMISE.search(p) and focus._guess_topics(p)) for p in pieces)
                if separate_claims:
                    parts = pieces
                elif (len(pieces) > 1 and any(_is_noise(_clean(p.strip()), vocabulary) for p in pieces)
                        and not _EXAMPLE.search(sentence) and not _FILLER.fullmatch(sentence)):
                    parts = pieces
                else:
                    parts = [sentence]
                for part in parts:
                    word = _clean(part.strip())
                    if _is_noise(word, vocabulary):
                        yield None
                        continue
                    quote = turn if len(sentences) == 1 and len(parts) == 1 else part.strip()
                    if len(parts) == 1 and part.strip() == body.strip():
                        quote = turn
                    evidence = _parts(block, quote) if len(block) > 1 else [(segment['locator'], quote)]
                    yield (word, evidence, role, word if separate_claims else body)


def _terms(text):
    return {t for t in tokenize(text) if len(t) >= 2 and not t.isdecimal()
            and not _LESSON_CUE.fullmatch(t) and t not in ('内容', '相关', '包括', '支持', '可以', '需要')}


@dataclass
class _Glossary:
    aliases: dict
    definitions: set
    neighbors: dict
    vocabulary: set

    def fingerprint(self):
        return stable_id('', sorted(self.aliases.items()), sorted(self.definitions), sorted(self.vocabulary),
                         sorted((name, sorted(words)) for name, words in self.neighbors.items()))


def _dictionary(sources):
    """Only terms actually present in the selected course may be corrected."""
    forms = defaultdict(set)
    pronunciations = defaultdict(set)
    hints = {name.casefold() for name in _TERM_ALIASES.values()}
    neighbors = defaultdict(set)
    vocabulary = set()
    for source in sources:
        if source['kind'] in RECORD_KINDS or source.get('status') in ('pending', 'failed'):
            continue
        strings = [Path(source.get('filename', '')).stem] + [p.get('text') or '' for p in source.get('pages', [])]
        for text in strings:
            vocabulary.update(_terms(text[:160]))
            # Index only selected spelling candidates and their local contexts.
            for match in _IDENTIFIER.finditer(text):
                term = match[0]
                if term.casefold() in hints:
                    forms[term.casefold()].add(term)
                    context = text[max(0, match.start()-60):match.start()] + ' ' + text[match.end():match.end()+60]
                    neighbors[term].update(_terms(context))
            if source['kind'] != 'code':
                for spelling, sound in _PRONUNCIATION.findall(text):
                    pronunciations[sound].add(spelling)
    aliases = {}
    definitions = set(pronunciations)
    for alias, name in _TERM_ALIASES.items():
        if alias not in definitions and name.casefold() in forms:
            pronunciations[alias].update(forms[name.casefold()])
    for sound, names in pronunciations.items():
        aliases[sound] = next(iter(names)) if len(names) == 1 else None
    return _Glossary(aliases, definitions, neighbors, vocabulary)


def _correct(text, dictionary, peer_terms=frozenset()):
    changes = []
    unresolved = []
    parts = []
    cursor = 0
    for literal in [*_LITERAL.finditer(text), None]:
        end = literal.start() if literal else len(text)
        part = text[cursor:end]
        for word, replacement in dictionary.aliases.items():
            if word not in part:
                continue
            if replacement is None:
                unresolved.append(word)
                continue
            if word not in dictionary.definitions:
                linked = dictionary.neighbors.get(replacement, set())
                # A glossary-only handout may list terms without definitions.
                # Require another term from that list in this lecture and a
                # definition here before accepting a phonetic hint in that case.
                supported = (not linked.isdisjoint(_terms(part.replace(word, ' '))) or
                             bool(linked & (peer_terms - {replacement.casefold()})) and
                             _DEFINITION.match(part, part.index(word) + len(word)))
                if not supported:
                    unresolved.append(word)
                    continue
            changes.append({'from': word, 'to': replacement})
            part = part.replace(word, replacement)
        parts.append(part)
        if literal:
            parts.append(literal[0])
            cursor = literal.end()
    return ''.join(parts), changes, unresolved


def _scope_topic(text):
    body = re.sub(r'^(?:老师|教师)(?:说|强调|表示|提到|提醒|明确|指出)?[：: ，,]*', '', text)
    for clause in focus._CLAUSE_SPLIT.split(body):
        for pattern in (focus._SCOPE_EXCLUSION, focus._SCOPE_PREFIX):
            match = pattern.fullmatch(clause.strip())
            if match:
                return focus._clean_topic(match[1])
    return ''


def _scope(text, context, role, record):
    exclusion = _EXCLUDE.search(text)
    assured = _PROMISE.search(text)
    if _EXAM_INFO.search(text) and not exclusion and not assured:
        reason = '' if (role == 'teacher' and record in ('transcript', 'audio')
                        and not re.search(r'[？?]|可能|也许|暂定', text)) else '考试安排尚需核实'
        return 'exam_info', '考试安排', reason, ''
    if not (exclusion or assured or _REVIEW.search(text)):
        return None
    if role == 'student':
        return 'ignore', '', '', ''
    if focus._HISTORY.search(text) or re.search('考过', text):
        return 'history', '', '', ''
    if not exclusion and not assured and not re.search(r'考|必须掌握', text):
        return 'priority', '', '', 'priority'
    claim = 'exclude' if exclusion else 'exam_assured' if assured else 'priority'
    kind = 'exclude' if exclusion else 'priority'
    if exclusion:
        title = _scope_topic(text)
    else:
        body = re.sub(r'^(?:老师|教师)(?:说|强调|表示|提到|提醒|明确|指出)?[：: ，,]*', '', text)
        names = focus._guess_topics(body) or focus._guess_topics(body, summary=True)
        title = names[0] if names else ''
        fill = re.match(r'(.+?)(?:这道题)?(?:期末|考试)(?:会|要)让(?:你们?|大家)?(补全|写|画|计算|解释)([^，。！？；]+)', body)
        if fill:
            title = focus._clean_topic(f'{fill[1]} {fill[2]}{fill[3]}')
        if not title and not assured:
            subject = re.match(r'^(?:可能|也许|或许|不一定)?(?:会考|考查|考察)(.+)', body)
            if not subject:
                subject = re.match(r'(.+?)(?:可能|也许|或许|不一定)?(?:会考|考查|考察|考)', body)
            if subject:
                title = focus._clean_topic(subject[1])
    reason = ''
    if record not in ('transcript', 'audio'):
        reason = '纪要或笔记属于转述，请核对考试范围'
    elif role != 'teacher':
        reason = '无法确认教师身份'
    elif not title or title in ('说', '强调', '这', '那', '肯定', '今年', '今年期末', '考试内容'):
        reason = '缺少明确知识点'
    elif exclusion:
        if (focus._SCOPE_UNCERTAIN.search(context) or focus._CONDITIONAL.search(context)
                or focus._REPORTED.search(context) or re.search(r'[？?]|要是|也许|大概|应该', context)):
            reason = '不考范围存在疑问'
    else:
        reason = focus._reason(context, 'transcript', role, title) or ''
        if focus._NEGATIVE.search(context) and exclusion is None:
            reason = '包含否定或更正表述'
    if re.search(r'更正|刚才说错|说反了|不确定|还没定|我猜|估计|大概|也说不准|未定', context):
        reason = '表述有更正或不确定之处'
    return kind, title, reason, claim


def _classify(text, context, role, record):
    result = _scope(text, context, role, record)
    if result:
        return result
    if _PITFALL.search(text):
        kind = 'pitfall'
    elif _TIP.search(text):
        kind = 'tip'
    elif _EXAMPLE.search(text):
        kind = 'example'
    elif _EXTENSION.search(text):
        kind = 'extension'
    else:
        kind = 'knowledge'
    return kind, '', '', ''


def _new_item(identifier, kind, topic, text, source, locator, quote, topic_title):
    return {'id': identifier, 'kind': kind, 'topic': topic, 'text': text, 'brief': text[:160],
            'source_refs': [{'source_id': source['id'], 'filename': source['filename'],
                             'locator': deepcopy(locator), 'quote': quote}],
            'lecture_ids': [source['lecture_id']] if source.get('lecture_id') else [],
            'topic_ids': [focus.topic_id(topic_title)], 'chapter_ids': [], 'page_refs': [],
            'comparison_ids': [], 'question_ids': [], 'code_ids': [], 'corrections': [],
            'record_type': record_type(source), 'reason': '', 'claim_type': '', 'teacher_explicit': False}


def _code_items(source):
    for segment in source['segments']:
        title = segment['topic_title']
        item = _new_item(segment['block_id'], 'code', title, '待讲解 · ' + title, source,
                         segment['locator'], segment['text'], title)
        item.update(snippet=segment['text'], language=segment['language'], steps=[],
                    content_hash=segment['content_hash'], symbol=segment['symbol'])
        yield item


def _lessons(source, dictionary, stats):
    record = record_type(source)
    pending = None
    peer_terms = {name.casefold() for word, name in dictionary.aliases.items()
                  if name and any(word in seg['text'] for seg in source['segments'])}
    for fragment in _fragments(source, dictionary.vocabulary):
        stats['segment_count'] += 1
        if fragment is None:
            stats['filtered_count'] += 1
            continue
        original, evidence, role, context = fragment
        locator, quote = evidence[0]
        text, corrections, ambiguous = _correct(original, dictionary, peer_terms)
        kind, title, reason, claim = _classify(text, context, role, record)
        if kind == 'ignore':
            stats['filtered_count'] += 1
            continue
        if ambiguous:
            reason = '术语存在歧义，请核对 ' + '、'.join(ambiguous)
        if role == 'student' and re.search(r'[？?]|怎么|为什么|如何|吗|能否|是否', text):
            pending = (text, quote, locator)
            continue
        refs = [{'source_id': source['id'], 'filename': source['filename'],
                 'locator': deepcopy(loc), 'quote': piece} for loc, piece in evidence[1:]]
        if pending and role == 'teacher' and kind not in ('priority', 'exclude', 'exam_info'):
            question, raw_question, location = pending
            text = '问：' + question + '\n答：' + text
            refs.append({'source_id': source['id'], 'filename': source['filename'],
                         'locator': location, 'quote': raw_question})
        pending = None
        stats['corrected_count'] += len(corrections)
        heading = title or (_block_heading(text) if len(evidence) > 1 and kind in _TEACHING else _heading(text))
        signature = re.sub(r'[\s，,。；;！!？?：:]+', '', text.casefold())
        identifier = stable_id('rec_', kind, signature, claim, bool(reason))
        item = _new_item(identifier, kind, heading, text, source, locator, quote, record_title(source))
        item.update(corrections=corrections, reason=reason, claim_type=claim, speaker=role,
                    teacher_explicit=(role == 'teacher' and record in ('audio', 'transcript')
                                      and kind in ('priority', 'exclude') and not reason and bool(title)))
        item['source_refs'].extend(refs)
        yield item


def _cached_lessons(store, cid, source, dictionary, fingerprint):
    """Reuse only identical OCR/transcription output under an identical glossary."""
    version = PDF_RECORD_VERSION if is_pdf_record(source) else _VERSION
    key = stable_id('', version, source.get('sha256'), source['segments'], source.get('declared_speaker'),
                    source.get('lecture_id'), record_type(source), fingerprint)
    cache = store.contained(cid, f"processing/{source['id']}/classroom-v1.json")
    try:
        doc = json.loads(cache.read_text(encoding='utf-8'))
        if doc['key'] == key and isinstance(doc['items'], list):
            return doc['items'], doc['stats'], True
    except (OSError, ValueError, KeyError, TypeError):
        pass
    stats = Counter()
    items = list(_lessons(source, dictionary, stats))
    try:
        atomic_json(cache, {'key': key, 'items': items, 'stats': stats})
    except OSError:
        pass
    return items, stats, False


def _merge_evidence(left, right):
    for field in ('source_refs', 'topic_ids', 'lecture_ids', 'corrections'):
        for part in right[field]:
            if part not in left[field]:
                left[field].append(part)


def _resolve_scope(items, state, stats):
    """Opposite claims require a decision unless a user has already chosen the scope."""
    claims = defaultdict(list)
    for item in items:
        if item['claim_type'] in ('exam_assured', 'exclude') and item['topic']:
            claims[re.sub(r'\s+', '', item['topic']).casefold()].append(item)
    user_topics = {re.sub(r'\s+', '', entry['topic_title']).casefold() for entry in state.get('focus', {}).values()
                   if entry['source_type'] == 'user_designated' and entry.get('status', 'active') == 'active'}
    suppressed = set()
    conflicts = []
    for tid, group in claims.items():
        positive = [item for item in group if item['claim_type'] == 'exam_assured']
        negative = [item for item in group if item['claim_type'] == 'exclude']
        if tid in user_topics:
            suppressed.update(item['id'] for item in negative)
            continue
        if not positive or not negative:
            # A transcript can confirm a paraphrase. Keep only actual teacher
            # quotations as authoritative evidence; summaries remain traceable
            # but must never be represented as speech from that teacher.
            direct = [row for row in group if row['teacher_explicit']]
            if direct:
                primary = direct[0]
                for other in group:
                    if other == primary or (not other['teacher_explicit'] and
                                            other['record_type'] not in ('summary', 'handwritten', 'notes')):
                        continue
                    if other['teacher_explicit']:
                        _merge_evidence(primary, other)
                    else:
                        primary.setdefault('corroborating_refs', []).extend(other['source_refs'])
                    suppressed.add(other['id'])
                    stats['duplicate_count'] += 1
            continue
        evidence = [*positive, *negative]
        conflict = deepcopy(evidence[0])
        for peer in evidence:
            suppressed.add(peer['id'])
            _merge_evidence(conflict, peer)
        conflict.update(id=stable_id('conflict_', tid, *sorted(i['id'] for i in evidence)), kind='uncertain',
                        text='\n'.join(item['text'] for item in evidence), brief=conflict['topic'],
                        teacher_explicit=False, claim_type='conflict', reason='考试范围说法冲突')
        conflicts.append(conflict)
    return [item for item in items if item['id'] not in suppressed] + conflicts


def analyze_classroom(store, cid, state, source_ids, chapters, *, comparisons=None):
    """Build a provisional overlay from the selected snapshot without modifying user state."""
    from .classroom_match import link_items
    sources = [state['sources'][sid] for sid in dict.fromkeys(source_ids)]
    glossary = _dictionary(sources if any(s['kind'] in RECORD_KINDS for s in sources) else ())
    fingerprint = glossary.fingerprint()
    stats = Counter({'source_count': 0, 'segment_count': 0, 'filtered_count': 0,
                     'duplicate_count': 0, 'corrected_count': 0, 'cache_hits': 0, 'matched_count': 0})
    unique = {}
    for source in sources:
        if source['kind'] not in RECORD_KINDS | {'code'}:
            continue
        stats['source_count'] += 1
        if source.get('status') in ('pending', 'failed'):
            continue
        if source['kind'] == 'code':
            rows = list(_code_items(source))
            stats['segment_count'] += len(rows)
        else:
            rows, local, hit = _cached_lessons(store, cid, source, glossary, fingerprint)
            stats.update(local)
            stats['cache_hits'] += int(hit)
        for row in rows:
            if row['id'] in unique:
                stats['duplicate_count'] += 1
                _merge_evidence(unique[row['id']], row)
            else:
                unique[row['id']] = row
    rows = _resolve_scope(list(unique.values()), state, stats)
    link_items(rows, sources, chapters, comparisons or [])
    stats['matched_count'] = sum(bool(item['chapter_ids']) for item in rows)
    items = [item for item in rows if not item['reason']]
    candidates = [item for item in rows if item['reason']]
    exclusions = list(dict.fromkeys(item['topic'] for item in items if item['kind'] == 'exclude' and item['teacher_explicit']))
    return {'items': items, 'candidates': candidates, 'excluded_topics': exclusions, 'stats': dict(stats)}

