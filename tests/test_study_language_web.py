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

    def test_review_and_navigation_preferences_survive_refresh(self):
        web = Path(__file__).resolve().parents[1] / "web"
        course = {"id": "test-course", "name": "Linux", "mode": "high"}
        chapters = [
            {"id": "source-1", "title": "Storage", "chapter_kind": "material", "status": "source",
             "review_notes": ["Check disk size."]},
            {"id": "topic-1", "title": "Old exercises", "chapter_kind": "topic", "content": "Practice."},
        ]
        detail = {"course": course, "package": {"manifest": {"id": "pkg"}, "chapters": chapters}}
        deck = {"source_id": "source-1", "filename": "Storage.ppt", "pages": [
            {"page": 1, "text": "Disk size", "review_notes": ["Check units."]}]}
        mime = {".html": "text/html", ".css": "text/css", ".js": "application/javascript", ".ico": "image/x-icon"}

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith("/api/"):
                source = web / (path.lstrip("/") or "index.html")
                return route.fulfill(path=str(source), content_type=mime[source.suffix])
            data = {"/api/courses": [course], "/api/course": detail, "/api/defaults": {},
                    "/api/chapter-insights": {"slides": {"status": "ready", "decks": [deck]}}}.get(path)
            if path == "/api/study-translation":
                data = {"translations": route.request.post_data_json["texts"]}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route("http://127.0.0.1:9179/**", respond)
        p.goto("http://127.0.0.1:9179/?page=chapters&course=test-course#token=test")
        p.get_by_role("group", name="资料章节").get_by_text("课件", exact=True).wait_for()
        p.get_by_role("group", name="旧专题与练习").get_by_text("Old exercises", exact=True).wait_for()
        p.locator(".chapter-content > article + .chapter-slides").wait_for()
        p.get_by_role("navigation", name="本章导航").get_by_role("button", name="PPT 讲解").click()
        p.locator(".slide-deck").get_by_text("Storage.ppt", exact=True).wait_for()
        body = p.locator(".source-review-notes").filter(has_text="Check disk size.")
        body.get_by_text("Check disk size.", exact=True).wait_for()
        body.get_by_role("button", name="隐藏全部待核对内容").click()
        self.assertFalse(body.locator(".review-note-body").is_visible())

        index = p.locator("#chapter-index")
        index_button = p.locator('button[aria-controls="chapter-index"]')
        self.assertEqual(p.locator(".chapter-directory-heading").locator(index_button).count(), 1)
        self.assertEqual(index_button.get_attribute("aria-expanded"), "true")
        sidebar = p.locator("#workbench-sidebar")
        toggle = p.locator("#sidebar-toggle")
        width = p.locator(".chapter-content").bounding_box()["width"]
        index_button.press("Enter")
        self.assertFalse(index.is_visible())
        self.assertTrue(index_button.is_visible())
        self.assertEqual(index_button.get_attribute("aria-expanded"), "false")
        self.assertGreater(p.locator(".chapter-content").bounding_box()["width"], width + 100)
        toggle.press("Space")
        self.assertFalse(sidebar.is_visible())
        self.assertEqual(p.locator(".workspace").bounding_box()["x"], 0)
        p.reload()
        body.get_by_role("button", name="显示全部待核对内容").wait_for()
        self.assertFalse(index.is_visible())
        self.assertFalse(sidebar.is_visible())
        p.get_by_role("button", name="Switch to English").click()
        p.set_viewport_size({"width": 375, "height": 720})
        self.assertEqual(toggle.get_attribute("aria-label"), "Expand navigation")
        toggle.click()
        sidebar.wait_for()
        p.get_by_role("button", name="Show chapter list").click()
        index.wait_for()
        body.get_by_role("button", name="Show all review notes").click()
        body.get_by_text("Check disk size.", exact=True).wait_for()
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 375)

    def test_material_directory_counts_and_resume_across_modes(self):
        web = Path(__file__).resolve().parents[1] / "web"
        course = {"id": "test-course", "name": "Linux", "mode": "high"}
        material = {"id": "deck", "title": "第7章 存储", "status": "source", "chapter_kind": "material"}
        topic = {"id": "old", "title": "昔日练习", "chapter_kind": "topic", "content": "课堂习题。"}
        plans = [material, topic]
        detail = {"course": course, "package": {"manifest": {"id": "pkg", "chapters": plans}, "chapters": [topic]},
                  "workbench": {"reading": {"old": {"status": "read"}}, "last_chapter": "old"}}
        insights = []
        mime = {".html": "text/html", ".js": "application/javascript", ".css": "text/css", ".ico": "image/x-icon"}

        def respond(route):
            request = urlsplit(route.request.url)
            if not request.path.startswith("/api/"):
                source = web / (request.path.lstrip("/") or "index.html")
                return route.fulfill(path=str(source), content_type=mime[source.suffix])
            data = {"/api/courses": [course], "/api/defaults": {}, "/api/course": detail}.get(request.path)
            if request.path == "/api/mode":
                course["mode"] = route.request.post_data_json["mode"]
            elif request.path == "/api/chapter-insights":
                chosen = parse_qs(request.query)["chapter_id"][0]
                insights.append((chosen, course["mode"]))
                data = {"focus": {"text": "本章重点。"}, "slides": {"status": "hidden" if course["mode"] == "pass" else "ready",
                        "message": "已读取本章节课件。", "decks": []}}
                if course["mode"] == "high" and material.get("material_bindings") == [{"format": "book"}]:
                    data["slides"] = {"status": "missing", "message": "这里没有 PPT 课件。", "decks": []}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route("http://127.0.0.1:9179/**", respond)
        p.goto("http://127.0.0.1:9179/?page=overview&course=test-course#token=test")
        p.get_by_role("button", name="继续旧专题").wait_for()
        self.assertEqual(p.locator(".stat-card").filter(has_text="复习章节").locator(".stat-value").inner_text(), "1章")
        self.assertEqual(p.locator(".progress-ring strong").inner_text(), "0%")
        row = p.locator(".chapter-row").filter(has_text=material["title"])
        row.get_by_text("课件", exact=True).wait_for()
        row.get_by_role("button", name="查看").click()
        p.locator(".chapter-content article .eyebrow").get_by_text("资料章节", exact=True).wait_for()
        p.locator('[data-chapter-mode="pass"]').click()
        p.locator(".chapter-focus-summary").get_by_text("本章重点。", exact=True).wait_for()
        self.assertEqual(p.locator(".chapter-slide-insights").count(), 0)
        p.locator('[data-chapter-mode="high"]').click()
        p.get_by_role("navigation", name="本章导航").get_by_role("button", name="PPT 讲解").click()
        p.locator(".chapter-slide-insights").get_by_text("已读取本章节课件。", exact=True).wait_for()
        p.locator(".chapter-focus-summary").get_by_text("本章重点。", exact=True).wait_for()
        self.assertEqual(insights[-2:], [("deck", "pass"), ("deck", "high")])
        p.locator("#chapter-index").get_by_text(topic["title"], exact=True).click()
        p.locator(".chapter-content article .eyebrow").get_by_text("旧专题与练习", exact=True).wait_for()
        plans.remove(topic)
        material["material_bindings"] = [{"format": "book"}]
        material["primary_source_id"] = "published-textbook"
        detail["package"]["chapters"] = []
        detail["workbench"]["last_chapter"] = "removed"
        p.goto("http://127.0.0.1:9179/?page=chapters&course=test-course#token=test")
        p.locator("#chapter-index .active").get_by_text(material["title"], exact=True).wait_for()
        self.assertEqual(p.locator("#chapter-index [role=group]").count(), 0)
        p.locator("#missing-slides-dialog[open]").wait_for()
        p.locator("#missing-slides-dialog").get_by_role("button").first.click()
        p.locator("#chapter-index .active").get_by_text("教材", exact=True).wait_for()
        p.locator(".chapter-focus-summary").get_by_text("本章重点。", exact=True).wait_for()

    def test_missing_slide_lessons_can_be_queued_without_rebuilding_chapters(self):
        web = Path(__file__).resolve().parents[1] / "web"
        course = {"id": "test-course", "name": "计算机系统", "mode": "pass"}
        decks = [
            {"source_id": "s1", "filename": "已整理.pptx", "status": "completed", "completed_pages": 8, "total_pages": 8},
            {"source_id": "s2", "filename": "待补.ppt", "status": "failed", "completed_pages": 4, "total_pages": 12},
            {"source_id": "s3", "filename": "处理中.pdf", "status": "running", "completed_pages": 6, "total_pages": 25},
        ]
        detail = {"course": course, "slide_coverage": {"total": 3, "completed": 1, "decks": decks}, "jobs": []}
        submitted = []
        mime = {".html": "text/html", ".js": "application/javascript", ".css": "text/css", ".ico": "image/x-icon"}

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith("/api/"):
                asset = web / (path.lstrip("/") or "index.html")
                return route.fulfill(path=str(asset), content_type=mime[asset.suffix])
            data = {"/api/defaults": {}, "/api/courses": [course], "/api/course": detail}.get(path)
            if path == "/api/jobs" and route.request.method == "POST":
                submitted.append(route.request.post_data_json)
                decks[1]["status"] = "queued"
                data = {"id": "job_new", "kind": "slide_batch", "status": "queued", "source_ids": ["s2"]}
                detail["jobs"].append(data)
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route("http://127.0.0.1:9179/**", respond)
        p.goto("http://127.0.0.1:9179/?page=materials&course=test-course#token=test")
        p.get_by_text("课件讲解已完成 1/3 份", exact=True).wait_for()
        p.get_by_text("查看各份课件的进度", exact=True).click()
        line = p.locator(".slide-coverage li").filter(has_text="待补.ppt")
        line.get_by_text("处理未完成 · 4/12 页", exact=True).wait_for()
        p.get_by_role("button", name="补齐课件讲解", exact=True).click()
        p.get_by_role("button", name="补齐课件讲解", exact=True).wait_for(state="hidden")
        self.assertEqual(submitted, [{"course_id": "test-course", "kind": "slide_batch", "source_ids": ["s2"], "study_locale": "zh-CN"}])
        line.get_by_text("等待处理 · 4/12 页", exact=True).wait_for()

    def test_material_chapter_keeps_notes_practice_and_slide_sources_separate(self):
        web = Path(__file__).resolve().parents[1] / "web"
        course = {"id": "test-course", "name": "大数据", "mode": "high"}
        material = {"id": "zk-deck", "chapter_kind": "material", "status": "source", "title": "ZooKeeper 课件", "material_bindings": [{"format": "pptx"}],
                    "related_chapter_ids": ["ch05", "ch04"]}
        zk = {"id": "ch05", "title": "协调服务", "summary": "用会话维持节点。", "explanation": "## 会话\n客户端与集群建立会话。",
              "examples": [{"title": "服务注册", "question": "怎样登记？", "solution": "创建节点。"}],
              "pitfalls": ["断线后会话可能仍然有效。"], "mindmap": "mindmap\n  root((协调))\n    选举"}
        hdfs = {"id": "ch04", "title": "文件系统", "summary": "关注副本。", "explanation": "文件由数据块组成。",
                "questions": [{"id": "q4", "question": "副本放在哪儿？", "answer": "数据节点。"}]}
        detail = {"course": course, "package": {"manifest": {"id": "pkg", "chapters": [
            material, {**material, "id": "fs-deck", "title": "HDFS 原课件", "related_chapter_ids": ["ch04"]},
            *[{"id": c["id"], "title": c["title"], "chapter_kind": "topic"} for c in [zk, hdfs]]]},
            "chapters": [zk, hdfs]}, "workbench": {"reading": {"ch05": {"status": "read"}}}}
        calls, progress = [], []
        mime = {".html": "text/html", ".js": "application/javascript", ".css": "text/css", ".ico": "image/x-icon"}

        def respond(route):
            path = urlsplit(route.request.url)
            if not path.path.startswith("/api/"):
                asset = web / (path.path.lstrip("/") or "index.html")
                return route.fulfill(path=str(asset), content_type=mime[asset.suffix])
            data = {"/api/courses": [course], "/api/defaults": {}, "/api/course": detail}.get(path.path)
            if path.path == "/api/mode":
                course["mode"] = route.request.post_data_json["mode"]
            elif path.path == "/api/progress":
                update = route.request.post_data_json
                progress.append(update["chapter_id"])
                detail["workbench"]["reading"][update["chapter_id"]] = {"status": update["status"]}
            elif path.path == "/api/chapter-insights":
                chapter_id = parse_qs(path.query)["chapter_id"][0]
                calls.append((course["mode"], chapter_id))
                data = {"focus": {"text": hdfs["summary"]}, "slides": {"status": "ready", "decks": [{
                    "source_id": "zksrc", "filename": "ZooKeeper.ppt", "guidance_ready": True, "pages": [{"number": 9}],
                    "guided": [{"start": 9, "end": 9, "title": "怎样找服务？",
                                "text": "在目录读取服务地址。" if chapter_id == "zk-deck" else "从副本读取数据块。"}]}]}}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route("http://127.0.0.1:9179/**", respond)
        p.set_viewport_size({"width": 375, "height": 720})
        p.goto("http://127.0.0.1:9179/?page=chapters&course=test-course#token=test")
        nav = p.get_by_role("navigation", name="本章导航")
        for title in ["重点总结", "知识讲解", "例题", "易错点", "章节导图", "课程答疑"]:
            nav.get_by_role("button", name=title, exact=True).wait_for()
        p.get_by_text("客户端与集群建立会话。", exact=True).wait_for()
        p.get_by_text("断线后会话可能仍然有效。", exact=True).wait_for()
        self.assertFalse(p.locator(".chapter-slides").evaluate("n => n.open"))
        self.assertEqual(p.locator(".chapter-reading-choice select").input_value(), "ch05")
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 375)
        p.get_by_role("combobox", name="关联章节讲解").select_option("ch04")
        p.get_by_text(hdfs["explanation"], exact=True).wait_for()
        p.reload()
        p.get_by_text(hdfs["explanation"], exact=True).wait_for()
        nav.get_by_role("button", name="PPT 讲解").click()
        p.locator(".slide-lesson").get_by_text("在目录读取服务地址。").wait_for()
        p.locator('[data-chapter-mode="pass"]').click()
        p.locator(".chapter-focus-summary").get_by_text(hdfs["summary"], exact=True).wait_for()
        p.wait_for_function("!document.querySelector('[data-chapter-mode=high]').disabled")
        p.get_by_role("button", name="标记已读").click()
        self.assertEqual(progress, ["ch04"])
        if not p.locator("#chapter-index").is_visible():
            p.get_by_role("button", name="展开章节目录").click()
        p.locator("#chapter-index .active").get_by_text("关联讲解已读 2/2").wait_for()
        self.assertIn(("pass", "ch04"), calls)
        self.assertNotIn(("high", "ch04"), calls)
        self.assertIn(("high", "zk-deck"), calls)
        self.assertEqual(p.locator(".chapter-slide-insights").count(), 0)
        p.get_by_role("button", name="练习这一章 →").click()
        self.assertEqual(p.get_by_role("combobox", name="按章节筛选当前来源的题目").input_value(), "ch04")
        p.get_by_text("副本放在哪儿？", exact=True).wait_for()
        course["mode"] = "high"
        p.goto("http://127.0.0.1:9179/?page=chapters&course=test-course&chapter=ch05#token=test")
        p.get_by_text("客户端与集群建立会话。", exact=True).wait_for()
        p.get_by_role("navigation", name="本章导航").get_by_role("button", name="PPT 讲解").click()
        p.locator(".slide-lesson").get_by_text("在目录读取服务地址。").wait_for()
        self.assertEqual(calls[-1], ("high", "zk-deck"))
        p.goto("http://127.0.0.1:9179/?page=chapters&course=test-course&chapter=ch04#token=test")
        p.get_by_role("navigation", name="本章导航").get_by_role("button", name="PPT 讲解").click()
        p.get_by_role("combobox", name="对应资料章").select_option("fs-deck")
        p.locator(".slide-lesson").get_by_text("从副本读取数据块。").wait_for()
        self.assertEqual(calls[-1], ("high", "fs-deck"))

    def test_topic_lessons_and_original_pages_are_separate(self):
        web = Path(__file__).resolve().parents[1] / "web"
        course = {"id": "test-course", "name": "Data", "mode": "high"}
        chapter = {"id": "ch1", "title": "Service discovery", "chapter_kind": "material", "status": "source"}
        detail = {"course": course, "package": {"manifest": {"id": "pkg", "chapters": [chapter]}}}
        deck = {"source_id": "zk", "filename": "ZooKeeper.pdf", "format": "pdf", "guidance_ready": True,
                "guided": [{"start": 9, "end": 10, "title": "服务搬走后怎么找到它？",
                            "text": "**订单服务**换了地址。客户端先查服务名，再读取当前地址。"}],
                "skipped": [{"start": 8, "end": 8, "reason": "目录"}],
                "pages": [{"number": n, "source_text": f"第{n}页原文", "points": ["步骤 · 的分布式ID"]}
                          for n in (8, 9, 10)]}
        lessons = [deck]
        images, requests = [], []
        mime = {".js": "application/javascript", ".css": "text/css", ".html": "text/html", ".ico": "image/x-icon"}
        png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aYqkAAAAASUVORK5CYII=")

        def respond(route):
            path = urlsplit(route.request.url)
            if not path.path.startswith("/api/"):
                asset = web / (path.path.lstrip("/") or "index.html")
                return route.fulfill(path=str(asset), content_type=mime[asset.suffix])
            data = {"/api/courses": [course], "/api/course": detail, "/api/defaults": {},
                    "/api/chapter-insights": {"slides": {"status": "ready", "decks": lessons}}}.get(path.path)
            if path.path == "/api/source-page-image":
                images.append(parse_qs(path.query)["page"][0])
                return route.fulfill(body=png, content_type="image/png")
            if path.path == "/api/jobs":
                requests.append(route.request.post_data_json)
                data = {"status": "queued"}
            if path.path == "/api/study-translation":
                data = {"translations": route.request.post_data_json["texts"]}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route("http://127.0.0.1:9179/**", respond)
        p.goto("http://127.0.0.1:9179/?page=chapters&course=test-course#token=test")
        lesson = p.locator(".slide-lesson")
        p.get_by_text("章节讲解待整理。", exact=True).wait_for()
        self.assertFalse(p.locator(".chapter-slides").evaluate("node => node.open"))
        p.get_by_role("navigation", name="本章导航").get_by_role("button", name="PPT 讲解").click()
        lesson.get_by_text("订单服务", exact=True).wait_for()
        self.assertTrue(p.locator("#chapter-insights > .chapter-slide-insights").is_visible())
        self.assertEqual(lesson.locator("strong").inner_text(), "订单服务")
        lesson.get_by_text("第 9–10 页", exact=True).wait_for()
        self.assertEqual(images, [])
        self.assertNotIn("步骤 · 的分布式ID", p.locator(".slide-deck").inner_text())
        lesson.locator("summary").first.click()
        lesson.get_by_role("img", name="ZooKeeper.pdf · 第 9 页").wait_for()
        self.assertTrue(lesson.get_by_role("button", name="上一页").is_disabled())
        lesson.get_by_role("button", name="下一页").click()
        lesson.get_by_role("img", name="ZooKeeper.pdf · 第 10 页").wait_for()
        self.assertTrue(lesson.get_by_role("button", name="下一页").is_disabled())
        lesson.get_by_role("button", name="上一页").click()
        lesson.get_by_role("img", name="ZooKeeper.pdf · 第 9 页").wait_for()
        lesson.get_by_role("combobox").select_option("10")
        lesson.get_by_role("img", name="ZooKeeper.pdf · 第 10 页").wait_for()
        lesson.get_by_text("查看原页提取文字").click()
        lesson.get_by_text("第10页原文", exact=True).wait_for()
        originals = p.locator(".slide-details").filter(has_text="查看课件原页（3 页）")
        originals.get_by_text("查看课件原页（3 页）", exact=True).click()
        originals.get_by_text("目录", exact=True).wait_for()
        self.assertEqual(images, ["9", "10", "8"])
        originals.get_by_role("button", name="上下模式").click()
        self.assertEqual(originals.locator(".slide-reader-stack .slide-original").count(), 3)
        self.assertFalse(originals.get_by_role("button", name="下一页", include_hidden=True).is_visible())
        originals.get_by_role("combobox").select_option("10")
        originals.get_by_role("img", name="ZooKeeper.pdf · 第 10 页").wait_for()
        self.assertGreater(originals.locator(".slide-reader-stack").evaluate("node => node.scrollTop"), 0)
        originals.get_by_role("button", name="单页模式").click()
        self.assertEqual(originals.locator(".slide-original").count(), 1)
        originals.get_by_role("img", name="ZooKeeper.pdf · 第 10 页").wait_for()

        # A deck from an old cache has originals and possibly a stale "points" list.
        lessons[:] = [{**deck, "guided": [], "guidance_ready": False}]
        p.locator("#refresh-button").click()
        p.get_by_text("这份课件尚未生成主题讲解。").wait_for()
        self.assertEqual(p.locator(".slide-lesson").count(), 0)
        p.get_by_role("button", name="生成这份课件的讲解").click()
        self.assertEqual(requests[0]["source_ids"], ["zk"])
        self.assertEqual(requests[0]["kind"], "slide_explain")
        lessons[:] = [{**deck, "guided": [], "guidance_ready": True}]
        p.locator("#refresh-button").click()
        p.get_by_text("这段课件没有单独的讲解主题，可查看原页。").wait_for()
        self.assertEqual(p.get_by_role("button", name="生成这份课件的讲解").count(), 0)
        p.get_by_role("button", name="Switch to English").click()
        p.get_by_role("heading", name="Slide explanations").wait_for()
        originals = p.locator(".slide-details").filter(has_text="View original slides (3 pages)")
        if not originals.evaluate("element => element.open"):
            originals.get_by_text("View original slides (3 pages)", exact=True).click()
        p.get_by_role("combobox", name="Select a page").select_option("10")
        p.get_by_text("Read text extracted from this page").click()
        p.get_by_text("第10页原文", exact=True).wait_for()

        long_deck = {**deck, "guided": [], "pages": [{"number": n} for n in range(1, 41)]}
        lessons[:] = [long_deck]
        p.locator("#refresh-button").click()
        originals = p.locator(".slide-details").filter(has_text="View original slides (40 pages)")
        originals.get_by_text("View original slides (40 pages)", exact=True).click()
        originals.get_by_role("button", name="Continuous mode").click()
        self.assertEqual(originals.get_by_role("region", name="Original pages").locator("figure").count(), 40)
        self.assertNotIn("40", images)
        originals.get_by_role("combobox", name="Select a page").select_option("40")
        originals.get_by_role("img", name="ZooKeeper.pdf · Page 40").wait_for()
        self.assertNotIn("20", images)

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
        card.get_by_role("button", name="Previous page", exact=True).click()
        card.get_by_role("img", name="权限.ppt · Page 7", exact=True).wait_for()
        card.get_by_role("button", name="Continuous mode", exact=True).click()
        self.assertEqual(card.locator(".slide-reader-stack figure").count(), 4)
        for entry in (deck, scan):
            self.assertNotIn(entry["filename"], translations)
            self.assertNotIn(entry["evidence"][0]["excerpt"], translations)
        self.assertEqual(p.get_by_text(answer["evidence"][0]["excerpt"], exact=True).count(), 0)
        self.assertEqual(p.get_by_text(answer["message"], exact=True).count(), 0)
        p.locator(".answer-dropdown summary").click()
        p.locator(".answer-panel").get_by_text(answer["evidence"][0]["excerpt"], exact=True).wait_for()
