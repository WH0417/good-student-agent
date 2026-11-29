"""Locate review notices in the archived course text, without changing source records."""
from collections import defaultdict
from itertools import groupby
import re

from .ocr import LOW_CONFIDENCE


_NUMBERS = r"\d+(?:\s*(?:[、,，]|[-–—~～至到])\s*\d+)*"
_PAGE = re.compile(rf"第\s*({_NUMBERS})\s*页|\b(?:pages?|slides?|pp?\.)\s*({_NUMBERS})", re.I)
_TOKEN = re.compile(r"[-+.]?[a-zA-Z0-9_]+(?:[.\-/][a-zA-Z0-9_]+)*|[\u3400-\u9fff]+")
_GENERIC = ("原图和可能以图像保存的公式仍须结合原件核对", "已读取旧版课件的当前幻灯片文本，图示仍需结合原件核对")
_NOISE = re.compile(r"待核对|请核对|需核对|复核|原(?:课件|件|图)|说明|文字|命令|存在疑点|疑似|内容|示例|的|关于")
_SEGMENT = re.compile(r"第\s*(\d+)\s*([段行])|\b(paragraph|line|text block)\s*(\d+)", re.I)
_TIME = re.compile(r"(?<!\d)(?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d+)?(?!\d)")
_QUOTED = re.compile(r"[“「`\"]([^”」`\"]{3,120})[”」`\"]")


def _ranges(text):
    spans = []
    for match in _PAGE.finditer(text):
        for part in re.split(r"[、,，]", match[1] or match[2]):
            bounds = [int(n) for n in re.findall(r"\d+", part)]
            spans.append([min(bounds), max(bounds)])
    return spans


def _sentences(message):
    start = 0
    # A period inside an explicitly quoted sentence belongs to the source excerpt.
    for match in re.finditer(_QUOTED.pattern + r"|[。！？]", message):
        if len(match[0]) == 1:
            yield message[start:match.end()].strip()
            start = match.end()
    if start < len(message):
        yield message[start:].strip()


def _within(number, ranges):
    return isinstance(number, int) and any(lo <= number <= hi for lo, hi in ranges)


def _page_of(locator):
    return locator.get("slide") or locator.get("page")


def _segment_position(message):
    match = _SEGMENT.search(message)
    if not match:
        return None, None
    name = (match[2] or match[3]).lower()
    key = {"段": "paragraph", "行": "line", "text block": "text_block"}.get(name, name)
    return key, int(match[1] or match[4])


def _same_timestamp(a, b):
    if a == b:
        return a is not None
    if not isinstance(a, str) or not isinstance(b, str) or not _TIME.fullmatch(a) or not _TIME.fullmatch(b):
        return False
    def seconds(value):
        return sum(float(part) * 60**index for index, part in enumerate(reversed(value.replace(",", ".").split(":"))))
    return abs(seconds(a) - seconds(b)) < 0.001


def _clue(message, number):
    """A warning can discuss unrelated issues on successive pages in one sentence."""
    markers = list(_PAGE.finditer(message))
    return " ".join(message[m.end():markers[i+1].start() if i+1 < len(markers) else None]
                    for i, m in enumerate(markers) if _within(number, _ranges(m[0]))) or message


def _terms(clue):
    terms = {}
    if "行号" in clue:
        terms["行数"] = 3
    if "关闭" in clue:
        terms["取消"] = 2
    for word in _TOKEN.findall(_NOISE.sub(" ", clue)):
        if word.isdigit():
            continue
        if word.isascii():
            terms[word] = 9
        else:
            for size in (2, 3, 4):
                for start in range(len(word)-size+1):
                    token = word[start:start+size]
                    weight = 3 if token == word else (1 if size == 2 else size)
                    terms[token] = max(weight, terms.get(token, 0))
    return terms


def _best_line(text, clue):
    lines = text.splitlines(keepends=True)
    terms = _terms(clue)
    matches = [set() for line in lines]
    for word in terms:
        pattern = (r"(?<![a-zA-Z0-9_])" + re.escape(word) + r"(?![a-zA-Z0-9_])"
                   if word.isascii() else re.escape(word))
        hits = [i for i, line in enumerate(lines) if re.search(pattern, line)]
        # Prefer the specific switch or identifier over a command repeated on the page.
        terms[word] /= max(1, len(hits)) ** 0.5
        for i in hits:
            matches[i].add(word)
    scores = []
    for i, hit in enumerate(matches):
        score = sum(terms[w] for w in hit)
        if hit and len(lines[i].strip()) <= 35 and i + 1 < len(matches):
            score += 0.8 * sum(terms[w] for w in matches[i + 1] - hit)
        scores.append(score)
    index = max(range(len(lines)), key=scores.__getitem__, default=0)
    return (scores[index] if scores else 0), index, terms


