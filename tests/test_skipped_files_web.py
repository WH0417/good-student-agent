"""Skipped material feedback in the workbench, with a local, in-memory API."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import parse_qs, urlsplit

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


WEB = Path(__file__).resolve().parents[1] / "web"
BASE = "http://127.0.0.1:9179/"


@unittest.skipUnless(sync_playwright, "Playwright is required for workbench browser tests")
class SkippedFilesWebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        try:
            cls.browser = pw.chromium.launch(channel="chrome")
        except Error:
            try:
                cls.browser = pw.chromium.launch()
            except Error:
                raise unittest.SkipTest("Chrome or Playwright Chromium is required")

        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(5000)
        self.errors, self.uploads, self.scans, self.jobs = [], [], [], []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.courses = {key: {"id": key, "name": key, "mode": "high"} for key in ("Linux", "Java")}
        self.scan_result = {
            "files": [{"name": "lesson.md", "path": "D:/project/lesson.md", "size": 12, "kind": "material"}],
            "skipped": [{"name": "project/.git/", "reason": "隐藏目录或文件"},
                        {"name": "settings.py", "reason": "敏感配置文件"}],
        }
        self.job_result = {"id": "job1", "status": "queued", "source_ids": ["s1"], "kind": "build"}
        self.page.route(BASE + "**", self.respond)
        self.page.goto(BASE + "?course=Linux&page=materials#token=test")
        expect(self.page.locator("#course-select")).to_have_value("Linux")
        expect(self.page.locator("#pending-files")).to_be_visible()

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def respond(self, route):
        req = route.request
        url = urlsplit(req.url)
        query = parse_qs(url.query)
        if not url.path.startswith("/api/"):
            return route.fulfill(path=str(WEB / (url.path.lstrip("/") or "index.html")))
        data = {}
        if url.path == "/api/courses":
            data = list(self.courses.values())
        elif url.path == "/api/course":
            data = {"course": self.courses[query["course_id"][0]], "sources": [], "jobs": []}
        elif url.path == "/api/scan":
            self.scans.append(req.post_data_json)
            data = self.scan_result
        elif url.path == "/api/upload":
            name = query["filename"][0]
            self.uploads.append(query.get("relative_path", [name])[0])
            data = {"name": name, "path": "D:/stage/" + name, "size": 12,
                    "kind": "code" if name.endswith(".py") else "material"}
        elif url.path == "/api/jobs" and req.method == "POST":
            self.jobs.append(req.post_data_json)
            data = self.job_result
        return route.fulfill(json={"ok": True, "data": data})

    def scan(self):
        self.page.get_by_label("资料文件夹路径", exact=True).fill("D:/project")
        self.page.get_by_role("button", name="扫描文件", exact=True).click()
        expect(self.page.locator("#skipped-files")).to_be_visible()
        self.assertTrue(self.scans[-1].get("include_skipped"))

    def details(self):
        panel = self.page.locator("#skipped-files")
        expect(panel).to_be_visible()
        expect(panel.locator("summary")).to_contain_text(re.compile("已跳过|Skipped", re.I))
        if not panel.evaluate("node => node.open"):
            panel.locator("summary").click()
        return panel

    def test_pdf_role_on_import_and_archived_materials(self):
        p = self.page
        self.scan_result["files"].append({"name":"课程.PDF", "path":"D:/project/课程.PDF",
                                         "kind":"material", "size":1245})
        self.scan()
        pdf = p.get_by_label("课程.PDF 的资料类型", exact=True)
        expect(pdf).to_have_value("material")
        expect(p.get_by_label("lesson.md 的资料类型", exact=True).locator("option[value=pdf_slides]")).to_have_count(0)
        pdf.select_option(label="按 PPT 讲解")
        p.get_by_role("button", name="提交整理任务", exact=True).click()
        p.wait_for_function("() => !document.querySelector('#toast').hidden")
        self.assertEqual(self.jobs[0]["settings"]["file_kinds"]["D:/project/课程.PDF"], "pdf_slides")
        source = {"id":"s1", "kind":"material", "filename":"课堂资料.pdf", "pdf_display":"slides", "status":"complete"}
        def reclassify(route):
            payload = route.request.post_data_json
            self.assertEqual(payload['source_id'], "s1")
            source['pdf_role'] = payload['pdf_role']
            route.fulfill(json={"ok":True,"data":payload})
        p.route(BASE + 'api/course?*', lambda route: route.fulfill(json={"ok": True, "data": {
            "course":self.courses["Linux"], "sources":[source], "jobs":[]}}))
        p.route(BASE + 'api/pdf-role', reclassify)
        p.reload()
        select = p.locator(".pdf-role")
        expect(select.locator("option:checked")).to_contain_text("自动 · PPT 课件")
        select.select_option(label="作为教材")
        expect(p.locator("#toast")).to_contain_text("已保存 PDF 用途")
        p.reload()
        expect(select).to_have_value("book")
        self.assertEqual(len(self.jobs), 1)

    def test_scan_submit_and_clear_preserve_valid_files(self):
        self.scan()
        panel = self.details()
        for text in ("project/.git/", "隐藏目录或文件", "settings.py", "敏感配置文件"):
            expect(panel).to_contain_text(text)
        expect(self.page.locator("#pending-files .file-item")).to_have_count(1)
        expect(self.page.locator("#pending-files [data-pending-path]")).to_be_checked()
        self.page.locator("#clear-skipped-files").click()
        expect(panel).to_be_hidden()
        expect(self.page.locator("#pending-files [data-pending-path]")).to_be_checked()
        self.job_result["skipped"] = [{"name": "other/config.js", "reason": "敏感配置文件"}]
        self.page.get_by_role("button", name="提交整理任务", exact=True).click()
        expect(self.details()).to_contain_text("other/config.js")
        self.assertEqual(self.jobs[0]["files"], ["D:/project/lesson.md"])
        self.assertEqual(list(self.jobs[0]["settings"]["file_kinds"]), ["D:/project/lesson.md"])
        self.assertNotIn("settings.py", str(self.jobs))

    def test_skips_survive_language_toggle_and_do_not_leak_across_courses(self):
        self.page.set_viewport_size({"width": 390, "height": 780})
        self.scan()
        self.page.locator("#language-toggle").click()
        panel = self.details()
        expect(panel).to_contain_text("settings.py")
        expect(panel).to_contain_text(re.compile("hidden", re.I))
        expect(panel).to_contain_text(re.compile("sensitive|credentials", re.I))
        expect(panel).not_to_contain_text(re.compile("[一-鿿]"))
        self.assertTrue(self.page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        self.page.locator("#course-select").select_option("Java")
        expect(self.page.locator("#breadcrumb-course")).to_have_text("Java")
        expect(panel).to_be_hidden()
        expect(self.page.locator("#pending-files .file-item")).to_have_count(0)

    def test_empty_scan_reports_all_skips_and_creates_no_task(self):
        self.scan_result["files"] = []
        self.scan()
        panel = self.details()
        expect(panel).to_contain_text("project/.git/")
        expect(panel).to_contain_text("settings.py")
        expect(self.page.locator("#pending-files .file-item")).to_have_count(0)
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.uploads, [])

    def test_large_skip_list_preserves_names_as_plain_text_and_loads_remaining_items(self):
        skipped = [{"name": f"project/build/{i}.class", "reason": "编译或构建产物"}
                   for i in range(54)]
        skipped.append({"name": "src/<b>settings</b>.py", "reason": "敏感配置文件"})
        self.scan_result["skipped"] = skipped
        self.scan()
        panel = self.details()
        expect(panel.locator("summary")).to_contain_text("55")
        panel.get_by_role("button", name="显示更多", exact=True).click()
        expect(panel.locator("li")).to_have_count(55)
        expect(panel).to_contain_text("src/<b>settings</b>.py")
        expect(panel.locator("b")).to_have_count(0)
        expect(self.page.locator("#pending-files [data-pending-path]")).to_be_checked()

    def test_file_picker_skips_before_upload_and_code_index_reports_late_skips(self):
        p = self.page
        with p.expect_file_chooser() as picker:
            p.get_by_role("button", name="选择文件", exact=True).click()
        names = ["settings.py", "one.py", ".hidden.py", "two.py", "vendor.min.js"]
        picker.value.set_files([{"name": name, "mimeType": "text/plain", "buffer": b"print(1)"} for name in names])
        expect(p.locator("#pending-files .file-item")).to_have_count(2)
        panel = self.details()
        for name in ("settings.py", ".hidden.py", "vendor.min.js"):
            expect(panel).to_contain_text(name)
        self.assertEqual(self.uploads, ["one.py", "two.py"])
        expect(p.locator("#upload-issues")).to_be_hidden()
        self.job_result.update(kind="code_index", status="completed", indexed=1, source_ids=[],
                               skipped=[{"name": "two.py", "reason": "敏感配置文件"}])
        p.locator("#index-code-only").click()
        expect(panel).to_contain_text("two.py")
        self.assertEqual(self.jobs[0]["files"], ["D:/stage/one.py", "D:/stage/two.py"])

    def test_server_skip_during_upload_is_not_an_upload_failure_and_next_file_is_kept(self):
        p = self.page
        p.route(re.compile(r"/api/upload\?.*filename=blocked\.py"), lambda route: route.fulfill(json={
            "ok": True, "data": {"skipped": [{"name": "blocked.py", "reason": "敏感配置文件"}]}}))
        with p.expect_file_chooser() as picker:
            p.get_by_role("button", name="选择文件", exact=True).click()
        picker.value.set_files([{"name": file, "mimeType": "text/plain", "buffer": b"example"}
                                for file in ("blocked.py", "lesson.md")])
        expect(p.locator("#pending-files .file-item")).to_have_count(1)
        expect(p.locator("#pending-files")).to_contain_text("lesson.md")
        panel = self.details()
        expect(panel).to_contain_text("blocked.py")
        expect(panel).to_contain_text("敏感配置文件")
        expect(p.locator("#upload-issues")).to_be_hidden()
        self.assertEqual(self.uploads, ["lesson.md"])

    def test_all_files_filtered_at_submission_never_offer_processing_authorization(self):
        self.scan()
        self.details()
        self.page.locator("#clear-skipped-files").click()
        self.job_result = {"kind": "skipped", "status": "skipped",
                           "skipped": [{"name": "lesson.md", "path": "D:/project/lesson.md",
                                        "reason": "敏感配置文件"}]}
        self.page.get_by_role("button", name="提交整理任务", exact=True).click()
        expect(self.details()).to_contain_text("lesson.md")
        expect(self.page.locator("#pending-files .file-item")).to_have_count(0)
        expect(self.page.locator("#consent-dialog")).to_be_hidden()
        self.assertEqual(len(self.jobs), 1)

    def test_folder_upload_omits_dependencies_and_keeps_the_relative_path(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            for name in ("src/demo.py", "node_modules/package/main.js", ".git/index.txt", "scripts/config.py"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"example")
            with self.page.expect_file_chooser() as picker:
                self.page.get_by_role("button", name="选择文件夹", exact=True).click()
            picker.value.set_files(str(root))
            expect(self.page.locator("#pending-files .file-item")).to_have_count(1)
            panel = self.details()
            for path in ("project/node_modules", "project/.git", "project/scripts/config.py"):
                expect(panel).to_contain_text(path)
            expect(panel).to_contain_text("依赖")
            self.assertEqual(self.uploads, ["project/src/demo.py"])
            expect(self.page.locator("#upload-issues")).to_be_hidden()
