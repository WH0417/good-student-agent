"""Course-local study-language views. Source records and grading keys stay authoritative."""
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
import importlib
from pathlib import Path
import re
import sqlite3
import sys
from threading import RLock

from .storage import DataError, resolved_path


class TranslationUnavailable(DataError):
    """The optional local translation runtime must be prepared first."""


_VERSION = "argos1.9-view3"
_LOCK = RLock()
_PAIRS = {"zh-CN": "en_zh", "en": "zh_en"}
# Official release URLs are listed in argosopentech/argospm-index/index.json.
MODEL_ARCHIVES = {
    "zh_en": "62e7af5a3a48b530e47b7b3e5c78c2de79073ecd815750d2bf3ab35b4a67da2d",
    "en_zh": "433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab",
}
MODEL_FILES = ("metadata.json", "README.md", "sentencepiece.model", "model/model.bin",
               "model/config.json", "model/shared_vocabulary.json")
_HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
# Keep markup and literal course material outside the model. Link text remains translatable.
_LITERAL = re.compile(r"(```[^\n]*\n[\s\S]*?(?:```|\Z)|~~~[^\n]*\n[\s\S]*?(?:~~~|\Z)|`[^`\n]+`|"
                      r"\$\$[\s\S]+?\$\$|\$[^\s$](?:[^$\n]*?[^\s$])?\$|"
                      r"\]\([^()\n]+\)|!?\[|\]|https?://[\x21-\x7e]+|"
                      r"(?:[A-Za-z]:\\|/)(?:[A-Za-z0-9_.~+-]+[\\/])*[A-Za-z0-9_.~+-]+|"
                      r"(?m:^[ \t]*(?:#{1,6} |[>*+-] |\d+[.)] ))|\*\*|__|\||▶\ufe0f?"
                      r"|\r\n|\r|\n)")
_CODE_LINE = re.compile(r"^(?:[$#>]\s+\S|(?:SELECT|INSERT INTO|UPDATE\s+\w+\s+SET|CREATE TABLE|"
                        r"DELETE FROM)\s+|(?:sudo\s+)?(?:ls|chmod|chown|grep|cat|cd|mv|cp|rm|mkdir|"
                        r"tar|find|systemctl|mount|ps|kill|awk|sed|git)\s+(?:[-./~]|\S+\s+[-/]))", re.I)
_TERMINATOR = re.compile(r"(?<=[。？！!?])|(?<=[.])(?=\s)|(?<=；)")
_ENGLISH_RUN = re.compile(r"[A-Za-z][A-Za-z'’-]*(?:[ \t]+[A-Za-z][A-Za-z'’-]*)+")
_LATIN_PHRASE = re.compile(r"[A-Za-z][A-Za-z0-9_.:+/-]*(?:[ \t]+[A-Za-z0-9+/-][A-Za-z0-9_.:+/-]*)+")
_PUNCTUATION = str.maketrans("，。；：？！（）", ",.;:?!()")
_IDENTIFIER = re.compile(r"(?:[A-Z]|[A-Z]+[-.]?\d+[A-Z\d.-]*|[-+][A-Za-z0-9-]+|[\w.-]+\.(?:py|sh|sql|c|cpp|conf|md|pptx?|pdf|xlsx?|docx?)|\w+_\w+)")
_ACRONYMS = frozenset("ACL ACPI AI API ASCII BIOS BSD CLI CMOS CPU CSV CUDA DBMS DHCP DLL DNS DOM EFI "
                      "FTP GCC GID GNU GPU GUI HTML HTTP HTTPS IDE IEEE IP IPv4 IPv6 IRQ ISO JDBC JSON JWT "
                      "KDE LAN LIFO FIFO LVM MIME NAT NFS NIC NTFS OS OSI PDF PID POSIX PPID RAM RAID "
                      "RDBMS REST ROM RPC SMTP SQL SSH SSL TCP TCP/IP TLS TTY UDP UEFI UID UNIX URI URL "
                      "USB UTC UUID VLAN VPN WAN XML YAML JVM JDK JNI OOP UTF PNG IEEE".split())