def _text_excerpt(text, clue, locator):
    """Quote a contiguous slice of page text; weak lexical evidence is labeled page context."""
    if not text.strip():
        return {"kind": "unavailable", "locator": locator, "excerpt": ""}
    quotes = _QUOTED.findall(clue)
    for quote in quotes:
        if quote in text:
            return {"kind": "excerpt", "locator": locator, "excerpt": quote}
    if quotes:
        return {"kind": "page_context", "locator": locator, "excerpt": text.strip()[:360]}
    lines = text.splitlines(keepends=True)
    score, index, terms = _best_line(text, clue)
    if score < 2.5:
        return {"kind": "page_context", "locator": locator, "excerpt": text.strip()[:360]}
    start = index
    end = index + 1
    # Slide tables often put a flag on one line and its meaning on the next.
    label = re.fullmatch(r"[-+\w.]{1,12}", lines[index].strip(), re.ASCII)
    if len(lines[index].strip()) <= 35:
        end = min(len(lines), end + (1 if label else 2))
    if not label and index and len(lines[index-1].strip()) <= 18:
        start -= 1
    snippet = "".join(lines[start:end]).strip()
    if len(snippet) > 420:
        offsets = [(weight, snippet.find(word)) for word, weight in terms.items() if word in snippet]
        offset = max(offsets, default=(0, 0))[1]
        begin = max(0, min(offset-90, len(snippet)-420))
        snippet = snippet[begin:begin+420]
    return {"kind": "excerpt", "locator": locator, "excerpt": snippet}


class SourceText:
    def __init__(self, source):
        self.source = source
        self.pages = {page["number"]: page.get("text") or "" for page in source.get("pages", [])}
        self.segments = source.get("segments", [])
        self.by_page = defaultdict(list)
        for segment in self.segments:
            loc = segment.get("locator") or {}
            self.by_page[_page_of(loc)].append(segment)
        filename = source.get("filename", "").lower()
        self.paged = (source.get("location_type") in ("page", "image", "slide")
                      or filename.endswith((".ppt", ".pptx", ".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp")))
        self.page_key = "slide" if filename.endswith((".ppt", ".pptx")) or source.get("location_type") == "slide" else "page"

    def evidence(self, message, ranges):
        if self.paged and ranges:
            result = []
            numbers = set(self.pages) | {n for n in self.by_page if isinstance(n, int)}
            # Keep a cited page without extracted text visible as an explicit gap.
            numbers.update(n for bounds in ranges for n in bounds)
            for number in sorted(n for n in numbers if _within(n, ranges)):
                segments = self.by_page[number]
                clue = _clue(message, number)
                key, value = _segment_position(clue)
                if key in ("paragraph", "line"):
                    specific = [s for s in segments if s["locator"].get(key) == value]
                    result.extend(self.segment_quote(s) for s in specific)
                    if not specific:
                        result.append({"kind": "unavailable", "locator": {self.page_key: number, key: value}, "excerpt": ""})
                    continue
                if re.search(r"低置信|未返回置信度|low confidence", message, re.I):
                    low = [s for s in segments if (s.get("text") or "").strip()
                           and (s["locator"].get("ocr_confidence") is None
                                or s["locator"]["ocr_confidence"] < LOW_CONFIDENCE)]
                    if low:
                        result.extend(self.segment_quote(s) for s in low)
                        continue
                text = self.pages.get(number) or ""
                if not text.strip() and segments:
                    segment = max(segments, key=lambda s: _best_line(s.get("text") or "", clue)[0])
                    result.append(_text_excerpt(segment.get("text") or "", clue, self.locator(segment)))
                else:
                    result.append(_text_excerpt(text, clue, {self.page_key: number}))
            return result
        key, value = _segment_position(message)
        stamp = _TIME.search(message)
        if key:
            if key == "text_block" and self.source.get("location_type") == key:
                return [_text_excerpt(self.pages.get(value, ""), message, {key: value})]
        elif stamp:
            key, value = "timestamp", stamp[0]
        else:
            quotes = _QUOTED.findall(message)
            candidates = [s for s in self.segments if quotes and all(q in (s.get("text") or "") for q in quotes)]
            return [self.segment_quote(candidates[0])] if len(candidates) == 1 else []
        if key == "timestamp":
            candidates = [s for s in self.segments if _same_timestamp((s.get("locator") or {}).get(key), value)]
        else:
            candidates = [s for s in self.segments if (s.get("locator") or {}).get(key) == value]
        if len(candidates) > 1:
            return []
        return [self.segment_quote(s) for s in candidates] or [{"locator": {key: value}, "kind": "unavailable", "excerpt": ""}]

    def locator(self, segment):
        locator = dict(segment.get("locator", {}))
        if self.page_key == "slide" and locator.get("page"):
            locator["slide"] = locator.pop("page")
        elif not self.paged and locator.get("page"):
            locator["text_block"] = locator.pop("page")
        return locator

    def segment_quote(self, segment):
        excerpt = (segment.get("text") or "").strip()[:420]
        return {"locator": self.locator(segment), "excerpt": excerpt, "kind": "excerpt" if excerpt else "unavailable"}

    def quoted_page(self, clue):
        if not self.paged:
            return []
        quotes = _QUOTED.findall(clue)
        if not quotes:
            return []
        matches = [number for number, text in self.pages.items() if all(quote in text for quote in quotes)]
        return [[matches[0], matches[0]]] if len(matches) == 1 else []


