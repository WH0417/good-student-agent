"""Application operations. Every operation receives an explicit course ID."""
from __future__ import annotations

from copy import deepcopy
from collections import defaultdict
import hashlib
import os
from pathlib import Path
import re
import tempfile
import uuid

from . import focus as focus_tools
from . import ingest
from .storage import DataError, Store, exam_exclusions_text, file_lock, now, score_settings
from .vendor.coach import index as index_tools
from .vendor.coach.text import pack


def _merge_ocr_retry(previous, result):
    from .watermarks import clean_document, needs_cleanup
    if needs_cleanup(previous):
        # Do not bring a legacy watermark back when preserving older readable
        # lines on pages that could not be re-read in this attempt.
        previous = deepcopy(previous)
        clean_document(previous)
    old_pages = {p['number']: p for p in previous.get('pages', [])}
    pages = {p['number']: p for p in result.get('pages', [])}
    old_records = {r.get('page', r.get('number')): r for r in previous.get('page_results', [])}
    records = {r.get('page', r.get('number')): r for r in result.get('page_results', [])}
    old_records.pop(None, None)
    records.pop(None, None)
    retained = set()
    for n, page in old_pages.items():
        old_text = (page.get('text') or '').strip()
        if not old_text:
            continue
        new_text = (pages.get(n, {}).get('text') or '').strip()
        new_incomplete = records.get(n, {}).get('status') in ('failed', 'pending', 'partial')
        lost_text = new_text != old_text and new_text in old_text
        if not new_text or new_incomplete and (old_records.get(n, {}).get('status') == 'complete' or lost_text):
            pages[n] = page
            retained.add(n)
    if not retained:
        return result
    pages = {**old_pages, **pages}
    # Keep selected text and its original OCR boxes, line numbers and confidence
    # together. Mark pages which could not be re-read for local verification.
    for n in retained:
        old = old_records.get(n, {})
        new = records.get(n, {})
        warnings = [*old.get('warnings', []), *new.get('warnings', []), '本次识别未能核实此页，已保留上次识别的正文。']
        records[n] = {**old, 'page': n, 'status': 'partial', 'warnings': list(dict.fromkeys(warnings))}
    records = {**old_records, **records}
    segments_by_page = defaultdict(list)
    for source, use_old in ((previous, True), (result, False)):
        for segment in source.get('segments', []):
            n = segment.get('locator', {}).get('page')
            if n is None and len(source.get('pages', [])) == 1:
                n = source['pages'][0]['number']
            if (n in retained) == use_old:
                segments_by_page[n].append(segment)
    segments = [seg for n in sorted(segments_by_page, key=lambda n: -1 if n is None else n)
                for seg in segments_by_page[n]]
    resolved = {n for n, record in records.items() if record.get('status') == 'complete'}
    processing = {**previous.get('processing', {}), **result.get('processing', {}),
                  'page_count': max(len(pages), len(records)), 'complete_pages': sorted(resolved),
                  'ocr_pages': sorted(n for n, record in records.items() if record.get('method') == 'ocr')}
    warnings = []
    for warning in previous.get('warnings', []):
        page = re.match(r'^第\s*(\d+)\s*页[：:]', warning)
        if not page or int(page[1]) not in resolved:
            warnings.append(warning)
    warnings.extend(result.get('warnings', []))
    warnings.extend(f'第 {n} 页：本次未能核实，已保留上次识别的正文。' for n in sorted(retained))
    return {**result, 'status': 'partial', 'pages': [pages[n] for n in sorted(pages)],
            'page_results': [records[n] for n in sorted(records)], 'segments': segments,
            'processing': processing, 'warnings': list(dict.fromkeys(warnings))}