# Established data-structure terms, matched as phrases before their components.
_ZH_TERMS = {
    "栈遵循后进先出原则": "a stack follows the last-in, first-out (LIFO) principle",
    "栈的后进先出原则": "the last-in, first-out (LIFO) principle of a stack",
    "队列的先进先出原则": "the first-in, first-out (FIFO) principle of a queue",
    "后进先出栈": "last-in, first-out (LIFO) stack", "先进先出队列": "first-in, first-out (FIFO) queue",
    "后进先出": "last-in, first-out (LIFO)", "先进先出": "first-in, first-out (FIFO)",
    "栈顶": "top of the stack", "栈底": "bottom of the stack", "入栈": "push", "出栈": "pop",
    "栈": "stack", "队列": "queue",
}
_STACK_CONTEXT = re.compile(r"数据结构|后进先出|先进先出|栈(?:顶|底|指针|内存)|[入出压弹]栈|入队|出队|队首|队尾|LIFO|FIFO", re.I)
_EN_TERMS = {
    "last-in, first-out": "后进先出", "last in, first out": "后进先出",
    "first-in, first-out": "先进先出", "first in, first out": "先进先出",
}
_TERMS = {
    "en": re.compile(r"(?<![客驿货])(?:" + "|".join(map(re.escape, _ZH_TERMS)) + r")(?!道)"),
    "zh-CN": re.compile(r"\b(?:" + "|".join(map(re.escape, _EN_TERMS)) + r")\b", re.I),
}
# Explicit shell names and their clearly command-shaped arguments retain their spelling.
_COMMAND = re.compile(r"(?<![A-Za-z0-9_.-])(?:chmod|chown|chgrp|systemctl|journalctl|umount|mount|grep|"
                      r"awk|sed|ls|lsblk|useradd|userdel|usermod|groupadd|groupdel|passwd|mkfs|tune2fs|"
                      r"ifconfig|nslookup|ipconfig|renice|nohup|rpm|dpkg|apt-get|crontab|iptables|"
                      r"tar|gzip|gcc|gdb|mkdir|rmdir|pwd|ps)(?![A-Za-z0-9_.-])"
                      r"(?:[ \t]+(?:[-+][A-Za-z0-9_=-]+|\d+(?:\.\d+)*|[\w/.-]+\.[A-Za-z]{1,5}))*")


def _model_dir(target):
    return Path(sys.prefix) / "models" / "study-translation" / _PAIRS[target]


def model_installed(directory, archive_digest):
    try:
        marker = directory / "installed.sha256"
        return (marker.read_text(encoding="ascii").strip() == archive_digest
                and all(path.is_file() and path.stat().st_size > 0
                        for path in (directory / name for name in MODEL_FILES)))
    except (OSError, UnicodeError):
        return False


def translation_status():
    importlib.invalidate_caches()
    try:
        import ctranslate2
        import sentencepiece
    except (ImportError, OSError):
        available = False
    else:
        available = True
    targets = {key: available and model_installed(_model_dir(key), MODEL_ARCHIVES[pair])
               for key, pair in _PAIRS.items()}
    return {"ready": all(targets.values()), "targets": targets}


@lru_cache(maxsize=2)
def _model(target):
    try:
        importlib.invalidate_caches()
        import ctranslate2
        import sentencepiece
        root = _model_dir(target)
        if not model_installed(root, MODEL_ARCHIVES[_PAIRS[target]]):
            raise FileNotFoundError("model not installed")
        tokenizer = sentencepiece.SentencePieceProcessor(model_proto=(root / "sentencepiece.model").read_bytes())
        translator = ctranslate2.Translator(str(root / "model"), device="cpu", compute_type="int8", intra_threads=4)
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        raise TranslationUnavailable("Local translation tools or models are unavailable.") from error
    return tokenizer, translator


def _target(name):
    if name not in _PAIRS:
        raise DataError("Unsupported study language")
    return name


def _connection(course_dir):
    root = resolved_path(course_dir)
    if not root.is_dir():
        raise DataError("Course directory is unavailable")
    cache = resolved_path(root / "processing" / "study-language.sqlite3")
    if not cache.is_relative_to(root):
        raise DataError("Invalid study-language cache location")
    cache.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(cache, timeout=30)
    db.execute("CREATE TABLE IF NOT EXISTS translations (language TEXT, version TEXT, digest TEXT, "
               "value TEXT NOT NULL, PRIMARY KEY(language,version,digest))")
    return db


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _lookup(db, texts, target):
    result = {}
    for text in texts:
        row = db.execute("SELECT value FROM translations WHERE language=? AND digest=? "
                         "AND version IN ('reviewed',?) ORDER BY (version='reviewed') DESC LIMIT 1",
                         (target, _digest(text), _VERSION)).fetchone()
        if row is not None:
            result[text] = row[0]
    return result


def _save(db, values, target, version):
    with db:
        db.executemany("INSERT OR REPLACE INTO translations VALUES (?,?,?,?)",
                       ((target, version, _digest(text), value) for text, value in values.items()))