def chapter_issues(chapter, sources):
    scope = {sid: sources[sid] for sid in chapter.get("source_ids", []) if sid in sources}
    indexes, issues, seen = {}, [], set()

    def add(message, source_id=None):
        if not isinstance(message, str):
            return
        mentioned = [sid for sid, src in scope.items() if src.get("filename") and src["filename"] in message]
        for sentence in _sentences(message):
            if not sentence or sentence.startswith("资料未完整处理：") or any(word in sentence for word in _GENERIC):
                continue
            matches = [sid for sid, src in scope.items() if src.get("filename") and src["filename"] in sentence]
            candidates = matches or mentioned or list(scope)
            quotes = _QUOTED.findall(sentence)
            if not source_id and not matches and len(candidates) > 1 and quotes:
                ranges = _ranges(sentence)
                matching_sources = []
                for candidate in candidates:
                    if candidate not in indexes:
                        indexes[candidate] = SourceText(scope[candidate])
                    index = indexes[candidate]
                    if ranges and not index.paged:
                        continue
                    texts = [text for n, text in index.pages.items() if not ranges or _within(n, ranges)]
                    texts.extend(s.get("text") or "" for s in index.segments
                                 if not ranges or _within(_page_of(s.get("locator") or {}), ranges))
                    if any(all(q in text for q in quotes) for text in texts):
                        matching_sources.append(candidate)
                if len(matching_sources) == 1:
                    candidates = matching_sources
            sid = source_id or (candidates[0] if len(candidates) == 1 else None)
            if (sid, sentence) in seen:
                continue
            seen.add((sid, sentence))
            filename = scope[sid].get("filename") if sid else None
            clue = sentence.replace(filename, "") if filename else sentence
            ranges = _ranges(clue)
            evidence = []
            if sid:
                if sid not in indexes:
                    indexes[sid] = SourceText(scope[sid])
                if not indexes[sid].paged:
                    ranges = []
                if not ranges:
                    ranges = indexes[sid].quoted_page(clue)
                evidence = indexes[sid].evidence(clue, ranges)
            issues.append({"source_id": sid, "filename": filename, "message": sentence,
                           "ranges": ranges, "evidence": evidence})

    for message in chapter.get("warnings", []):
        add(message)
    for sid, source in scope.items():
        for message in source.get("warnings", []):
            if isinstance(message, str) and (_PAGE.search(message) or _SEGMENT.search(message) or _TIME.search(message)
                                             or _QUOTED.search(message)):
                add(message, sid)
        if source.get("status") == "partial" and source.get("location_type") in ("page", "slide", "image"):
            blank = {p["number"] for p in source.get("pages", []) if not (p.get("text") or "").strip()}
            blank.difference_update(_page_of(s.get("locator") or {}) for s in source.get("segments", []) if s.get("text"))
            missing = sorted(n for n in blank if not any(issue["source_id"] == sid and _within(n, issue["ranges"]) for issue in issues))
            for _, group in groupby(enumerate(missing), key=lambda pair: pair[1] - pair[0]):
                numbers = [n for _, n in group]
                span = str(numbers[0]) if len(numbers) == 1 else f"{numbers[0]}–{numbers[-1]}"
                add(f"第{span}页未提取到文字，请查看原页。", sid)
    return issues


def details_at(issues, sid, page):
    if not sid or not isinstance(page, int):
        return []
    return [{**issue, "ranges": [[page, page]],
             "evidence": [e for e in issue["evidence"] if _page_of(e["locator"]) == page]}
            for issue in issues if issue["source_id"] == sid and _within(page, issue["ranges"])]


def _messages(issues):
    return list(dict.fromkeys(issue["message"] for issue in issues))


