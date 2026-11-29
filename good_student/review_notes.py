"""Route specific extraction uncertainties to the material they describe."""
import re


_PAGE = re.compile(r"第\s*(\d+(?:\s*(?:[、,，]|[-–—~～至到])\s*\d+)*)\s*页")
_GENERIC = (
    "原图和可能以图像保存的公式仍须结合原件核对",
    "已读取旧版课件的当前幻灯片文本，图示仍需结合原件核对",
)


def _ranges(text):
    spans = []
    for match in _PAGE.finditer(text):
        for part in re.split(r"[、,，]", match[1]):
            bounds = [int(n) for n in re.findall(r"\d+", part)]
            spans.append((min(bounds), max(bounds)))
    return spans


def chapter_issues(chapter, sources):
    """Keep unlocated notes at chapter level. A page number alone cannot identify a deck."""
    scope = {sid: sources[sid] for sid in chapter.get("source_ids", []) if sid in sources}
    issues = []

    def add(message, source_id=None):
        if not isinstance(message, str):
            return
        for sentence in re.split(r"(?<=[。！？])\s*", message):
            sentence = sentence.strip()
            if not sentence or sentence.startswith("资料未完整处理：") or any(word in sentence for word in _GENERIC):
                continue
            matches = [sid for sid, source in scope.items() if source.get("filename") and source["filename"] in sentence]
            candidates = matches or list(scope)
            sid = source_id or (candidates[0] if len(candidates) == 1 else None)
            issue = (sid, _ranges(sentence), sentence)
            if issue not in issues:
                issues.append(issue)

    for message in chapter.get("warnings", []):
        add(message)
    for sid, source in scope.items():
        for message in source.get("warnings", []):
            # File-wide ingestion status is already shown in the materials inventory.
            if isinstance(message, str) and _PAGE.search(message):
                add(message, sid)
    return issues


def notes_at(issues, sid, page):
    if not isinstance(page, int) or not sid:
        return []
    return [text for source_id, spans, text in issues
            if sid == source_id and any(lo <= page <= hi for lo, hi in spans)]


def attach_review_notes(chapter, sources):
    issues = chapter_issues(chapter, sources)
    chapter["summary_review_notes"] = list(dict.fromkeys(text for _, _, text in issues))
    # A PDF or an unidentified file has no PPT page card to carry its note.
    def has_slide_card(sid, spans):
        source = sources.get(sid, {})
        if not spans or not source.get("filename", "").lower().endswith((".ppt", ".pptx")):
            return False
        numbers = [page.get("number") for page in source.get("pages", [])]
        return any(isinstance(n, int) and lo <= n <= hi for n in numbers for lo, hi in spans)

    chapter["review_notes"] = [text for sid, spans, text in issues if not has_slide_card(sid, spans)]
    attach_question_notes(chapter.get("questions", []), issues)


def attach_question_notes(questions, issues):
    for question in questions:
        provenance = question.get("question_source") or {}
        refs = list(question.get("answer_source_refs") or []) + list(provenance.get("refs") or [])
        source = question.get("source")
        if isinstance(source, dict):
            refs.append({"source_id": question.get("source_id"), "locator": source.get("locator", source)})
        notes = []
        for ref in refs:
            locator = ref.get("locator") or {}
            notes.extend(notes_at(issues, ref.get("source_id"), locator.get("slide") or locator.get("page")))
        if notes:
            question["review_notes"] = list(dict.fromkeys(notes))
