"""Validated lecture/code additions and immutable, source-scoped package forks."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import re

from .exam import _names_topic, question_evidence, validate_question_links
from .focus import topic_id
from .packages import _atomic_text, _flag_visible_answer, _position, _sources
from .storage import DataError, atomic_json, file_lock, now


SUPPLEMENT_KINDS = frozenset(("code", "classroom", "transcript", "summary", "audio"))


def _revision_key(source):
    if source.get("kind") != "code":
        return None
    return source.get("code_key") or source["filename"].casefold()


def _revisions(sources, old_ids, new_ids):
    by_key = {_revision_key(sources[sid]): sid for sid in new_ids if _revision_key(sources[sid])}
    return {sid: by_key[_revision_key(sources[sid])] for sid in old_ids
            if sid not in new_ids and _revision_key(sources[sid]) in by_key}


def merge_sources(base_manifest, source_ids, state):
    """An appended code revision supersedes the same logical file in this build only."""
    sources = state["sources"]
    incoming = list(dict.fromkeys(source_ids))
    if any(sid not in sources for sid in incoming):
        raise DataError("选择的资料不属于当前课程")
    old = base_manifest.get("source_ids", []) if base_manifest else []
    preferred = {}
    for sid in [*old, *incoming]:
        key = _revision_key(sources[sid])
        if key:
            preferred[key] = sid
    return [sid for sid in dict.fromkeys([*old, *incoming])
            if preferred.get(_revision_key(sources[sid]), sid) == sid]


def incremental_base(packages, cid, source_ids, settings):
    """A fully written course with legacy slide warnings can still receive a supplement."""
    state = packages.store.read(cid)
    records = state["sources"]
    selected = set(source_ids)
    if not selected or not selected.issubset(records):
        return None
    base = packages.selected_manifest(cid, preview=True)
    if (not base or not base.get("published_at") or base["status"] not in ("complete", "partial")
            or not base.get("overview_ready") or base.get("comparisons_ready") is False
            or not base["chapters"] or any(p["status"] != "complete" for p in base["chapters"])):
        return None
    if (settings.get("exam_exclusions", "") != base.get("exam_exclusions", "")
            or (settings.get("study_locale") and settings["study_locale"] != base.get("study_locale", "zh-CN"))):
        return None
    if any(row.get("sha256") != records.get(row["id"], {}).get("sha256") for row in base["input_sources"]):
        return None
    def primary(ids):
        return {sid for sid in ids if records[sid]["kind"] not in SUPPLEMENT_KINDS}
    main = primary(selected)
    if main == selected or (main and main != primary(base["source_ids"])):
        return None
    return base


def _read_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        if default is not None:
            return default
        raise DataError(f"复习包缺少 {path.name}") from exc
    except (OSError, ValueError) as exc:
        raise DataError(f"无法读取复习包中的 {path.name}") from exc


def _topics(bundle):
    return [topic.strip() for topic in (bundle or {}).get("classroom", {}).get("excluded_topics", [])
            if isinstance(topic, str) and topic.strip()]


def filter_questions(questions, bundle):
    """Apply confirmed scope changes to study practice, never to the stored past paper."""
    topics = _topics(bundle)
    if not topics:
        return questions
    def excluded(q):
        title = "\n".join(str(q.get(k) or "") for k in ("question", "focus_title", "chapter_title"))
        return any(_names_topic(title, topic) for topic in topics)
    return [q for q in questions if not excluded(q)]


def _key(title):
    return re.sub(r"\s+", "", title or "").casefold()


def filter_focus(cards, bundle):
    """Synthesize only confirmed, attributed marks. User deletions are tombstones."""
    supplement = (bundle or {}).get("classroom")
    if not supplement:
        return cards
    exclusions = _topics(bundle)
    unresolved = {_key(row["topic"]) for row in supplement.get("candidates", [])
                  if row.get("kind") in ("uncertain", "exclude", "priority")}
    explicit = {_key(row["topic"]) for row in supplement.get("items", [])
                if row.get("teacher_explicit") and row.get("claim_type") == "exam_assured"}
    pending = unresolved - explicit
    blocked = {_key(row.get("topic_title")) for row in cards.values()
               if row.get("status", "active") != "active"}
    scope = set(bundle["manifest"]["source_ids"])
    result = {}
    for fid, row in cards.items():
        title = row.get("topic_title", "")
        if row.get("status", "active") == "active" and row.get("source_type") != "user_designated":
            if any(_names_topic(title, topic) for topic in exclusions):
                continue
            if row.get("source_type") == "teacher_explicit":
                if _key(title) in pending:
                    continue
                evidence = [e for e in row.get("evidence", []) if e.get("source_id") in scope]
                if not evidence:
                    continue
                row = {**row, "evidence": evidence}
        result[fid] = dict(row)

    bank = {q["id"]: q for q in bundle.get("practice", [])}
    code = {i["id"]: i for i in supplement["items"] if i["kind"] == "code"}
    for item in supplement["items"]:
        title = item["topic"]
        key = _key(title)
        if not title or key in blocked:
            continue
        matches = [card for card in result.values() if _key(card.get("topic_title")) == key]
        direct = (item["kind"] == "priority" and item.get("claim_type") == "exam_assured"
                  and item.get("teacher_explicit") is True and key not in pending
                  and not any(_names_topic(title, topic) for topic in exclusions))
        if direct:
            # An existing explicit user selection takes precedence over inference.
            for card in list(matches):
                if card.get("source_type") == "agent_inferred":
                    matches.remove(card)
                    result.pop(card["id"])
            if not matches:
                fid = "f_" + sha256(("classroom:" + key).encode()).hexdigest()[:20]
                if fid in bundle["manifest"].get("excluded_focus_ids", []):
                    continue
                card = {"id": fid, "topic_id": topic_id(title), "topic_title": title, "status": "active",
                        "source_type": "teacher_explicit", "claim_type": "exam_assured",
                        "evidence": deepcopy(item["source_refs"]), "classroom_item_id": item["id"]}
                result[fid] = card
                matches = [card]
        if not matches:
            continue
        related = [*item.get("question_ids", [])]
        for identifier in item.get("code_ids", []):
            related.extend(code.get(identifier, {}).get("question_ids", []))
        related.extend(qid for qid, q in bank.items() if _names_topic(q["question"], title))
        for card in matches:
            if direct and card.get("source_type") == "teacher_explicit" and card.get("claim_type") != "exam_assured":
                card.update(claim_type="exam_assured", evidence=deepcopy(item["source_refs"]),
                            classroom_item_id=item["id"])
            ids = list(dict.fromkeys([*card.get("question_ids", []), *related]))
            card["question_ids"] = [qid for qid in ids if qid in bank]
            if not card.get("method_steps"):
                method = item.get("method_steps") or [step["label"] for step in item.get("steps", [])]
                if not method and card["question_ids"]:
                    method = [bank[card["question_ids"][0]]["explanation"]]
                card["method_steps"] = method
    return result


def _validate_items(packages, state, manifest, classroom):
    from .code_sources import code_excerpt
    permitted = set(manifest["source_ids"])
    chapters = {ch["id"] for ch in manifest["chapters"]}
    items = {}
    for candidate in classroom["candidates"]:
        if isinstance(candidate, dict) and candidate.get("kind") == "code" and not candidate.get("text"):
            candidate["text"] = candidate.get("reason") or candidate["topic"]
    for record in [*classroom["items"], *classroom["candidates"]]:
        if (not isinstance(record, dict) or not isinstance(record.get("id"), str)
                or not record["id"] or record["id"] in items or not record.get("topic")
                or not isinstance(record.get("text"), str) or not record["text"].strip()):
            raise DataError("课堂补充编号、主题或内容有误")
        refs = packages._check_refs(state, manifest, manifest, record.get("source_refs"))
        record["source_refs"] = refs
        items[record["id"]] = record
        if not set(record.get("chapter_ids", [])).issubset(chapters):
            raise DataError("课堂补充关联了当前复习包以外的章节")
        for page in record.get("page_refs", []):
            if (page.get("source_id") not in permitted or type(page.get("page")) is not int
                    or not any(p["number"] == page["page"] for p in state["sources"][page["source_id"]]["pages"])):
                raise DataError("课堂补充引用了无效的课件页")
        if record["kind"] == "code":
            source = state["sources"][refs[0]["source_id"]]
            if source["kind"] != "code":
                raise DataError("代码讲解须定位到代码文件")
            loc = refs[0]["locator"]
            record["snippet"] = code_excerpt(source, loc)
            record["language"] = record.get("language") or source.get("language") or "text"
            for step in record.get("steps", []):
                if (not isinstance(step, dict) or type(step.get("line")) is not int
                        or not loc["line"] <= step["line"] <= loc["line_end"]
                        or not all(isinstance(step.get(field), str) for field in ("label", "state"))):
                    raise DataError("静态推演步骤须有说明、状态及本片段内的行号")
    processed = set(classroom.get("processed_source_ids", []))
    processed.update(ref["source_id"] for row in items.values() for ref in row["source_refs"]
                     if state["sources"][ref["source_id"]]["kind"] in SUPPLEMENT_KINDS)
    if any(sid not in permitted or state["sources"][sid]["kind"] not in SUPPLEMENT_KINDS for sid in processed):
        raise DataError("课堂处理范围包含其他资料")
    classroom["processed_source_ids"] = sorted(processed)


def validate_practice(packages, cid, source_ids, report):
    """Validate a checkpoint before the lease advances. Chapter IDs may still change."""
    if not report.get("questions"):
        return
    payload = deepcopy(report)
    for question in payload["questions"]:
        question.pop("chapter_id", None)
    for item in payload["items"]:
        item["chapter_ids"] = []
    _prepare_practice(packages, packages.store.read(cid), {"source_ids": source_ids, "chapters": []}, payload)


def _prepare_practice(packages, state, manifest, classroom):
    by_id = {i["id"]: i for i in classroom["items"]}
    titles = {ch["id"]: ch["title"] for ch in manifest["chapters"]}
    seen = {qid for ch in manifest["chapters"] for qid in ch.get("question_ids", [])}
    saved = []
    for raw in classroom.get("questions", []):
        item = by_id.get(raw.get("item_id"))
        if not item:
            raise DataError("课堂练习必须关联已采用的课堂内容或代码片段")
        chapter_ids = item.get("chapter_ids", [])
        chapter_id = raw.get("chapter_id") or next(iter(chapter_ids), None)
        if chapter_id and chapter_id not in chapter_ids:
            raise DataError("课堂练习不属于对应章节")
        refs = deepcopy(item["source_refs"])
        additional = raw.get("answer_source_refs")
        if additional:
            additional = packages._check_refs(state, manifest, manifest, additional)
        for ref in additional or []:
            if not any(r["source_id"] == ref["source_id"] and r["locator"] == ref["locator"] for r in refs):
                refs.append(ref)
        refs = packages._check_refs(state, manifest, manifest, refs)
        sources = list(dict.fromkeys(r["source_id"] for r in refs))
        data = {k: raw[k] for k in ("question", "answer", "explanation", "options", "reference_ids",
                                    "points", "code_type", "tolerance") if k in raw}
        if not isinstance(data.get("reference_ids", []), list):
            raise DataError("课堂练习原题编号必须是列表")
        if any(not isinstance(ref, str) or ref not in state["questions"]
               or state["questions"][ref].get("origin") == "ai_generated"
               or state["questions"][ref].get("source_id") not in manifest["source_ids"]
               or ref in manifest.get("excluded_question_ids", []) for ref in data.get("reference_ids", [])):
            raise DataError("课堂练习引用的原题不在本次范围内")
        data.update(source_ids=sources, answer_source_refs=refs,
                    topic_ids=[t for t in item.get("topic_ids", []) if t in state["topics"]
                               and _sources(state["topics"][t]).intersection(sources)])
        question, _ = packages._prepare_question(state, manifest, manifest, data)
        question = packages._answer_evidence(state, manifest, manifest, question, data, refs)
        question.update(chapter_id=chapter_id, chapter_title=titles.get(chapter_id, "课堂补充"),
                        item_id=item["id"], focus_title=item["topic"], answer_origin="agent_generated")
        question["focus_ids"] = validate_question_links(dict(data, focus_ids=raw.get("focus_ids", [])), question,
                                                        state, manifest["source_ids"], manifest["source_ids"])
        question.update(question_evidence(question, state, manifest["source_ids"]))
        question = _flag_visible_answer(question)
        ids = item.setdefault("question_ids", [])
        if question["id"] not in ids:
            ids.append(question["id"])
        if question["id"] not in seen:
            saved.append(question)
            seen.add(question["id"])
    classroom["questions"] = saved


def _carry_questions(directory, classroom, manifest, state):
    previous = _read_json(directory / "classroom.json", {})
    old = {i["id"]: i for i in previous.get("items", [])}
    incoming = {i["id"]: i for i in classroom["items"]}
    provided = {q["item_id"] for q in classroom.get("questions", [])}
    scope = set(manifest["source_ids"]) - set(manifest.get("excluded_source_ids", []))
    seen = {qid for ch in manifest["chapters"] for qid in ch.get("question_ids", [])}
    seen.update(q["id"] for q in classroom["questions"])
    reused = []
    for q in previous.get("questions", []):
        item_id = q["item_id"]
        if item_id in provided or item_id not in incoming or item_id not in old:
            continue
        item = incoming[item_id]
        if item["kind"] == "code" and item["snippet"] != old[item_id]["snippet"]:
            continue
        if q["id"] not in state["questions"] or q["id"] in seen:
            continue
        seen.add(q["id"])
        stale_sources = set(q["source_ids"]).difference(scope)
        if stale_sources:
            if item["kind"] != "code" or stale_sources != {old[item_id]["source_refs"][0]["source_id"]}:
                continue
            q["source_id"] = item["source_refs"][0]["source_id"]
            q["source_ids"] = list(dict.fromkeys([q["source_id"], *(sid for sid in q["source_ids"] if sid in scope)]))
        q["chapter_id"] = next(iter(item.get("chapter_ids", [])), None)
        if q["chapter_id"]:
            q["chapter_title"] = next(c["title"] for c in manifest["chapters"] if c["id"] == q["chapter_id"])
        q["answer_source_refs"] = deepcopy(item["source_refs"]) + [
            ref for ref in q["answer_source_refs"] if ref["source_id"] in scope and ref not in old[item_id]["source_refs"]]
        ids = item.setdefault("question_ids", [])
        if q["id"] not in ids:
            ids.append(q["id"])
        reused.append(q)
    return reused


def _carry_temporary_chapters(packages, cid, previous, manifest, payload):
    """Retain anchored practice when a textbook replaces a provisional code index."""
    if not any(c.get("material_bindings") for c in manifest["chapters"]):
        return
    if any(c.get("material_bindings") for c in previous["chapters"]):
        return
    old = _read_json(packages._directory(cid, previous["id"]) / "classroom.json", {})
    old_items = {i["id"]: i for i in old.get("items", [])}
    titles = {c["id"]: c["title"] for c in manifest["chapters"]}
    transitions = {}
    by_source = {}
    for item in payload["items"]:
        if item["kind"] != "code" or item["id"] not in old_items:
            continue
        for old_id in old_items[item["id"]].get("chapter_ids", []):
            transitions.setdefault(old_id, set()).update(item.get("chapter_ids", []))
        by_source.setdefault(item["source_refs"][0]["source_id"], []).append(item)
    mapping = {old_id: next(iter(ids)) for old_id, ids in transitions.items() if len(ids) == 1}
    manifest["inherited_chapter_ids"] = mapping
    seen = {qid for ch in manifest["chapters"] for qid in ch.get("question_ids", [])}
    seen.update(q["id"] for q in payload["questions"])
    selected = set(manifest["source_ids"]) - set(manifest.get("excluded_source_ids", []))
    for plan in previous["chapters"]:
        if not by_source.keys() & set(plan["source_ids"]):
            continue
        chapter = packages._saved_chapter(cid, previous["id"], plan)
        for q in chapter["questions"]:
            if q["origin"] != "ai_generated" or q["id"] in seen or not _sources(q).issubset(selected):
                continue
            for ref in q.get("answer_source_refs", []):
                loc = ref["locator"]
                if "line" not in loc:
                    continue
                linked = [i for i in by_source.get(ref["source_id"], [])
                          if _covers(i["source_refs"][0]["locator"], loc)]
                if len(linked) != 1:
                    continue
                item = linked[0]
                target = mapping.get(plan["id"]) or next(iter(item.get("chapter_ids", [])), None)
                q.update(chapter_id=target, chapter_title=titles.get(target, "代码补充"), item_id=item["id"])
                payload["questions"].append(q)
                ids = item.setdefault("question_ids", [])
                if q["id"] not in ids:
                    ids.append(q["id"])
                seen.add(q["id"])
                break


def _covers(segment, loc):
    return (segment.get("cell") == loc.get("cell") and
            segment["line"] <= loc["line"] <= loc["line_end"] <= segment["line_end"])


def save_classroom(packages, cid, package_id, classroom):
    """Validate all supplement records before committing any derived artifacts."""
    with file_lock(packages._root(cid) / ".packages.lock"):
        state = packages.store.read(cid)
        manifest = packages._manifest(cid, package_id)
        if manifest["status"] == "complete":
            raise DataError("完整复习包已发布，请创建增量版本")
        payload = deepcopy(classroom)
        for k in ("items", "candidates", "questions", "excluded_topics"):
            if not isinstance(payload.setdefault(k, []), list):
                raise DataError("课堂记录结构有误")
        _validate_items(packages, state, manifest, payload)
        _prepare_practice(packages, state, manifest, payload)
        parents = manifest.get("inherited_package_ids")
        if parents:
            previous = packages._directory(cid, parents[0])
            old = packages._manifest(cid, parents[0])
            if (old.get("exam_exclusions", "") == manifest.get("exam_exclusions", "")
                    and old.get("study_locale", "zh-CN") == manifest.get("study_locale", "zh-CN")):
                payload["questions"].extend(_carry_questions(previous, payload, manifest, state))
                _carry_temporary_chapters(packages, cid, old, manifest, payload)
        directory = packages._directory(cid, package_id)
        manifest.update(classroom_ready=True, processed_source_ids=payload["processed_source_ids"], updated_at=now())
        atomic_json(directory / "classroom.json", payload)
        atomic_json(directory / "manifest.json", manifest)
        return payload


def attach_classroom(packages, cid, state, bundle):
    from .challenges import AnswerReviewManager
    from .classroom_flow import apply_decisions
    from .lesson_alignment import project_teaching

    manifest = bundle["manifest"]
    pid = manifest["id"]
    payload = _read_json(packages._directory(cid, pid) / "classroom.json")
    classroom = apply_decisions(payload, state)
    bundle["classroom"] = classroom
    chapters = {c["id"]: c for c in bundle["chapters"]}
    plans = {c["id"]: c for c in manifest["chapters"]}
    bank = {q["id"]: q for q in bundle["practice"]}
    reviews = AnswerReviewManager(packages.service) if (packages._directory(cid, pid) / "reviews").is_dir() else None
    additions = []
    for record in classroom["questions"]:
        if record["id"] in bank:
            continue
        q = reviews.overlay(cid, pid, record) if reviews else record
        if q.get("answer_review"):
            q["answer_source_refs"] = q["answer_review"]["source_refs"]
        q.update(question_evidence(q, state, manifest["source_ids"]))
        additions.append(q)
        bank[q["id"]] = q
        ch = q.get("chapter_id")
        if ch in chapters:
            chapters[ch]["questions"].append(q)
            plans[ch].setdefault("question_ids", []).append(q["id"])
            plans[ch]["question_count"] = len(chapters[ch]["questions"])
    classroom["questions"] = filter_questions(additions, bundle)
    bundle["practice"] = filter_questions(list(bank.values()), bundle)
    visible = {q["id"] for q in bundle["practice"]}
    for chapter in chapters.values():
        chapter["questions"] = [q for q in chapter["questions"] if q["id"] in visible]
    # Focus links are derived on read so retractions/confirmations take effect immediately.
    cards = filter_focus(state["focus"], bundle)
    for card in cards.values():
        if card.get("status", "active") != "active":
            continue
        for qid in card.get("question_ids", []):
            if qid in bank and card["id"] not in bank[qid]["focus_ids"]:
                bank[qid]["focus_ids"].append(card["id"])
    bundle["focus"] = [v for v in cards.values() if v.get("status", "active") == "active"]
    project_teaching(bundle, state)


def _remap_refs(refs, revisions, state):
    """Re-anchor unchanged code after edits above it. Never guess ambiguous positions."""
    from .code_sources import code_excerpt, code_text

    rewritten = []
    for ref in refs:
        old = ref.get("source_id")
        if old not in revisions:
            rewritten.append(ref)
            continue
        new = revisions[old]
        locator = ref["locator"]
        old_text = code_excerpt(state["sources"][old], locator)
        try:
            text = code_text(state["sources"][new], locator.get("cell"))
            lines = text.splitlines()
            expected = old_text.splitlines()
            n = len(expected)
            positions = [i for i in range(len(lines) - n + 1)
                         if lines[i] == expected[0] and lines[i:i+n] == expected] if n else []
            if len(positions) != 1:
                continue
            pos = positions[0]
            rewritten.append(dict(ref, source_id=new, filename=state["sources"][new]["filename"],
                                  locator={**locator, "line": pos + 1, "line_end": pos + n}))
        except DataError:
            continue
    return rewritten


def _remap_chapter(chapter, plan, revisions, state, classroom):
    plan["source_ids"] = list(dict.fromkeys(revisions.get(sid, sid) for sid in plan["source_ids"]))
    chapter["source_ids"] = plan["source_ids"]
    chapter["source_refs"] = _remap_refs(chapter["source_refs"], revisions, state)
    for method in chapter.get("focus_methods", []):
        method["source_refs"] = _remap_refs(method["source_refs"], revisions, state)
    chapter["focus_methods"] = [m for m in chapter.get("focus_methods", []) if m["source_refs"]]
    retained = []
    for q in chapter["questions"]:
        old = _sources(q).intersection(revisions)
        if old:
            evidence = q.get("answer_source_refs", [])
            updated = _remap_refs(evidence, revisions, state)
            if q["origin"] == "ai_generated" and (len(updated) < len(evidence) or not updated):
                continue
            q.update(answer_source_refs=updated, source_ids=[revisions.get(sid, sid) for sid in q["source_ids"]],
                     source_id=revisions.get(q.get("source_id"), q.get("source_id")))
        if q.get("explanation_source_refs"):
            q["explanation_source_refs"] = _remap_refs(q["explanation_source_refs"], revisions, state)
        retained.append(q)
    chapter["questions"] = retained
    plan["question_ids"] = [q["id"] for q in retained]
    if not chapter["source_refs"]:
        entries = [i for i in classroom["items"] if i["kind"] == "code" and plan["id"] in i.get("chapter_ids", [])]
        if not entries:
            raise DataError("代码修改后章节缺少有效的新依据，请重新整理相关知识点")
        chapter["source_refs"] = [i["source_refs"][0] for i in entries]
        chapter["summary"] = "\n".join(i.get("brief") or i["topic"] for i in entries)
        chapter["explanation"] = "\n\n".join(i["text"] for i in entries)
        chapter["pitfalls"] = [i["pitfall"] for i in entries if i.get("pitfall")]
        chapter["examples"] = [{"title": i["topic"], "question": i.get("conditions") or i["topic"],
                                "solution": i["text"]} for i in entries]


def _copy_history(packages, cid, previous, manifest, state, revisions):
    base = packages._directory(cid, previous["id"])
    target = packages._directory(cid, manifest["id"])
    events = _read_json(base / "comparison-updates.json", {})
    allowed = set(manifest["source_ids"])
    if events:
        for entry in events.values():
            for item in entry["comparisons"]:
                if revisions:
                    item["source_refs"] = _remap_refs(item["source_refs"], revisions, state)
            entry["comparisons"] = [i for i in entry["comparisons"]
                                    if i["source_refs"] and _sources(i).issubset(allowed)]
        atomic_json(target / "comparison-updates.json", events)
    for path in (base / "reviews").glob("*/*.json"):
        if (not re.fullmatch(r"[A-Za-z0-9_-]+", path.parent.name)
                or not re.fullmatch(r"current|review_[0-9a-f]{12}", path.stem)):
            continue
        record = _read_json(path)
        if path.stem != "current":
            record["package_id"] = manifest["id"]
            if revisions:
                record["source_refs"] = _remap_refs(record["source_refs"], revisions, state)
        atomic_json(target / "reviews" / path.parent.name / path.name, record)


def fork_package(packages, cid, job, base_manifest, classroom):
    """Create a private version first, switch the selected pointer only after validation."""
    if job["course_id"] != cid or not job.get("id"):
        raise DataError("增量任务与课程不一致")
    root = packages._root(cid)
    pid = "pkg_" + sha256(("classroom:" + cid + job["id"] + job.get("classroom_revision", "")).encode()).hexdigest()[:12]
    target = packages._directory(cid, pid)
    with file_lock(root / ".packages.lock"):
        if (target / "manifest.json").exists():
            previous = packages._manifest(cid, pid)
            if previous.get("job_id") != job["id"]:
                raise DataError("复习包编号冲突，请重新提交")
            if previous.get("published_at"):
                if not previous.get("inherited_package_ids"):
                    raise DataError("增量版本缺少原复习包")
                latest = packages.selected_manifest(cid, preview=True)
                if latest and latest["id"] == base_manifest["id"]:
                    if previous["status"] == "complete":
                        atomic_json(root / "current.json", {"package_id": pid, "updated_at": now()})
                    atomic_json(root / "latest.json", {"package_id": pid, "updated_at": now()})
                return previous
        latest = packages.selected_manifest(cid, preview=True)
        if not latest or latest["id"] != base_manifest["id"] or not latest.get("published_at"):
            raise DataError("原复习包已有新版本，请重新提交增量内容")
        state = packages.store.read(cid)
        ids = list(dict.fromkeys(job["source_ids"]))
        if not ids or any(sid not in state["sources"] for sid in ids):
            raise DataError("增量资料不属于当前课程")
        sources = state["sources"]
        frozen = {s["id"]: s["sha256"] for s in job.get("input_sources", [])}
        if frozen and any(sources[sid]["sha256"] != frozen.get(sid) for sid in ids):
            raise DataError("增量任务中的资料版本已变化")
        def primary(source_ids):
            return {sid for sid in source_ids if sources[sid]["kind"] not in SUPPLEMENT_KINDS}
        if primary(ids) != primary(latest["source_ids"]):
            raise DataError("主资料有变动，需按新目录整理")
        revisions = _revisions(sources, latest["source_ids"], ids)
        if set(latest["source_ids"]).difference(ids, revisions):
            raise DataError("增量整理缺少原资料")
        old = packages._directory(cid, latest["id"])
        manifest = deepcopy(latest)
        inherited = [latest["id"], *latest.get("inherited_package_ids", [])]
        manifest.update(id=pid, source_ids=ids, job_id=job["id"], status="building", input_sources=[
            {k: sources[sid].get(k) for k in ("id", "filename", "sha256", "status")} for sid in ids],
            inherited_package_ids=inherited, incremental_from=latest["id"], created_at=now(), updated_at=now(), warnings=[],
            mode=job.get("mode") or latest.get("mode"))
        for key in ("published_at", "review_only", "classroom_ready", "processed_source_ids"):
            manifest.pop(key, None)
        target.mkdir(parents=True, exist_ok=True)
        for name in ("overview.md", "mindmap.mmd"):
            _atomic_text(target / name, (old / name).read_text(encoding="utf-8"))
        for filename in ("mock_exam.json", "comparisons.json"):
            if (old / filename).exists():
                content = _read_json(old / filename)
                if revisions and filename == "comparisons.json":
                    for item in content:
                        item["source_refs"] = _remap_refs(item["source_refs"], revisions, state)
                    content = [item for item in content if item["source_refs"]]
                atomic_json(target / filename, content)
        for plan in manifest["chapters"]:
            chapter = packages._saved_chapter(cid, latest["id"], plan)
            if revisions and set(plan["source_ids"]).intersection(revisions):
                _remap_chapter(chapter, plan, revisions, state, classroom)
            atomic_json(packages._chapter_path(cid, pid, plan["id"]), chapter)
            _atomic_text(packages._chapter_path(cid, pid, plan["id"], "md"), packages._chapter_markdown(chapter))
        atomic_json(target / "focus.json", packages._current_focus(state, set(ids)))
        atomic_json(target / "manifest.json", manifest)
    save_classroom(packages, cid, pid, classroom)
    # Do not introduce any new gap when extending a complete book. Legacy partial
    # packages stay preview-only while their original source warnings still apply.
    return packages.publish(cid, pid, partial=base_manifest["status"] == "partial")


def publish_classroom(packages, cid, manifest):
    """Make new practice available for attempts, preserve verified prior chapter progress."""
    directory = packages._directory(cid, manifest["id"])
    payload = _read_json(directory / "classroom.json")
    state = packages.store.read(cid)
    changes = [q for q in payload["questions"] if q["id"] not in state["questions"] or
               q["answer_source_refs"] != state["questions"][q["id"]].get("answer_source_refs")]
    if changes:
        packages.service._save_generated_questions(cid, changes)
    parents = manifest.get("inherited_package_ids")
    if not parents:
        return
    base = packages._manifest(cid, parents[0])
    if manifest.get("incremental_from"):
        revisions = _revisions(state["sources"], base["source_ids"], manifest["source_ids"])
        _copy_history(packages, cid, base, manifest, state, revisions)
        return
    if not any(c.get("material_bindings") for c in manifest["chapters"]) or any(
            c.get("material_bindings") for c in base["chapters"]):
        return
    _copy_history(packages, cid, base, manifest, state, {})
    transitions = manifest.get("inherited_chapter_ids")
    if not transitions:
        return
    with packages.store.transaction(cid) as course:
        workbench = course.setdefault("workbench", {})
        reading = workbench.setdefault("reading", {})
        for previous_id, current_id in transitions.items():
            if previous_id not in reading:
                continue
            reading.setdefault(current_id, deepcopy(reading[previous_id]))
            if workbench.get("last_chapter") == previous_id:
                workbench["last_chapter"] = current_id


def classroom_markdown(package):
    """Only accepted supplements are exported. Preserve literal code and quoted evidence."""
    lines = ["# 课堂补充与代码讲解", ""]
    titles = {ch["id"]: ch["title"] for ch in package["manifest"]["chapters"]}
    for item in package["classroom"]["items"]:
        if item.get("alignment") == "unverified":
            continue
        lines.extend(["## " + item["topic"], ""])
        related = [titles[c] for c in item.get("chapter_ids", []) if c in titles]
        if related:
            lines.extend(["、".join(related), ""])
        if item["kind"] == "code":
            code = item["snippet"]
            fence = "`" * max(3, max((len(run) + 1 for run in re.findall(r"`+", code)), default=3))
            language = re.sub(r"[^\w+#-]", "", item.get("language", ""))
            lines.extend([fence + language, code.removesuffix("\n").removesuffix("\r"), fence, "", "### 静态推演", ""])
        lines.extend([item["text"], ""])
        if item.get("conditions"):
            lines.extend([item["conditions"], ""])
        for step in item.get("steps", []):
            lines.extend([f"- 第{step['line']}行　{step['label']}　`{step['state']}`"])
        if item.get("pitfall"):
            lines.extend(["", "### 易错点", "", item["pitfall"]])
        for ref in item["source_refs"]:
            lines.extend(["", f"- {ref['filename']} · {_position(ref['locator'])}"])
        lines.append("")
    return "\n".join(lines)