def notes_at(issues, sid, page):
    return _messages(details_at(issues, sid, page))


def attach_review_notes(chapter, sources):
    issues = chapter_issues(chapter, sources)
    chapter["summary_review_details"] = issues
    chapter["summary_review_notes"] = _messages(issues)
    def has_slide_card(issue):
        source = sources.get(issue["source_id"], {})
        return (source.get("filename", "").lower().endswith((".ppt", ".pptx"))
                and any(_within(p.get("number"), issue["ranges"]) for p in source.get("pages", [])))
    remaining = [issue for issue in issues if not has_slide_card(issue)]
    chapter["review_details"] = remaining
    chapter["review_notes"] = _messages(remaining)
    scope = {sid: sources[sid] for sid in chapter.get("source_ids", []) if sid in sources}
    attach_question_notes(chapter.get("questions", []), issues, scope)


_SUBLOCATION = ("timestamp", "text_block", "paragraph", "line")


def _matches_ref(evidence_loc, ref_loc):
    keys = [k for k in _SUBLOCATION if k in ref_loc and k in evidence_loc]
    return all(ref_loc[k] == evidence_loc[k] for k in keys) if keys else bool(_page_of(ref_loc))


def _ref_issues(issues, sid, loc):
    number = _page_of(loc)
    candidates = details_at(issues, sid, number) if number else [
        issue for issue in issues if sid and sid == issue["source_id"] and not issue["ranges"]]
    for item in candidates:
        evidence = [entry for entry in item["evidence"] if _matches_ref(entry["locator"], loc)]
        if evidence or (number and not item["evidence"]):
            yield {**item, "evidence": evidence}


def _direct_detail(source_text, ref, message, clue):
    """An explicitly flagged question can request original context even on a clean page."""
    loc = ref.get("locator") or {}
    number = _page_of(loc) if source_text.paged else None
    ranges = [[number, number]] if number else []
    if not number and not any(key in loc for key in _SUBLOCATION):
        return None
    if any(k in loc for k in ("paragraph", "timestamp", "line")):
        parts = source_text.by_page.get(number, []) if number else source_text.segments
        parts = [s for s in parts if all(source_text.locator(s).get(k) == loc[k] for k in _SUBLOCATION if k in loc)]
        evidence = [source_text.segment_quote(s) for s in parts]
        if not evidence:
            evidence = [{"kind": "unavailable", "locator": dict(loc), "excerpt": ""}]
    elif loc.get("text_block"):
        block = loc["text_block"]
        evidence = [_text_excerpt(source_text.pages.get(block, ""), clue, {"text_block": block})]
    else:
        evidence = source_text.evidence(clue, ranges)
    return {"message": message, "source_id": ref["source_id"], "filename": source_text.source.get("filename"),
            "ranges": ranges, "evidence": evidence}


def attach_question_notes(questions, issues, sources=None):
    indexes = {}
    for question in questions:
        stem_refs = list((question.get("question_source") or {}).get("refs") or [])
        source = question.get("source")
        if not stem_refs and isinstance(source, dict):
            stem_refs.append({"source_id": question.get("source_id"), "locator": source.get("locator", source)})
        answer_refs = question.get("answer_source_refs") or []
        found = []
        for scope, refs in (("answer", answer_refs), ("question", stem_refs)):
            direct = None
            if scope == "question" and question.get("requires_original_page"):
                direct = "原题引用图表或共用材料，请对照此处作答。"
            if (scope == "answer" and question.get("answer_status") in ("needs_review", "needs_support")
                    and question.get("answer_reference_precision") != "chapter"):
                direct = question.get("answer_note") or "请核对原资料中的答案依据。"
            for ref in refs:
                sid, loc = ref.get("source_id"), ref.get("locator") or {}
                candidates = list(_ref_issues(issues, sid, loc))
                if direct and sources and sid in sources:
                    if sid not in indexes:
                        indexes[sid] = SourceText(sources[sid])
                    item = _direct_detail(indexes[sid], ref, direct, question.get("question", ""))
                    if item:
                        candidates.append(item)
                for item in candidates:
                    if scope == "question" and item["evidence"]:
                        withheld = [entry for row in found if row["scope"] == "answer" and
                                    row["source_id"] == sid for entry in row["evidence"]]
                        remaining = [entry for entry in item["evidence"] if entry not in withheld]
                        if not remaining:
                            continue
                        item = {**item, "evidence": remaining}
                    if not any(all(row.get(k) == v for k, v in item.items()) for row in found):
                        found.append({**item, "scope": scope})
        if found:
            question["review_notes"] = _messages(found)
            question["review_details"] = found
