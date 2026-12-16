"""Course removal and recovery in a browser with an isolated, in-memory API."""
from pathlib import Path
import re
import unittest
from urllib.parse import parse_qs, urlsplit

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


WEB = Path(__file__).resolve().parents[1] / "web"
BASE = "http://127.0.0.1:9179/"


@unittest.skipUnless(sync_playwright, "Playwright is needed for course management browser tests")
class CourseDeleteWebTest(unittest.TestCase):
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
                raise unittest.SkipTest("Chrome or Playwright Chromium is needed")
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(5000)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.courses = {
            "db": {"id": "db", "name": "数据库", "mode": "pass"},
            "linux": {"id": "linux", "name": "Linux", "mode": "high"},
        }
        self.deleted = {}
        self.jobs = []
        self.writes = []
        self.storage = {"courses": [], "legacy": {"staging": 0, "staging_total": 0}}
        self.storage_reads = 0
        self.page.route(BASE + "**", self.respond)

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def respond(self, route):
        req = route.request
        url = urlsplit(req.url)
        if not url.path.startswith("/api/"):
            return route.fulfill(path=str(WEB / (url.path.lstrip("/") or "index.html")))
        data = {}
        if req.method == "POST" and url.path.startswith("/api/courses/"):
            body = req.post_data_json
            self.writes.append((url.path, body))
            cid = body["course_id"]
            if url.path == "/api/courses/delete":
                data = dict(self.courses.pop(cid), deleted_at="2026-12-15T12:00:00+08:00")
                self.deleted[cid] = data
            elif url.path == "/api/courses/restore":
                data = self.deleted.pop(cid)
                data.pop("deleted_at")
                self.courses[cid] = data
            elif url.path == "/api/courses/purge":
                course = self.deleted.pop(cid)
                data = {"id": cid, "name": course["name"]}
        elif url.path == "/api/courses":
            data = list(self.courses.values())
        elif url.path == "/api/courses/deleted":
            data = list(self.deleted.values())
        elif url.path == "/api/storage":
            self.storage_reads += 1
            data = self.storage
        elif req.method == "POST" and url.path == "/api/storage/clean":
            body = req.post_data_json
            self.writes.append((url.path, body))
            item = next(course for course in self.storage["courses"] if course["id"] == body["course_id"])
            freed = sum(item[kind] for kind in body["kinds"])
            for kind in body["kinds"]:
                item[kind] = 0
            item["total"] -= freed
            data = {"freed": freed}
        elif url.path == "/api/course":
            cid = parse_qs(url.query)["course_id"][0]
            if cid in self.deleted:
                return route.fulfill(status=410, json={"ok": False, "code": "course_deleted",
                                                       "error": "课程已删除，可从「已删除课程」恢复。"})
            if cid not in self.courses:
                return route.fulfill(status=400, json={"ok": False, "error": "课程不存在"})
            data = {"course": self.courses[cid], "jobs": self.jobs, "sources": []}
        elif url.path == "/api/jobs":
            data = self.jobs
        return route.fulfill(json={"ok": True, "data": data})

    def open_course(self):
        self.page.goto(BASE + "?page=overview&course=db#token=test")
        expect(self.page.locator("#course-select")).to_have_value("db")
        expect(self.page.locator("#global-search")).to_be_enabled()

    def open_confirmation(self):
        self.page.locator("#delete-course").click()
        dialog = self.page.locator("#delete-course-dialog")
        expect(dialog).to_be_visible()
        expect(dialog).to_contain_text(self.courses["db"]["name"])
        return dialog

    def open_bin(self):
        self.deleted = {
            "old-linux": {"id": "old-linux", "name": "Linux 旧版", "deleted_at": "2026-12-15T12:00:00+08:00"},
            "old-db": {"id": "old-db", "name": "大数据批处理与分布式应用技术", "deleted_at": "2026-12-14T12:00:00+08:00"},
        }
        self.open_course()
        self.page.locator("#deleted-courses").click()
        dialog = self.page.locator("#deleted-courses-dialog")
        expect(dialog.locator(".purge-course")).to_have_count(2)
        return dialog

    def test_purge_requires_confirmation_and_only_removes_selected_deleted_course(self):
        dialog = self.open_bin()
        self.page.evaluate("""() => {
            localStorage.setItem("goodstudent_chapter_old-db", "hive");
            localStorage.setItem("goodstudent_chapter_old-linux", "shell");
        }""")
        target = self.deleted["old-db"]
        purge = dialog.locator(".deleted-course-row").filter(has_text=target["name"]).locator(".purge-course")
        purge.click()
        confirmation = self.page.locator("#purge-course-dialog")
        expect(confirmation).to_be_visible()
        expect(confirmation).to_contain_text(target["name"])
        warning = confirmation.locator("#purge-description")
        expect(warning).to_contain_text("无法恢复")
        expect(warning).to_contain_text(re.compile("删除[^。]*资料副本"))
        confirmation.locator("#cancel-purge-course").click()
        expect(confirmation).to_be_hidden()
        expect(dialog).to_be_visible()
        self.assertEqual(self.writes, [])
        self.assertEqual(self.page.evaluate("localStorage.getItem('goodstudent_chapter_old-db')"), "hive")
        purge.click()
        confirmation.locator("#confirm-purge-course").click()
        expect(confirmation).to_be_hidden()
        expect(dialog).to_be_visible()
        expect(dialog.locator(".purge-course")).to_have_count(1)
        expect(dialog).not_to_contain_text(target["name"])
        expect(dialog).to_contain_text("Linux 旧版")
        self.assertEqual(self.writes, [("/api/courses/purge", {
            "course_id": target["id"], "name": target["name"], "deleted_at": target["deleted_at"],
        })])
        self.assertEqual(list(self.deleted), ["old-linux"])
        self.assertIsNone(self.page.evaluate("localStorage.getItem('goodstudent_chapter_old-db')"))
        self.assertEqual(self.page.evaluate("localStorage.getItem('goodstudent_chapter_old-linux')"), "shell")
        expect(self.page.locator("#course-select")).to_have_value("db")
        expect(self.page.locator("#course-select option")).to_have_count(2)

    def test_purge_failure_keeps_confirmation_and_course(self):
        dialog = self.open_bin()
        self.page.route(BASE + "api/courses/purge", lambda route: route.fulfill(
            status=409, json={"ok": False, "error": "课程已变更，请刷新后重试"}))
        dialog.locator(".purge-course").first.click()
        confirmation = self.page.locator("#purge-course-dialog")
        confirmation.locator("#confirm-purge-course").click()
        expect(confirmation.locator("#purge-course-error")).to_contain_text("课程已变更")
        expect(confirmation).to_be_visible()
        confirmation.locator("#cancel-purge-course").click()
        expect(dialog).to_be_visible()
        expect(dialog.locator(".restore-course")).to_have_count(2)
        self.assertEqual(len(self.deleted), 2)

    def test_purge_mobile_layout_keeps_actions_in_view(self):
        self.page.set_viewport_size({"width": 350, "height": 750})
        dialog = self.open_bin()
        self.assertTrue(dialog.locator("#deleted-course-list").evaluate("el => el.scrollWidth <= el.clientWidth"))
        row = dialog.locator(".deleted-course-row").filter(has_text=self.deleted["old-db"]["name"])
        expect(row.locator(".restore-course")).to_be_in_viewport(ratio=1)
        expect(row.locator(".purge-course")).to_be_in_viewport(ratio=1)
        row.locator(".purge-course").click()
        confirmation = self.page.locator("#purge-course-dialog")
        expect(confirmation).to_be_visible()
        self.assertTrue(confirmation.evaluate("el => el.scrollWidth <= el.clientWidth"))
        expect(confirmation.locator("#confirm-purge-course")).to_be_in_viewport(ratio=1)
        expect(confirmation.locator("#cancel-purge-course")).to_be_in_viewport(ratio=1)
        self.page.keyboard.press("Escape")
        expect(confirmation).to_be_hidden()
        expect(dialog).to_be_visible()
        self.assertEqual(self.writes, [])

    def open_storage(self):
        mb = 1024 * 1024
        self.storage["courses"] = [
            {"id": cid, "name": course["name"], "total": 10 * mb,
             "sources": 4 * mb, "packages": 2 * mb, "cache": mb,
             "backups": 0, "backups_total": 2 * mb, "staging": 0, "staging_total": mb,
             "duplicates": mb, "busy": cid == "linux"}
            for cid, course in self.courses.items()
        ]
        self.open_course()
        self.page.locator("#storage-manager").click()
        dialog = self.page.locator("#storage-dialog")
        expect(dialog).to_be_visible()
        expect(dialog.locator('.storage-row[data-course-id="db"] input[value="cache"]')).to_be_visible()
        return dialog

    def test_storage_clean_only_selected_course_and_kind_after_confirmation(self):
        dialog = self.open_storage()
        row = dialog.locator('.storage-row[data-course-id="db"]')
        cache = row.locator('input[value="cache"]')
        clean = row.locator(".storage-clean")
        expect(dialog.locator('input[type="checkbox"]:checked')).to_have_count(0)
        expect(clean).to_be_disabled()
        cache.check()
        expect(clean).to_be_enabled()
        clean.click()
        expect(self.page.locator("#storage-target")).to_contain_text("数据库")
        expect(self.page.locator("#storage-items")).to_contain_text("缓存")
        expect(self.page.locator("#storage-notice")).to_contain_text("保留原始资料、复习包和学习记录")
        self.page.locator("#cancel-storage-clean").click()
        expect(dialog).to_be_visible()
        self.assertEqual(self.writes, [])
        cache.check()
        reads = self.storage_reads
        clean.click()
        self.page.locator("#confirm-storage-clean").click()
        expect(self.page.locator("#storage-confirm-dialog")).to_be_hidden()
        expect(dialog).to_be_visible()
        expect(cache).to_be_disabled()
        expect(row.locator('input[value="duplicates"]')).to_be_enabled()
        self.assertGreater(self.storage_reads, reads)
        self.assertEqual(self.writes, [("/api/storage/clean", {"course_id": "db", "kinds": ["cache"]})])
        self.assertEqual(self.storage["courses"][1]["cache"], 1024 * 1024)
        expect(self.page.locator("#course-select")).to_have_value("db")

    def test_storage_protects_unavailable_and_busy_items(self):
        dialog = self.open_storage()
        expect(dialog.locator(".storage-row")).to_have_count(2)
        current = dialog.locator('.storage-row[data-course-id="db"]')
        for kind in ("backups", "staging"):
            expect(current.locator(f'input[value="{kind}"]')).to_be_disabled()
        busy = dialog.locator('.storage-row[data-course-id="linux"]')
        expect(busy.locator('input[value="cache"]')).to_be_hidden()
        busy.locator("summary").click()
        expect(busy.locator('input[value="cache"]')).to_be_visible()
        expect(busy.locator('input[type="checkbox"]:enabled')).to_have_count(0)
        expect(busy.locator(".storage-clean")).to_be_disabled()
        self.assertEqual(self.writes, [])

    def test_storage_mobile_english_and_legacy_staging(self):
        self.page.set_viewport_size({"width": 350, "height": 750})
        self.page.add_init_script("localStorage.setItem('goodstudent_language', 'en')")
        self.courses["db"]["name"] = "Database and distributed data processing"
        self.storage["legacy"] = {"staging": 1024 * 1024, "staging_total": 2 * 1024 * 1024}
        dialog = self.open_storage()
        expect(dialog).to_contain_text(re.compile("storage", re.I))
        expect(dialog.locator(".storage-row")).to_have_count(3)
        row = dialog.locator('.storage-row[data-course-id="db"]')
        expect(row).to_contain_text(re.compile("cache", re.I))
        expect(row).not_to_contain_text(re.compile("[一-鿿]"))
        legacy = dialog.locator('.storage-row[data-course-id="legacy"]')
        legacy.locator("summary").click()
        staging = legacy.locator('input[value="staging"]')
        expect(staging).to_be_enabled()
        expect(staging).not_to_be_checked()
        staging.check()
        expect(legacy.locator(".storage-clean")).to_be_enabled()
        self.assertTrue(dialog.evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.assertTrue(legacy.evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.assertEqual(self.writes, [])

    def test_cancel_then_confirm_only_the_selected_course(self):
        self.open_course()
        dialog = self.open_confirmation()
        self.page.locator("#cancel-delete-course").click()
        expect(dialog).to_be_hidden()
        self.assertEqual(self.writes, [])
        self.open_confirmation()
        self.page.locator("#confirm-delete-course").click()
        expect(dialog).to_be_hidden()
        expect(self.page.locator("#course-select")).to_have_value("linux")
        expect(self.page.locator("#breadcrumb-course")).to_have_text("Linux")
        expect(self.page.locator("#course-select option")).to_have_count(1)
        self.assertEqual(self.writes, [
            ("/api/courses/delete", {"course_id": "db", "name": "数据库"}),
        ])
        self.page.reload()
        expect(self.page.locator("#course-select")).to_have_value("linux")
        expect(self.page.locator("#global-search")).to_be_enabled()

    def test_last_course_can_be_recovered_after_reload_on_mobile(self):
        self.courses.pop("linux")
        p = self.page
        p.set_viewport_size({"width": 390, "height": 844})
        self.open_course()
        # Compact mobile selects must still have room for a full line of Chinese text.
        self.assertTrue(p.locator("#course-select").evaluate("""select => {
            const style = getComputedStyle(select);
            const room = select.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
            return room >= parseFloat(style.fontSize) * 1.2;
        }"""))
        self.open_confirmation()
        p.locator("#confirm-delete-course").click()
        expect(p.locator("#main")).to_contain_text("暂无课程")
        expect(p.locator("#global-search")).to_be_disabled()
        p.reload()
        expect(p.locator("#main")).to_contain_text("暂无课程")
        p.locator("#deleted-courses").click()
        dialog = p.locator("#deleted-courses-dialog")
        expect(dialog).to_contain_text("数据库")
        dialog.locator(".restore-course").click()
        expect(p.locator("#course-select")).to_have_value("db")
        expect(p.locator("#breadcrumb-course")).to_have_text("数据库")
        expect(p.locator("#global-search")).to_be_enabled()
        self.assertEqual(self.writes[-1], ("/api/courses/restore", {"course_id": "db"}))
        self.assertFalse(self.deleted)
        self.assertTrue(p.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_another_tab_deleted_the_course_while_confirmation_was_open(self):
        self.open_course()
        dialog = self.open_confirmation()
        self.deleted["db"] = self.courses.pop("db")
        self.page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(dialog).to_be_hidden()
        expect(self.page.locator("#course-select")).to_have_value("linux")
        expect(self.page.locator("#breadcrumb-course")).to_have_text("Linux")
        self.assertNotIn("course=db", self.page.url)
        self.assertEqual(self.writes, [])

    def test_unfinished_job_prevents_confirmation(self):
        self.jobs.append({"id": "build1", "kind": "build", "course_id": "db",
                          "status": "running", "stage": "整理章节"})
        self.open_course()
        self.open_confirmation()
        expect(self.page.locator("#confirm-delete-course")).to_be_disabled()
        self.page.locator("#cancel-delete-course").click()
        self.assertEqual(self.writes, [])

    def test_same_name_courses_are_deleted_by_id(self):
        self.courses["linux"]["name"] = self.courses["db"]["name"]
        self.open_course()
        self.page.locator("#course-select").select_option("linux")
        expect(self.page.locator("#global-search")).to_be_enabled()
        self.open_confirmation()
        self.page.locator("#confirm-delete-course").click()
        expect(self.page.locator("#course-select")).to_have_value("db")
        self.assertEqual(list(self.deleted), ["linux"])
        self.assertEqual(list(self.courses), ["db"])

    def test_delete_error_keeps_course_and_allows_cancel(self):
        self.open_course()
        self.page.route(BASE + "api/courses/delete", lambda route: route.fulfill(
            status=400, json={"ok": False, "error": "本地课程正在更新，请稍后重试"}))
        dialog = self.open_confirmation()
        self.page.locator("#confirm-delete-course").click()
        expect(dialog.locator("#delete-course-error")).to_contain_text("正在更新")
        self.page.locator("#cancel-delete-course").click()
        expect(self.page.locator("#course-select")).to_have_value("db")
        expect(self.page.locator("#course-select option")).to_have_count(2)

    def test_english_action_and_dialog_preserve_original_course_name(self):
        self.courses["db"]["name"] = "Database <SQL>"
        self.page.add_init_script("localStorage.setItem('goodstudent_language', 'en')")
        self.open_course()
        expect(self.page.locator("#delete-course")).to_have_accessible_name("Delete course")
        dialog = self.open_confirmation()
        self.assertIn("delete", dialog.inner_text().lower())
        expect(dialog.locator("sql")).to_have_count(0)
        self.page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        self.assertEqual(self.writes, [])