def _merge_audio_retry(previous, result):
    old = previous.get('segments', [])
    if not old or result['status'] == 'complete':
        return result
    # An interrupted ASR run covers a prefix. Keep previously transcribed
    # intervals when a new partial prefix overlaps; accept new disjoint speech.
    new = result.get('segments', [])
    if len(new) >= len(old) and new[:len(old)] == old:
        return {**result, 'warnings': list(dict.fromkeys([*previous.get('warnings', []), *result.get('warnings', [])]))}
    intervals = sorted((s['locator']['start'], s['locator']['end']) for s in old
                       if all(k in s.get('locator', {}) for k in ('start', 'end')))
    segments = list(old)
    index = 0
    for segment in new:
        loc = segment.get('locator', {})
        if 'start' not in loc or 'end' not in loc:
            continue
        while index < len(intervals) and intervals[index][1] <= loc['start']:
            index += 1
        if index == len(intervals) or loc['end'] <= intervals[index][0]:
            # Preserve stored paragraph IDs for references to the previous run.
            segments.append({**segment, 'locator': {**loc, 'paragraph': len(segments) + 1}})
    segments.sort(key=lambda s: s.get('locator', {}).get('start', 0))
    ranges = [{k: s['locator'][k] for k in ('start', 'end')} for s in segments
              if all(k in s.get('locator', {}) for k in ('start', 'end'))]
    failed = result.get('failed_ranges') or previous.get('failed_ranges') or []
    end = max((r['end'] for r in ranges), default=0)
    missing = [{**r, 'start': max(r.get('start', 0), end)} for r in failed
               if r.get('end') is None or r['end'] > end]
    return {**result, 'status': 'partial', 'segments': segments, 'completed_ranges': ranges, 'failed_ranges': missing,
            'processing': {**previous.get('processing', {}), **result.get('processing', {})},
            'pages': [{'number': 1, 'text': '\n'.join(
                f"[{s['locator']['timestamp']}] {s['text']}" if s.get('locator', {}).get('timestamp') else s['text']
                for s in segments)}],
            'warnings': list(dict.fromkeys([*previous.get('warnings', []), *result.get('warnings', []),
                                          '本次转写未完成，已保留先前识别的语音片段。']))}


