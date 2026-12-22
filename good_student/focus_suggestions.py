"""Derive review priorities from the locally organized course evidence."""
from __future__ import annotations

import re
from collections import Counter

from .focus import _hash, _title, topic_id
from .vendor.coach.text import tokenize


_NUMBERED_TITLE = re.compile(r"^(?:第\s*\d+\s*章|\d+(?:\.\d+)+(?:[.、])?)\s*")
_AMBIGUOUS_NOTE = re.compile(r"^\d+\s*(?:最重要|很重要|重要|重点|必考)?$")
_GENERIC_TITLE = re.compile(r"^(?:主要内容|目录|封面|大纲|本章小结|小结|总结|思考题|习题|练习|例题|示例|学习目标|参考答案)(?:[&和与、].*)?$")
_GENERIC_EXAMPLE = re.compile(r"^(?:典型|经典|章节|本章|综合)?(?:例题|例子|示例|例\s*\d+)(?:$|[\s（(：:])")
_CHAPTER_NUMBER = re.compile(r"^第\s*(\d+)\s*章")
_CHAPTER_MARK = re.compile(r"^(?:第\s*)?([0-9一二三四五六七八九十两]+)\s*章(?:节)?(?:最?重要|是?重点|必考|会考|全部|整体)?$")
_OVERVIEW_CHAPTERS = re.compile(r"第\s*(\d+(?:\s*[、，,–—-]\s*\d+)*)\s*章")
_SUPPORTED_SOURCE = {"material", "textbook", "course_focus", "scope", "exam_scope", "syllabus",
                     "exam", "exercise", "homework", "summary", "transcript", "audio"}


def _subject(value):
    return _title(_NUMBERED_TITLE.sub("", str(value or "")))


def _subject_key(title):
    return re.sub(r"\s+", "", title.casefold())


def _marked_chapter(title):
    match = _CHAPTER_MARK.fullmatch(_subject_key(title))
    if not match:
        return None
    number = match[1].replace("两", "二")
    if number.isascii():
        return int(number)
    digits = "〇一二三四五六七八九"
    if "十" in number:
        tens, units = number.split("十", 1)
        if tens in digits and units in digits:
            return (digits.index(tens) if tens else 1) * 10 + (digits.index(units) if units else 0)
    return digits.index(number) if len(number) == 1 and number in digits else None


def _references(state, refs, scope):
    result = []
    sources = state["sources"]
    for ref in refs:
        sid = ref.get("source_id")
        source = sources.get(sid, {})
        locator = ref.get("locator")
        if (sid not in scope or source.get("status") in ("pending", "failed")
                or source.get("in_exam_scope") is False or source.get("exam_scope") is False or not locator):
            continue
        row = {"source_id": sid, "filename": source.get("filename") or sid, "locator": locator}
        if row not in result:
            result.append(row)
    return result


def _explicit_recommendation_order(overview):
    order = {}
    for match in _OVERVIEW_CHAPTERS.finditer(overview):
        for part in re.split(r"\s*[、，,]\s*", match[1]):
            numbers = [int(n) for n in re.findall(r"\d+", part)]
            if len(numbers) == 2 and 0 < numbers[1] - numbers[0] <= 50:
                numbers = range(numbers[0], numbers[1] + 1)
            for number in numbers:
                order.setdefault(number, len(order))
    return order


def listed_focus(item):
    return (item.get("source_type") in ("user_designated", "agent_inferred")
            or item.get("source_type") == "teacher_explicit" and item.get("claim_type") == "exam_assured")


_WORDS = re.compile(r"[a-zA-Z][a-zA-Z0-9_+.-]*|[\u3400-\u9fff]+")
_COMMON = set("课件 课程 题目 问题 使用 分别 哪个 什么 进行 方法 步骤 如何 依据 示例 可以 执行 需要 检查 以下 用哪个".split())


