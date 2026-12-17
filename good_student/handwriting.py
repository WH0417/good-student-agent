"""Read handwritten images locally and keep visible priorities as candidates."""

from __future__ import annotations

from copy import deepcopy
from math import ceil, floor, isfinite
from pathlib import Path
import re
import unicodedata

from .ingest import stable_id
from .ocr import IMAGE_SUFFIXES
from .watermarks import is_stamp, needs_cleanup
from .storage import DataError


_ORIGIN = "handwritten_ocr"
_MARKER = r"(?:(?:考试|复习|课程)?重点(?:内容|知识点)?|必考(?:内容|知识点)?|IMPORTANT|EXAM FOCUS)"
_PREFIX = re.compile(
    rf"^\s*(?:\d+[.、)]\s*)?(?:[★☆⭐※]+\s*[:：]?\s*|"
    rf"[\[(【]\s*{_MARKER}\s*[\])】]\s*[:：]?\s*|{_MARKER}(?:\s*[:：]\s*|\s+|$))",
    re.IGNORECASE,
)
_SUFFIX = re.compile(rf"\s*[\[(【]\s*{_MARKER}\s*[\])】]\s*$", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-•·、]+\s*|\d+[.、)]\s*)")
_NEGATED = re.compile(r"^(?:不考|不会考|不是重点|不必掌握|取消|并非重点)")
_MOST_IMPORTANT = re.compile(r"(?:^|[，,。；;])\s*([^，,。；;]+?最重要)(?=$|[，,。；;])")
_DENIES_IMPORTANCE = re.compile(r"(?:不|非)(?:是|算|属于)?(?:很|最)重要")
_TRUNCATED = re.compile(r"[0-9]+\s*(?:章|节)?\s*最重(?=$|[.,，、。；;])")


def _title(text):
    return " ".join(text.strip(" \t:：★⭐☆※-、.。；;").split())[:160]


def _extract_candidates(source, whole_image_focus):
    results = []
    marked_page = None
    for segment in source.get("segments", []):
        quote = segment.get("text", "").strip()
        if not quote:
            continue
        line = unicodedata.normalize("NFKC", quote)
        locator = deepcopy(segment.get("locator") or {})
        page = locator.get("page")
        prefix = _PREFIX.match(line)
        suffix = _SUFFIX.search(line)
        most_important = _MOST_IMPORTANT.search(line)
        if prefix:
            content = line[prefix.end():]
            if not _title(content):
                marked_page = page
                continue
        elif suffix:
            content = line[:suffix.start()]
        elif most_important:
            content = most_important.group(1)
        elif whole_image_focus or (marked_page is not None and page == marked_page and _BULLET.match(line)):
            content = _BULLET.sub("", line, count=1)
        else:
            marked_page = None
            continue
        if prefix or suffix or most_important or page != marked_page:
            marked_page = None
        title = _title(content)
        if not title or not any(c.isalpha() for c in title) or _NEGATED.match(title) or _DENIES_IMPORTANCE.search(title):
            continue
        results.append({
            "id": stable_id("c_", _ORIGIN, source["id"], page, locator.get("paragraph"), quote),
            "origin": _ORIGIN,
            "source_id": source["id"],
            "locator": locator,
            "quote": quote,
            "topic_guess": title,
            "claim_type": "priority",
            "reason": "用户选为重点图片，需核对文字" if whole_image_focus else "图片有重点标记，需核对文字",
            "status": "pending",
        })
    return results


def _present(candidate, source):
    return {"id": candidate["id"], "title": candidate["topic_guess"],
            "text": candidate["quote"], "filename": source["filename"],
            "locator": deepcopy(candidate["locator"])}


def list_handwritten_candidates(state):
    """Return pending handwritten findings with source and review coordinates."""
    sources = state.get("sources", {})
    return [_present(item, sources[item["source_id"]]) for item in state.get("candidates", {}).values()
            if item.get("origin") == _ORIGIN and item.get("status") == "pending"
            and item.get("source_id") in sources]


def _recognition_box(box, dimensions):
    if not isinstance(box, list) or len(box) != 4:
        return None
    try:
        xs, ys = zip(*(tuple(float(axis) for axis in point) for point in box))
        if not all(isfinite(axis) for axis in (*xs, *ys)):
            return None
    except (TypeError, ValueError):
        return None
    x1, y1 = max(0, floor(min(xs))), max(0, floor(min(ys)))
    x2, y2 = min(dimensions[0], ceil(max(xs))), min(dimensions[1], ceil(max(ys)))
    if x2 - x1 < 30 or y2 - y1 < 12:
        return None
    return x1, y1, x2, y2