class StudentService:
    def __init__(self, data_dir):
        self.store = Store(data_dir)

    def _event(self, state, action, **details):
        state["events"].append({"action": action, "at": now(), **details})

    @staticmethod
    def _source_metadata(source):
        return {**{key: deepcopy(value) for key, value in source.items() if key not in ("pages", "segments")},
                "page_count": len(source.get("pages", [])), "segment_count": len(source.get("segments", [])),
                "readable_page_count": sum(bool(str(page.get("text") or "").strip()) for page in source.get("pages", []))}

    def _refresh(self, state, *, rebuild_questions=True):
        from .knowledge import build_knowledge
        from .practice import build_bank
        topics = build_knowledge(state["sources"], state["focus"])
        for key, old in state["topics"].items():
            if old.get("user_defined") and key not in topics:
                topics[key] = old
            elif key in topics:
                topics[key]["prerequisite_ids"] = old.get("prerequisite_ids", [])
        state["topics"] = topics
        if not rebuild_questions:
            return
        generated = {key: value for key, value in state["questions"].items()
                     if value.get("origin") == "ai_generated"}
        can_supply_questions = any(source["kind"] in ("exam", "exercise") and source.get("pages")
                                   and source["status"] in ("complete", "partial")
                                   for source in state["sources"].values())
        originals = build_bank(state["sources"]) if can_supply_questions else {}
        from .exam_review import refresh_bank
        state["questions"] = {**refresh_bank(state, originals), **generated}

    def _index_exams(self, state, ids):
        from .exam_review import recognize
        for sid in ids:
            source = state['sources'].get(sid)
            if source and source['kind'] == 'exam' and source['status'] in ('complete', 'partial'):
                recognize(self.store, state, sid)

    def _merge_focus(self, state, item):
        key = item["id"]
        existing = state["focus"].get(key)
        if existing:
            new_evidence = False
            for evidence in item["evidence"]:
                if evidence not in existing["evidence"]:
                    existing["evidence"].append(evidence)
                    new_evidence = True
            # Explicitly adding an already retracted user focus reactivates it.
            if item["source_type"] == "user_designated":
                existing["status"] = "active"
            elif new_evidence and existing["status"] == "retracted":
                existing["status"] = "conflicted"
            for field in ("candidate_context", "confirmed_candidate_id"):
                if field in item:
                    existing[field] = item[field]
            existing["updated_at"] = now()
        else:
            state["focus"][key] = {**item, "created_at": now(), "updated_at": now()}
        return state["focus"][key]

    def set_mode(self, course_id, mode, score_max=None, passing_score=None):
        if mode not in ("high", "pass"):
            raise DataError("模式应为 high 或 pass")
        with self.store.transaction(course_id) as state:
            course = state["course"]
            maximum, target = score_settings(
                course["score_max"] if score_max is None else score_max,
                course["passing_score"] if passing_score is None else passing_score)
            course.update(mode=mode, score_max=maximum, passing_score=target)
            self._event(state, "mode_changed", mode=mode, passing_score=target, score_max=maximum)
        return state["course"]

    def import_material(self, course_id, path, kind, *, speaker="unknown", lecture_id=None, lesson_name=None,
                        auto_process=True):
        result = self.import_materials(course_id, [(path, kind)], speaker=speaker,
                                       lecture_id=lecture_id, lesson_name=lesson_name)[0]
        source = result["source"]
        from .media_jobs import needs_recognition
        if auto_process and source.get("media_task") and needs_recognition(source):
            processed = self.process_source(course_id, source["id"], retry_missing_only=result["duplicate"])
            result.update(processed)
        return result

    def import_materials(self, course_id, entries, *, speaker="unknown", lecture_id=None, lesson_name=None):
        """Register files in bounded groups. OCR/ASR is scheduled separately by the caller."""
        if speaker not in ("teacher", "student", "unknown"):
            raise DataError("说话人应为 teacher、student 或 unknown")
        snapshot = self.store.read(course_id)
        if lecture_id and lecture_id not in snapshot["lectures"]:
            raise DataError("指定课次不存在或不属于当前课程")
        pending, new_ids, results = [], set(), []
        pending_bytes = 0

        def flush():
            nonlocal snapshot, pending_bytes
            if not pending:
                return
            # Reusing an archive must still honor a new explicit PDF role.
            if all((old := snapshot["sources"].get(source["id"])) is not None
                   and not self._import_updates(old, source) for source, _ in pending):
                results.extend(self._duplicate(snapshot["sources"][source["id"]], lecture_id)
                               for source, _ in pending)
            else:
                changed = False
                file_error = None
                with self.store.transaction(course_id, commit_if=lambda: changed) as state:
                    added = False
                    for source, raw in pending:
                        existing = state["sources"].get(source["id"])
                        try:
                            if existing is not None:
                                result = self._duplicate(existing, lecture_id)
                                defaults = self._import_updates(existing, source)
                                existing.update(defaults)
                                result['source'].update(defaults)
                                changed |= bool(defaults)
                            else:
                                self._archive_source(course_id, source, raw, state["sources"].values())
                        except (OSError, DataError) as exc:
                            file_error = exc
                            break
                        if existing is None:
                            result = self._add_source(state, source, speaker, lecture_id, lesson_name)
                            added = changed = True
                        results.append(result)
                    if added:
                        self._refresh(state)
                        self._index_exams(state, new_ids)
                snapshot = state
                if file_error:
                    raise file_error
            pending.clear()
            new_ids.clear()
            pending_bytes = 0

        for path, kind in entries:
            try:
                source, raw = ingest.identify(path, kind)
                sid = source["id"]
                if sid not in snapshot["sources"] and sid not in new_ids:
                    ingest.extract_content(path, source, raw)
                    new_ids.add(sid)
                    pending_bytes += len(raw)
                else:
                    raw = None
                pending.append((source, raw))
            except Exception:
                flush()  # Previously valid files remain available if a later file cannot be read.
                raise
            if pending_bytes >= 32 * 1024 * 1024 or len(pending) >= 64:
                flush()
        flush()
        return results

    @staticmethod
    def _import_updates(existing, source):
        updates = {}
        if source.get('media_task'):
            updates.update({key: source[key] for key in ("media_task", "location_type") if key not in existing})
        if source.get('pdf_role') and source['pdf_role'] != existing.get('pdf_role'):
            updates['pdf_role'] = source['pdf_role']
        return updates

    def set_pdf_role(self, course_id, sid, role):
        if not isinstance(sid, str) or role not in ('auto', 'book', 'slides'):
            raise DataError('PDF 资料类型无效。')
        with self.store.transaction(course_id) as state:
            source = state['sources'].get(sid)
            if not source or source['kind'] != 'material' or Path(source['filename']).suffix.lower() != '.pdf':
                raise DataError('请选择本课程已归档的 PDF 课件或教材。')
            if role == 'auto':
                source.pop('pdf_role', None)
            else:
                source['pdf_role'] = role
            return {'source_id': sid, 'pdf_role': role}

    def _duplicate(self, existing, lecture_id):
        if lecture_id and existing.get("lecture_id") != lecture_id:
            raise DataError("该资料已归属另一个课次，未重复创建或变更归属")
        return {"duplicate": True, "source": self._source_metadata(existing),
                "lecture_id": existing.get("lecture_id")}

    def _archive_source(self, course_id, source, raw, previous=()):
        from .archive_dedup import link_existing
        original = self.store.contained(course_id, source["stored_path"])
        if original.exists():
            if hashlib.sha256(original.read_bytes()).hexdigest() != source["sha256"]:
                raise DataError(f"原始资料归档存在内容冲突：{source['filename']}")
            return
        original.parent.mkdir(parents=True, exist_ok=True)
        if link_existing(self.store.course_dir(course_id), source, previous, original):
            return
        fd, name = tempfile.mkstemp(dir=original.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw)
            os.replace(temporary, original)
        finally:
            temporary.unlink(missing_ok=True)

    def _add_source(self, state, source, speaker, lecture_id, lesson_name):
        kind = source["kind"]
        if kind in ("audio", "transcript", "summary", "classroom") and lecture_id is None:
            from .classroom import lecture_key
            lecture_id = ingest.stable_id("lec_", lecture_key(source) or source["id"])
            state["lectures"].setdefault(lecture_id, {
                "id": lecture_id, "name": lesson_name or source["filename"],
                "source_ids": [], "status": source["status"], "summary": "",
                "summary_kind": "extractive_preview", "created_at": now(),
            })
        source.update(imported_at=now(), declared_speaker=speaker, lecture_id=lecture_id)
        state["sources"][source["id"]] = source
        if lecture_id:
            lecture = state["lectures"][lecture_id]
            lecture["source_ids"].append(source["id"])
            statuses = [state["sources"][sid]["status"] for sid in lecture["source_ids"]]
            lecture["status"] = "complete" if all(s == "complete" for s in statuses) else "partial"
            if lecture["summary_kind"] == "extractive_preview":
                lecture["summary"] = "\n\n".join(
                    ingest.extractive_summary(state["sources"][sid]) for sid in lecture["source_ids"])
            else:
                lecture["summary_stale"] = True
        formal, candidates = focus_tools.extract_focus(source["id"], source["segments"], kind, speaker)
        added = 0
        for item in formal:
            added += int(item["id"] not in state["focus"])
            self._merge_focus(state, item)
        for item in candidates:
            state["candidates"].setdefault(item["id"], item)
        # Negative scope updates are evidence about an existing claim,
        # never a new positive exam priority or a change to user priorities.
        for change in focus_tools.extract_scope_updates(source["id"], source["segments"], kind, speaker):
            for item in state["focus"].values():
                if item["topic_id"] == change["topic_id"] and item["source_type"] == "teacher_explicit":
                    item["status"] = "retracted" if change["action"] == "retract" else "conflicted"
                    item.setdefault("scope_changes", []).append(change)
                    item["updated_at"] = now()
                    self._event(state, "teacher_scope_updated", focus_id=item["id"], source_id=source["id"])
        state["next_task"] = "复核候选重点，分段阅读课堂记录并保存知识总结"
        self._event(state, "source_imported", source_id=source["id"], lecture_id=lecture_id)
        return {"duplicate": False, "source": self._source_metadata(source), "lecture_id": lecture_id,
                  "new_focus": added, "new_candidates": len(candidates),
                  "summary_kind": "extractive_preview" if lecture_id else None}

    def process_source(self, course_id, source_id, on_progress=None, *, retry_missing_only=False):
        """Run a long media operation outside the short course-state transaction."""
        snapshot = self.store.read(course_id)
        source = snapshot["sources"].get(source_id)
        if not source:
            raise DataError("资料不存在或不属于当前课程")
        task = source.get("media_task")
        if not task:
            suffix = Path(source.get("stored_path", "")).suffix.lower()
            task = "transcribe" if source.get("kind") == "audio" else "ocr" if suffix in ingest.IMAGES | {".pdf"} else None
        if task not in ("transcribe", "ocr"):
            raise DataError("该资料不需要录音转写或扫描识别")
        original = self.store.contained(course_id, source["stored_path"])
        work = self.store.contained(course_id, "processing/" + source.get('archive_source_id', source_id))
        work.mkdir(parents=True, exist_ok=True)
        last_progress = None

        def report(progress):
            nonlocal last_progress
            last_progress = progress
            on_progress(progress)

        with file_lock(work / ".processing.lock", timeout=1):
            if task == "transcribe":
                from .audio import transcribe_audio
                language = os.environ.get("GOOD_STUDENT_AUDIO_LANGUAGE", "zh")
                output = (transcribe_audio(original, work, language=language, on_progress=report)
                          if on_progress else transcribe_audio(original, work, language=language))
            else:
                from .ocr import clean_archived, process_document
                options = {'retry_missing_only': True} if retry_missing_only else {}
                if on_progress:
                    options['on_progress'] = report
                output = clean_archived(source) if retry_missing_only else None
                if output is None:
                    output = process_document(original, work, **options)
        if output.get("status") not in ("complete", "partial", "pending", "failed"):
            raise DataError("媒体处理器返回了无效状态，原资料仍已保存")
        if on_progress:
            on_progress({**(last_progress or {"completed": 1, "total": 1, "unit": "份"}),
                         "phase": "保存识别结果"})
        with self.store.transaction(course_id) as state:
            current = state["sources"][source_id]
            current["media_task"] = task
            output = (_merge_ocr_retry(current, output) if task == 'ocr' else _merge_audio_retry(current, output))
            for key in ("pages", "segments", "status", "warnings", "processing", "page_results", "completed_ranges", "failed_ranges"):
                if key in output:
                    current[key] = deepcopy(output[key])
            if task == "ocr" and current.get("processing", {}).get("watermark_lines"):
                # Retire only old automatic suggestions. Never touch confirmed user priorities.
                from .watermarks import is_stamp
                for item in state["candidates"].values():
                    if (item.get("origin") == "handwritten_ocr" and item.get("source_id") == source_id
                            and item.get("status") == "pending" and is_stamp(item.get("quote"))):
                        item["status"] = "filtered"
            current["processed_at"] = now()
            kind = "transcript" if task == "transcribe" else current["kind"]
            formal, candidates = focus_tools.extract_focus(source_id, current["segments"], kind,
                                                           current.get("declared_speaker", "unknown"))
            added = 0
            for item in formal:
                added += int(item["id"] not in state["focus"])
                self._merge_focus(state, item)
            for item in candidates:
                state["candidates"].setdefault(item["id"], item)
            for change in focus_tools.extract_scope_updates(source_id, current["segments"], kind,
                                                             current.get("declared_speaker", "unknown")):
                for item in state["focus"].values():
                    if item["topic_id"] == change["topic_id"] and item["source_type"] == "teacher_explicit":
                        item["status"] = "retracted" if change["action"] == "retract" else "conflicted"
                        if change not in item.setdefault("scope_changes", []):
                            item["scope_changes"].append(change)
            lecture_id = current.get("lecture_id")
            if lecture_id:
                lecture = state["lectures"][lecture_id]
                statuses = [state["sources"][sid]["status"] for sid in lecture["source_ids"]]
                lecture["status"] = "complete" if all(s == "complete" for s in statuses) else "partial"
                if lecture["summary_kind"] == "extractive_preview":
                    lecture["summary"] = "\n\n".join(ingest.extractive_summary(state["sources"][sid])
                                                      for sid in lecture["source_ids"])
                else:
                    lecture["summary_stale"] = True
            self._refresh(state)
            self._index_exams(state, [source_id])
            self._event(state, "media_processed", source_id=source_id, status=current["status"])
            result = {"source": self._source_metadata(current), "lecture_id": lecture_id,
                      "new_focus": added, "new_candidates": len(candidates)}
        return result

    def exam_sources(self, course_id, source_ids):
        """Create equivalent exam archives and reuse prior media recognition."""
        from .exam import exam_filename_kind, marked_exam_evidence

        if not isinstance(source_ids, list) or any(not isinstance(sid, str) for sid in source_ids):
            raise DataError('指定试卷应为已选资料的编号列表')
        if not source_ids:
            return {}
        mapping = {}
        changed = False
        with self.store.transaction(course_id, commit_if=lambda: changed) as state:
            for sid in dict.fromkeys(source_ids):
                source = state['sources'].get(sid)
                if not source:
                    raise DataError('指定试卷不属于当前课程')
                if source['kind'] == 'exam':
                    mapping[sid] = sid
                    continue
                suffix = Path(source['stored_path']).suffix.lower()
                if (source['kind'] in ('audio', 'transcript', 'summary', 'classroom', 'code')
                        or source['kind'] == 'solution' and exam_filename_kind(source['filename']) != 'exam'
                        and not marked_exam_evidence(source)
                        or suffix in ingest.AUDIO or suffix in ('.srt', '.vtt')):
                    raise DataError(f'该资料不能作为试卷：{source["filename"]}')
                original = self.store.contained(course_id, source['stored_path'])
                if not original.is_file():
                    raise DataError(f'试卷原档缺失：{source["filename"]}')
                exam_id = ingest.stable_id('src_', 'exam', source['sha256'])
                mapping[sid] = exam_id
                if exam_id not in state['sources']:
                    exam = deepcopy(source)
                    exam.update(id=exam_id, kind='exam', lecture_id=None, declared_speaker='unknown',
                                archive_source_id=source.get('archive_source_id', sid), imported_at=now())
                    state['sources'][exam_id] = exam
                    self._event(state, 'exam_source_saved', source_id=exam_id, archive_source_id=sid)
                    changed = True
            if changed:
                self._refresh(state)
                self._index_exams(state, mapping.values())
        return mapping

    def add_focus(self, course_id, title, note):
        item = focus_tools.make_user_focus(title, note)
        with self.store.transaction(course_id) as state:
            item = self._merge_focus(state, item)
            self._refresh(state, rebuild_questions=False)
            self._event(state, "user_focus_added", focus_id=item["id"])
        return item

    def confirm_focus(self, course_id, candidate_id, title, note):
        with self.store.transaction(course_id) as state:
            candidate = state["candidates"].get(candidate_id)
            if not candidate:
                raise DataError("候选重点不存在或不属于当前课程")
            item = focus_tools.make_user_focus(title, note, candidate)
            item = self._merge_focus(state, item)
            candidate.update(status="confirmed", confirmed_focus_id=item["id"])
            self._refresh(state, rebuild_questions=False)
            self._event(state, "candidate_confirmed_as_user_focus", candidate_id=candidate_id)
        return item

    def retract_focus(self, course_id, focus_id, reason, *, bundle=None, allow_inferred=False):
        if not isinstance(focus_id, str):
            raise DataError("重点编号无效")
        if not reason.strip():
            raise DataError("请记录撤回原因")
        with self.store.transaction(course_id) as state:
            item = state["focus"].get(focus_id)
            if not item and allow_inferred:
                from .focus_suggestions import focus_cards
                from .classroom_package import filter_focus
                cards = focus_cards(state, bundle, state["focus"].values())
                item = filter_focus(cards, bundle).get(focus_id)
                if item:
                    state["focus"][focus_id] = item
            if not item:
                raise DataError("重点不存在或不属于当前课程")
            item.update(status="retracted", retraction_reason=reason, updated_at=now())
            self._event(state, "focus_retracted", focus_id=focus_id, reason=reason)
        return item

    def save_summary(self, course_id, lecture_id, text, source_ids=None):
        if not text.strip():
            raise DataError("总结不能为空")
        with self.store.transaction(course_id) as state:
            lecture = state["lectures"].get(lecture_id)
            if not lecture:
                raise DataError("课次不存在或不属于当前课程")
            ids = source_ids or lecture["source_ids"]
            if not ids or any(sid not in lecture["source_ids"] for sid in ids):
                raise DataError("总结引用必须属于当前课次")
            if not any(state["sources"][sid]["segments"] for sid in ids):
                raise DataError("该课次尚无文本证据，不能根据未转写录音生成总结")
            lecture.update(summary=text, summary_kind="agent_summary", summary_source_ids=list(ids),
                           summary_stale=False, summary_updated_at=now())
            self._event(state, "summary_saved", lecture_id=lecture_id)
        return lecture

    def source_slice(self, course_id, source_id, start=0, limit=30, *, state=None):
        if state is None:
            state = self.store.read(course_id)
        source = state["sources"].get(source_id)
        if not source:
            raise DataError("资料不存在或不属于当前课程")
        if start < 0 or not 1 <= limit <= 200:
            raise DataError("start 不得小于零，limit 应在 1 到 200 之间")
        segments = source["segments"]
        return {"source_id": source_id, "filename": source["filename"], "kind": source["kind"],
                "status": source["status"], "total_segments": len(segments), "start": start,
                "next_start": start + limit if start + limit < len(segments) else None,
                "material_data": segments[start:start + limit]}

    def search(self, course_id, query, limit=5):
        state = self.store.read(course_id)
        chunks = []
        for source in state["sources"].values():
            if source['kind'] == 'code':
                chunks.extend({'source_id': source['id'], 'file': source['filename'],
                               'page': None, 'chapter': segment['symbol'], 'text': segment['text'],
                               'locator': segment['locator']} for segment in source['segments'])
                continue
            for page in source["pages"]:
                for piece in pack(page["text"], 600):
                    chunks.append({"source_id": source["id"], "file": source["filename"],
                                   "page": page["number"], "chapter": None, "text": piece})
        if not 1 <= limit <= 30:
            raise DataError("检索条数应在 1 到 30 之间")
        return [{**chunk, "retrieval_score": score} for chunk, score in index_tools.search(chunks, query, limit)]

    def link_prerequisite(self, course_id, topic_id, prerequisite_id):
        with self.store.transaction(course_id) as state:
            topics = state["topics"]
            if topic_id not in topics or prerequisite_id not in topics:
                raise DataError("知识点不属于当前课程")
            def reaches(start, target, seen):
                if start == target:
                    return True
                if start in seen:
                    return False
                seen.add(start)
                return any(reaches(child, target, seen) for child in topics[start].get("prerequisite_ids", []))
            if reaches(prerequisite_id, topic_id, set()):
                raise DataError("前置关系会形成循环")
            refs = topics[topic_id].setdefault("prerequisite_ids", [])
            if prerequisite_id not in refs:
                refs.append(prerequisite_id)
        return topics[topic_id]

    def add_generated(self, course_id, record):
        from .practice import validate_generated
        with self.store.transaction(course_id) as state:
            item = validate_generated(record, state)
            state["questions"].setdefault(item["id"], {**item, "created_at": now()})
            self._event(state, "generated_practice_saved", question_id=item["id"])
        return item

    def _save_generated_questions(self, course_id, questions):
        """Save a validated chapter's generated questions under one course lock."""
        with self.store.transaction(course_id) as state:
            for question in questions:
                item = state['questions'].setdefault(question['id'], {**deepcopy(question), 'created_at': now()})
                for key in ('answer_basis', 'answer_source_refs', 'explanation_source_refs', 'answer_reference_precision', 'answer_note',
                            'answer_status', 'independent_eligible', 'focus_ids', 'question_source'):
                    if key in question:
                        item[key] = deepcopy(question[key])
                    else:
                        item.pop(key, None)
                self._event(state, 'generated_practice_saved', question_id=question['id'])

    @staticmethod
    def _reference_question(question, reference):
        if reference is None:
            return deepcopy(question)
        if (not isinstance(reference, dict) or reference.get("id") != question["id"]
                or reference.get("question") != question["question"]):
            raise DataError("复习包题目与课程原题不一致")
        # Only prepared answers/metadata may override the immutable source item.
        result = deepcopy(question)
        for key in ("answer", "explanation", "answer_origin", "original_reference_answer",
                    "reference_package_id", "reference_paper_id", "reference_version", "answer_visible_in_stem",
                    "independent_eligible", "practice_note", "answer_status", "answer_note",
                    "candidate_answer", "candidate_explanation", "answer_review", "answer_reviews",
                    "answer_source", "answer_source_id", "answer_source_refs", "explanation_source_refs", "answer_basis",
                    "answer_reference_precision", "answer_provenance", "question_source", "focus_ids"):
            if key in reference:
                result[key] = deepcopy(reference[key])
        return result

    @staticmethod
    def _reference_version(question):
        if question.get("reference_version"):
            return question["reference_version"]
        import json
        text = json.dumps({"answer": question.get("answer"), "explanation": question.get("explanation")},
                          ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return "ref_" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def _remember_answer_view(state, question_id, version):
        previous = state["question_views"].get(question_id, {})
        versions = deepcopy(previous.get("versions", {}))
        versions[version] = {"answer_viewed": True, "at": now()}
        state["question_views"][question_id] = {"answer_viewed": True, "at": now(),
                                                 "reference_version": version, "versions": versions}

    def show_question(self, course_id, question_id, show_answer=False, reference=None):
        with self.store.transaction(course_id) as state:
            question = state["questions"].get(question_id) or state.get("exam_archive", {}).get(question_id)
            if not question:
                raise DataError("题目不存在或不属于当前课程")
            result = self._reference_question(question, reference)
            if reference is None:
                from .exam import question_evidence
                result.update(question_evidence(result, state))
            if show_answer:
                self._remember_answer_view(state, question_id, self._reference_version(result))
            else:
                for key in ("answer", "explanation", "answer_source", "answer_source_id"):
                    result.pop(key, None)
        return result

    def answer(self, course_id, question_id, response, used_hint=False, tolerance=None, reference=None):
        from .practice import grade_answer
        if not response.strip():
            raise DataError("作答不能为空")
        with self.store.transaction(course_id) as state:
            question = state["questions"].get(question_id) or state.get("exam_archive", {}).get(question_id)
            if not question:
                raise DataError("题目不存在或不属于当前课程")
            question = self._reference_question(question, reference)
            if reference is None:
                from .exam import question_evidence
                from .packages import _flag_visible_answer
                question = _flag_visible_answer(question)
                question.update(question_evidence(question, state))
                if not question.get('answer'):
                    question.update(answer_status='pending_generation', answer_basis='insufficient_material',
                                    independent_eligible=False)
            result = grade_answer(question, response, tolerance)
            if question.get("answer_status") in ("needs_review", "needs_support", "pending_generation"):
                result.update(result="unsure", reason="答案存在疑点或课程资料依据不足，请先复核答案与出处。")
            version = self._reference_version(question)
            view = state["question_views"].get(question_id, {})
            if view.get("versions") is not None:
                viewed = bool(view["versions"].get(version, {}).get("answer_viewed"))
            else:
                viewed = bool(view.get("answer_viewed")) and view.get("reference_version", version) == version
            viewed = viewed or bool(question.get("answer_visible_in_stem"))
            independent = not viewed and not used_hint and question.get("independent_eligible", True)
            attempt = {"id": "a_" + uuid.uuid4().hex, "course_id": course_id,
                       "question_id": question_id, "response": response, "used_hint": bool(used_hint),
                       "answer_viewed": viewed, "independent": independent,
                       "result": result["result"], "feedback": result, "at": now()}
            attempt["reference_package_id"] = question.get("reference_package_id")
            if question.get('reference_paper_id'):
                attempt['reference_paper_id'] = question['reference_paper_id']
            attempt["reference_version"] = version
            state["attempts"].append(attempt)
            # The returned feedback reveals the reference; later attempts retain that fact.
            self._remember_answer_view(state, question_id, version)
            for topic_id in question.get("topic_ids", []):
                if topic_id in state["topics"]:
                    previous = state["progress"].get(topic_id, {})
                    if result["result"] == "right" and independent:
                        state["progress"][topic_id] = {"status": "practice_passed", "attempt_id": attempt["id"],
                                                        "question_id": question_id, "reference_version": version, "at": now()}
                    elif (result["result"] != "wrong" and previous.get("status") == "practice_passed"
                          and (previous.get("question_id") != question_id or previous.get("reference_version") == version)):
                        previous["last_attempt_id"] = attempt["id"]
                    else:
                        state["progress"][topic_id] = {"status": "needs_review", "attempt_id": attempt["id"], "at": now()}
            state["next_task"] = "复习错题和未覆盖知识；当前练习结果不代表真实考试分数"
        return {**attempt, 'reference': {**question, 'reference_version': version}}

    def mark_progress(self, course_id, topic_id, status):
        if status not in ("read", "explained", "needs_review"):
            raise DataError("只能手动记录 read、explained 或 needs_review，练习通过由独立作答产生")
        with self.store.transaction(course_id) as state:
            if topic_id not in state["topics"]:
                raise DataError("知识点不属于当前课程")
            state["progress"][topic_id] = {"status": status, "basis": "agent_or_user_report", "at": now()}
        return state["progress"][topic_id]

    def status(self, course_id):
        from .knowledge import compute_coverage
        state = self.store.read(course_id)
        return {"course": state["course"], "revision": state["revision"],
                "sources": [{key: source.get(key) for key in ("id", "filename", "kind", "status", "warnings", "lecture_id")}
                            for source in state["sources"].values()],
                "lectures": [{key: lecture.get(key) for key in ("id", "name", "status", "summary_kind", "summary_stale")}
                             for lecture in state["lectures"].values()],
                "active_focus": sum(item["status"] == "active" for item in state["focus"].values()),
                "pending_candidates": sum(item["status"] == "pending" for item in state["candidates"].values()),
                "topics": len(state["topics"]), "questions": len(state["questions"]),
                "attempts": len(state["attempts"]), "progress": state["progress"],
                "coverage": compute_coverage(state),
                "next_task": state["next_task"], "updated_at": state["updated_at"]}

    def set_exam_exclusions(self, course_id, value):
        text = exam_exclusions_text(value)
        changed = False
        with self.store.transaction(course_id, commit_if=lambda: changed) as state:
            course = state["course"]
            changed = course.get("exam_exclusions", "") != text
            course["exam_exclusions"] = text
            if changed:
                self._event(state, "exam_exclusions_saved")
        return course

    def set_scope(self, course_id, scope):
        if not isinstance(scope, (str, list, dict)):
            raise DataError("考试范围应为章节列表或文字说明")
        with self.store.transaction(course_id) as state:
            state["course"]["exam_scope"] = deepcopy(scope)
            self._event(state, "exam_scope_saved")
        return state["course"]

    def export(self, course_id):
        from .exporter import export_course
        state = self.store.read(course_id)
        if not state["course"]["mode"]:
            raise DataError("请先选择 high 或 pass 模式后导出复习计划")
        export_id = "export_" + uuid.uuid4().hex[:12]
        directory = self.store.contained(course_id, "exports/" + export_id)
        manifest = export_course(state, directory)
        return {**manifest, "export_id": export_id, "directory": str(directory),
                "file_paths": {name: str(directory / name) for name in
                               ("exam_focus.md", "review_guide.md", "practice.md", "mindmap.mmd", "export_manifest.json")}}