def _terms(text):
    terms = set()
    for word in _WORDS.findall(str(text).lower()):
        if word.isascii():
            if len(word) > 1:
                terms.add(word)
        else:
            for n in (2, 3):
                terms.update(word[i:i+n] for i in range(len(word) - n + 1))
    return terms - _COMMON


def _source_pages(refs):
    return {(ref.get("source_id"), kind, value) for ref in refs
            for kind, value in (ref.get("locator") or {}).items()
            if kind in ("slide", "page", "text_block", "paragraph") and isinstance(value, int)}


class _QuestionBank:
    def __init__(self, state, bundle, scope):
        self.records = {}
        self.frequency = Counter()
        originals = (q for q in state.get("questions", {}).values() if q.get("origin") != "ai_generated")
        excluded = set(bundle.get('manifest', {}).get('excluded_question_ids', []))
        for q in [*bundle.get("practice", []), *originals]:
            qid = q.get("id")
            if not qid or qid in self.records or qid in excluded:
                continue
            sources = set(q.get("source_ids") or []) | {q.get("source_id")}
            refs = q.get("answer_source_refs") or q.get("source_refs") or []
            if not scope.intersection(sources | {r.get("source_id") for r in refs}):
                continue
            text = " ".join(str(q.get(k) or "") for k in ("question", "answer", "explanation"))
            terms = _terms(text)
            self.frequency.update(terms)
            self.records[qid] = (q, terms, _source_pages(refs))

    def matches(self, title, context="", refs=(), chapter_id=None, focus_id=None):
        title_key = _subject_key(title)
        terms = _terms(title + " " + context)
        pages = _source_pages(refs)
        matches = []
        for qid, (q, qterms, qpages) in self.records.items():
            direct = bool(focus_id and focus_id in (q.get("focus_ids") or []))
            name_match = bool(title_key and title_key in _subject_key(
                " ".join(str(q.get(k) or "") for k in ("question", "answer", "explanation"))))
            # An example belongs to its chapter. A shared file on its own is never a match.
            if chapter_id and q.get("chapter_id") != chapter_id and not direct:
                continue
            shared = [w for w in terms & qterms if self.frequency[w] <= max(3, len(self.records) * .2)]
            keywords = sum(1 for w in shared if w.isascii() or len(w) >= 3)
            overlap = len(pages & qpages)
            if (direct or name_match or overlap and (keywords or len(shared) >= 2)
                    or (not pages or not qpages) and keywords >= 2):
                rank = (direct, name_match, bool(overlap), keywords, len(shared), overlap)
                matches.append((rank, qid))
        return [qid for _, qid in sorted(matches, key=lambda row: row[0], reverse=True)[:5]]


def _example_refs(example, chapter_refs):
    if example.get("source_refs"):
        return example["source_refs"]
    # The source must be unambiguous before interpreting a page number in prose.
    if len({r["source_id"] for r in chapter_refs}) == 1:
        pages = set()
        for group in re.findall(r"第\s*([\d、,，\s–—\-至到]+)\s*页", str(example.get("solution") or "")):
            for start, end in re.findall(r"(\d+)(?:\s*[–—\-至到]\s*(\d+))?", group):
                first, last = int(start), int(end or start)
                if first <= last < first + 100:
                    pages.update(range(first, last + 1))
        if pages:
            return [r for r in chapter_refs if any(r["locator"].get(k) in pages for k in ("slide", "page"))]
    return chapter_refs if len(chapter_refs) == 1 else []


def _steps(solution):
    text = str(solution or "").strip()
    if not text:
        return []
    text = re.sub(r"(?:依据|参见)第[\d、,，\s–—\-至到]+页[。.]?$", "", text)
    return [s.strip() for s in re.split(r"[①②③④⑤⑥⑦⑧⑨⑩]|\n+", text) if s.strip()]


def _file_refs(refs):
    return [{"source_id": sid, "filename": name} for sid, name in
            dict.fromkeys((r["source_id"], r["filename"]) for r in refs)]


