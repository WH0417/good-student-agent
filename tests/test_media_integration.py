from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from good_student.service import StudentService
from good_student.storage import DataError


def recognition(text, status="complete", *, engine="test"):
    return {"status": status, "pages": [{"number": 1, "text": text}],
            "segments": [{"text": text, "speaker": "unknown",
                          "locator": {"paragraph": 1, "timestamp": "00:01", "start": 1, "end": 3}}],
            "warnings": [] if status == "complete" else ["后续部分未识别"],
            "processing": {"engine": engine}}


class MediaFlowTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.service = StudentService(self.root / "data")
        self.course = self.service.store.create("数据结构", "pass")["course"]["id"]

    def binary(self, name):
        path = self.root / name
        path.write_bytes(b"Synthetic adapter input")
        return path

    def test_import_audio_automatically_transcribes_and_keeps_evidence(self):
        result = recognition("二叉树一定会考。")
        with patch("good_student.audio.transcribe_audio", return_value=result) as adapter:
            imported = self.service.import_material(self.course, self.binary("lecture.wav"), "audio", speaker="teacher")
        adapter.assert_called_once()
        self.assertEqual(imported["source"]["status"], "complete")
        self.assertEqual(imported["new_focus"], 1)
        state = self.service.store.read(self.course)
        focus = next(iter(state["focus"].values()))
        self.assertEqual(focus["evidence"][0]["source_id"], imported["source"]["id"])
        self.assertEqual(focus["evidence"][0]["locator"]["timestamp"], "00:01")
        self.assertEqual(state["lectures"][imported["lecture_id"]]["status"], "complete")

    def test_unknown_audio_speaker_is_not_automatically_teacher(self):
        with patch("good_student.audio.transcribe_audio", return_value=recognition("队列是重点。")):
            self.service.import_material(self.course, self.binary("unknown.m4a"), "audio")
        self.assertEqual(self.service.status(self.course)["active_focus"], 0)

    def test_scanned_exam_becomes_source_backed_question_bank(self):
        scanned = recognition("1. What is one plus one?\nAnswer: 2")
        with patch("good_student.ocr.process_document", return_value=scanned) as adapter:
            result = self.service.import_material(self.course, self.binary("scan.png"), "exam")
        adapter.assert_called_once()
        self.assertEqual(result["source"]["status"], "complete")
        state = self.service.store.read(self.course)
        self.assertEqual(len(state["questions"]), 1)
        question = next(iter(state["questions"].values()))
        self.assertEqual(question["source_id"], result["source"]["id"])
        self.assertEqual(self.service.answer(self.course, question["id"], "2.4")["result"], "wrong")

    def test_partial_media_retry_does_not_duplicate_focus(self):
        audio = self.binary("partial.wav")
        with patch("good_student.audio.transcribe_audio", return_value=recognition("队列是重点。", "partial")):
            first = self.service.import_material(self.course, audio, "audio", speaker="teacher")
        self.assertEqual(first["source"]["status"], "partial")
        with patch("good_student.audio.transcribe_audio", return_value=recognition("队列是重点。")):
            self.service.process_source(self.course, first["source"]["id"])
        state = self.service.store.read(self.course)
        self.assertEqual(len(state["focus"]), 1)
        self.assertEqual(len(next(iter(state["focus"].values()))["evidence"]), 1)
        self.assertEqual(state["sources"][first["source"]["id"]]["status"], "complete")

    def test_single_file_reimport_reuses_readable_ocr_and_retries_only_real_gaps(self):
        path = self.binary("课程试卷.pdf")
        partial = {**recognition("已识别文字需要核对", "partial"),
                   "page_results": [{"page": 1, "status": "partial", "method": "ocr", "line_count": 1}]}
        with patch("good_student.ocr.process_document", return_value=partial) as adapter:
            first = self.service.import_material(self.course, path, "exam")
            revision = self.service.store.read(self.course)["revision"]
            second = self.service.import_material(self.course, path, "exam")
            self.assertTrue(second["duplicate"])
            self.assertEqual(adapter.call_count, 1)
            self.assertEqual(self.service.store.read(self.course)["revision"], revision)
            sid = first["source"]["id"]
            with self.service.store.transaction(self.course) as state:
                state["sources"][sid]["page_results"].append({"page": 2, "status": "failed"})
            self.service.import_material(self.course, path, "exam")
            self.assertTrue(adapter.call_args.kwargs["retry_missing_only"])
            self.service.process_source(self.course, sid)
            self.assertFalse(adapter.call_args.kwargs.get("retry_missing_only", False))

    def test_retry_cannot_read_other_courses_source(self):
        audio = self.binary("pending.wav")
        first = self.service.import_material(self.course, audio, "audio", auto_process=False)
        other = self.service.store.create("英语", "high")["course"]["id"]
        with self.assertRaises(DataError):
            self.service.process_source(other, first["source"]["id"])

    def test_partial_pdf_retry_keeps_old_pages_and_new_pages_with_their_own_boxes(self):
        source = self.service.import_material(self.course, self.binary('课程.pdf'), 'material', auto_process=False)
        sid = source['source']['id']
        def output(texts, statuses, warnings):
            return {'status': 'partial', 'pages': [{'number': i, 'text': text} for i, text in enumerate(texts, 1)],
                    'segments': [{'text': text, 'locator': {'page': i, 'paragraph': 1, 'box': [i]}, 'speaker': 'unknown'}
                                 for i, text in enumerate(texts, 1) if text],
                    'page_results': [{'page': i, 'status': status, 'warnings': []} for i, status in enumerate(statuses, 1)],
                    'warnings': warnings}
        before = output(['旧版可读的首页', ''], ['complete', 'failed'], ['第 2 页：未能识别'])
        retry = output(['', '刚补回的第二页'], ['failed', 'complete'], ['第 1 页：识别组件不可用'])
        failure = {'status': 'pending', 'pages': [], 'segments': [], 'warnings': ['PDF 读取依赖未就绪']}
        with patch('good_student.ocr.process_document', side_effect=[before, retry, failure]):
            self.service.process_source(self.course, sid)
            self.service.process_source(self.course, sid)
            state = self.service.store.read(self.course)['sources'][sid]
            self.assertEqual([p['text'] for p in state['pages']], ['旧版可读的首页', '刚补回的第二页'])
            self.assertEqual([s['locator']['box'] for s in state['segments']], [[1],[2]])
            self.assertEqual(state['processing']['complete_pages'], [2])
            self.assertNotIn('第 2 页：未能识别', state['warnings'])
            self.service.process_source(self.course, sid)
        saved = self.service.store.read(self.course)['sources'][sid]
        self.assertEqual(saved['status'], 'partial')
        self.assertEqual(saved['pages'], state['pages'])
        self.assertEqual(saved['segments'], state['segments'])
        self.assertIn('PDF 读取依赖未就绪', saved['warnings'])
        self.assertIn('第 1 页：识别组件不可用', saved['warnings'])

    def test_partial_audio_retry_keeps_existing_timestamps_and_adds_new_speech(self):
        source = self.service.import_material(self.course, self.binary('课.m4a'), 'audio', auto_process=False)
        sid = source['source']['id']
        before = recognition('已经转写的片段', 'partial')
        new = recognition('后来转写的片段', 'partial')
        new['segments'][0]['locator'].update(start=4, end=6, timestamp='00:04')
        failure = {'status':'failed', 'pages':[], 'segments':[], 'warnings':['音频解码失败']}
        with patch('good_student.audio.transcribe_audio', side_effect=[before, new, failure]):
            for _ in range(3):
                self.service.process_source(self.course, sid)
        saved = self.service.store.read(self.course)['sources'][sid]
        self.assertEqual([s['locator']['start'] for s in saved['segments']], [1, 4])
        self.assertEqual(saved['pages'][0]['text'], '[00:01] 已经转写的片段\n[00:04] 后来转写的片段')
        self.assertIn('音频解码失败', saved['warnings'])

    def test_existing_v01_audio_can_be_reprocessed_without_reupload(self):
        audio = self.binary("old.wav")
        first = self.service.import_material(self.course, audio, "audio", auto_process=False)
        source_id = first["source"]["id"]
        with self.service.store.transaction(self.course) as state:
            state["sources"][source_id].pop("media_task")
        with patch("good_student.audio.transcribe_audio", return_value=recognition("队列是重点。")):
            result = self.service.process_source(self.course, source_id)
        self.assertEqual(result["source"]["status"], "complete")
        self.assertEqual(len(self.service.store.read(self.course)["sources"]), 1)


if __name__ == "__main__":
    unittest.main()
