import unittest

from good_student.review_notes import attach_review_notes, chapter_issues, notes_at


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