def _question_title(q):
    return re.sub(r"^(基础|应用|综合)[｜|：:]\s*", "", str(q.get("question") or "")).strip()


_TECH_TERM = re.compile(r"/(?:[\w.-]+/?)+|(?<![\w-])-\w+|[A-Za-z][A-Za-z0-9_.+-]*", re.ASCII)
_TASK_TITLE = (
    (r"^(?:如何|怎样|怎么)?(?:区分|辨别)(.{2,25})$", "区分{}"),
    (r"^(.{1,22}(?:和|与|、).{1,22}?)(?:有何|有什么|的)(?:区别|差异|不同)", "区分{}"),
    (r"^(?:用)?(?:哪个|什么|哪条)命令(?:来)?(.{3,23})$", "{}"),
    (r"^(.{2,25}?)分别(?:做什么|表示什么|指定什么|对应什么|指什么)", "区分{}"),
    (r"^(.{2,25}?)的(?:作用|职责)(?:是什么|是|如何)", "说明{}的作用"),
    (r"^(.{2,22}?)(?:各承担|各负责|各用在|分别属于|各归哪)", "区分{}的用途"),
    (r"^(.{2,20}?)(?:分为哪|有哪些|包括哪|列出哪)", "归纳{}"),
    (r"^(.{2,20}?)属于哪层", "判断{}的所属层次"),
)


def _task_title(q, evidence, state):
    canonical = state.get("questions", {}).get(q.get("id"), {})
    authored = str(q.get("focus_title") or canonical.get("focus_title") or q.get("topic_title") or "").strip()
    if 1 < len(authored) <= 48:
        return authored
    prompt = re.sub(r"^(?:在)?课件(?:中|将|的|列出的)?\s*", "", _question_title(q))
    clause = re.split(r"[？?。]", prompt, maxsplit=1)[0].strip()
    for pattern, form in _TASK_TITLE:
        if match := re.search(pattern, clause):
            return form.format(match[1].strip(" ，,"))
    headings = []
    context = _terms(str(q.get("answer") or "") + " " + str(q.get("explanation") or ""))
    for ref in evidence:
        loc = ref.get("locator") or {}
        number = loc.get("slide") or loc.get("page")
        if not isinstance(number, int):
            continue
        source = state["sources"].get(ref.get("source_id"), {})
        page = next((p for p in source.get("pages", []) if p.get("number") == number), {})
        lines = (page.get("text") or "").strip().splitlines()
        context.update(_terms(page.get("text") or ""))
        title = _subject(lines[0]) if lines else ""
        if 1 < len(title) <= 26 and not _GENERIC_TITLE.fullmatch(title) and not re.search(r"[。？！?]|第\d+章|范例|例题", title):
            headings.append(title)
    tech = list(dict.fromkeys(_TECH_TERM.findall(clause)))
    tech = [word for word in tech if len(word) > 1 and tokenize(word)]
    # Keep the concepts supported by this question and its actual sources.
    # A course-wide label is still useful when it is the subject of the task.
    supported = [word for word in tech if word.lower() in context]
    course_terms = _terms(state.get('course', {}).get('name', ''))
    tech = [word for word in supported if word.lower() not in course_terms] or supported or tech
    if headings:
        shared = _terms(prompt + " " + str(q.get("answer") or ""))
        title = max(headings, key=lambda value: len(_terms(value) & shared))
        extras = [word for word in tech if word.casefold() not in title.casefold()]
        return title + (" · " + "、".join(extras[:3]) if extras else "")
    if tech:
        return "应用 " + "、".join(tech[:3])
    fragments = re.split(r"[，,；;：:（）()]|(?:是什么|如何|为什么|怎样|应当|应该|哪个|哪项|采取|选择)", clause)
    return next((part.strip() for part in fragments if 3 <= len(part.strip()) <= 20
                 and part.strip() != clause and not _GENERIC_TITLE.fullmatch(part.strip())), "")


