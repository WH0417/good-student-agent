from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import patch
import zipfile

from good_student import study_translation as language


class StudyTranslationTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_status_and_installer_repair_missing_or_empty_model_files(self):
        scripts = Path(__file__).resolve().parents[1] / "skills/good-student/scripts"
        with patch.object(sys, "path", [str(scripts), *sys.path]):
            install = runpy.run_path(str(scripts / "setup_translation.py"))["install_model"]
        model_root = self.root / "models" / "study-translation"
        model_root.parent.mkdir()
        archived = model_root.parent / "translate-zh_en-1_9.argosmodel"
        with zipfile.ZipFile(archived, "w") as z:
            for name in language.MODEL_FILES:
                z.writestr(f"translate-zh_en-1_9/{name}", b"test model file")
        digest = sha256(archived.read_bytes()).hexdigest()
        install(model_root, "zh_en", digest)
        folder = model_root / "zh_en"
        libraries = {name: ModuleType(name) for name in ("ctranslate2", "sentencepiece")}
        with patch.dict(language.MODEL_ARCHIVES, zh_en=digest), patch.dict(sys.modules, libraries), \
                patch.object(sys, "prefix", str(self.root)):
            self.assertTrue(language.translation_status()["targets"]["en"])
            (folder / "sentencepiece.model").unlink()
            self.assertFalse(language.translation_status()["targets"]["en"])
            install(model_root, "zh_en", digest)
            (folder / "model/model.bin").write_bytes(b"")
            self.assertFalse(language.translation_status()["targets"]["en"])
            install(model_root, "zh_en", digest)
            self.assertEqual((folder / "model/model.bin").read_bytes(), b"test model file")
            (folder / "installed.sha256").write_text("wrong digest", encoding="ascii")
            self.assertFalse(language.translation_status()["targets"]["en"])
            install(model_root, "zh_en", digest)
            self.assertTrue(language.translation_status()["targets"]["en"])

    def test_reviewed_cache_precedes_model_even_in_mixed_batch(self):
        language.save_reviewed_translations(self.root, {"原题": "Original question"}, "en")
        texts = [" 原题 ", "未翻译", "Already English", "\n", "`保留代码`"]
        with patch.object(language, "_model", side_effect=language.TranslationUnavailable("missing")):
            self.assertEqual(language.cached_translations(self.root, texts, "en"),
                             [" Original question ", None, "Already English", "\n", "`保留代码`"])
            self.assertEqual(language.translate_texts(self.root, [texts[0]], "en"), [" Original question "])
            with self.assertRaises(language.TranslationUnavailable):
                language.translate_texts(self.root, texts, "en")

    def test_preserves_structure_and_command_literals(self):
        source = "## **权限**\n查看 `ls -l` 或 [配置](/etc/config) 中的 $x^2$。\n```sh\nls -la /tmp/a\n```"
        translations = {"权限": "Permissions", "查看": "See", "或": "or", "配置": "settings", "中的": "in"}
        with patch.object(language, "_infer", side_effect=lambda chunks, _: {k: translations[k] for k in chunks}):
            value = language.translate_texts(self.root, [source], "en")[0]
        self.assertEqual(value, "## **Permissions**\nSee `ls -l` or [settings](/etc/config) in $x^2$.\n```sh\nls -la /tmp/a\n```")
        with patch.object(language, "_model", side_effect=AssertionError("Unexpected model invocation")):
            self.assertEqual(language.translate_texts(self.root, [source], "en"), [value])

    def test_simultaneous_requests_share_results_and_course_overrides_are_isolated(self):
        other = self.root / "another-course"
        other.mkdir()
        calls = []

        def infer(chunks, _):
            calls.extend(chunks)
            return dict.fromkeys(chunks, "Machine view")

        with patch.object(language, "_infer", side_effect=infer), ThreadPoolExecutor(3) as pool:
            tasks = [pool.submit(language.translate_texts, self.root, ["重点"], "en") for _ in range(3)]
            self.assertEqual([task.result() for task in tasks], [["Machine view"]] * 3)
        self.assertEqual(calls, ["重点"])
        language.save_reviewed_translations(self.root, {"重点": "Exam focus"}, "en")
        self.assertEqual(language.cached_translations(self.root, ["重点"], "en"), ["Exam focus"])
        self.assertEqual(language.cached_translations(other, ["重点"], "en"), [None])

    def test_translates_english_inside_localized_heading_without_losing_long_text(self):
        provided = "第 3 页 · File permissions"
        english = "Explain how permissions work. " * 30
        with patch.object(language, "_infer", side_effect=lambda chunks, _: {k: "权限" for k in chunks}):
            titles = language.translate_texts(self.root, [provided, "ls -la /home/test"], "zh-CN")
        self.assertEqual(titles, ["第 3 页 · 权限", "ls -la /home/test"])
        pieces = language._pieces(english, "zh-CN")
        self.assertEqual("".join(fragment for _, fragment in pieces), english)
        self.assertTrue(all(len(text) <= 180 for prose, text in pieces if prose))

    def test_existing_english_and_unquoted_command_arguments_survive_english_view(self):
        values = ["概念：The kernel schedules processes and manages memory.", "使用 ls -la /tmp 显示权限。"]
        with patch.object(language, "_infer", side_effect=lambda chunks, _: {chunk: "Translated" for chunk in chunks}):
            result = language.translate_texts(self.root, values, "en")
        self.assertIn("The kernel schedules processes and manages memory.", result[0])
        self.assertIn("ls -la /tmp", result[1])

    def test_missing_placeholder_falls_back_to_course_terminology(self):
        sentence = "先理解栈的后进先出原则，再学习基本操作并完成典型练习。"
        def dropping_model(chunks, _):
            return {chunk: "Model omitted the marker" for chunk in chunks}
        with patch.object(language, "_infer", side_effect=dropping_model):
            results = language.translate_texts(self.root, [sentence, "栈遵循后进先出原则。", "先进先出队列"], "en")
        self.assertIn("last-in, first-out (LIFO) principle of a stack", results[0])
        self.assertIn("stack", results[1])
        self.assertIn("last-in, first-out", results[1])
        self.assertEqual(results[2], "first-in, first-out (FIFO) queue")
        self.assertFalse(language._term_spans("这家客栈建于明朝。", "en"))

    def test_installed_model_translates_the_stack_summary_and_preserves_commands(self):
        if not language.translation_status()["targets"]["en"]:
            self.skipTest("Optional local Chinese-to-English model is not installed")
        sources = ["先理解栈的后进先出原则，再学习基本操作并完成典型练习。",
                   "使用 ls -la /tmp 查看所有文件。", "运行 chmod 644 file.txt 修改权限。"]
        summary, listing, permissions = language.translate_texts(self.root, sources, "en")
        self.assertIn("last-in, first-out (LIFO) principle of a stack", summary)
        self.assertNotIn("inn", summary.lower().split())
        self.assertIn("ls -la /tmp", listing)
        self.assertIn("chmod 644 file.txt", permissions)

    def test_english_uppercase_headings_keep_acronyms_and_use_natural_case(self):
        self.assertEqual(language._heading_case("NETWORK CONFIGURATION"), "Network configuration")
        self.assertEqual(language._heading_case("DNS AND CPU SECURITY"), "DNS and CPU security")
        self.assertFalse(language._needs_translation("CPU", "zh-CN"))
        self.assertFalse(language._needs_translation("TCP/IP", "zh-CN"))
        self.assertTrue(language._needs_translation("PERMISSIONS", "zh-CN"))
        if language.translation_status()["targets"]["zh-CN"]:
            result = language.translate_texts(self.root, ["NETWORK CONFIGURATION", "PERMISSIONS", "SECURITY", "CPU"], "zh-CN")
            self.assertIn("网络配置", result[0])
            self.assertEqual(result[1:3], ["权限", "安全"])
            self.assertEqual(result[-1], "CPU")