def save_reviewed_translations(course_dir, values, target):
    """Store approved target text separately from the immutable source record."""
    _target(target)
    normalized = {source.strip(): translated.strip() for source, translated in values.items()
                  if source.strip() and translated.strip()}
    with _LOCK, closing(_connection(course_dir)) as db:
        _save(db, normalized, target, "reviewed")


def _needs_translation(text, target):
    if not text:
        return False
    if target == "en":
        return bool(_HAN.search(text))
    return bool(not _HAN.search(text) and re.search(r"[A-Za-z]", text) and text not in _ACRONYMS and not _IDENTIFIER.fullmatch(text)
                and not _CODE_LINE.match(text))


def _pieces(text, target):
    """Return literal pieces and prose chunks, retaining whitespace and markup."""
    parts = []

    def add_segment(segment):
        clean = segment.strip()
        if not _needs_translation(clean, target):
            value = segment.translate(_PUNCTUATION) if target == "en" and not re.search(r"\w", segment) else segment
            parts.append((False, value))
            return
        if segment[:1].isspace():
            parts.append((False, segment[:len(segment) - len(segment.lstrip())]))
        parts.append((True, clean))
        if segment[-1:].isspace():
            parts.append((False, segment[len(segment.rstrip()):]))
    # Preserve complete command lines (including paths) before splitting out markup.
    if not _HAN.search(text) and "\n" not in text and _CODE_LINE.match(text.lstrip()):
        return [(False, text)]
    for index, span in enumerate(_LITERAL.split(text)):
        if not span:
            continue
        if index % 2 or not span.strip():
            parts.append((False, span))
            continue
        # Both models have a finite context. Select sentence boundaries, then word
        # boundaries for long unpunctuated segments, rather than truncating input.
        sentences = _TERMINATOR.split(span) if len(span) > 140 or target == "zh-CN" else [span]
        for sentence in sentences:
            while sentence:
                cut = len(sentence)
                if cut > 180:
                    boundaries = list(re.finditer(r"[，、,;:\s]+", sentence[:180]))
                    cut = boundaries[-1].end() if boundaries and boundaries[-1].end() > 80 else 180
                segment, sentence = sentence[:cut], sentence[cut:]
                clean = segment.strip()
                if target == "zh-CN" and _HAN.search(clean):
                    # A localized heading can share a text node with an English passage.
                    start = 0
                    for match in _ENGLISH_RUN.finditer(segment):
                        if len(match[0].split()) >= 3 or re.search(r"[页章点骤例念错]\s*·\s*$", segment[:match.start()]):
                            parts.extend([(False, segment[start:match.start()]), (True, match[0])])
                            start = match.end()
                    parts.append((False, segment[start:]))
                    continue
                if target == "en" and _HAN.search(clean):
                    # Do not feed already-English prose or literal command arguments to the
                    # Chinese model, which can drop or silently change the English words.
                    start = 0
                    for match in _LATIN_PHRASE.finditer(segment):
                        add_segment(segment[start:match.start()])
                        parts.append((False, match[0]))
                        start = match.end()
                    segment = segment[start:]
                add_segment(segment)
    return parts


def _infer(chunks, target):
    if not chunks:
        return {}
    tokenizer, translator = _model(target)
    translated = {}
    for index in range(0, len(chunks), 32):
        batch = chunks[index:index + 32]
        encoded = [tokenizer.encode(_heading_case(item) if target == "zh-CN" else item, out_type=str)
                   for item in batch]
        results = translator.translate_batch(encoded, beam_size=2, max_batch_size=16, max_input_length=0,
                                             max_decoding_length=512, disable_unk=False, replace_unknowns=True)
        for source, result in zip(batch, results):
            # Argos models use joined SentencePiece tokens to restore spaces.
            value = "".join(result.hypotheses[0]).replace("▁", " ").strip()
            if not value:
                raise DataError("Local translation returned an empty passage. Retry this section.")
            translated[source] = value
    return translated


def _heading_case(text):
    if not text.isupper():
        return text
    return re.sub(r"\b[A-Z]{2,}\b", lambda word: word[0] if word[0] in _ACRONYMS
                  else word[0].capitalize() if word.start() == 0 else word[0].lower(), text)


