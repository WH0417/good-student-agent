import unittest

from good_student.review_notes import attach_question_notes, attach_review_notes, chapter_issues, details_at, notes_at


class ReviewLocationsTest(unittest.TestCase):
    def test_legacy_notes_stay_with_specific_pages_and_question_sources(self):
        sources = {"ppt": {"filename": "安装.ppt", "pages": [{"number": n} for n in range(1, 15)]}, "pdf": {"filename": "习题.pdf",
                   "warnings": ["第 4 页：OCR 数字模糊。"]}}
        chapter = {"source_ids": ["ppt"], "warnings": [
            "安装.ppt为旧版 PPT，原图和可能以图像保存的公式仍须结合原件核对。",
            "第2、9页的版本待核对。第12–14页没有安装截图文字。"],
                   "questions": [{"question_source": {"refs": [{"source_id": sid, "locator": {"page": page}}]}}
                                 for sid, page in [("ppt", 9), ("ppt", 13), ("pdf", 13), ("ppt", 8)]]}
        attach_review_notes(chapter, sources)
        self.assertEqual(chapter["review_notes"], [])
        self.assertEqual(len(chapter["summary_review_notes"]), 2)
        self.assertEqual(chapter["questions"][0]["review_notes"], ["第2、9页的版本待核对。"])
        self.assertEqual(chapter["questions"][1]["review_notes"], ["第12–14页没有安装截图文字。"])
        self.assertFalse(any(q.get("review_notes") for q in chapter["questions"][2:]))

    def test_ambiguous_source_stays_in_chapter_and_ocr_matches_its_file(self):
        sources = {"a": {"filename": "A.pdf", "warnings": ["第4页小数点需核对。"]}, "b": {"filename": "B.ppt"}}
        chapter = {"source_ids": ["a", "b"], "warnings": ["第4页年份需核对。", "B.ppt 第6页公式不清。"]}
        attach_review_notes(chapter, sources)
        self.assertIn("第4页年份需核对。", chapter["review_notes"])
        issues = chapter_issues(chapter, sources)
        self.assertEqual(notes_at(issues, "b", 4), [])
        self.assertEqual(notes_at(issues, "a", 4), ["第4页小数点需核对。"])
        self.assertEqual(notes_at(issues, "b", 6), ["B.ppt 第6页公式不清。"])

    def test_one_warning_checks_each_slide_against_its_own_original(self):
        text = "rm [选项] 目录\nrm 命令\n-f\n强制删除\n-R\n递归拷贝目录, 复制整个目录及其所有子目录\n-other\n另一说明"
        sources = {"deck": {"filename": "命令.ppt", "location_type": "slide",
                            "pages": [{"number": 12, "text": text}, {"number": 13, "text": "标签\numonut /mnt/floppy"},
                                      {"number": 14, "text": ""}]}}
        chapter = {"source_ids": ["deck"], "warnings": ["第12页 rm -R 复制说明和第13页「umonut /mnt/floppy」待核对。",
                                                      "第14页的图未识别。"]}
        issues = chapter_issues(chapter, sources)
        first = issues[0]
        self.assertEqual(first["filename"], "命令.ppt")
        self.assertEqual(first["ranges"], [[12, 12], [13, 13]])
        evidence = first["evidence"]
        self.assertEqual(evidence[0], {"kind": "excerpt", "locator": {"slide": 12},
                                      "excerpt": "-R\n递归拷贝目录, 复制整个目录及其所有子目录"})
        self.assertIn(evidence[0]["excerpt"], text)
        self.assertEqual(evidence[1]["excerpt"], "umonut /mnt/floppy")
        self.assertEqual(details_at(issues, "deck", 13)[0]["evidence"], [evidence[1]])
        self.assertEqual(issues[1]["evidence"], [{"locator": {"slide": 14}, "kind": "unavailable", "excerpt": ""}])

    def test_ocr_preserves_only_flagged_regions_and_keeps_answer_evidence_separate(self):
        box = [[8, 2], [20, 2], [20, 6], [8, 6]]
        source = {"filename": "手写卷.pdf", "warnings": ["第2页有低置信文字。"],
                  "segments": [{"text": text, "locator": {"page": 2, "paragraph": index, "box": box,
                                                          "ocr_confidence": conf}} for index, text, conf in
                               [(1, "题目模糊字", .4), (2, "清楚的字", .95), (3, "答案模糊字", .55)]]}
        def reference(p):
            return {"source_id": "p", "locator": {"page": 2, "paragraph": p}}
        q = {"question_source": {"refs": [reference(1), {"source_id": "p", "locator": {"page": 2}}]},
             "answer_source_refs": [reference(3)]}
        issues = chapter_issues({"source_ids": ["p"]}, {"p": source})
        self.assertEqual([e["excerpt"] for e in issues[0]["evidence"]], ["题目模糊字", "答案模糊字"])
        attach_question_notes([q], issues)
        self.assertEqual(len(q["review_details"]), 2)
        for issue in q["review_details"]:
            expected = 3 if issue["scope"] == "answer" else 1
            self.assertEqual([e["locator"]["paragraph"] for e in issue["evidence"]], [expected])
            self.assertEqual(issue["evidence"][0]["locator"]["box"], box)

    def test_unknown_source_missing_text_and_nonpaged_transcript(self):
        sources = {"a": {"filename": "录音.txt", "segments": [{"text": "原话", "locator": {"paragraph": 3, "line": 7}}]},
                   "b": {"filename": "复习.pdf", "location_type": "page", "status": "partial",
                         "pages": [{"number": 1, "text": "背景"}, {"number": 2, "text": ""},
                                   {"number": 3, "text": ""}, {"number": 4, "text": "此处有唯一标记。"}]}}
        chapter = {"source_ids": ["a", "b"], "warnings": ["录音.txt 第3段待核对。", "第1页资料中的引述待核对。",
            "复习.pdf 中「唯一标记。」需复核。", "复习.pdf 第1页「找不到的摘录」待核对。"]}
        issues = chapter_issues(chapter, sources)
        self.assertEqual(issues[0]["evidence"][0]["locator"], {"paragraph": 3, "line": 7})
        self.assertEqual(issues[0]["ranges"], [])
        self.assertIsNone(issues[1]["source_id"])
        self.assertFalse(issues[1]["evidence"])
        self.assertEqual(issues[2]["ranges"], [[4, 4]])
        self.assertEqual(issues[2]["evidence"][0]["excerpt"], "唯一标记。")
        self.assertEqual(issues[3]["evidence"][0]["kind"], "page_context")
        self.assertEqual(issues[-1]["ranges"], [[2, 3]])
        self.assertTrue(all(e["kind"] == "unavailable" for e in issues[-1]["evidence"]))

    def test_cited_words_disambiguate_only_inside_the_chapter_and_named_page(self):
        def source(name, texts):
            return {"filename": name, "pages": [{"number": n, "text": text} for n, text in enumerate(texts, 1)]}
        sources = {"a": source("a.pdf", ["共有短语", "第一个文件的内容"]),
                   "b": source("b.pdf", ["共有短语", "共有短语"]), "outside": source("秘密.pdf", ["", "共有短语"])}
        chapter = {"source_ids": ["a", "b"], "warnings": ["第2页「共有短语」待核对。", "第1页「共有短语」待核对。"]}
        first, shared = chapter_issues(chapter, sources)
        self.assertEqual(first["filename"], "b.pdf")
        self.assertEqual(first["evidence"][0]["locator"], {"page": 2})
        self.assertIsNone(shared["filename"])
        self.assertFalse(shared["evidence"])

    def test_question_flag_without_chapter_warning_uses_its_archived_reference(self):
        source = {"filename": "样卷.pdf", "segments": [
            {"text": "请比较图中两条线。", "locator": {"page": 8, "paragraph": 4}},
            {"text": "另一题", "locator": {"page": 8, "paragraph": 5}}]}
        q = {"requires_original_page": True, "question_source": {"refs": [
            {"source_id": "exam", "locator": {"page": 8, "paragraph": 4}}]}}
        attach_question_notes([q], [], {"exam": source})
        self.assertEqual(q["review_details"][0]["scope"], "question")
        self.assertEqual(q["review_details"][0]["evidence"], [
            {"locator": {"page": 8, "paragraph": 4}, "excerpt": "请比较图中两条线。", "kind": "excerpt"}])

    def test_document_text_blocks_are_never_physical_page_numbers(self):
        sources = {"doc": {"filename": "讲义.docx", "location_type": "text_block",
                           "pages": [{"number": 3, "text": "这是讲义摘录"}],
                           "segments": [{"text": "这是讲义摘录", "locator": {"page": 3, "paragraph": 2}}]}}
        issues = chapter_issues({"source_ids": ["doc"], "warnings": ["第3页图表待核对。", "第2段文字待核对。"]}, sources)
        self.assertEqual((issues[0]["ranges"], issues[0]["evidence"]), ([], []))
        self.assertEqual(issues[1]["evidence"][0]["locator"], {"text_block": 3, "paragraph": 2})