def _chapter_candidates(state, bundle, scope, bank):
    order = _explicit_recommendation_order(bundle.get("overview") or "")
    for index, chapter in enumerate(bundle.get("chapters", [])):
        chapter_title = chapter.get("title") or ""
        refs = _references(state, chapter.get("source_refs", []), scope)
        if not refs:
            continue
        number = _CHAPTER_NUMBER.match(chapter_title)
        position = order.get(int(number[1]), len(order) + index) if number else len(order) + index
        covered = set()
        for example in chapter.get("examples", []):
            if not isinstance(example, dict):
                continue
            title = _subject(example.get("title"))
            steps = _steps(example.get("solution"))
            prompt = str(example.get("question") or "")
            if not steps:
                continue
            evidence = _references(state, _example_refs(example, refs), scope)
            if not title or _GENERIC_EXAMPLE.match(title) or _GENERIC_TITLE.fullmatch(title) or title == _subject(chapter_title):
                title = _task_title({"question": prompt, "answer": example["solution"]}, evidence, state)
            if not title:
                continue
            ids = bank.matches(title, " ".join([prompt, *steps]), evidence, chapter["id"])
            if not ids and bank.records:
                continue
            reason = f"章节例题 · {chapter_title}"
            yield ((0, position), title, reason, evidence or _file_refs(refs), ids, steps, prompt if prompt != title else "")
            covered.update(ids)
        for q in chapter.get("questions", []):
            if (q.get("id") in covered or q.get("id") not in bank.records or not q.get("answer")
                    or not q.get("explanation") or q.get("answer_status") == "needs_review"):
                continue
            evidence = _references(state, q.get("answer_source_refs") or q.get("source_refs") or [], scope)
            if not evidence:
                continue
            title = _task_title(q, evidence, state)
            if not title:
                continue
            ids = bank.matches(title, _question_title(q) + " " + str(q["explanation"]), evidence, chapter["id"])
            ids = list(dict.fromkeys([q["id"], *ids]))
            yield ((0, position), title, chapter_title, evidence, ids, _steps(q["explanation"]), _question_title(q))
            covered.add(q["id"])


def _material_candidates(state, scope, bank):
    sources = state["sources"]
    for topic in state["topics"].values():
        title = _subject(topic.get("title"))
        text = str(topic.get("text") or "")
        if (not 1 <= len(title) <= 65 or _GENERIC_TITLE.fullmatch(title) or _AMBIGUOUS_NOTE.fullmatch(title)
                or len(text.strip()) <= len(title) + 3 or topic.get("in_exam_scope") is False
                or topic.get("exam_scope") is False):
            continue
        refs = _references(state, topic.get("source_refs", []), scope)
        if not refs:
            continue
        ids = {r["source_id"] for r in refs}
        kinds = {sources[sid].get("kind") for sid in ids}
        versions = {sources[sid].get("sha256") or sid for sid in ids}
        repeated = len(versions)
        rank = (1, "course_focus" not in kinds, "exam" not in kinds, -repeated, -min(4, len(refs)), title.casefold())
        reason = (f"在 {repeated} 份资料中有相关内容，建议先复习。" if repeated > 1 else
                  "这部分有课程资料可供复习，适合作为自测起点。")
        ids = bank.matches(title, refs=refs)
        steps = next((_steps(bank.records[qid][0]["explanation"]) for qid in ids
                      if bank.records[qid][0].get("explanation")), [])
        yield (rank, title, reason, refs, ids, steps, "")


def _scope(state, bundle):
    scope = {sid for sid, source in state["sources"].items() if source.get("kind") in _SUPPORTED_SOURCE}
    if bundle:
        scope.intersection_update(bundle["manifest"]["source_ids"])
        scope.difference_update(bundle["manifest"].get("excluded_source_ids", []))
    return scope


