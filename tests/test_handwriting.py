"""OCR focus preserves source evidence and respects a cancelled media lease."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from good_student.handwriting import confirm_handwritten_focus, list_handwritten_candidates, process_handwritten_focus
from good_student.service import StudentService
from good_student.storage import DataError


class HandwritingTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.service = StudentService(root / "data")
        self.cid = self.service.store.create("Linux", mode="pass")["course"]["id"]
        source = root / "笔记.jpg"
        source.write_bytes(b"fixture")
        self.sid = self.service.import_material(self.cid, source, "material", auto_process=False)["source"]["id"]
        excerpts = ["【重点】文件权限", "用户组", "这一章不是最重要", "网络管理（必考）", "★ 硬链接"]
        self.output = {"status": "partial", "pages": [{"number": 1, "text": "\n".join(excerpts)}],
                       "segments": [{"text": text, "locator": {"page": 1, "paragraph": i, "ocr_confidence": 0.71},
                                     "speaker": "unknown"} for i, text in enumerate(excerpts, 1)]}

    def test_candidates_require_confirmation_and_keep_actual_ocr(self):
        with patch("good_student.ocr.process_document", return_value=self.output) as adapter:
            result = process_handwritten_focus(self.service, self.cid, self.sid)
            again = process_handwritten_focus(self.service, self.cid, self.sid)
        adapter.assert_called_once()
        self.assertTrue(again["reused_ocr"])
        self.assertEqual(again["new_candidates"], 0)
        self.assertEqual([item["title"] for item in result["candidates"]], ["文件权限", "网络管理", "硬链接"])
        state = self.service.store.read(self.cid)
        self.assertFalse(state["focus"])
        candidate = result["candidates"][0]
        self.assertEqual(candidate["locator"]["ocr_confidence"], .71)
        self.assertEqual(candidate["filename"], "笔记.jpg")
        confirmed = confirm_handwritten_focus(self.service, self.cid, candidate["id"], "文件与目录权限")
        self.assertEqual(confirmed["source_type"], "user_designated")
        self.assertEqual(confirmed["topic_title"], "文件与目录权限")
        self.assertEqual(confirmed["candidate_context"]["quote"], "【重点】文件权限")
        self.assertNotIn(candidate, list_handwritten_candidates(self.service.store.read(self.cid)))

    def test_whole_image_scope_must_be_explicit(self):
        with patch("good_student.ocr.process_document", return_value=self.output):
            result = process_handwritten_focus(self.service, self.cid, self.sid, whole_image_focus=True)
        self.assertIn("用户组", [item["title"] for item in result["candidates"]])
        self.assertFalse(self.service.store.read(self.cid)["focus"])

    def test_cancel_at_commit_boundaries_preserves_saved_results(self):
        def cancel_source(progress):
            if progress["phase"] == "保存识别结果":
                raise DataError("已失去任务租约")

        with patch("good_student.ocr.process_document", return_value=self.output):
            with self.assertRaisesRegex(DataError, "失去任务租约"):
                process_handwritten_focus(self.service, self.cid, self.sid, cancel_source)
            source = self.service.store.read(self.cid)["sources"][self.sid]
            self.assertEqual(source["status"], "pending")
            self.service.process_source(self.cid, self.sid)

        def cancel_candidate(progress):
            if progress["phase"] == "保存候选重点":
                raise DataError("已失去任务租约")

        with self.assertRaisesRegex(DataError, "失去任务租约"):
            process_handwritten_focus(self.service, self.cid, self.sid, cancel_candidate)
        state = self.service.store.read(self.cid)
        self.assertEqual(state["sources"][self.sid]["segments"], self.output["segments"])
        self.assertFalse(state["candidates"])


if __name__ == "__main__":
    unittest.main()
