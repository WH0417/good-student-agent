"""Derive provisional, source-bound classroom notes from a frozen course selection.

Original recordings, transcripts and source programs never change. Only explicit
teacher assertions may change scope; uncertainty remains available for review.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path
import re
import unicodedata

from . import focus
from .ingest import AUDIO, IMAGES, stable_id
from .storage import atomic_json

RECORD_KINDS = frozenset({'audio', 'transcript', 'summary', 'classroom'})
_VERSION = 'classroom-v2'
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
_TERM_ALIASES = {'哈杜普': 'Hadoop', '哈度普': 'Hadoop', '海夫': 'Hive', '卡夫卡': 'Kafka',
                 '麦普瑞丢斯': 'MapReduce', '麦普瑞杜斯': 'MapReduce', '内姆诺德': 'NameNode',
                 '戴塔诺德': 'DataNode', '斯帕克': 'Spark', '弗林克': 'Flink'}
_DOMAIN = re.compile(r'配置|分区|分桶|建表|数据|文件|存储|节点|平台|消息|队列|日志|元信息|编程|集群|'
                     r'组件|副本|架构|映射|归约|框架|命令|读写|查询|分布式|SQL|HDFS|Map|Reduce|Shuffle|Mapper|NameNode', re.I)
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


def _is_noise(text):
    if not text or _FILLER.fullmatch(text) or not re.search(r'[\w\u4e00-\u9fff]', text):
        return True
    if focus.administrative(text):
        return True
    if _CHAT.search(text) and not (_EXAMPLE.search(text) or re.search(r'统计|数据集|数据表|算法|日志|SQL', text)):
        return True
    return False


def _clean(text):
    text = re.sub(r'^(?:\s*[-*#•]+\s*)+', '', text).strip()
    return _SOFT.sub('', text).strip()


def _fragments(source):
    """Keep each evidence location anchored to its actual utterance, including mixed turns."""
    kind = record_type(source)
    for segment in source.get('segments', []):
        raw = segment['text']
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
                elif (len(pieces) > 1 and any(_is_noise(_clean(p.strip())) for p in pieces)
                        and not _EXAMPLE.search(sentence) and not _FILLER.fullmatch(sentence)):
                    parts = pieces
                else:
                    parts = [sentence]
                for part in parts:
                    word = _clean(part.strip())
                    if _is_noise(word):
                        yield None
                        continue
                    quote = turn if len(sentences) == 1 and len(parts) == 1 else part.strip()
                    if len(parts) == 1 and part.strip() == body.strip():
                        quote = turn
                    yield (word, quote, role, segment['locator'], word if separate_claims else body)


def _dictionary(sources):
    """Only terms actually present in the selected course may be corrected."""
    forms = defaultdict(Counter)
    pronunciations = defaultdict(set)
    for source in sources:
        if source['kind'] in RECORD_KINDS or source.get('status') in ('pending', 'failed'):
            continue
        strings = [source.get('filename', '')] + [p.get('text', '') for p in source.get('pages', [])]
        for text in strings:
            for term in _IDENTIFIER.findall(text):
                forms[term.casefold()][term] += 1
            if source['kind'] != 'code':
                for spelling, sound in _PRONUNCIATION.findall(text):
                    pronunciations[sound].add(spelling)
    aliases = {}
    for alias, name in _TERM_ALIASES.items():
        if name.casefold() in forms:
            pronunciations[alias].add(name)
    for sound, names in pronunciations.items():
        aliases[sound] = next(iter(names)) if len(names) == 1 else None
    # Preserve distinct identifiers that differ by case. An ambiguous spelling
    # is not permission to alter a program or its quoted expressions.
    canonical = {key: next(iter(names)) for key, names in forms.items() if len(names) == 1}
    return aliases, canonical


def _correct(text, dictionary):
    aliases, canonical = dictionary
    changes = []
    unresolved = []
    topical = _DOMAIN.search(text) or any(w.casefold() in canonical for w in _IDENTIFIER.findall(text))
    parts = []
    cursor = 0
    for literal in [*_LITERAL.finditer(text), None]:
        end = literal.start() if literal else len(text)
        part = text[cursor:end]
        for word, replacement in aliases.items():
            if word not in part:
                continue
            if replacement is None:
                unresolved.append(word)
                continue
            if not topical or re.search(r'作家|小说|文学|作品|变形记|城堡', text):
                if not re.search(r'作家|小说|文学|作品|变形记|城堡', text):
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
    for fragment in _fragments(source):
        stats['segment_count'] += 1
        if fragment is None:
            stats['filtered_count'] += 1
            continue
        original, quote, role, locator, context = fragment
        text, corrections, ambiguous = _correct(original, dictionary)
        kind, title, reason, claim = _classify(text, context, role, record)
        if kind == 'ignore':
            stats['filtered_count'] += 1
            continue
        if ambiguous:
            reason = '术语存在歧义，请核对 ' + '、'.join(ambiguous)
        if role == 'student' and re.search(r'[？?]|怎么|为什么|如何|吗|能否|是否', text):
            pending = (text, quote, locator)
            continue
        refs = []
        if pending and role == 'teacher' and kind not in ('priority', 'exclude', 'exam_info'):
            question, raw_question, location = pending
            text = '问：' + question + '\n答：' + text
            refs.append({'source_id': source['id'], 'filename': source['filename'],
                         'locator': location, 'quote': raw_question})
        pending = None
        stats['corrected_count'] += len(corrections)
        heading = title or re.split(r'[，,。；;！!？?\n]', text)[0].strip(' ：:')[:48] or '课堂补充'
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
    key = stable_id('', _VERSION, source.get('sha256'), source['segments'], source.get('declared_speaker'),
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
    glossary = _dictionary(sources)
    fingerprint = stable_id('', sorted(glossary[0].items()), sorted(glossary[1]))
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