def infer_focus(state, bundle=None, bank=None):
    """Build a stable shortlist without creating teacher claims or changing state."""
    focus = state["focus"]
    if any(item.get("status", "active") == "active"
           and listed_focus(item) and item.get("source_type") != "agent_inferred"
           and (title := _title(str(item.get("topic_title") or ""))) and not _AMBIGUOUS_NOTE.fullmatch(title)
           and _marked_chapter(title) is None
           for item in focus.values()):
        return {}
    scope = _scope(state, bundle)
    bank = bank or _QuestionBank(state, bundle or {}, scope)
    rows = list(_chapter_candidates(state, bundle or {}, scope, bank))
    if not rows and not (bundle or {}).get('manifest', {}).get('exam_exclusions'):
        rows = sorted(_material_candidates(state, scope, bank), key=lambda row: row[0])[:8]
    blocked = {_subject_key(title) for item in focus.values() if item.get("status", "active") != "active"
               and (title := _subject(item.get("topic_title")))}
    shortlist = {}
    for _, title, reason, refs, ids, steps, example in sorted(rows, key=lambda row: row[0]):
        key = _subject_key(title)
        if key not in shortlist:
            fid = "f_" + _hash("agent_inferred", key)
            shortlist[key] = {"id": fid, "topic_id": topic_id(title), "topic_title": title, "reason": reason,
                              "source_type": "agent_inferred", "claim_type": "review_suggestion",
                              "status": "active", "evidence": refs[:4], "question_ids": ids,
                              "method_steps": steps, "example_prompt": example}
        else:
            card = shortlist[key]
            card["question_ids"] = list(dict.fromkeys([*card["question_ids"], *ids]))
            for ref in refs:
                if ref not in card["evidence"] and len(card["evidence"]) < 6:
                    card["evidence"].append(ref)
    return {item["id"]: item for key, item in shortlist.items() if key not in blocked and item["id"] not in focus}


def focus_cards(state, bundle, existing):
    """Attach bank links and worked methods to current marks without changing historical packages."""
    bank = _QuestionBank(state, bundle or {}, _scope(state, bundle))
    cards = {}
    for source in existing:
        if source['id'] in (bundle or {}).get('manifest', {}).get('excluded_focus_ids', []):
            continue
        item = dict(source)
        cards[item["id"]] = item
        if not listed_focus(item) or item.get("status", "active") != "active":
            continue
        title = item.get("topic_title") or ""
        number = _marked_chapter(title)
        target = next((c for c in (bundle or {}).get("chapters", []) if
                       (m := _CHAPTER_NUMBER.match(c.get("title", "").strip())) and int(m[1]) == number), None)
        if target:
            parts = []
            for q in target.get("questions", []):
                if q.get("id") not in bank.records:
                    continue
                refs = q.get("answer_source_refs", [])
                ids = bank.matches(_question_title(q), str(q.get("explanation") or ""), refs, target["id"])
                parts.append({"topic_title": _task_title(q, refs, state) or _question_title(q),
                              "method_steps": _steps(q.get("explanation")),
                              "method_source_refs": refs, "question_ids": list(dict.fromkeys([q["id"], *ids]))})
            if parts:
                item["subpoints"] = parts
                item["question_ids"] = list(dict.fromkeys(qid for p in parts for qid in p["question_ids"]))
                continue
        refs = [r for r in item.get("evidence", []) if r.get("locator")]
        method = next((m for m in (bundle or {}).get("focus_methods", [])
                       if item["id"] in m.get("focus_ids", [])), {})
        ids = bank.matches(title, refs=refs, focus_id=item["id"])
        item["question_ids"] = ids
        item["method_steps"] = method.get("method_steps") or next(
            (_steps(bank.records[qid][0]["explanation"]) for qid in ids if bank.records[qid][0].get("explanation")), [])
        sample = method.get("example") or {}
        if isinstance(sample, dict):
            item["example_prompt"] = sample.get("question")
        if method.get("source_refs"):
            item["method_source_refs"] = method["source_refs"]
    cards.update(infer_focus(state, bundle, bank))
    return cards
