from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from good_student.classroom_package import (
    filter_focus, filter_questions, fork_package, incremental_base, merge_sources,
    save_classroom, validate_practice,
)
from good_student.challenges import AnswerReviewManager
from good_student.localized_export import _document_parts
from good_student.packages import PackageManager
from good_student.practice import grade_answer, validate_generated
from good_student.service import StudentService
from good_student.storage import DataError, atomic_json


class ClassroomPackageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = StudentService(self.root / "data")
        self.cid = self.service.store.create("数据工程", "pass")["course"]["id"]
        self.manager = PackageManager(self.service)
        self.sid = self.import_text("讲义.md", "# 计数\n以词为键，保存每个词当前次数。", "material")

    def import_text(self, filename, text, kind="classroom"):
        path = self.root / filename
        path.write_text(text, encoding="utf-8", newline="\n")
        return self.service.import_material(self.cid, path, kind)["source"]["id"]

    def job(self, ids, num=1, **settings):
        return {"id": f"job_{num:012x}", "source_ids": ids, "course_id": self.cid, "settings": settings}

    def create(self, sid=None, loc=None, **settings):
        sid = sid or self.sid
        source_ids = [sid] + settings.pop("extra", [])
        chapter_id = settings.pop("chapter_id", "counts")
        job = self.job(source_ids, **settings)
        plan = [{"id": chapter_id, "title": "词频统计", "source_ids": source_ids, "question_count": 1}]
        manifest = self.manager.create(self.cid, job, plan)
        pid = manifest["id"]
        ref = {"source_id": sid, "locator": loc or {"text_block": 1}}
        self.manager.write_chapter(self.cid, pid, chapter_id, {
            "summary": "单词的出现次数可以在一次扫描中累计。",
            "explanation": "同一个单词多次出现，使用同一个计数器。首次出现时从零开始计算。",
            "examples": [{"title": "计数", "question": "x x y 中 x 出现几次？", "solution": "两次，每次加一。"}],
            "pitfalls": ["注意初始化"], "mindmap": "flowchart TD\n A[统计] --> B[计数]",
            "source_refs": [ref],
            "questions": [{"question": "如何为首次出现的单词初始化次数？", "answer": "初始化为零。",
                           "explanation": "初始化为零，再累计第一次。"}]})
        self.manager.write_overview(self.cid, pid, "本课程的实验将对输入数据进行分组统计，重点是词频计算方法。",
                                    "flowchart TD\n A[实验] --> B[词频]", comparisons=[], comparison_note="仅有一个概念")
        return pid

    def publish(self):
        return self.manager.publish(self.cid, self.create())

    def supplement(self, sid, is_code=False, chapter=True, block=0):
        state = self.service.store.read(self.cid)
        source = state["sources"][sid]
        segment = source["segments"][block]
        locator = segment["locator"]
        ref = {"source_id": sid, "locator": locator, "quote": segment["text"]}
        item = {"id": segment.get("block_id", "mark"), "kind": "code" if is_code else "priority",
                "claim_type": "exam_assured" if not is_code else "", "teacher_explicit": not is_code,
                "topic": "词频统计", "text": "使用单词作为键，按次累计。", "chapter_ids": ["counts"] if chapter else [],
                "source_refs": [ref]}
        payload = {"items": [item], "questions": [], "candidates": [], "processed_source_ids": [sid]}
        if is_code:
            item.update(steps=[{"line": locator["line"], "label": "读取单词", "state": "n=1"}],
                        snippet="不能使用输入的伪造源码", pitfall="注意缩进。", conditions="仅使用给定数据。")
            payload["questions"].append({"item_id": item["id"], "question": "写一段程序实现词频统计。",
                                         "answer": "1", "explanation": "评分时应检查初始化与累计。", "code_type": "program"})
        return payload

    def test_incremental_base_checks_scope_language_and_reuses_published_partial(self):
        pid = self.create(study_locale="en")
        self.manager.publish(self.cid, pid, partial=True)
        note = self.import_text("课堂纪要.txt", "词频统计应先分词。")
        new = self.import_text("第二份讲义.md", "统计指标分析", "material")
        self.assertEqual(incremental_base(self.manager, self.cid, [note], {"study_locale": "en"})["id"], pid)
        for selected, settings in (([note], {"study_locale": "zh-CN"}), ([note], {"exam_exclusions": "计数"}),
                                   ([note, new], {}), ([self.sid], {})):
            self.assertIsNone(incremental_base(self.manager, self.cid, selected, settings))

    def test_preserve_prior_package_history_comparisons_and_restore_on_failure(self):
        base = self.publish()
        note = self.import_text("逐字稿.txt", "老师：词频统计一定会考。")
        path = self.manager._directory(self.cid, base["id"])
        raw = (path / "chapters/counts.json").read_bytes()
        comparison = {"id": "count", "title": "两种计数", "source_refs": [
            {"source_id": self.sid, "locator": {"text_block": 1}}]}
        atomic_json(path / "comparison-updates.json", {"change": {"comparisons": [comparison], "response": {}}})
        payload = self.supplement(note)
        bad = deepcopy(payload)
        bad["items"][0]["source_refs"][0]["locator"] = {"paragraph": 999}
        job = self.job([self.sid, note], 2)
        with self.assertRaises(DataError):
            fork_package(self.manager, self.cid, job, base, bad)
        for preview in (False, True):
            self.assertEqual(self.manager.selected_manifest(self.cid, preview=preview)["id"], base["id"])
        updated = fork_package(self.manager, self.cid, job, base, payload)
        retry = fork_package(self.manager, self.cid, job, base, payload)
        self.assertEqual(retry["id"], updated["id"])
        self.assertEqual(updated["inherited_package_ids"], [base["id"]])
        self.assertEqual(raw, (path / "chapters/counts.json").read_bytes())
        package = self.manager.read(self.cid)
        self.assertEqual(package["comparisons"], [comparison])
        self.assertEqual(len(package["chapters"]), 1)
        self.assertEqual(len(package["practice"]), 1)
        self.assertNotIn("classroom", self.manager.read(self.cid, base["id"]))
        card, = filter_focus({}, package).values()
        self.assertEqual(card["source_type"], "teacher_explicit")
        self.service.retract_focus(self.cid, card["id"], "用户删除", bundle=package, allow_inferred=True)
        deleted = self.service.store.read(self.cid)["focus"]
        self.assertFalse(any(i["status"] == "active" for i in filter_focus(deleted, package).values()))

    def test_code_excerpt_question_programming_grading_and_export(self):
        base = self.publish()
        code = "def mapper(word):\n    # 原注释\n    return word, 1\n"
        sid = self.import_text("Mapper.py", code, "code")
        payload = self.supplement(sid, True)
        job = self.job([self.sid, sid], 2)
        validate_practice(self.manager, self.cid, job["source_ids"], payload)
        updated = fork_package(self.manager, self.cid, job, base, payload)
        package = self.manager.read(self.cid)
        excerpt, = package["classroom"]["items"]
        self.assertEqual(excerpt["snippet"], code)
        q = package["practice"][-1]
        self.assertEqual(q["answer_source_refs"][0]["locator"], {"line": 1, "line_end": 3})
        self.assertEqual(q["id"], package["chapters"][0]["questions"][-1]["id"])
        response = self.service.answer(self.cid, q["id"], "1", reference=q)
        self.assertEqual(response["result"], "unsure")
        exported = Path(self.manager.export(self.cid, updated["id"])["directory"])
        supplement = (exported / "classroom.md").read_text(encoding="utf-8")
        self.assertIn(code, supplement)
        self.assertIn("第1–3行", supplement)
        self.assertIn("静态推演", supplement)
        self.assertNotIn("不能使用输入的伪造源码", supplement)
        self.assertIn("第1–3行", (exported / "practice.md").read_text(encoding="utf-8"))
        localized = "".join("TRANSLATED" if trans else text for trans, text in _document_parts(supplement, False, []))
        self.assertIn(code, localized)

    def test_code_revisions_retain_unchanged_exercise_and_scope(self):
        sid = self.import_text("Mapper.py", "def first():\n    return 0\ndef second():\n    return 1\n", "code")
        pid = self.create(sid, {"line": 1, "line_end": 2})
        save_classroom(self.manager, self.cid, pid, self.supplement(sid, True, block=1))
        base = self.manager.publish(self.cid, pid)
        old = self.manager.read(self.cid)
        original = old["practice"][-1]
        updated = self.import_text("Mapper.py", "def first():\n    x = 10\n    return x\ndef second():\n    return 1\n", "code")
        selected = merge_sources(base, [sid, updated], self.service.store.read(self.cid))
        self.assertEqual(selected, [updated])
        payload = self.supplement(updated, True, block=1)
        payload["items"].extend(self.supplement(updated, True, block=0)["items"])
        payload["questions"] = []
        fork_package(self.manager, self.cid, self.job(selected, 2), base, payload)
        package = self.manager.read(self.cid)
        self.assertEqual(package["practice"][-1]["id"], original["id"])
        self.assertEqual(package["practice"][-1]["answer_source_refs"][0]["locator"]["line"], 4)
        self.assertEqual(original["answer_source_refs"][0]["locator"]["line"], 3)
        self.assertEqual(package["manifest"]["source_ids"], [updated])
        self.assertEqual(package["chapters"][0]["source_refs"][0]["source_id"], updated)

    def test_notebook_locations_and_rejected_ranges(self):
        raw = {"cells": [{"cell_type": "markdown", "source": ["# 演示"]},
                         {"cell_type": "code", "source": ["x = 1\n", "print(x)"], "outputs": [{"text": "999"}]}]}
        sid = self.import_text("计算.ipynb", json.dumps(raw), "code")
        state = self.service.store.read(self.cid)
        scope = {"source_ids": [sid]}
        def checked(**loc):
            return self.manager._check_refs(state, scope, scope, [{"source_id": sid, "locator": loc}])
        self.assertEqual(checked(cell=2, line=1, line_end=2)[0]["filename"], "计算.ipynb")
        for loc in ({"line": 1, "line_end": 1}, {"cell": 2, "line": 1, "line_end": 3},
                    {"cell": True, "line": 1, "line_end": 1}, {"page": 1}, {"cell": 3, "line": 1, "line_end": 2}):
            with self.assertRaises(DataError):
                checked(**loc)

    def test_scope_tombstones_and_candidate_filtering(self):
        bundle = {"manifest": {"source_ids": ["x"]}, "classroom": {"items": [], "excluded_topics": ["Mapper"],
                  "candidates": [{"topic": "Hive", "kind": "uncertain"}]}}
        evidence = {"source_type": "teacher_explicit", "status": "active", "evidence": [{"source_id": "x"}]}
        cards = {"a": dict(evidence, topic_title="Hive"), "b": dict(evidence, topic_title="Mapper"),
                 "c": dict(evidence, topic_title="Hive", source_type="user_designated")}
        self.assertEqual(set(filter_focus(cards, bundle)), {"c"})
        questions = [{"question": "Mapper 的作用是什么？"}, {"question": "What does MyMapper do?"}]
        self.assertEqual(filter_questions(questions, bundle), questions[1:])

    def test_indentation_sensitive_question_ids_and_missing_chapter_challenge(self):
        base = self.publish()
        sid = self.import_text("demo.py", "print(1)\n", "code")
        payload = self.supplement(sid, True, chapter=False)
        fork_package(self.manager, self.cid, self.job([self.sid, sid], 2), base, payload)
        package = self.manager.read(self.cid)
        q = package["practice"][-1]
        manager = AnswerReviewManager(self.service)
        self.assertEqual(manager._scope(self.cid, package["manifest"]["id"], q["id"])[0]["id"], q["id"])
        state = self.service.store.read(self.cid)
        one = validate_generated(dict(q, question="if flag:\n    y=1\nx=1"), state)
        two = validate_generated(dict(q, question="if flag:\n    y=1\n    x=1"), state)
        self.assertNotEqual(one["id"], two["id"])
        self.assertEqual(grade_answer(one, "1")["result"], "unsure")

    def test_temporary_code_course_moves_to_real_deck_without_losing_questions(self):
        sid = self.import_text("Map.py", "def count(word):\n    return word, 1\n", "code")
        original = self.create(sid, {"line": 1, "line_end": 2})
        first = self.supplement(sid, True)
        save_classroom(self.manager, self.cid, original, first)
        self.manager.publish(self.cid, original)
        before = self.manager.read(self.cid)
        self.assertEqual(len(before["practice"]), 2)
        with self.service.store.transaction(self.cid) as state:
            state["workbench"] = {"reading": {"counts": {"status": "read"}}, "last_chapter": "counts"}
            state["sources"]["deck"] = {"id": "deck", "kind": "material", "filename": "词频统计.pptx",
                "stored_path": "sources/deck.pptx", "location_type": "slide", "status": "complete",
                "sha256": "a"*64, "segments": [], "pages": [{"number": 1, "text": "词频统计"}]}
        updated = self.create("deck", {"slide": 1}, extra=[sid], chapter_id="ch01",
                              classroom_previous_id=original)
        first["items"][0]["chapter_ids"] = ["ch01"]
        first["questions"] = []
        save_classroom(self.manager, self.cid, updated, first)
        self.manager.publish(self.cid, updated)
        bundle = self.manager.read(self.cid)
        self.assertEqual(bundle["manifest"]["inherited_chapter_ids"], {"counts": "ch01"})
        self.assertEqual(bundle["manifest"]["chapters"][0]["material_bindings"][0]["source_id"], "deck")
        self.assertEqual(set(q["chapter_id"] for q in bundle["practice"]), {"ch01"})
        old = {q["id"] for q in before["practice"]}
        self.assertTrue(old.issubset({q["id"] for q in bundle["practice"]}))
        saved = self.service.store.read(self.cid)["workbench"]
        self.assertEqual(saved["reading"]["ch01"]["status"], "read")
        self.assertEqual(saved["last_chapter"], "ch01")

    def test_filtered_notes_count_as_processed_without_leaking_to_export(self):
        base = self.publish()
        note = self.import_text("课上纪要.txt", "签到码是 1234。")
        fork_package(self.manager, self.cid, self.job([self.sid, note], 2), base, {
            "processed_source_ids": [note], "items": [], "stats": {"filtered_count": 1}})
        bundle = self.manager.read(self.cid)
        self.assertEqual(bundle["manifest"]["status"], "complete")
        self.assertFalse(bundle["classroom"]["items"])
        target = Path(self.manager.export(self.cid)["directory"])
        for path in target.rglob("*.md"):
            self.assertNotIn("签到码是", path.read_text(encoding="utf-8"))

    def test_rejects_forged_step_and_off_scope_processed_documents(self):
        sid = self.import_text("demo.py", "print('x')\n", "code")
        pid = self.create(sid, {"line": 1, "line_end": 1})
        first = self.supplement(sid, True)
        first["items"][0]["steps"][0]["line"] = 2
        with self.assertRaises(DataError):
            save_classroom(self.manager, self.cid, pid, first)
        with self.assertRaises(DataError):
            save_classroom(self.manager, self.cid, pid, {"processed_source_ids": [self.sid]})
        self.assertFalse((self.manager._directory(self.cid, pid) / "classroom.json").exists())

