"""Filtering must never rewrite surviving text, source locators or raw checkpoints."""
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch

from good_student.handwriting import process_handwritten_focus
from good_student.jobs import JobManager
from good_student.media_jobs import needs_recognition, run_media_job
from good_student.ocr import process_document
from good_student.service import StudentService
from tests.test_ocr import BOX, FakePage, FakePdf, fake_frames


def slanted(y):
    return [[40, y], [180, y + 90], [170, y + 110], [30, y + 20]]


class WatermarkTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = self.root / "work"
        self.image = self.root / "笔记.png"
        self.pdf = self.root / "课件.pdf"
        for file in (self.image, self.pdf):
            file.write_bytes(b"original test material")

    def scan(self, rows):
        with patch("good_student.ocr._image_pages", fake_frames):
            return process_document(self.image, self.work, engine=lambda _: (rows, None))

    def test_single_image_keeps_real_line_numbers_raw_cache_and_low_confidence_body(self):
        rows = [[BOX, "CS 扫描全能王 创建", .25], [BOX, "数字水印可用于版权保护", .93],
                [BOX, "仅供内部学习交流使用，请勿外传", .68], [BOX, "TCP 确认号", .99]]
        doc = self.scan(rows)
        self.assertEqual(doc["status"], "complete")
        self.assertEqual(doc["processing"]["watermark_lines"], 2)
        self.assertFalse(doc["warnings"])
        self.assertEqual(doc["pages"][0]["text"], "数字水印可用于版权保护\nTCP 确认号")
        self.assertEqual([s["locator"]["paragraph"] for s in doc["segments"]], [2, 4])
        self.assertEqual(doc["segments"][1]["locator"]["box"], BOX)
        self.assertEqual(doc["segments"][1]["locator"]["ocr_confidence"], .99)
        self.assertEqual(self.image.read_bytes(), b"original test material")
        raw = json.loads((self.work / "pages/00001.json").read_text(encoding="utf8"))
        self.assertEqual([s["text"] for s in raw["segments"]], [r[1] for r in rows])
        rows[-1][-1] = .42
        low = self.scan(rows)
        self.assertEqual(low["status"], "partial")
        self.assertIn("TCP 确认号", low["pages"][0]["text"])
        self.assertIn("低置信", low["warnings"][0])

    def test_only_stamps_does_not_claim_readable_coverage(self):
        result = self.scan([[BOX, "Scanned with CamScanner", .98], [BOX, "版权所有，侵权必究", .89]])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["segments"], [])
        self.assertEqual(result["processing"]["complete_pages"], [])
        self.assertIn("水印", result["warnings"][0])

    def test_tiled_diagonal_stamp_keeps_upright_and_rotated_course_text(self):
        rows = [[slanted(y), "示例学院 内部资料", .44] for y in (10, 50, 90)]
        rows.extend([[BOX, "示例学院 内部资料", .93], [BOX, "HTTPS 为什么要加密", .95],
                     [slanted(125), "路由器转发表", .97]])
        doc = self.scan(rows)
        self.assertEqual(doc["pages"][0]["text"], "示例学院 内部资料\nHTTPS 为什么要加密\n路由器转发表")
        self.assertEqual(doc["status"], "complete")
        self.assertEqual(doc["processing"]["watermark_lines"], 3)
        rotated = self.scan(rows[:3] + rows[-1:])
        self.assertEqual(len(rotated["segments"]), 4)

    def test_native_watermark_must_not_bypass_ocr_or_reuse_a_bad_native_checkpoint(self):
        stamp = "本资料仅供学习交流，请勿外传"
        engine = Mock(return_value=([[BOX, stamp, .21], [BOX, "IP 地址格式", .91]], None))
        with patch("good_student.ocr._open_pdf", return_value=FakePdf([FakePage(stamp)])), \
             patch("good_student.ocr._default_engine", return_value=engine):
            # An earlier release would misclassify the searchable overlay.
            with patch("good_student.ocr._usable_native_text", return_value=True):
                process_document(self.pdf, self.work)
            engine.assert_not_called()
            fixed = process_document(self.pdf, self.work)
            reused = process_document(self.pdf, self.work)
        self.assertEqual(engine.call_count, 1)
        self.assertEqual(fixed["page_results"][0]["method"], "ocr")
        self.assertEqual(fixed["pages"][0]["text"], "IP 地址格式")
        self.assertEqual(fixed, reused)

    def test_native_pages_keep_headers_urls_and_course_examples(self):
        header = "第 3 章 计算机网络\nDNS\nhttps://www.example.com"
        pages = [FakePage(f"{header}\n案例 {i}：使用扫描全能王识别文件\n学号：DEMO_ID_01\n请勿外传")
                 for i in range(1, 4)]
        with patch("good_student.ocr._open_pdf", return_value=FakePdf(pages)):
            result = process_document(self.pdf, self.work, engine=Mock(side_effect=AssertionError()))
        self.assertEqual(result["processing"]["watermark_lines"], 6)
        self.assertEqual(result["status"], "complete")
        for i, page in enumerate(result["pages"], 1):
            self.assertEqual(page["text"], f"{header}\n案例 {i}：使用扫描全能王识别文件")
        self.assertEqual(len(self.scan([[BOX, "学号：DEMO_ID_01", .99]])["segments"]), 1)

    def test_media_step_reports_filtered_lines_without_disclosing_them(self):
        service = StudentService(self.root / "course")
        cid = service.store.create("网络", "high")["course"]["id"]
        jobs = JobManager(service)
        sid = service.import_material(cid, self.image, "material", auto_process=False)["source"]["id"]
        job = jobs.create(cid, [sid], kind="media")
        engine = Mock(return_value=([[BOX, "扫描全能王", .93], [BOX, "子网划分", .98]], None))
        with patch("good_student.ocr._image_pages", fake_frames), \
             patch("good_student.ocr._default_engine", return_value=engine):
            run_media_job(service, jobs, job, Event())
        saved = jobs.read(cid, job["id"])
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(saved["steps"][0]["message"], "已过滤 1 行水印")

    def test_archive_refresh_reuses_text_and_excludes_watermark_from_handwriting(self):
        service = StudentService(self.root / "course")
        cid = service.store.create("网络")["course"]["id"]
        source = service.import_material(cid, self.image, "course_focus", auto_process=False)["source"]
        sid = source["id"]
        raw = [[BOX, "扫描全能王", .93], [BOX, "子网划分", .98]]
        with patch("good_student.ocr.clean_document"):
            old = self.scan(raw)
        with service.store.transaction(cid) as state:
            state["sources"][sid].update(old)
            for status in ("confirmed", "pending"):
                state["candidates"][status] = {"id": status, "status": status, "source_id": sid,
                                               "origin": "handwritten_ocr", "quote": "扫描全能王"}
        self.assertTrue(needs_recognition(old))
        with patch("good_student.ocr.process_document", side_effect=AssertionError("unnecessary rescan")):
            result = process_handwritten_focus(service, cid, sid, whole_image_focus=True)
        self.assertEqual([c["title"] for c in result["candidates"]], ["子网划分"])
        state = service.store.read(cid)
        saved = state["sources"][sid]
        self.assertEqual(state["candidates"]["pending"]["status"], "filtered")
        self.assertEqual(state["candidates"]["confirmed"]["status"], "confirmed")
        self.assertEqual(saved["pages"][0]["text"], "子网划分")
        self.assertEqual(saved["segments"][0]["locator"]["paragraph"], 2)
        self.assertFalse(needs_recognition(saved))

    def test_incomplete_retry_never_restores_a_removed_stamp(self):
        service = StudentService(self.root / "course")
        cid = service.store.create("网络")["course"]["id"]
        source = service.import_material(cid, self.image, "material", auto_process=False)["source"]
        sid = source["id"]
        with patch("good_student.ocr.clean_document"):
            old = self.scan([[BOX, "扫描全能王", .93], [BOX, "三次握手流程", .98]])
        with service.store.transaction(cid) as state:
            state["sources"][sid].update(old)
        with patch("good_student.ocr.process_document", return_value={
                "status": "pending", "pages": [], "segments": [], "warnings": ["OCR 组件未就绪"]}):
            service.process_source(cid, sid)
        saved = service.store.read(cid)["sources"][sid]
        self.assertEqual(saved["pages"][0]["text"], "三次握手流程")
        self.assertEqual(saved["status"], "partial")