def _term_spans(source, target):
    if target == "zh-CN" and source == "SECURITY":
        # The standalone section heading names the topic; "a security guard" is a different sense.
        return [(0, len(source), "安全")]
    spans = [(match.start(), match.end(), match[0]) for match in _COMMAND.finditer(source)]
    glossary = _ZH_TERMS if target == "en" else _EN_TERMS
    for match in _TERMS[target].finditer(source):
        word = match[0].lower()
        if word in ("栈", "队列", "入栈", "出栈", "栈顶", "栈底") and not (
                _STACK_CONTEXT.search(source) or source.strip() == word):
            continue
        spans.append((match.start(), match.end(), glossary[word]))
    return sorted(spans)


def _translate_chunks(chunks, target):
    # Number placeholders survive both SentencePiece models. Verify every placeholder
    # before using its result; on loss or duplication translate only the intervening prose.
    plans, masked_inputs, result = {}, set(), {}
    for source in chunks:
        spans = _term_spans(source, target)
        if not spans:
            masked_inputs.add(source)
            continue
        pieces, markers, marked = [], {}, []
        start, number = 0, 9876541
        for left, right, value in spans:
            while str(number) in source:
                number += 1
            marker = str(number)
            number += 1
            pieces.extend([(True, source[start:left]), (False, value)])
            marked.extend([source[start:left], f" {marker} "])
            markers[marker] = value
            start = right
        pieces.append((True, source[start:]))
        if not any(prose and _needs_translation(text.strip(), target) for prose, text in pieces):
            result[source] = "".join(text for _, text in pieces)
            continue
        masked = "".join(marked) + source[start:]
        masked_inputs.add(masked)
        plans[source] = (masked, markers, pieces)

    output = _infer(sorted(masked_inputs), target) if masked_inputs else {}
    fallbacks = {}
    for source in chunks:
        if source in result:
            continue
        if source not in plans:
            result[source] = output[source]
            continue
        masked, markers, pieces = plans[source]
        value = output[masked]
        if all(value.count(marker) == 1 for marker in markers):
            for marker, text in markers.items():
                value = value.replace(marker, text)
            result[source] = value
        else:
            fallbacks[source] = pieces
    if fallbacks:
        missing = {text.strip() for pieces in fallbacks.values() for prose, text in pieces
                   if prose and _needs_translation(text.strip(), target)}
        retry = _infer(sorted(missing), target) if missing else {}
        for source, pieces in fallbacks.items():
            result[source] = _combine([(prose and text.strip() in retry, text) for prose, text in pieces],
                                      {text: _restore(text, retry) for prose, text in pieces if text.strip() in retry},
                                      target)
    return result


def _combine(pieces, translated, target):
    values = []
    last_translated = False
    for is_prose, text in pieces:
        value = translated[text] if is_prose else text
        if not value:
            continue
        if target == "en" and (is_prose and last_translated or values and (is_prose or last_translated)
                               and value[0].isalnum() and (values[-1][-1].isalnum() or values[-1][-1] in ".:;!?)")):
            values.append(" ")
        values.append(value)
        last_translated = is_prose
    return "".join(values)


def _restore(item, values):
    clean = item.strip()
    if not clean:
        return item
    if clean not in values:
        return None
    return item[:len(item) - len(item.lstrip())] + values[clean] + item[len(item.rstrip()):]


def cached_translations(course_dir, texts, target):
    """Return available target values, even when a fresh text in the batch needs a model."""
    _target(target)
    keys = {item.strip() for item in texts if item.strip()}
    with closing(_connection(course_dir)) as db:
        result = _lookup(db, keys, target)
    for key in keys - result.keys():
        pieces = _pieces(key, target)
        if not any(prose for prose, _ in pieces):
            result[key] = _combine(pieces, {}, target)
    return [_restore(item, result) for item in texts]


def translate_texts(course_dir, texts, target):
    """Return translations in request order. Previously reviewed copies work offline without models."""
    _target(target)
    items = list(texts)
    if not all(isinstance(item, str) for item in items):
        raise DataError("Study passages must be strings")
    keys = dict.fromkeys(item.strip() for item in items if item.strip())
    if not keys:
        return items
    with closing(_connection(course_dir)) as db:
        result = _lookup(db, keys, target)
        if len(result) != len(keys):
            with _LOCK:
                pending = [text for text in keys if text not in result]
                result.update(_lookup(db, pending, target))
                plans = {text: _pieces(text, target) for text in pending if text not in result}
                chunks = list(dict.fromkeys(text for parts in plans.values() for prose, text in parts if prose))
                translated = _translate_chunks(chunks, target)
                fresh = {text: _combine(parts, translated, target) for text, parts in plans.items()}
                _save(db, fresh, target, _VERSION)
                result.update(fresh)
    return [_restore(item, result) for item in items]
