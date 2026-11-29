"""Browser regression coverage for locally translated study content."""
from base64 import b64decode
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Playwright is needed for the study-language browser tests")
class StudyLanguageWebTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        try:
            browser = pw.chromium.launch(channel="chrome")
        except Error:
            try:
                browser = pw.chromium.launch()
            except Error:
                self.skipTest("Chrome or Playwright Chromium is needed")
        self.addCleanup(browser.close)
        self.page = browser.new_page()
        self.page.set_default_timeout(5000)
        self.page.set_content("""
          <span id="breadcrumb-course">Linux</span><select id="course-select"></select>
          <div id="study-language-bar" hidden><span id="study-language-state"></span>
            <button id="study-language-original"></button><button id="study-language-action"></button></div>
          <main id="main"><div class="hero-copy"><h2>系统简介</h2><p>使用命令</p></div>
            <div class="markdown"><strong>权限</strong><code>echo 权限</code></div>
            <details><summary>Example</summary><div class="markdown">参考解析</div></details>
            <label class="question-option"><input type="radio" value="B">
              <span><span translate="no">B. </span>启动系统</span></label>
            <textarea>我的草稿</textarea><div class="source-refs">我的课件.ppt</div></main>
        """)
        self.page.add_script_tag(path=str(Path(__file__).resolve().parents[1] / "web/study-language.js"))
        self.page.evaluate("""() => {
          window.language = 'en';
          window.workbenchI18n = {get locale() {return language}, ui: (zh,en) => language === 'en' ? en : zh};
          window.en = {'系统简介':'System overview','使用命令':'Using commands','权限':'Permissions',
            '参考解析':'Reference explanation','启动系统':'Start the system'};
          window.zh = {'Study plan':'学习计划'};
          window.calls = [];
        }""")

    def test_cached_reading_then_setup_and_reversible_dynamic_content(self):
        p = self.page
        p.evaluate("""() => {
          let ready = false;
          workbenchStudyLanguage.start(async (path, body) => {
            if (path.endsWith('/prepare')) { ready = true; return {}; }
            if (path.endsWith('/status')) return {status:'ready'};
            calls.push(...body.texts);
            const translations = body.texts.map(s => (body.locale === 'en' ? en : zh)[s] || s);
            if (!ready) throw Object.assign(Error('model missing'), {code:'translation_setup_required',
              data:{translations:body.texts.map(s => s === '系统简介' ? en[s] : null)}});
            return {translations};
          }, () => 'course-test');
        }""")
        p.get_by_text("System overview", exact=True).wait_for()
        p.get_by_role("button", name="Set up local translation").click()
        p.get_by_text("Using commands", exact=True).wait_for()
        self.assertNotIn("参考解析", p.evaluate("calls"))
        p.locator("summary").click()
        p.get_by_text("Reference explanation", exact=True).wait_for()
        self.assertEqual(p.locator("code").inner_text(), "echo 权限")
        self.assertEqual(p.locator(".source-refs").inner_text(), "我的课件.ppt")
        self.assertEqual(p.locator("textarea").input_value(), "我的草稿")
        self.assertEqual(p.locator(".question-option > span").inner_text(), "B. Start the system")
        self.assertEqual(p.locator("input").input_value(), "B")
        p.get_by_role("button", name="Show originals").click()
        p.get_by_text("系统简介", exact=True).wait_for()
        p.get_by_role("button", name="Show translation").click()
        p.get_by_text("System overview", exact=True).wait_for()
        p.evaluate("""() => {window.language = 'zh-CN'; const p=document.createElement('p');
          p.className='markdown'; p.textContent='Study plan'; document.querySelector('main').append(p);}""")
        p.get_by_text("学习计划", exact=True).wait_for()
        p.get_by_text("系统简介", exact=True).wait_for()

    def test_uppercase_english_headings_and_technical_identifiers(self):
        p = self.page
        p.evaluate("""() => {
          language='zh-CN';
          const words = {'NETWORK CONFIGURATION': '网络配置','LEARNING OBJECTIVES': '学习目标','PERMISSIONS': '权限设置'};
          document.querySelector('main').innerHTML = Object.keys(words).concat(['TCP/IP','CPU / GPU','MAX_SIZE'])
            .map(s => '<h2 data-study-text>'+s+'</h2>').join('');
          workbenchStudyLanguage.start(async (path, body) => {
            calls.push(...body.texts);
            return {translations:body.texts.map(s => words[s])};
          }, () => 'course-test');
        }""")
        for title in ("网络配置", "学习目标", "权限设置", "TCP/IP", "CPU / GPU", "MAX_SIZE"):
            p.get_by_text(title, exact=True).wait_for()
        self.assertCountEqual(p.evaluate("calls"), ["NETWORK CONFIGURATION", "LEARNING OBJECTIVES", "PERMISSIONS"])

    def test_previous_course_response_cannot_replace_current_page(self):
        p = self.page
        p.evaluate("""() => {
          window.course = 'first';
          workbenchStudyLanguage.start((path, body) => {
            if (body.course_id === 'first') return new Promise(resolve => {
              window.oldResponse = () => resolve({translations:body.texts.map(() => 'Stale translation')});
            });
            return Promise.resolve({translations:body.texts.map(() => 'New course')});
          }, () => course);
        }""")
        p.wait_for_function("typeof window.oldResponse === 'function'")
        p.evaluate("""() => {course='second'; document.querySelector('main').innerHTML='<div class="markdown">第二门课</div>'}""")
        p.get_by_text("New course", exact=True).wait_for()
        p.evaluate("oldResponse()")
        self.assertEqual(p.locator("main").inner_text(), "New course")

    def test_desktop_shortcut_notice_is_localized_and_consumed_at_launch(self):
        web = Path(__file__).resolve().parents[1] / "web"
        base = "http://127.0.0.1:9179/"
        def respond(route):
            path = urlsplit(route.request.url).path
            if path.startswith("/api/"):
                return route.fulfill(json={"ok": True, "data": [] if path == "/api/courses" else {}})
            return route.fulfill(path=str(web / (path.lstrip("/") or "index.html")))

        p = self.page
        p.route(base + "**", respond)
        name = "好学生工作台 (2)"
        p.goto(base + "#token=test&shortcut=created&shortcut_name=" + name)
        notice = p.locator("#desktop-shortcut-note")
        notice.wait_for()
        self.assertIn(f"已在桌面创建「{name}」", notice.inner_text())
        self.assertEqual(p.evaluate("location.hash"), "")
        p.get_by_role("button", name="Switch to English").click()
        self.assertIn(f"Your desktop shortcut “{name}” is ready", notice.inner_text())
        notice.get_by_role("button", name="Close").click()
        p.get_by_role("button", name="切换到中文").click()
        self.assertTrue(notice.is_hidden())
        p.goto(base + "?page=materials#token=test&shortcut=updated&shortcut_name=" + name)
        notice.wait_for()
        self.assertIn(f"桌面快捷方式「{name}」已更新", notice.inner_text())
        p.reload()
        p.wait_for_load_state("domcontentloaded")
        self.assertTrue(notice.is_hidden())
        p.goto(base + "?page=overview#token=test&shortcut=failed")
        notice.wait_for()
        self.assertIn("下次双击项目中的「启动工作台.cmd」时会重试", notice.inner_text())

    def test_search_fallback_and_verbatim_answer_in_the_workbench(self):
        web = Path(__file__).resolve().parents[1] / "web"
        course = {"id": "test-course", "name": "Linux", "mode": "pass"}
        question = {"id": "q1", "question": "什么是访问权限？", "origin": "provided", "answer_origin": "source",
                    "answer": "允许读取文件。", "explanation": "权限控制文件访问。"}
        detail = {"course": course, "package": {"manifest": {"id": "test-package"}, "practice": [question]}}
        lookups = []
        phrases = {"什么是访问权限？": "What are access permissions?", "允许读取文件。": "Reading the file is permitted.",
                   "权限控制文件访问。": "Permissions govern file access.", "access policy": "访问规则", "访问规则": "Access policy"}

        def respond(route):
            parsed = urlsplit(route.request.url)
            if not parsed.path.startswith("/api/"):
                source = web / (parsed.path.lstrip("/") or "index.html")
                mime = {".js": "application/javascript", ".css": "text/css", ".html": "text/html", ".ico": "image/x-icon"}
                return route.fulfill(path=str(source), content_type=mime[source.suffix])
            data = {"/api/courses": [course], "/api/defaults": {}, "/api/course": detail, "/api/reveal": question}.get(parsed.path)
            if parsed.path == "/api/study-translation":
                texts = route.request.post_data_json["texts"]
                data = {"translations": [phrases.get(text, text) for text in texts]}
            if parsed.path == "/api/search":
                query = parse_qs(parsed.query)["q"][0]
                lookups.append(query)
                data = [{"title": "访问规则", "text": "权限控制文件访问。"}] if query == "访问规则" else []
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.add_init_script("localStorage.setItem('goodstudent_language','en')")
        p.route("http://127.0.0.1:9179/**", respond)
        p.goto("http://127.0.0.1:9179/?page=practice&practice=provided&course=test-course#token=test")
        p.get_by_text("What are access permissions?", exact=True).wait_for()
        p.locator(".answer-dropdown summary").click()
        p.get_by_text("Reading the file is permitted.", exact=True).wait_for()
        p.get_by_text("Check the original answer", exact=True).click()
        self.assertEqual(p.locator(".source-answer-original .markdown").inner_text(), "允许读取文件。")
        p.get_by_role("button", name="Show originals").click()
        self.assertEqual(p.locator(".answer-panel > .markdown").first.inner_text(), "允许读取文件。")
        p.get_by_role("button", name="Show translation").click()
        p.locator("#global-search").fill("access policy")
        p.locator("#global-search").press("Enter")
        p.locator(".search-result").wait_for()
        self.assertEqual(lookups, ["access policy", "访问规则"])
        self.assertEqual(p.locator("#global-search").input_value(), "access policy")

    def test_source_reference_lists_collapse_independently_in_both_languages(self):
        web = Path(__file__).resolve().parents[1] / "web"
        course = {"id": "test-course", "name": "Linux", "mode": "pass"}
        filename = "第5章字符操作环境.ppt"
        pages = [3, 4, 7, 8, 10, 11, 14, 18, 21, 22, 23, 24, 27, 28, 29, 30, 32, 33, 37, 38, 41, 43, 44]
        refs = [{"filename": filename, "locator": {"slide": n}} for n in pages]
        questions = [{"id": f"q{i}", "question": f"Question {i}", "origin": "provided",
                      "question_source": {"label": "练习原题", "refs": group}}
                     for i, group in enumerate([refs, refs[:2], []], start=1)]
        chapter = {"id": "ch5", "title": "Shell", "source_refs": refs}
        detail = {"course": course, "package": {"manifest": {"id": "pkg"}, "practice": questions, "chapters": [chapter]}}
        chapter_summary = "Initial summary"

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith("/api/"):
                source = web / (path.lstrip("/") or "index.html")
                mime = {".js": "application/javascript", ".css": "text/css", ".html": "text/html", ".ico": "image/x-icon"}
                return route.fulfill(path=str(source), content_type=mime[source.suffix])
            data = {"/api/courses": [course], "/api/defaults": {}, "/api/course": detail}.get(path)
            if path == "/api/study-translation":
                data = {"translations": route.request.post_data_json["texts"]}
            if path == "/api/chapter-insights":
                data = {"focus": {"text": chapter_summary, "refs": refs}, "slides": {"status": "hidden"}}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route("http://127.0.0.1:9179/**", respond)
        p.goto("http://127.0.0.1:9179/?page=practice&practice=provided&study_locale=zh-CN&course=test-course#token=test")
        groups = p.locator(".question-source")
        first, second = groups.nth(0), groups.nth(1)
        summary = first.locator("summary")
        summary.scroll_into_view_if_needed()
        self.assertEqual(summary.text_content(), "资料引用（23）")
        self.assertEqual(groups.nth(2).locator("summary").count(), 0)
        self.assertEqual(groups.locator(".source-ref:visible").count(), 0)
        summary.press("Enter")
        self.assertEqual(first.locator(".source-ref:visible").all_inner_texts(),
                         [f"{filename} · 幻灯片 {page}" for page in pages])
        self.assertEqual(second.locator(".source-ref:visible").count(), 0)
        second.locator("summary").click()
        summary.press("Space")
        self.assertEqual(first.locator(".source-ref:visible").count(), 0)
        self.assertEqual(second.locator(".source-ref:visible").count(), 2)

        p.get_by_role("button", name="Switch to English").click()
        self.assertEqual(summary.text_content(), "Source references (23)")
        summary.click()
        self.assertIn(filename, first.locator(".source-ref:visible").last.inner_text())
        self.assertRegex(first.locator(".source-ref:visible").last.inner_text(), r"(?i)slide 44$")

        p.goto("http://127.0.0.1:9179/?page=chapters&course=test-course#token=test")
        card = p.locator(".chapter-focus-summary")
        card.get_by_text(chapter_summary, exact=True).wait_for()
        self.assertEqual(card.locator(".source-ref:visible").count(), 0)
        card.get_by_text("Source references (23)", exact=True).click()
        chapter_summary = "Updated chapter summary"
        p.locator("#refresh-button").click()
        card.get_by_text(chapter_summary, exact=True).wait_for()
        self.assertEqual(card.locator(".source-ref:visible").count(), 23)

    def test_source_passages_and_lazy_page_and_region_previews(self):
        web = Path(__file__).resolve().parents[1] / "web"
        course = {"id": "test-course", "name": "Linux", "mode": "pass"}
        deck = {"message": "请核对权限表。", "source_id": "deck", "filename": "权限.ppt",
                "ranges": [[5, 7], [11, 11]], "evidence": [
                    {"kind": "page_context", "locator": {"slide": 6}, "excerpt": "原页示例：rwx"}]}
        scan = {"message": "扫描的数字不清晰。", "source_id": "scan", "filename": "扫描.pdf",
                "ranges": [[2, 2]], "evidence": [
                    {"kind": "excerpt", "locator": {"page": 2, "paragraph": 3, "box": [[2, 4], [6, 4], [6, 8], [2, 8]]},
                     "excerpt": "权限位 7 或 1"}]}
        unknown = {"message": "需要原始资料确认。", "filename": None, "source_id": None, "ranges": [], "evidence": []}
        answer = {"message": "复核答案末行。", "scope": "answer", "source_id": "key", "filename": "答案.txt",
                  "ranges": [], "evidence": [{"kind": "excerpt", "locator": {"line": 8}, "excerpt": "资料答案 755"}]}
        question = {"id": "q1", "question": "说明访问权限。", "origin": "provided", "answer": "755",
                    "review_notes": [deck["message"], answer["message"], "Earlier note"], "review_details": [deck, scan, unknown, answer]}
        detail = {"course": course, "package": {"manifest": {"id": "pkg"}, "practice": [question]}}
        images = []
        translations = []
        png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+t028AAAAASUVORK5CYII=")

        def respond(route):
            parsed = urlsplit(route.request.url)
            if not parsed.path.startswith("/api/"):
                file = web / (parsed.path.lstrip("/") or "index.html")
                mime = {".js": "application/javascript", ".css": "text/css", ".html": "text/html", ".ico": "image/x-icon"}
                return route.fulfill(path=str(file), content_type=mime[file.suffix])
            if parsed.path in ("/api/slide-image", "/api/source-page-image"):
                params = {key: values[0] for key, values in parse_qs(parsed.query).items()}
                images.append((parsed.path, params, route.request.headers.get("x-session-token")))
                return route.fulfill(body=png, content_type="image/png")
            data = {"/api/courses": [course], "/api/defaults": {}, "/api/course": detail, "/api/reveal": question}.get(parsed.path)
            if parsed.path == "/api/study-translation":
                texts = route.request.post_data_json["texts"]
                translations.extend(texts)
                data = {"translations": ["Verify the permissions table." if t == deck["message"] else t for t in texts]}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.add_init_script("localStorage.setItem('goodstudent_language','en')")
        p.route("http://127.0.0.1:9179/**", respond)
        p.goto("http://127.0.0.1:9179/?page=practice&practice=provided&course=test-course#token=test")
        card = p.locator(".review-issue").filter(has_text=deck["filename"])
        card.get_by_text("Verify the permissions table.", exact=True).wait_for()
        card.get_by_text("Pages 5–7, 11", exact=True).wait_for()
        card.get_by_text(deck["evidence"][0]["excerpt"], exact=True).wait_for()
        p.get_by_text("Earlier note", exact=True).wait_for()
        self.assertEqual(images, [])
        self.assertEqual(p.locator(".review-issue").filter(has_text="Source file unconfirmed").locator("summary").count(), 0)
        card.get_by_text("Show full page", exact=True).click()
        card.get_by_role("img", name="权限.ppt · Page 6", exact=True).wait_for()
        picker = card.get_by_role("spinbutton", name="Page to check")
        picker.fill("9")
        card.get_by_role("button", name="Go to page").click()
        self.assertFalse(picker.evaluate("input => input.validity.valid"))
        picker.fill("11")
        card.get_by_role("button", name="Go to page").click()
        card.get_by_role("img", name="权限.ppt · Page 11", exact=True).wait_for()
        scan_card = p.locator(".review-issue").filter(has_text=scan["filename"])
        scan_card.get_by_text(scan["evidence"][0]["excerpt"], exact=True).wait_for()
        scan_card.get_by_text("Show original detail", exact=True).click()
        scan_card.get_by_role("img").wait_for()
        scan_card.get_by_text("Show full page", exact=True).click()
        scan_card.get_by_role("img", name="扫描.pdf · Page 2", exact=True).wait_for()
        self.assertEqual(images, [
            ("/api/slide-image", {"course_id": "test-course", "source_id": "deck", "page": "6"}, "test"),
            ("/api/slide-image", {"course_id": "test-course", "source_id": "deck", "page": "11"}, "test"),
            ("/api/source-page-image", {"course_id": "test-course", "source_id": "scan", "page": "2", "paragraph": "3"}, "test"),
            ("/api/source-page-image", {"course_id": "test-course", "source_id": "scan", "page": "2"}, "test"),
        ])
        for entry in (deck, scan):
            self.assertNotIn(entry["filename"], translations)
            self.assertNotIn(entry["evidence"][0]["excerpt"], translations)
        self.assertEqual(p.get_by_text(answer["evidence"][0]["excerpt"], exact=True).count(), 0)
        self.assertEqual(p.get_by_text(answer["message"], exact=True).count(), 0)
        p.locator(".answer-dropdown summary").click()
        p.locator(".answer-panel").get_by_text(answer["evidence"][0]["excerpt"], exact=True).wait_for()