def _recheck_markers(service, cid, source, state, on_progress):
    """A bounded contrast pass on reading boxes with cut-off priority marks."""
    remembered = {(item["locator"].get("page"), item["locator"].get("paragraph"))
                  for item in state["candidates"].values()
                  if item.get("origin") == _ORIGIN and item.get("source_id") == source["id"]
                  and item.get("locator", {}).get("ocr_pass") == "annotation_crop"}
    suspect = [segment for segment in source.get("segments", [])
               if _TRUNCATED.search(unicodedata.normalize("NFKC", segment.get("text", "")))
               and segment.get("locator", {}).get("box")
               and (segment["locator"].get("page"), segment["locator"].get("paragraph")) not in remembered][:2]
    if not suspect:
        return []

    from PIL import Image, ImageOps
    from .ocr import _default_engine, normalize_result

    if on_progress:
        on_progress({"completed": 0, "total": len(suspect), "unit": "处", "phase": "核对手写重点"})

    image_path = service.store.contained(cid, source["stored_path"])
    work = service.store.contained(cid, "processing/" + source.get("archive_source_id", source["id"]))
    refined = []
    with Image.open(image_path) as image:
        engine = _default_engine(work)
        for index, segment in enumerate(suspect, 1):
            locator = segment["locator"]
            image.seek(locator.get("page", 1) - 1)
            box = _recognition_box(locator["box"], image.size)
            if box:
                with image.crop(box) as original:
                    factor = min(2, 1800 / original.width, 1200 / original.height)
                    crop = ImageOps.autocontrast(ImageOps.grayscale(original)).convert("RGB")
                    width, height = round(crop.width * factor), round(crop.height * factor)
                    with crop.resize((width, height)) as scaled:
                        rows = normalize_result(engine(scaled))
                    crop.close()
                    sx, sy = width / original.width, height / original.height
                for row in rows:
                    if (row["confidence"] or 0) < 0.75 or not row["box"] or is_stamp(row["text"]):
                        continue
                    refined.append({"text": row["text"], "locator": {
                        **locator, "ocr_pass": "annotation_crop", "ocr_confidence": row["confidence"],
                        "box": [[box[0] + x / sx, box[1] + y / sy] for x, y in row["box"]],
                    }})
            if on_progress:
                on_progress({"completed": index, "total": len(suspect), "unit": "处", "phase": "核对手写重点"})
    return _extract_candidates({"id": source["id"], "segments": refined}, False)


def process_handwritten_focus(service, cid, sid, on_progress=None, *, whole_image_focus=False):
    """Run local image OCR if needed, then propose reviewable focus entries."""
    if not isinstance(whole_image_focus, bool):
        raise DataError("请明确是否把整张图片标为重点")
    state = service.store.read(cid)
    source = state["sources"].get(sid)
    if not source or Path(source.get("stored_path", "")).suffix.lower() not in IMAGE_SUFFIXES:
        raise DataError("请先在当前课程归档需要识别手写重点的图片")

    reused_ocr = source.get("status") in ("complete", "partial") and bool(source.get("segments"))
    if reused_ocr and needs_cleanup(source):
        service.process_source(cid, sid, on_progress=on_progress, retry_missing_only=True)
        state = service.store.read(cid)
        source = state["sources"][sid]
    elif not reused_ocr:
        service.process_source(cid, sid, on_progress=on_progress)
        state = service.store.read(cid)
        source = state["sources"][sid]
    elif on_progress:
        pages = len(source.get("pages", [])) or 1
        on_progress({"completed": pages, "total": pages, "unit": "页", "phase": "资料识别"})

    extracted = _extract_candidates(source, whole_image_focus)
    if not whole_image_focus:
        extracted.extend(_recheck_markers(service, cid, source, state, on_progress))
    new_candidates = 0
    if any(item["id"] not in state["candidates"] for item in extracted):
        if on_progress:
            on_progress({"completed": 0, "total": 1, "unit": "步", "phase": "保存候选重点"})
        with service.store.transaction(cid) as saved:
            source = saved["sources"][sid]
            for item in extracted:
                if item["id"] not in saved["candidates"]:
                    saved["candidates"][item["id"]] = item
                    new_candidates += 1
            state = saved
    return {"source": service._source_metadata(source), "reused_ocr": reused_ocr,
            "new_candidates": new_candidates,
            "candidates": [item for item in list_handwritten_candidates(state)
                           if state["candidates"][item["id"]]["source_id"] == sid]}


def confirm_handwritten_focus(service, cid, candidate_id, title=None):
    """Record the user's confirmation, including any correction to OCR text."""
    if not isinstance(candidate_id, str):
        raise DataError("请选择需要核对的手写候选重点")
    candidate = service.store.read(cid)["candidates"].get(candidate_id)
    if not candidate or candidate.get("origin") != _ORIGIN:
        raise DataError("手写候选重点不存在或不属于当前课程")
    if title is not None and (not isinstance(title, str) or not title.strip() or len(title) > 160):
        raise DataError("重点标题需为 1 至 160 个字符")
    return service.confirm_focus(cid, candidate_id, title or candidate["topic_guess"], "用户核对并确认了图片重点")
