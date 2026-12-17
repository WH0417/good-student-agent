"""Remove confident stamp lines from study text, never from original page images."""
from collections import defaultdict
import math
import re
import unicodedata


FILTER_VERSION = 1
UNCERTAIN = "本页存在低置信或未返回置信度的文字，需核对原图"
LOW_CONFIDENCE = 0.75

# Always match the entire line. A lecture about digital watermarks, an example
# URL, or a sentence mentioning a scanner is still course material.
_STAMP = re.compile(
    r"(?:cs)?(?:扫描全能王|夸克扫描王|百度网盘扫描|全能扫描王|白描扫描|手机扫描王)"
    r"(?:创建|制作|扫描|生成|camscanner|扫描生成)?"
    r"|(?:cs|scanned(?:by|with|using)|createdwith|poweredby)?(?:camscanner|adobescan|tinyscanner)"
    r"|(?:https?://)?(?:www\.)?camscanner\.com/?"
    r"|(?:由|使用)(?:扫描全能王|夸克扫描王|camscanner)(?:创建|生成|扫描|扫描生成)"
    r"|(?:本(?:资料|课件|文件))?仅(?:供|限)(?:本校|校内|个人|内部|课堂|学生)?"
    r"(?:学习交流|教学交流|教学|学习|交流|参考|授课|培训)(?:之用|使用)?"
    r"(?:[,、。!;|/·-]?(?:请勿|严禁|禁止|不得)(?:外传|转发|传播|商用|用于商业用途|转载|复制)){0,3}"
    r"|(?:内部资料[,、。!;·-]?)?(?:严禁|请勿|禁止|不得)外传"
    r"|(?:仅供内部使用|内部教学资料)[,、。!;·-]?(?:严禁|请勿|禁止|不得)外传"
    r"|版权所有[,、。!;·-]?(?:侵权必究|禁止转载)"
    r"|(?:for(?:internal|educational|personal)useonly|donotdistribute)"
    r"|(?:请)?(?:关注|扫码关注|微信扫码关注)(?:微信)?公众号[:：]?[\w.-]{2,32}"
)
_ACCOUNT = re.compile(
    r"(?:微信(?:号|公众号)?|公众号|qq(?:群)?|下载用户):[\w.-]{3,32}"
    r"|(?:学号|用户id):[a-z0-9*_-]{6,24}"
    r"|[\u3400-\u9fff]{2,5}[-_·]?20\d{7,14}"
)
_INSTITUTION = re.compile(r"[\w.-]{2,24}(?:大学|学院|学校|出版社|教育|网校|文库)(?:内部资料|专用)?")


def _key(text):
    if not text or len(text) > 140:
        return ""
    value = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[\s\u200b\ufeff]+", "", value).strip(".,!。·-_|©")


def is_stamp(text):
    return bool(_STAMP.fullmatch(_key(text)))


def _diagonal(box):
    """Use actual OCR quadrilaterals; never infer angle from text alone."""
    if not box:
        return False
    try:
        (x, y), (x2, y2) = box[:2]
        return 15 <= math.degrees(math.atan2(abs(y2 - y), abs(x2 - x))) <= 65
    except (TypeError, ValueError, OverflowError):
        return False


def _marked_lines(segments):
    diagonal = defaultdict(list)
    accounts = defaultdict(list)
    upright_pages = set()
    for index, segment in enumerate(segments):
        locator = segment.get("locator", {})
        page = locator.get("page")
        key = _key(segment.get("text"))
        if page is None:
            continue
        if _STAMP.fullmatch(key):
            yield index
        elif _ACCOUNT.fullmatch(key):
            accounts[key].append(index)
        elif _diagonal(locator.get("box")):
            if len(key) >= 4:
                diagonal[key].append(index)
        else:
            upright_pages.add(page)
    # An account alone is ambiguous (e.g. a form in a programming lesson).
    for indices in accounts.values():
        if (len({segments[i]["locator"]["page"] for i in indices}) >= 2
                or any(segments[i]["locator"]["page"] in upright_pages
                       and _diagonal(segments[i]["locator"].get("box")) for i in indices)):
            yield from indices
    # Require contrasting upright content and repeated slanted text. A scan
    # of a rotated worksheet, recurring chapter headings and small diagram
    # labels should not be mistaken for a tiled watermark.
    for key, indices in diagonal.items():
        locations = set()
        matches = []
        for i in indices:
            loc = segments[i]["locator"]
            if loc["page"] in upright_pages:
                locations.add((loc["page"], *loc["box"][0]))
                matches.append(i)
        if (len(locations) >= 3 and len(key) >= 6) or (len(locations) >= 2 and _INSTITUTION.fullmatch(key)):
            yield from matches


def is_legacy_ocr(source):
    proc = source.get("processing") or {}
    return (proc.get("engine") == "rapidocr" and proc.get("watermark_filter") != FILTER_VERSION
            and bool(source.get("page_results")))


def needs_cleanup(source):
    """Avoid scheduling extra media jobs for old documents with no marks."""
    return is_legacy_ocr(source) and (
        "segments" not in source or next(_marked_lines(source["segments"]), None) is not None)


def clean_document(result):
    """Filter after raw checkpoints are written, preserving original line locators."""
    segments = result["segments"]
    marked = set(_marked_lines(segments))
    processing = result["processing"]
    processing.update(watermark_filter=FILTER_VERSION, watermark_lines=len(marked))
    if not marked:
        return

    removed = defaultdict(int)
    by_page = defaultdict(list)
    for i, segment in enumerate(segments):
        number = segment["locator"]["page"]
        if i in marked:
            removed[number] += 1
        else:
            by_page[number].append(segment)
    result["segments"] = [s for i, s in enumerate(segments) if i not in marked]
    for page in result["pages"]:
        if page["number"] in removed:
            page["text"] = "\n".join(s["text"] for s in by_page[page["number"]])

    obsolete = set()
    for record in result["page_results"]:
        number = record["page"]
        if number not in removed:
            continue
        kept = by_page[number]
        record.update(line_count=len(kept), watermark_count=removed[number])
        warnings = record.setdefault("warnings", [])
        if UNCERTAIN in warnings and all((s["locator"].get("ocr_confidence") or 0) >= LOW_CONFIDENCE for s in kept):
            warnings.remove(UNCERTAIN)
            obsolete.add(f"第 {number} 页：{UNCERTAIN}")
            if not warnings and record["status"] == "partial":
                record["status"] = "complete"
        if not kept:
            record["status"] = "partial"
            message = "本页仅识别到水印，请核对原页"
            warnings.append(message)
            result["warnings"].append(f"第 {number} 页：{message}")
    result["warnings"] = [w for w in result["warnings"] if w not in obsolete]
    processing["complete_pages"] = [p["page"] for p in result["page_results"] if p["status"] == "complete"]
    result["status"] = "complete" if len(processing["complete_pages"]) == len(result["page_results"]) else "partial"
