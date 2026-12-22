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

    def _open_supplement_course(self, page="chapters", mode="high", locale="zh-CN", library=None, lesson_text=None,
                                chapter_data=None, question_data=None, class_notes=None):
        web = Path(__file__).resolve().parents[1] / "web"
        course = {"id": "demo", "name": "大数据", "mode": mode}
        chapter = {"id": "ch", "title": "词频统计", "summary": "数次数", "explanation": "以单词为键。",
                   "chapter_kind": "material", "source_ids": ["slides"], "mindmap": "词频统计"}
        note_ref = {"source_id": "note", "filename": "课堂记录.txt", "locator": {"paragraph": 7},
                    "quote": "第一个词要从 0 开始。"}
        code_ref = {"source_id": "nb", "filename": "counts.ipynb", "locator": {"line": 2, "line_end": 5, "cell": 4}}
        snippet = "counts = {}\nfor word in words:\n    counts[word] = counts.get(word, 0) + 1\n# 中文注释 <svg onload=alert(0)>"
        code = {"id": "c01", "kind": "code", "topic": "WordCount", "language": "Python", "snippet": snippet,
                "text": "先取旧值，缺省时为零。", "brief": "按单词累加", "conditions": "输入 a a",
                "pitfall": "不能在循环内初始化。", "chapter_ids": ["ch"], "source_refs": [code_ref], "question_ids": ["q"],
                "steps": [{"label": "初始化", "line": 2, "state": "{}"}, {"label": "第一次", "line": 4, "state": "{a:1}"}]}
        note = {"id": "lesson", "kind": "tip", "topic": "首次计数", "text": "必须提供初始值。",
                "brief": "注意初值", "source_refs": [note_ref], "chapter_ids": ["ch"], "code_ids": ["c01"],
                "page_refs": [{"source_id": "slides", "page": 4}], "question_ids": ["q"]}
        pending = dict(note, id="pending", reason="来源为转述", topic="考试范围", text="不考初始值")
        exercise = {"id": "q", "origin": "ai_generated", "type": "open", "question": "写出计数过程。",
                    "answer": "给出初值", "explanation": "再加一。", "source_refs": [code_ref], "answer_source_refs": [code_ref]}
        chapter.update(chapter_data or {})
        exercise.update(question_data or {})
        package = {"manifest": {"id": "pkg1", "source_ids": ["note", "nb", "slides"], "chapters": [chapter]},
                   "chapters": [chapter], "classroom": {"items": class_notes or [code, note], "candidates": [pending]}, "practice": [exercise]}
        detail = {"course": course, "package": package, "sources": [{"id": "nb", "filename": "counts.ipynb", "kind": "code"}]}
        if library:
            detail["code_library"] = library
        deck = {"source_id": "slides", "filename": "WordCount.pdf", "format": "pdf", "guidance_ready": True,
                "guided": [{"start": 3, "end": 4, "title": "计数", "text": "首先明确键和值。"}],
                "pages": [{"number": n, "source_text": "内容"} for n in (3, 4)]}
        if lesson_text is not None:
            deck["guided"][0]["text"] = lesson_text
        requests = []
        self.browser_errors = []
        self.page.on("pageerror", lambda error: self.browser_errors.append(str(error)))

        def respond(route):
            url = urlsplit(route.request.url)
            if not url.path.startswith("/api/"):
                return route.fulfill(path=str(web / (url.path.lstrip("/") or "index.html")))
            data = {"/api/courses": [course], "/api/course": detail, "/api/defaults": {}, "/api/reveal": exercise,
                    "/api/chapter-insights": {"slides": {"status": "ready", "decks": [deck]}, "focus": {"text": "掌握计数"}}}.get(url.path, {})
            if url.path == "/api/code":
                requests.append((url.path, parse_qs(url.query)))
                data = {"text": "words = 'a a'.split()\n" + snippet, "filename": "counts.ipynb", "language": "Python", "cell": 4}
            if url.path == "/api/code-library/mode":
                library["mode"] = route.request.post_data_json["mode"]
                data = {"mode": library["mode"]}
            if url.path == "/api/code-library/preview":
                requests.append((url.path, parse_qs(url.query)))
                data = {"filename":"WordCount.py", "language":"python", "dependencies": [],
                        "pages":[{"number": 1, "text":"# 原文\ncounts = {}"}]}
            if url.path == "/api/jobs":
                body = route.request.post_data_json
                requests.append((url.path, body))
                if body.get("kind") == "question":
                    detail["responses"] = [{"code_id": body["settings"]["code_id"], "request": body["request"], "text": "输入 b b"}]
                data = {"id": "job", "status": "queued"}
            if url.path == "/api/classroom/decision":
                requests.append((url.path, route.request.post_data_json))
                package["classroom"]["candidates"] = []
            if url.path == "/api/study-translation":
                texts = route.request.post_data_json["texts"]
                data = {"translations": ["Translated" if s == code["text"] else s for s in texts]}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route("http://127.0.0.1:9179/**", respond)
        if locale == "en":
            p.add_init_script("localStorage.setItem('goodstudent_language', 'en')")
        p.goto(f"http://127.0.0.1:9179/?page={page}&course=demo#token=test")
        return requests

    def test_lesson_math_and_literal_code(self):
        self._open_supplement_course(lesson_text=r"""仓库有三维货架和一个备用位，容量为 $n_1\times n_2\times n_3+1$。其中 $n_i$ 表示货架沿各方向的格数。

**\(x^2\)**，保留 `$n_i$`、$5 和 $10、\$x\$、$\unknowncommand{a}$。
$$
\frac{1}{2}
$$
\[a+b\]

| 事件 | 概率 |
| --- | --- |
| 条件 | $P(A|B)$ |

```sh
echo "$n_i$"
```
""")
        p = self.page
        p.locator(".chapter-slides > summary").click()
        body = p.locator(".slide-lesson > .markdown")
        body.wait_for()
        first = body.locator("p").first
        self.assertEqual(first.locator("math msub").count(), 4)
        self.assertEqual(first.locator("math mo").all_text_contents().count("×"), 2)
        self.assertNotIn("$", first.inner_text())
        self.assertEqual(body.locator("strong math msup").count(), 1)
        self.assertEqual(body.locator(".display-math math").count(), 2)
        self.assertEqual(body.locator("math mfrac").count(), 1)
        self.assertEqual(body.locator("tbody tr > *").count(), 2)
        self.assertEqual(body.locator("tbody math").count(), 1)
        self.assertEqual(body.locator("p code").inner_text(), "$n_i$")
        self.assertIn('echo "$n_i$"', body.locator("pre").inner_text())
        self.assertIn(r"$5 和 $10、\$x\$、$\unknowncommand{a}$", body.inner_text())
        p.set_viewport_size({"width": 390, "height": 800})
        self.assertTrue(first.evaluate("el => el.scrollWidth <= el.clientWidth + 1"))
        self.assertFalse(self.browser_errors)

    def test_math_accents_without_vertical_scrollbars(self):
        prediction = r"预测值可以写成 $\hat{y}=w_1x_1+w_2x_2+b$。"
        long_formula = "$y=" + "+".join(f"w_{i}x_{i}" for i in range(1, 10)) + "$"
        self._open_supplement_course(lesson_text=prediction + "\n\n" + long_formula)
        p = self.page
        p.locator(".chapter-slides > summary").click()
        formulas = p.locator(".slide-lesson > .markdown .study-math")
        formulas.first.locator("math mover").wait_for()
        for width in (1280, 390):
            p.set_viewport_size({"width": width, "height": 800})
            self.assertTrue(formulas.first.evaluate("""el => {
              const box = el.getBoundingClientRect(), math = el.querySelector('math').getBoundingClientRect();
              return el.scrollHeight <= el.clientHeight && el.scrollWidth <= el.clientWidth
                && math.top >= box.top && math.bottom <= box.bottom;
            }"""))
        self.assertTrue(formulas.last.evaluate("""el => {
          el.scrollLeft = el.scrollWidth;
          return el.scrollLeft > 0 && getComputedStyle(el).overflowX === 'auto'
            && getComputedStyle(el).overflowY === 'hidden';
        }"""))
        self.assertFalse(self.browser_errors)

    def test_plain_math_in_saved_chapters_slides_and_tables(self):
        notes = """在模拟器中，对变量 y 取对数。另一个仪表显示比值 p/(1−p)。

得分 z=wᵀx+b，转换后 p=1/(1+exp(−z))，反算可得 ln(p/(1−p))=z。试把旋钮调到 z=0。

分别记录 ln p 和 ln(1−p)。面板底部列出迭代式 θ新=θ旧−η∇L。"""
        self._open_supplement_course(chapter_data={"explanation": notes}, lesson_text=r"""ŷ=w₁x₁+w₂x₂+b，x^2 + y^2 = z^2，$\frac{1}{2}$。

| 事件 | 概率 |
| --- | --- |
| 条件 | P(A=晴|y=是)=1/6 |

`x=1` 和 `p/(1−p)`，C++，I/O，2026-07-02，$5 和 $10，1-3 章，K-means，https://example.org/?a=2，a_1.py

```python
p=1/(1+exp(-z))
```""")
        p = self.page
        article = p.locator("#chapter-section-lecture .markdown").first
        article.wait_for()
        self.assertEqual(article.locator("math").count(), 9)
        self.assertEqual(article.locator("mfrac").count(), 3)
        self.assertEqual(article.locator("msup").count(), 1)
        self.assertEqual(article.locator("msub").count(), 2)
        self.assertEqual(article.locator("msub mtext").all_text_contents(), ["新", "旧"])
        self.assertNotIn("p/(", article.inner_text())
        p.locator(".chapter-slides > summary").click()
        body = p.locator(".slide-lesson > .markdown")
        body.wait_for()
        self.assertEqual(body.locator("math").count(), 4)
        self.assertEqual(body.locator("math mover").count(), 1)
        self.assertEqual(body.locator("math msub").count(), 4)
        self.assertEqual(body.locator("tbody tr > *").count(), 2)
        self.assertEqual(body.locator("tbody math mfrac").count(), 1)
        self.assertEqual(body.locator("code math").count(), 0)
        self.assertIn("p=1/(1+exp(-z))", body.locator("pre").inner_text())
        self.assertFalse(self.browser_errors)

    def test_plain_math_in_exercise_and_answer(self):
        self._open_supplement_course(page="practice", question_data={
            "question": "设 z=wᵀx+b，哪个是正确的概率？", "type": "choice",
            "options": ["A. p=1/(1+exp(−z))", "B. p=1/z"],
            "answer": "p=1/(1+exp(−z))", "explanation": "对应 ln(p/(1−p))=z。"})
        card = self.page.locator(".question-card").first
        card.locator(".question-stem msup").wait_for()
        self.assertEqual(card.locator(".question-option mfrac").count(), 2)
        card.locator(".question-stem").click()
        card.locator(".answer-panel math").first.wait_for()
        self.assertEqual(card.locator(".answer-panel mfrac").count(), 2)
        self.assertFalse(self.browser_errors)

    @staticmethod
    def _integrated_notes():
        row = dict(id="a", kind="tip", reviewed=True, alignment="page", topic="词频",
                   text="单词计数从零开始，再逐个累加。", brief="词频从零开始。",
                   chapter_ids=["ch"], question_ids=["q"], page_refs=[dict(source_id="slides", page=4)],
                   source_refs=[dict(source_id="note", filename="课堂.m4a",
                                     locator=dict(start=65, end=78), quote="单词初始次数是零。")])
        return [row, dict(row, id="b"), dict(row, id="c", text="其它页的计数例子。",
                                              page_refs=[dict(source_id="slides", page=6)]),
                dict(row, id="d", alignment="unverified", text="不应显示的错误讲解。")]

    def test_aligned_paragraph_before_original_and_no_duplicate(self):
        rows = self._integrated_notes()
        self._open_supplement_course(class_notes=rows, chapter_data={"explanation": rows[0]["text"]},
                                     lesson_text="先明确单词计数的输入。\n\n最后写出排序结果。")
        p = self.page
        p.locator(".chapter-slides > summary").click()
        body = p.locator(".slide-lesson > .markdown")
        body.locator(".lesson-evidence > summary").click()
        self.assertEqual(body.locator(":scope > p").all_inner_texts(),
                         ["先明确单词计数的输入。", rows[0]["text"], "最后写出排序结果。"])
        self.assertEqual(body.locator(".source-quote").count(), 1)
        self.assertIn("1:05", body.inner_text())
        body.locator(".source-quote > summary").click()
        self.assertIn("单词初始次数是零", body.inner_text())
        self.assertEqual(p.locator("#chapter-section-lecture").inner_text().count(rows[0]["text"]), 1)
        self.assertNotIn("不应显示的错误讲解", p.locator("main").inner_text())
        self.assertEqual(p.locator(".slide-lesson .classroom-notes").count(), 0)
        self.assertFalse(self.browser_errors)

    def test_aligned_lecture_quick_summary_only(self):
        rows = self._integrated_notes()
        self._open_supplement_course(class_notes=rows, mode="pass")
        summary = self.page.locator(".chapter-focus-summary")
        summary.locator(".lesson-evidence").wait_for()
        self.assertEqual(summary.inner_text().count(rows[0]["brief"]), 1)
        self.assertNotIn(rows[0]["text"], summary.inner_text())
        self.assertFalse(self.browser_errors)

    def test_lecture_keeps_example_and_followup_together(self):
        row = self._integrated_notes()[0]
        original = ["先从单词计数开始。", "例如，统计重复的词。", "单词计数可以逐个累加。", "这个结论适用于词频统计。"]
        self._open_supplement_course(class_notes=[row], lesson_text="\n\n".join(original))
        self.page.locator(".chapter-slides > summary").click()
        passage = self.page.locator(".slide-lesson > .markdown")
        passage.locator(".lesson-evidence").wait_for()
        paragraphs = passage.locator(":scope > p").all_inner_texts()
        self.assertEqual(paragraphs[:2], original[:2])
        self.assertEqual(paragraphs.index(original[3]), paragraphs.index(original[2]) + 1)
        self.assertEqual(paragraphs.count(row['text']), 1)
        self.assertFalse(self.browser_errors)

    def test_adjacent_evidence_is_in_source_order_inside_its_own_page(self):
        row = self._integrated_notes()[0]
        row['source_refs'] = [dict(source_id="note", filename="课堂.pdf",
                                   locator=dict(page=p, paragraph=n), quote=s)
                              for p, n, s in [(4, 9, '后半句'), (4, 8, '前半句'), (5, 10, '新页')]]
        self._open_supplement_course(class_notes=[row])
        self.page.locator(".chapter-slides > summary").click()
        body = self.page.locator(".slide-lesson .lesson-evidence")
        body.locator(":scope > summary").click()
        self.assertEqual(body.locator(".source-quote").count(), 2)
        self.assertIn("8–9", body.inner_text())
        self.assertEqual(body.locator("blockquote").first.text_content(), "前半句\n后半句")
        self.assertFalse(self.browser_errors)

    def test_integrated_explanation_preserves_source_answer(self):
        rows = self._integrated_notes()
        self._open_supplement_course(page="practice", class_notes=rows, question_data={"explanation_origin": "source"})
        card = self.page.locator(".question-card").first
        card.locator(".question-stem").click()
        panel = card.locator(".answer-panel")
        panel.locator(".lesson-evidence").wait_for()
        self.assertIn("给出初值", panel.inner_text())
        self.assertIn("再加一。", panel.inner_text())
        self.assertEqual(panel.inner_text().count(rows[0]["text"]), 1)
        self.assertFalse(self.browser_errors)

    def test_duplicate_pdf_notes_keep_quotes_and_question_links(self):
        body = "在少数类样本及其近邻之间插值，生成新样本。"
        brief = "过采样增加少数类样本。"
        rows = [dict(id=f"row-{i}", kind="knowledge", topic=title, text=body, brief=brief, reviewed=True,
                     chapter_ids=["ch"], page_refs=[dict(source_id="slides", page=4)],
                     source_refs=[dict(source_id="note", filename="课堂纪要.pdf",
                                       locator=dict(page=2, paragraph=i), quote=f"原文{i}")],
                     question_ids=["q"] if i == 61 else [])
                for i, title in enumerate(["过采样增加少数类样本", "过采样方法（SMOTE）"], 61)]
        self._open_supplement_course(class_notes=rows)
        p = self.page
        p.locator(".chapter-slides > summary").click()
        p.locator(".slide-lesson .classroom-notes > summary").click()
        panel = p.locator(".slide-lesson .classroom-note")
        panel.first.wait_for()
        self.assertEqual(panel.count(), 1)
        self.assertIn("过采样方法（SMOTE）", panel.inner_text())
        self.assertEqual(panel.locator(".source-quote").count(), 2)
        self.assertEqual(panel.locator(".supplement-practice button").count(), 1)
        self.assertFalse(self.browser_errors)

    def test_library_modes_and_local_preview(self):
        lib = {"mode":"reference", "files":[{"key":"k1","name":"WordCount.py","chapter_ids":["ch"]}]}
        requests = self._open_supplement_course(page="materials", library=lib)
        p = self.page
        select = p.get_by_label("课程代码偏好", exact=True)
        select.wait_for()
        self.assertEqual(select.locator("option").all_text_contents(), ["仅供查阅", "按需匹配", "完整讲解"])
        select.select_option("full")
        p.get_by_role("button", name="整理已登记的全部代码").wait_for()
        select.select_option("on_demand")
        p.get_by_role("button", name="整理已登记的全部代码").wait_for(state="hidden")
        self.assertFalse(requests)
        p.get_by_role("button", name="查看原文", exact=True).click()
        p.locator(".library-source .source-line").first.wait_for()
        self.assertEqual(requests, [("/api/code-library/preview", {"course_id":["demo"], "key":["k1"]})])
        p.get_by_role("button", name="生成讲解", exact=True).click()
        p.wait_for_function("() => document.querySelector('#toast').textContent.includes('单独')")
        self.assertEqual(requests[-1][1]["kind"], "code_lesson")
        self.assertEqual(requests[-1][1]["settings"]["code_key"], "k1")
        self.assertFalse(self.browser_errors)

    def test_download_folder_is_shared_and_retry_reuses_the_archive_in_english(self):
        from playwright.sync_api import expect
        web = Path(__file__).resolve().parents[1] / "web"
        course = {"id": "demo", "name": "Course", "mode": "high"}
        package = {"manifest": {"id": "pack", "status": "complete"}}
        default, custom = r"C:\好学生agent", r"D:\复习 资料"
        settings = {"download_directory": default, "default_download_directory": default}
        exports, downloads = [], []

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith("/api/"):
                return route.fulfill(path=str(web / (path.lstrip("/") or "index.html")))
            data = {"/api/defaults": settings, "/api/courses": [course],
                    "/api/course": {"course": course, "package": package}}.get(path, {})
            if path == "/api/pick":
                self.assertEqual(route.request.post_data_json["kind"], "download")
                data = {"paths": [custom]}
            if path == "/api/download-directory":
                folder = route.request.post_data_json["directory"] or default
                settings["download_directory"] = folder
                data = {"directory": folder, "default_directory": default}
            if path in ("/api/export", "/api/export-offline"):
                self.assertIs(route.request.post_data_json["save_local"], True)
                exports.append(path)
                data = ({"archive_id": "study", "saved_path": custom + r"\study.zip"} if path == "/api/export"
                        else {"archive_id": "offline", "save_error": "下载目录已移动或不可用，请重新选择文件夹。"})
            if path == "/api/save-export":
                self.assertEqual(route.request.post_data_json["archive_id"], "offline")
                data = {"archive_id": "offline", "saved_path": default + r"\offline.zip", "save_error": ""}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route("http://127.0.0.1:9179/**", respond)
        p.on("download", lambda d: downloads.append(d.suggested_filename))
        p.add_init_script("localStorage.setItem('goodstudent_language', 'en')")
        p.goto("http://127.0.0.1:9179/?page=records&course=demo#token=test")
        folder = p.locator("#download-directory")
        dialog = p.locator("#download-directory-dialog")
        expect(folder).to_contain_text(default)
        folder.get_by_role("button", name="Change").click()
        dialog.get_by_role("button", name="Choose folder").click()
        expect(p.locator("#download-path")).to_have_value(custom)
        dialog.get_by_role("button", name="Save", exact=True).click()
        expect(folder).to_contain_text(custom)
        p.reload()
        expect(folder).to_contain_text(custom)
        p.get_by_role("button", name="Export course review pack").click()
        expect(p.locator("#export-result")).to_contain_text(custom + r"\study.zip")
        p.get_by_role("button", name="Export offline website").click()
        p.get_by_role("button", name="Create and download ZIP").click()
        expect(p.locator("#offline-export")).to_contain_text("The download folder has moved")
        folder.get_by_role("button", name="Change").click()
        dialog.get_by_role("button", name="Restore default").click()
        expect(folder).to_contain_text(default)
        p.get_by_role("button", name="Retry save").click()
        expect(p.locator("#offline-export")).to_contain_text(default + r"\offline.zip")
        self.assertEqual(exports, ["/api/export", "/api/export-offline"])
        self.assertEqual(downloads, [])

    def test_chapter_shows_related_code_without_loading_source(self):
        lib = {"mode":"on_demand", "files":[{"key":"k1","name":"WordCount.py","chapter_ids":["ch"]},
                                              {"key":"k2","name":"Other.py","chapter_ids":["other"]}]}
        requests = self._open_supplement_course(library=lib)
        self.page.locator("#chapter-section-matched-code > summary").click()
        self.page.locator("[data-code-key=k1]").wait_for()
        self.assertFalse(self.page.locator("[data-code-key=k2]").count())
        self.assertFalse(requests)
        self.assertFalse(self.browser_errors)

    def test_slide_code_filters_source_and_page_and_opens_only_on_request(self):
        def row(key, source, page):
            return {"key": key, "name": "lab/" + key + "/Main.java", "chapter_ids":["ch"],
                    "page_refs":[{"source_id":source, "page":page, "basis":"exercise"}]}
        lib = {"mode":"on_demand", "files":[row("first","slides",3),row("other","other",3),row("later","slides",5)]}
        requests = self._open_supplement_course(library=lib)
        p = self.page
        p.locator(".chapter-slides > summary").click()
        box = p.locator(".slide-lesson .slide-code-links")
        box.locator("summary").first.wait_for()
        self.assertFalse(box.evaluate("e => e.open"))
        box.locator("summary").first.click()
        box.locator("[data-code-key=first]").wait_for()
        self.assertEqual(box.locator("[data-code-key]").count(), 1)
        self.assertIn("第 3 页 · 练习编号", box.inner_text())
        self.assertFalse(requests)
        box.get_by_role("button", name="查看原文", exact=True).click()
        box.locator(".library-source .source-line").first.wait_for()
        self.assertEqual(requests[0][1]["key"], ["first"])
        self.assertEqual(len(requests), 1)
        self.assertFalse(self.browser_errors)

    def test_code_walkthrough_animation_citation_and_followup(self):
        p = self.page
        requests = self._open_supplement_course()
        p.locator("#chapter-section-code > summary").click()
        lesson = p.locator("#chapter-section-code .code-reading")
        source = lesson.locator(".source-code").first
        source.locator(".current[data-line='2']").wait_for()
        self.assertIn("    counts[word]", source.text_content())
        self.assertEqual(source.locator("svg").count(), 0)
        lesson.locator("[data-flow-action=next]").click()
        source.locator(".current[data-line='4']").wait_for()
        lesson.locator(".code-extras > .classroom-notes > summary").click()
        lesson.get_by_text("必须提供初始值。").wait_for()
        self.assertEqual(requests, [])
        lesson.locator(".code-extras > .source-ref-group > summary").click()
        lesson.locator(".code-citation > summary").click()
        lesson.locator(".code-citation .source-line.cited").first.wait_for()
        self.assertEqual(lesson.locator(".code-citation .source-line.cited").count(), 4)
        self.assertEqual(requests[0], ("/api/code", {"course_id": ["demo"], "source_id": ["nb"], "cell": ["4"]}))
        lesson.get_by_role("button", name="展开整个单元格").click()
        source.locator(".source-line[data-line='1']").wait_for()
        source.locator(".current[data-line='4']").wait_for()
        lesson.get_by_role("button", name="返回片段").click()
        self.assertEqual(source.locator(".source-line[data-line='1']").count(), 0)
        self.assertEqual(len(requests), 1)
        p.set_viewport_size({"width": 390, "height": 850})
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)
        lesson.locator(".code-followup > summary").click()
        lesson.locator("textarea").fill("换个例子")
        lesson.get_by_role("button", name="提交答疑问题").click()
        lesson.get_by_text("换个例子", exact=True).wait_for()
        self.assertEqual(requests[-1][0], "/api/jobs")
        self.assertEqual(requests[-1][1]["settings"], {"package_id": "pkg1", "chapter_id": "ch", "code_id": "c01"})
        self.assertEqual(requests[-1][1]["source_ids"], ["nb"])
        self.assertEqual(self.browser_errors, [])

    def test_classroom_inline_decision_and_course_scope(self):
        p = self.page
        requests = self._open_supplement_course()
        p.locator(".chapter-slides > summary").click()
        p.locator(".slide-lesson .classroom-notes > summary").click()
        p.locator(".slide-lesson").get_by_text("必须提供初始值。").wait_for()
        p.locator(".classroom-pending > summary").click()
        card = p.locator(".classroom-pending")
        card.locator(".source-ref-group > summary").click()
        card.locator(".source-quote > summary").click()
        card.get_by_text("第一个词要从 0 开始。").wait_for()
        card.locator(".supplement-edit > summary").click()
        card.get_by_role("textbox").fill("高级排序")
        card.get_by_role("button", name="确认不考").click()
        card.wait_for(state="detached")
        self.assertEqual(requests[-1], ("/api/classroom/decision", {
            "course_id": "demo", "package_id": "pkg1", "candidate_id": "pending", "topic": "高级排序", "action": "exclude"}))
        self.assertEqual(self.browser_errors, [])

    def test_quick_mode_supplements_do_not_render_full_walkthrough(self):
        p = self.page
        self._open_supplement_course(mode="pass")
        p.get_by_text("注意初值").wait_for()
        p.get_by_text("按单词累加").wait_for()
        self.assertEqual(p.locator(".code-lessons, .code-steps, .source-line").count(), 0)
        self.assertEqual(self.browser_errors, [])

    def test_code_source_preserved_in_english_and_answer(self):
        p = self.page
        self._open_supplement_course(locale="en")
        p.locator("#chapter-section-code > summary").click()
        p.get_by_text("Static walkthrough").wait_for()
        self.assertIn("中文注释", p.locator("#chapter-section-code .source-code").first.text_content())
        p.locator("#chapter-section-code .supplement-practice button").first.click()
        p.locator(".answer-dropdown > summary").click()
        p.locator(".answer-panel .code-lessons > summary").click()
        p.locator(".answer-panel .source-line").first.wait_for()
        self.assertEqual(self.browser_errors, [])

    def test_code_and_class_upload_types_and_folder_filters(self):
        p = self.page
        self._open_supplement_course(page="materials")
        received = []

        def upload(route):
            query = parse_qs(urlsplit(route.request.url).query)
            filename = query["filename"][0]
            received.append(filename)
            return route.fulfill(json={"ok": True, "data": {
                "name": filename, "path": "archive/" + filename,
                "kind": "classroom" if filename.endswith(".srt") else "code"}})

        p.route("http://127.0.0.1:9179/api/upload?**", upload)
        with p.expect_file_chooser() as chooser:
            p.get_by_role("button", name="选择文件", exact=True).click()
        files = ["实验.py", "任务.ipynb", "笔记.srt", ".env.py", "settings.js", "thirdparty.min.js"]
        chooser.value.set_files([{"name": filename, "mimeType": "text/plain", "buffer": b"example"} for filename in files])
        p.locator("#pending-files .file-item").nth(2).wait_for()
        self.assertEqual(received, files[:3])
        selects = p.locator("#pending-files .file-item select")
        self.assertEqual(selects.evaluate_all("items => items.map(x => x.value)"), ["code", "code", "classroom"])
        picker = p.get_by_label("本轮代码处理", exact=True)
        self.assertEqual(picker.input_value(), "reference")
        picker.select_option("full")
        self.assertIn("本次讲解 2 份", p.locator("#pending-code-count").inner_text())
        picker.select_option("on_demand")
        self.assertIn("本次讲解 0 份", p.locator("#pending-code-count").inner_text())
        self.assertEqual(self.browser_errors, [])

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
        p.get_by_text("Showing original text", exact=True).wait_for()
        self.assertEqual(p.locator(".hero-copy h2").inner_text(), "系统简介")
        self.assertEqual(p.evaluate("calls"), [])
        p.get_by_role("button", name="Show translation").click()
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
        p.get_by_text("正在显示原文", exact=True).wait_for()
        p.get_by_text("Study plan", exact=True).wait_for()
        self.assertNotIn("Study plan", p.evaluate("calls"))
        p.get_by_role("button", name="显示译文").click()
        p.get_by_text("学习计划", exact=True).wait_for()
        p.get_by_text("系统简介", exact=True).wait_for()

    def test_uppercase_english_headings_and_technical_identifiers(self):
        p = self.page
        p.evaluate("""() => {
          language='zh-CN';
          const words = {'NETWORK CONFIGURATION': '网络配置','LEARNING OBJECTIVES': '学习目标','PERMISSIONS': '权限设置'};
          document.querySelector('main').innerHTML = Object.keys(words).concat(['TCP/IP','CPU / GPU','MAX_SIZE','GDP / CPI','pH','NaCl'])
            .map(s => '<h2 data-study-text>'+s+'</h2>').join('');
          workbenchStudyLanguage.start(async (path, body) => {
            calls.push(...body.texts);
            return {translations:body.texts.map(s => words[s])};
          }, () => 'course-test');
        }""")
        p.get_by_role("button", name="显示译文").click()
        for title in ("网络配置", "学习目标", "权限设置", "TCP/IP", "CPU / GPU", "MAX_SIZE", "GDP / CPI", "pH", "NaCl"):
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
        p.get_by_role("button", name="Show translation").click()
        p.wait_for_function("typeof window.oldResponse === 'function'")
        p.evaluate("""() => {course='second'; document.querySelector('main').innerHTML='<div class="markdown">第二门课</div>'}""")
        p.get_by_text("Showing original text", exact=True).wait_for()
        self.assertEqual(p.locator("main").inner_text(), "第二门课")
        p.get_by_role("button", name="Show translation").click()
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
        p.get_by_text("什么是访问权限？", exact=True).wait_for()
        p.get_by_role("button", name="Show translation").click()
        p.get_by_text("What are access permissions?", exact=True).wait_for()
        p.reload()
        p.get_by_text("什么是访问权限？", exact=True).wait_for()
        p.get_by_role("button", name="Show translation").click()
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

    def test_question_and_answer_citations_open_readers_for_cited_decks(self):
        web = Path(__file__).resolve().parents[1] / "web"
        base = "http://127.0.0.1:9179/"
        course = {"id": "test-course", "name": "大数据批处理", "mode": "pass"}
        question = {"id": "q1", "question": "Hive 的作用是什么？", "origin": "provided",
                    "question_source": {"label": "资料原题", "refs": [{"source_id": "only-file"}]}}
        files = {"deck": "仓库.pptx", "pdf": "Hive.pdf", "doc": "答案.docx",
                 "old": "旧课件.ppt", "only-file": "复习讲义.pptx",
                 "dup1": "同名.ppt", "dup2": "同名.ppt"}
        refs = [
            {"source_id": "deck", "locator": {"slide": 3}},
            {"source_id": "pdf", "locator": {"page": 45}},
            {"source_id": "deck", "locator": {"slide": 7}},
            {"source_id": "deck", "locator": {"slide": 3}},
            {"filename": "旧课件.ppt", "locator": {"slide": 7}},
            {"source_id": "doc", "locator": {"paragraph": 182}},
            {"source_id": "deck", "locator": {}},
            {"source_id": "retired", "filename": "仓库.pptx", "locator": {"slide": 4}},
            {"filename": "同名.ppt", "locator": {"slide": 1}},
        ]
        detail = {"course": course, "original_questions": [question],
                  "sources": [{"id": key, "filename": name, "status": "complete", "page_count": 70}
                              for key, name in files.items()]}
        answer = {"answer": "数据仓库。", "answer_basis": "course_material", "answer_source_refs": refs}
        images = []
        png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aYqkAAAAASUVORK5CYII=")

        def respond(route):
            url = urlsplit(route.request.url)
            if not url.path.startswith("/api/"):
                return route.fulfill(path=str(web / (url.path.lstrip("/") or "index.html")))
            if url.path in ("/api/slide-image", "/api/source-page-image"):
                query = parse_qs(url.query)
                images.append((url.path, query["course_id"][0], query["source_id"][0], query["page"][0]))
                return route.fulfill(body=png, content_type="image/png")
            data = {"/api/courses": [course], "/api/course": detail, "/api/reveal": answer}.get(url.path, {})
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route(base + "**", respond)
        p.goto(base + "?page=practice&practice=provided&course=test-course#token=test")
        question_refs = p.locator(".question-source .source-ref-group")
        question_refs.locator(":scope > summary").click()
        question_refs.get_by_role("button", name="下载 PPT 原件").wait_for()
        self.assertIn("复习讲义.pptx", question_refs.inner_text())
        self.assertRegex(question_refs.inner_text(), r"(页.{0,8}待定位|待定位.{0,6}页|页码待核对)")
        self.assertTrue(question_refs.get_by_role("button", name="下载 PPT 原件").is_visible())
        self.assertEqual(question_refs.get_by_role("img").count(), 0)
        p.locator(".answer-dropdown > summary").click()
        group = p.locator(".answer-panel .source-ref-group")
        group.locator(":scope > summary").wait_for()
        self.assertEqual(images, [])
        group.locator(":scope > summary").press("Enter")
        readers = group.locator("details.slide-details")
        readers.first.wait_for()
        self.assertEqual(readers.count(), 3)
        deck = readers.filter(has=p.locator("summary", has_text="仓库.pptx"))
        deck.get_by_role("img", name="仓库.pptx · 第 3 页", exact=True).wait_for()
        self.assertEqual(images, [("/api/slide-image", "test-course", "deck", "3")])
        self.assertTrue(deck.get_by_role("button", name="下载 PPT 原件").is_visible())
        picker = deck.get_by_role("combobox", name="选择原页")
        self.assertEqual(picker.locator("option").evaluate_all("options => options.map(o => o.value)"), ["3", "7"])
        self.assertTrue(deck.get_by_role("button", name="上一页").is_disabled())
        deck.get_by_role("button", name="下一页").click()
        deck.get_by_role("img", name="仓库.pptx · 第 7 页").wait_for()
        self.assertTrue(deck.get_by_role("button", name="下一页").is_disabled())
        picker.select_option("3")
        deck.get_by_role("img", name="仓库.pptx · 第 3 页").wait_for()
        deck.get_by_role("button", name="上下模式").click()
        self.assertEqual(deck.locator(".slide-reader-stack .slide-original").count(), 2)
        deck.get_by_role("button", name="单页模式").click()
        self.assertEqual(deck.locator(".slide-original").count(), 1)
        for filename, ext, page in [("Hive.pdf", "PDF", 45), ("旧课件.ppt", "PPT", 7)]:
            book = readers.filter(has=p.locator("summary", has_text=filename))
            summary = book.locator(":scope > summary")
            self.assertFalse(book.evaluate("el => el.open"))
            summary.press("Enter")
            book.get_by_role("img", name=f"{filename} · 第 {page} 页", exact=True).wait_for()
            self.assertTrue(book.get_by_role("button", name=f"下载 {ext} 原件").is_visible())
            summary.press("Enter")
            self.assertEqual(book.get_by_role("img").count(), 0)
        self.assertIn("答案.docx", group.inner_text())
        self.assertIn("同名.ppt", group.inner_text())
        self.assertEqual(images, [("/api/slide-image", "test-course", "deck", "3"),
                                  ("/api/slide-image", "test-course", "deck", "7"),
                                  ("/api/source-page-image", "test-course", "pdf", "45"),
                                  ("/api/slide-image", "test-course", "old", "7")])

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
        beside_brand = sidebar.locator(".brand + #sidebar-toggle")
        self.assertTrue(beside_brand.is_visible())
        width = p.locator(".chapter-content").bounding_box()["width"]
        index_button.press("Enter")
        self.assertFalse(index.is_visible())
        self.assertTrue(index_button.is_visible())
        self.assertEqual(index_button.get_attribute("aria-expanded"), "false")
        self.assertGreater(p.locator(".chapter-content").bounding_box()["width"], width + 100)
        toggle.press("Space")
        self.assertFalse(sidebar.is_visible())
        self.assertTrue(p.locator(".topbar > #sidebar-toggle").is_visible())
        self.assertTrue(toggle.evaluate("el => el === document.activeElement"))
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
        self.assertTrue(beside_brand.is_visible())
        self.assertEqual(toggle.get_attribute("aria-label"), "Collapse navigation")
        self.assertLessEqual(toggle.bounding_box()["x"] + toggle.bounding_box()["width"],
                             p.locator(".course-switcher").bounding_box()["x"])
        p.get_by_role("button", name="Show chapter list").click()
        index.wait_for()
        body.get_by_role("button", name="Show all review notes").click()
        body.get_by_text("Check disk size.", exact=True).wait_for()
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 375)

    def test_background_progress_keeps_open_focus_and_failed_authorization_can_retry(self):
        web = Path(__file__).resolve().parents[1] / "web"
        mime = {".html": "text/html", ".css": "text/css", ".js": "application/javascript", ".ico": "image/x-icon"}
        course = {"id": "test-course", "name": "算法", "mode": "high"}
        name = "BoundsAnalysisOnNestedLoopCounter0"
        running = {"id": "live", "course_id": course["id"], "kind": "build", "status": "running", "progress": {"percent": 10}}
        waiting = {"id": "waiting", "course_id": course["id"], "kind": "paper", "status": "waiting_agent",
                   "authorization_required": True, "authorization": {"source_names": ["原卷.pdf"]}}
        detail = {"course": course, "jobs": [running, waiting], "runner": {"available": True},
                  "focus": [{"id": "loop", "source_type": "user_designated", "title": name,
                             "method_steps": ["先列出每层循环的上界。"]}]}
        consents = []

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith("/api/"):
                file = web / (path.lstrip("/") or "index.html")
                return route.fulfill(path=str(file), content_type=mime[file.suffix])
            if path == "/api/consent":
                consents.append(route.request.post_data_json)
                if len(consents) == 1:
                    return route.fulfill(status=409, json={"ok": False, "error": "请重新确认"})
                waiting["authorization_required"] = False
            data = {"/api/courses": [course], "/api/course": detail, "/api/defaults": {}}.get(path)
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        errors = []
        p.on("pageerror", lambda error: errors.append(str(error)))
        p.set_viewport_size({"width": 320, "height": 800})
        p.route("http://127.0.0.1:9179/**", respond)
        p.goto("http://127.0.0.1:9179/?page=focus&course=test-course#token=test")
        p.get_by_text(name, exact=True).wait_for()
        self.assertEqual(p.evaluate("document.documentElement.scrollWidth"), 320)
        method = p.locator(".focus-method")
        method.locator("summary").click()
        p.evaluate("window.originalMethod = document.querySelector('.focus-method'); document.activeElement.blur()")
        running["progress"]["percent"] = 60
        p.evaluate("window.dispatchEvent(new Event('focus'))")
        p.locator(".job-percent", has_text="60%").wait_for()
        self.assertTrue(p.evaluate("window.originalMethod === document.querySelector('.focus-method') && window.originalMethod.open"))

        p.locator("#navigation").get_by_role("button", name="资料与设置").click()
        p.get_by_role("button", name="允许 Codex 处理", exact=True).click()
        confirm = p.locator("#consent-allow")
        confirm.click()
        p.get_by_text("请重新确认", exact=True).wait_for()
        self.assertTrue(confirm.is_enabled())
        self.assertTrue(confirm.evaluate("button => button === document.activeElement"))
        confirm.click()
        p.locator("#consent-dialog").wait_for(state="hidden")
        self.assertEqual(consents, [{"course_id": course["id"], "job_id": "waiting", "allow": True}] * 2)
        self.assertEqual(errors, [])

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
        progress = p.get_by_role("progressbar", name="章节阅读进度")
        self.assertEqual(progress.get_attribute("value"), "0")
        self.assertEqual(progress.get_attribute("max"), "1")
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

    def test_course_exam_exclusions_can_be_submitted_saved_and_cleared(self):
        web = Path(__file__).resolve().parents[1] / "web"
        base = "http://127.0.0.1:9179/"
        courses = {cid: {"id": cid, "name": name, "mode": "pass"}
                   for cid, name in [("db", "数据库"), ("linux", "Linux")]}
        writes = []

        def respond(route):
            url = urlsplit(route.request.url)
            if not url.path.startswith("/api/"):
                return route.fulfill(path=str(web / (url.path.lstrip("/") or "index.html")))
            data = {}
            if url.path == "/api/courses":
                data = list(courses.values())
            elif url.path == "/api/course":
                course = courses[parse_qs(url.query)["course_id"][0]]
                data = {"course": course, "sources": [{"id": "s1", "filename": "课件.pptx", "kind": "material"}]}
                if course["id"] == "db":
                    data["package"] = {"manifest": {"id": "pkg", "exam_exclusions": "不考分桶",
                        "original_question_ids": ["in"], "excluded_question_ids": ["out"]}}
                    data["original_questions"] = [{"id": key, "origin": "provided", "question": stem}
                        for key, stem in [("in", "什么是分区？"), ("out", "什么是分桶？"), ("other", "其他资料中的题目")]]
            elif url.path in {"/api/exam-scope", "/api/jobs"} and route.request.method == "POST":
                payload = route.request.post_data_json
                writes.append((url.path, payload["course_id"], payload.get("exam_exclusions")))
                course = courses[payload["course_id"]]
                course["exam_exclusions"] = payload["exam_exclusions"]
                data = course if url.path == "/api/exam-scope" else {"id": "job1", "source_ids": ["s1"]}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route(base + "**", respond)
        p.goto(base + "?page=materials&course=db#token=test")
        scope = p.get_by_role("textbox", name="不考范围（可选）", exact=True)
        scope.fill("第 8 章不考；第 5 章保留基础题")
        with p.expect_response(lambda response: "/api/jobs" in response.url and response.request.method == "POST"):
            p.get_by_role("button", name="提交整理任务").click()
        self.assertEqual(writes, [("/api/jobs", "db", "第 8 章不考；第 5 章保留基础题")])
        p.reload()
        self.assertEqual(scope.input_value(), writes[0][2])
        p.locator("#course-select").select_option("linux")
        p.wait_for_function("document.querySelector('#exam-exclusions')?.value === ''")
        p.locator("#course-select").select_option("db")
        p.wait_for_function("document.querySelector('#exam-exclusions')?.value.includes('第 8 章')")
        scope.fill("")
        with p.expect_response(lambda response: "/api/exam-scope" in response.url):
            p.get_by_role("button", name="保存不考范围").click()
        self.assertEqual(writes[-1], ("/api/exam-scope", "db", ""))
        p.reload()
        self.assertEqual(scope.input_value(), "")
        # A changed preference applies to the next build. This published package keeps its frozen scope.
        p.goto(base + "?page=practice&practice=provided&course=db#token=test")
        p.locator(".question-stem").get_by_text("什么是分区？").wait_for()
        self.assertEqual(p.locator(".question-stem").count(), 1)

    def test_comparison_followups_stay_with_their_item_and_legacy_packages_can_generate(self):
        web = Path(__file__).resolve().parents[1] / "web"
        base = "http://127.0.0.1:9179/"
        course = {"id": "c1", "name": "存储", "mode": "pass"}
        bundle = {"manifest": {"id": "pkg1"}, "mindmap": "mindmap\n  root((存储))"}
        item = {"id": "io", "title": "读与写", "concepts": ["读取", "写入"],
                "rows": [{"dimension": "结果", "values": ["返回内容", "保存内容"]}]}
        detail = {"course": course, "package": bundle, "responses": [], "jobs": []}
        submitted = []

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith("/api/"):
                return route.fulfill(path=str(web / (path.lstrip("/") or "index.html")))
            data = {"/api/defaults": {}, "/api/courses": [course], "/api/course": detail}.get(path, {})
            if path == "/api/jobs" and route.request.method == "POST":
                payload = route.request.post_data_json
                submitted.append(payload)
                settings = payload["settings"]
                action = settings["comparison_action"]
                job_id = f"job{len(submitted)}"
                data = {"id": job_id, "kind": "question", "status": "completed",
                        "settings": settings, "request": payload["request"]}
                detail["jobs"].append(data)
                if action == "generate":
                    bundle["comparisons"] = [item]
                elif action == "revise":
                    item["example"] = "读取已有订单，写入订单更新。"
                detail["responses"].append({**settings, "job_id": job_id, "request": payload["request"], "text": "答复：" + action})
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route(base + "**", respond)
        p.goto(base + "?page=map&course=c1#token=test")
        p.get_by_role("heading", name="知识总结", exact=True).wait_for()
        p.get_by_role("tab", name="思维导图", exact=True).press("ArrowRight")
        p.get_by_role("button", name="生成重点对比总结", exact=True).click()
        card = p.locator("[data-comparison-id=io]")
        card.get_by_text("读与写", exact=True).wait_for()
        card.locator(".comparison-compose > summary").click()
        form = card.locator(".comparison-prompt")
        for action, request in [("ask", "为什么？"), ("revise", "请补一个订单例子")]:
            form.get_by_role("combobox").select_option(action)
            form.get_by_role("textbox").fill(request)
            form.get_by_role("button", name="提交", exact=True).click()
            card.get_by_text("答复：" + action, exact=True).wait_for()
        card.get_by_text(item["example"], exact=True).wait_for()
        self.assertEqual([s["settings"]["comparison_action"] for s in submitted], ["generate", "ask", "revise"])
        self.assertTrue(all(s["settings"]["package_id"] == "pkg1" for s in submitted))
        self.assertEqual([s["settings"].get("comparison_id") for s in submitted], [None, "io", "io"])
        self.assertEqual(card.get_by_text("答复：generate", exact=True).count(), 0)

    def test_comparison_card_changes_concepts_and_dimensions_and_stacks_on_mobile(self):
        web = Path(__file__).resolve().parents[1] / "web"
        base = "http://127.0.0.1:9179/"
        course = {"id": "course-test", "name": "存储", "mode": "pass"}
        item = {"id": "storage", "title": "三种存储的定位方式", "summary": "查找入口和保存位置。",
                "concepts": ["HDFS", "HBase", "Kafka"], "rows": [
                    {"group": "读取", "dimension": "入口", "values": ["NameNode", "RegionServer", "Leader"]},
                    {"group": "写入", "dimension": "入口", "values": ["申请块", "定位行", "选择分区"]},
                    {"group": "写入", "dimension": "步骤", "values": ["1. 建管线\n2. 发数据", "先写日志", "追加消息"]}],
                "example": "对一个新订单查询写入位置。", "pitfall": "先区分定位和传输。",
                "source_refs": [{"filename": "存储课件.pptx", "locator": {"slide": 8}}]}
        detail = {"course": course, "package": {"manifest": {"id": "pkg"}, "comparisons": [item]}}

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith("/api/"):
                return route.fulfill(path=str(web / (path.lstrip("/") or "index.html")))
            data = {"/api/courses": [course], "/api/course": detail, "/api/defaults": {}}.get(path, {})
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.set_viewport_size({"width": 1440, "height": 900})
        p.route(base + "**", respond)
        p.goto(base + "?page=map&course=course-test#token=test")
        p.get_by_role("tab", name="重点对比总结").click()
        card = p.locator(".comparison-card")
        lanes = card.locator(".comparison-lane")
        self.assertEqual(lanes.locator("h4").all_text_contents(), ["HDFS", "HBase"])
        # Read both lanes in the same layout frame, even during the tab transition.
        left, right = lanes.evaluate_all("nodes => nodes.map(node => node.getBoundingClientRect().y)")
        self.assertAlmostEqual(left, right, delta=2)
        self.assertEqual(lanes.first.locator("li").count(), 2)
        card.get_by_role("button", name="读取", exact=True).press("Enter")
        self.assertEqual(lanes.first.locator(".comparison-stage").count(), 1)
        card.get_by_role("combobox", name="对比对象一").select_option(label="Kafka")
        card.get_by_role("combobox", name="对比对象二").select_option(label="Kafka")
        self.assertEqual(lanes.locator("h4").all_text_contents(), ["HBase", "Kafka"])
        self.assertEqual(lanes.last.locator(".markdown").inner_text(), "Leader")
        p.get_by_role("tab", name="思维导图").click()
        p.get_by_role("tab", name="重点对比总结").click()
        self.assertEqual(card.get_by_role("button", name="读取", exact=True).get_attribute("aria-pressed"), "true")
        self.assertEqual(lanes.locator("h4").all_text_contents(), ["HBase", "Kafka"])
        p.set_viewport_size({"width": 390, "height": 844})
        self.assertGreater(lanes.last.bounding_box()["y"], lanes.first.bounding_box()["y"] + 20)
        self.assertLessEqual(card.evaluate("e => e.scrollWidth - e.clientWidth"), 1)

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
        self.assertEqual(p.get_by_role("combobox", name="章节", exact=True).input_value(), "ch04")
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

    def test_open_answer_accepts_ime_input_during_course_refresh(self):
        web = Path(__file__).resolve().parents[1] / "web"
        base = "http://127.0.0.1:9179/"
        course = {"id": "test-course", "name": "大数据批处理", "mode": "high"}
        question = {"id": "q2", "origin": "original", "type": "short_answer",
                    "question": "批处理与流处理的区别是什么？", "reference_version": "v1"}
        detail = {"course": course, "original_questions": [question], "content_version": "1",
                  "question_views": {"q2": {"answer_viewed": True, "reference_version": "v1"}}}
        pending_reads, submissions = [], []
        hold_refresh = False

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith("/api/"):
                return route.fulfill(path=str(web / (path.lstrip("/") or "index.html")))
            if path == "/api/course" and hold_refresh:
                pending_reads.append(route)
                return
            data = {"/api/courses": [course], "/api/course": detail}.get(path, {})
            if path == "/api/answer":
                submitted = route.request.post_data_json
                submissions.append(submitted)
                data = {"result": "unsure", "response": submitted["response"], "question_id": "q2",
                        "reference": {"answer": "按批次处理和持续处理。"}}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route(base + "**", respond)
        p.goto(base + "?page=practice&practice=provided&course=test-course#token=test")
        area = p.locator(".question-card textarea.answer-area")
        area.wait_for()
        hold_refresh = True
        with p.expect_request(lambda req: urlsplit(req.url).path == "/api/course"):
            p.locator("#refresh-button").click()
        area.click()
        session = p.context.new_cdp_session(p)
        session.send("Input.imeSetComposition", {"text": "pi", "selectionStart": 2, "selectionEnd": 2})
        hold_refresh = False
        detail["content_version"] = "2"
        pending_reads[0].fulfill(json={"ok": True, "data": detail})
        p.locator("#refresh-button:not(:disabled)").wait_for()
        self.assertTrue(area.evaluate("node => document.activeElement === node"))
        session.send("Input.insertText", {"text": "批处理"})
        area.press("Enter")
        p.keyboard.insert_text("流处理")
        self.assertEqual(area.input_value(), "批处理\n流处理")
        p.get_by_role("button", name="提交作答").click()
        p.locator(".answer-panel").wait_for()
        self.assertEqual([item["response"] for item in submissions], ["批处理\n流处理"])
        self.assertTrue(submissions[0]["used_hint"])

    def test_viewing_third_practice_answer_keeps_reading_position(self):
        web = Path(__file__).resolve().parents[1] / "web"
        base = "http://127.0.0.1:9179/"
        course = {"id": "test-course", "name": "数据库", "mode": "pass"}
        questions = [{"id": f"q{i}", "question": f"第 {i} 道题的题干。", "origin": "provided",
                      "type": "short", "reference_version": "a"} for i in range(1, 13)]
        explanation = "\n\n".join(f"第 {i} 步，根据资料分析题目。" for i in range(1, 15))
        detail = {"course": course, "original_questions": questions, "attempts": [], "jobs": []}
        revealed = []

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith("/api/"):
                return route.fulfill(path=str(web / (path.lstrip("/") or "index.html")))
            data = {"/api/courses": [course], "/api/defaults": {}, "/api/course": detail,
                    "/api/activity": {"content_version": detail["content_version"], "jobs": []}}.get(path, {})
            if path == "/api/reveal":
                question_id = route.request.post_data_json["question_id"]
                revealed.append(question_id)
                detail["question_views"][question_id] = {"answer_viewed": True, "reference_version": "a"}
                detail["content_version"] = str(len(revealed) + 1)
                data = {"id": question_id, "answer": "课程参考答案", "explanation": explanation}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route(base + "**", respond)
        for width in (1440, 390):
            with self.subTest(width=width):
                revealed.clear()
                detail.update(content_version="1", question_views={})
                p.set_viewport_size({"width": width, "height": 780})
                p.goto(base + f"?page=practice&practice=provided&course=test-course&width={width}#token=test")
                for i in (1, 2, 3):
                    card = p.locator(f"#practice-question-{i}")
                    summary = card.locator(".answer-dropdown > summary")
                    summary.evaluate("n => n.scrollIntoView({block:'center', behavior:'instant'})")
                    p.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
                    y = summary.bounding_box()["y"]
                    summary.click()
                    card.get_by_text("课程参考答案", exact=True).wait_for()
                    p.wait_for_load_state("networkidle")
                self.assertAlmostEqual(summary.bounding_box()["y"], y, delta=4)
                # Returning to the window also reconciles the newly saved view on the server.
                # Wait for the updated course payload, which follows the activity version check.
                with p.expect_response(lambda response: urlsplit(response.url).path == "/api/course"):
                    p.evaluate("window.dispatchEvent(new Event('focus'))")
                p.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
                self.assertAlmostEqual(summary.bounding_box()["y"], y, delta=4)
                for key in ("Space", "Enter"):
                    summary.press(key)
                    p.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
                    self.assertAlmostEqual(summary.bounding_box()["y"], y, delta=4)
                self.assertEqual(revealed, ["q1", "q2", "q3"])

    def test_optional_visuals_in_submitted_answers_and_slide_lessons(self):
        web = Path(__file__).resolve().parents[1] / "web"
        base = "http://127.0.0.1:9179/"
        course = {"id": "test-course", "name": "大数据批处理", "mode": "high"}
        chapter = {"id": "ch1", "title": "MapReduce 词频统计", "chapter_kind": "material", "status": "source"}
        question = {"id": "q1", "question": "词频统计时，相同的词在哪一步汇合？", "origin": "provided"}
        flow = ("| ▶ 步骤 | Map 输出 | Shuffle 分组 | Reduce 结果 |\n"
                "| --- | --- | --- | --- |\n"
                "| 拆成键值对 | 猫→1，狗→1，猫→1 | 等待输入 | 等待分组 |\n"
                "| 汇集相同的词 | 已发出 | 猫：[1, 1]，狗：[1] | 等待分组 |\n"
                "| 分组求和 | 已发出 | 分组完成 | 猫→2，狗→1 |")
        comparison = "| 阶段 | 负责什么 |\n| --- | --- |\n| Shuffle | 把相同的词聚到一起 |\n| Reduce | 对同一个词的计数求和 |"
        explanation = "假设原始记录只有三个词：猫、狗、猫。观察两次出现的猫如何合到一起。\n\n" + flow
        reference = {"answer": "Shuffle 阶段。", "answer_origin": "source", "explanation": explanation}
        detail = {"course": course, "package": {"manifest": {"id": "pkg", "chapters": [chapter]},
                                                "practice": [question]}, "attempts": []}
        deck = {"source_id": "map", "filename": "词频统计示例.pptx", "guidance_ready": True,
                "pages": [{"number": n} for n in (1, 2, 3)],
                "guided": [{"start": 1, "end": 1, "title": "三个词怎样汇总成两个计数？",
                            "text": explanation + "\n\n" + comparison},
                           {"start": 2, "end": 2, "title": "只有一个步骤", "text": "| ▶ 步骤 | 状态 |\n| --- | --- |\n| 结束 | 已保存 |"},
                           {"start": 3, "end": 3, "title": "复习", "text": (
                               "聚集之后再求和。\n\n### 查计数\n\n1. **读记录。**\n\n"
                               "   ```sql\n   SELECT word, count FROM counts;\n   ```\n\n"
                               "2. 核对输出。\n- 数据只有三个词。")}]}
        answers = []

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith("/api/"):
                return route.fulfill(path=str(web / (path.lstrip("/") or "index.html")))
            data = {"/api/courses": [course], "/api/course": detail, "/api/defaults": {},
                    "/api/chapter-insights": {"slides": {"status": "ready", "decks": [deck]}}}.get(path)
            if path == "/api/answer":
                response = route.request.post_data_json["response"]
                answers.append(response)
                data = {"question_id": question["id"], "package_id": "pkg", "result": "correct",
                        "response": response, "reference": reference}
                detail["attempts"].append(data)
            if path == "/api/study-translation":
                data = {"translations": route.request.post_data_json["texts"]}
            return route.fulfill(json={"ok": True, "data": data})

        p = self.page
        p.route(base + "**", respond)
        p.goto(base + "?page=practice&practice=provided&course=test-course#token=test")
        p.get_by_text(question["question"], exact=True).wait_for()
        self.assertEqual(p.locator(".study-flow").count(), 0)
        self.assertEqual(p.get_by_text(reference["answer"], exact=True).count(), 0)
        p.locator(".answer-area").fill("Shuffle")
        p.locator(".question-actions button[type=submit]").click()
        answer_panel = p.locator(".answer-panel")
        answer_panel.locator(".study-flow").wait_for()
        self.assertTrue(answer_panel.get_by_text(reference["answer"], exact=True).is_visible())
        self.assertEqual(answers, ["Shuffle"])
        p.locator(".answer-dropdown > summary").click()
        self.assertTrue(answer_panel.locator(".study-flow").is_hidden())

        p.goto(base + "?page=chapters&course=test-course&chapter=ch1#token=test")
        p.get_by_role("navigation", name="本章导航").get_by_role("button", name="PPT 讲解").click()
        lessons = p.locator(".slide-lesson")
        lesson = lessons.first
        diagram = lesson.locator(".study-flow")
        diagram.wait_for()
        self.assertEqual(lessons.nth(1).locator("table").count(), 1)
        self.assertEqual(lessons.nth(1).locator(".study-flow").count(), 0)
        self.assertEqual(lessons.nth(2).locator("table, .study-flow").count(), 0)
        self.assertTrue(lessons.nth(2).get_by_text("聚集之后再求和。", exact=True).is_visible())
        recap = lessons.nth(2)
        self.assertTrue(recap.get_by_role("heading", level=4, name="查计数").is_visible())
        self.assertEqual(recap.locator("ol > li").count(), 2)
        self.assertEqual(recap.locator("ol > li:first-child pre code").text_content(), "SELECT word, count FROM counts;")
        self.assertEqual(recap.locator("ul > li").count(), 1)
        self.assertTrue(lesson.get_by_role("rowheader", name="Shuffle", exact=True).is_visible())
        self.assertTrue(lesson.get_by_role("columnheader", name="负责什么").is_visible())
        next_step = diagram.locator('[data-flow-action="next"]')
        previous = diagram.locator('[data-flow-action="previous"]')
        play = diagram.locator('[data-flow-action="play"]')
        cells = diagram.locator(".study-flow-cell")
        self.assertTrue(previous.is_disabled())
        next_step.press("Enter")
        self.assertIn("猫：[1, 1]", cells.all_inner_texts()[1])
        previous.click()
        play.click()
        self.assertEqual(play.inner_text().strip(), "暂停")
        play.click()
        self.assertTrue(previous.is_disabled())
        p.clock.install()
        play.click()
        p.clock.run_for(6600)
        self.assertTrue(next_step.is_disabled())
        self.assertEqual(play.inner_text().strip(), "重播")
        self.assertIn("猫→2", cells.all_inner_texts()[-1])
        diagram.locator("details > summary").click()
        self.assertEqual(diagram.locator("details table tbody tr").count(), 3)
        diagram.locator("details > summary").click()
        p.set_viewport_size({"width": 360, "height": 780})
        self.assertTrue(p.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        play.click()
        self.assertTrue(previous.is_disabled())
        self.assertEqual(play.inner_text().strip(), "暂停")
        next_step.click()
        self.assertEqual(play.inner_text().strip(), "播放")
        self.assertIn("猫：[1, 1]", cells.all_inner_texts()[1])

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

    def test_long_slide_topic_navigation(self):
        web = Path(__file__).resolve().parents[1] / "web"
        course = {"id": "course", "name": "课程", "mode": "high"}
        chapter = {"id": "ch", "title": "资料", "chapter_kind": "material", "status": "source"}
        detail = {"course": course, "package": {"manifest": {"id": "pkg", "chapters": [chapter]}}}

        def deck(name, count):
            return {"source_id": name, "filename": name + ".pdf", "format": "pdf", "guidance_ready": True,
                    "pages": [{"number": n, "source_text": f"原页 {n}"} for n in range(1, 3 * count + 1)],
                    "guided": [{"start": 3 * i + 1, "end": 3 * i + 3, "title": f"{name}主题{i + 1}",
                                "text": "\n\n".join(f"第 {n} 段解释。" for n in range(1, 13))}
                               for i in range(count)]}

        decks = [deck("甲", 16), deck("乙", 16), deck("丙", 1)]
        api = {"/api/courses": [course], "/api/course": detail, "/api/defaults": {},
               "/api/chapter-insights": {"slides": {"status": "ready", "decks": decks}}}
        png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aYqkAAAAASUVORK5CYII=")

        def respond(route):
            path = urlsplit(route.request.url).path
            if not path.startswith("/api/"):
                return route.fulfill(path=str(web / (path.lstrip("/") or "index.html")))
            if path == "/api/source-page-image":
                return route.fulfill(body=png, content_type="image/png")
            return route.fulfill(json={"ok": True, "data": api.get(path, {})})

        p = self.page
        p.set_viewport_size({"width": 1760, "height": 960})
        p.route("http://127.0.0.1:9179/**", respond)
        p.goto("http://127.0.0.1:9179/?page=chapters&course=course#token=test")
        # Cached decks often mount while the PPT section is still closed.
        p.locator("slide-topic-guide").first.wait_for(state="attached")
        self.assertFalse(p.locator(".chapter-slides").evaluate("section => section.open"))
        p.get_by_role("navigation", name="本章导航").get_by_role("button", name="PPT 讲解").click()
        articles = p.locator(".slide-deck")
        articles.nth(2).wait_for()
        self.assertEqual(articles.nth(2).locator(".slide-topic-nav").count(), 0)
        nav = articles.first.locator(".slide-topic-nav")
        links = nav.locator(".slide-topic-rail a")
        choices = nav.get_by_role("combobox")
        self.assertEqual(links.count(), 16)
        self.assertIn("甲主题8", choices.locator("option").nth(7).inner_text())
        self.assertNotEqual(links.nth(7).get_attribute("href"),
                            articles.nth(1).locator(".slide-topic-rail a").nth(7).get_attribute("href"))

        toggle = articles.first.locator(".slide-outline-toggle")
        outline = articles.first.locator(".slide-outline-dock .slide-topic-outline")
        outline.wait_for()
        self.assertEqual(toggle.get_attribute("aria-expanded"), "true")
        titles = outline.get_by_role("link")
        self.assertEqual(titles.count(), 16)
        self.assertIn("甲主题8", titles.nth(7).inner_text())
        self.assertEqual(titles.nth(7).get_attribute("href"), links.nth(7).get_attribute("href"))
        toggle.click()
        outline.wait_for(state="hidden")
        self.assertEqual(toggle.get_attribute("aria-expanded"), "false")
        self.assertTrue(choices.is_visible())
        toggle.click()
        outline.wait_for()
        titles.nth(4).focus()
        titles.nth(4).press("Enter")
        links.nth(4).and_(p.locator('[aria-current="location"]')).wait_for()
        self.assertTrue(articles.first.locator(".slide-lesson").nth(4).evaluate("el => el === document.activeElement"))
        self.assertEqual(choices.evaluate("el => el.selectedIndex"), 4)

        p.emulate_media(reduced_motion="reduce")
        links.nth(7).click()
        links.nth(7).and_(p.locator('[aria-current="location"]')).wait_for()
        middle = articles.first.locator(".slide-lesson").nth(7)
        self.assertEqual(links.nth(7).get_attribute("href"), "#" + middle.get_attribute("id"))
        self.assertTrue(middle.evaluate("el => el === document.activeElement"))
        middle_heading = middle.get_by_role("heading", level=3)
        heading_y = middle_heading.bounding_box()["y"]
        self.assertGreaterEqual(heading_y + 1, nav.evaluate("el => el.getBoundingClientRect().bottom"))
        self.assertLess(heading_y, p.viewport_size["height"])
        original = middle.locator("details.slide-details")
        original.locator("summary").click()
        original.get_by_role("combobox").select_option("24")
        original.get_by_role("img", name="甲.pdf · 第 24 页").wait_for()

        # Simulate reading the next topics without clicking a navigation control.
        articles.first.locator(".slide-lesson").nth(10).evaluate(
            "node => window.scrollBy({top: node.getBoundingClientRect().top + 35, behavior: 'instant'})")
        links.nth(10).and_(p.locator('[aria-current="location"]')).wait_for()
        self.assertEqual(choices.evaluate("el => el.selectedIndex"), 10)
        self.assertEqual(titles.nth(10).get_attribute("aria-current"), "location")

        fold = nav.locator(".slide-nav-fold")
        controls = nav.locator(".slide-nav-controls")
        fold.focus()
        fold.press("Space")
        controls.wait_for(state="hidden")
        self.assertEqual(fold.get_attribute("aria-expanded"), "false")
        self.assertEqual(nav.get_by_role("button", name="展开导航").count(), 1)
        self.assertTrue(fold.evaluate("el => document.activeElement === el"))
        self.assertTrue(outline.is_visible())
        self.assertFalse(links.nth(10).is_visible())
        self.assertEqual(nav.get_by_role("combobox").count(), 0)
        articles.first.locator(".slide-lesson").nth(12).evaluate(
            "node => window.scrollBy({top: node.getBoundingClientRect().top + 35, behavior: 'instant'})")
        titles.nth(12).and_(p.locator('[aria-current="location"]')).wait_for()
        # The dock header must work independently of the folded page strip.
        hide = outline.get_by_role("button", name="隐藏课件目录")
        body = articles.first.locator(".slide-topic-body")
        docked_width = body.bounding_box()["width"]
        hide.click()
        outline.wait_for(state="hidden")
        self.assertGreater(body.bounding_box()["width"], docked_width + 100)
        self.assertEqual(toggle.inner_text(), "展开目录")
        self.assertEqual(toggle.get_attribute("aria-expanded"), "false")
        self.assertTrue(toggle.evaluate("el => el === document.activeElement"))
        self.assertFalse(controls.is_visible())
        toggle.press("Enter")
        outline.wait_for()
        self.assertFalse(controls.is_visible())
        self.assertEqual(titles.nth(12).get_attribute("aria-current"), "location")
        self.assertAlmostEqual(body.bounding_box()["width"], docked_width, delta=2)
        fold.press("Enter")
        controls.wait_for()
        self.assertEqual(fold.get_attribute("aria-expanded"), "true")
        self.assertEqual(nav.get_by_role("button", name="收起导航").count(), 1)
        self.assertEqual(choices.evaluate("el => el.selectedIndex"), 12)
        chip = links.nth(12)
        self.assertEqual(chip.get_attribute("aria-current"), "location")
        self.assertTrue(chip.evaluate("""el => {const a=el.getBoundingClientRect();
          const r=el.parentElement.getBoundingClientRect(); return a.left >= r.left-1 && a.right <= r.right+1;}"""))

        fold.click()
        hide.click()
        p.reload()
        p.get_by_role("navigation", name="本章导航").get_by_role("button", name="PPT 讲解").click()
        fold.wait_for()
        self.assertEqual(fold.get_attribute("aria-expanded"), "false")
        self.assertFalse(controls.is_visible())
        self.assertFalse(outline.is_visible())
        self.assertEqual(toggle.inner_text(), "展开目录")
        self.assertTrue(articles.nth(1).locator(".slide-outline-dock .slide-topic-outline").is_visible())
        toggle.click()
        self.assertTrue(outline.is_visible())
        p.set_viewport_size({"width": 320, "height": 760})
        second_nav = articles.nth(1).locator(".slide-topic-nav")
        second_fold = second_nav.locator(".slide-nav-fold")
        self.assertEqual(second_fold.get_attribute("aria-expanded"), "true")
        second_nav.scroll_into_view_if_needed()
        self.assertTrue(second_nav.evaluate("""nav => {
          const rail = nav.querySelector('.slide-topic-rail');
          const chip = rail.querySelector('a[aria-current]') || rail.firstChild;
          return rail.clientWidth >= chip.offsetWidth &&
            ['.slide-outline-toggle', 'select', '.slide-nav-fold'].every(selector => {
              const box = nav.querySelector(selector).getBoundingClientRect();
              return box.width > 0 && box.left >= 0 && box.right <= innerWidth;
            });
        }"""))
        second_fold.click()
        self.assertEqual(second_nav.get_by_role("combobox").count(), 0)
        self.assertTrue(second_fold.is_visible())
        second_fold.click()
        p.set_viewport_size({"width": 390, "height": 844})
        second_nav.get_by_role("combobox").select_option(index=13)
        second_location = articles.nth(1).locator(".slide-lesson").nth(13)
        second_nav.locator(".slide-topic-rail a").nth(13).and_(p.locator('[aria-current="location"]')).wait_for()
        self.assertEqual(second_nav.locator('[aria-current="location"]').get_attribute("href"),
                         "#" + second_location.get_attribute("id"))
        self.assertTrue(second_location.evaluate("el => el === document.activeElement"))
        self.assertLess(second_location.bounding_box()["y"], p.viewport_size["height"])
        mobile_toggle = articles.nth(1).locator(".slide-outline-toggle")
        drawer = p.locator("dialog.slide-outline-dialog[open]")
        self.assertEqual(mobile_toggle.get_attribute("aria-expanded"), "false")
        mobile_toggle.click()
        drawer.wait_for()
        self.assertTrue(drawer.evaluate("el => el.matches(':modal')"))
        drawer.get_by_role("button", name="关闭课件目录").click()
        drawer.wait_for(state="hidden")
        self.assertTrue(mobile_toggle.evaluate("el => el === document.activeElement"))
        mobile_toggle.click()
        drawer.wait_for()
        drawer_titles = drawer.locator(".slide-topic-outline a")
        self.assertEqual(drawer_titles.nth(13).get_attribute("aria-current"), "location")
        drawer_titles.nth(13).focus()
        p.keyboard.press("Escape")
        drawer.wait_for(state="hidden")
        self.assertTrue(mobile_toggle.evaluate("el => el === document.activeElement"))
        mobile_toggle.click()
        drawer_titles.nth(2).click()
        drawer.wait_for(state="hidden")
        self.assertEqual(mobile_toggle.get_attribute("aria-expanded"), "false")
        self.assertTrue(articles.nth(1).locator(".slide-lesson").nth(2).evaluate("el => el === document.activeElement"))
        self.assertEqual(second_nav.get_by_role("combobox").evaluate("el => el.selectedIndex"), 2)
        self.assertTrue(p.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
        mobile_toggle.click()
        drawer.wait_for()
        p.set_viewport_size({"width": 1760, "height": 960})
        drawer.wait_for(state="hidden")
        articles.nth(1).locator(".slide-outline-dock .slide-topic-outline").wait_for()
        self.assertEqual(p.locator(".slide-topic-outline").count(), 2)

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
        card.get_by_text(deck["message"], exact=True).wait_for()
        self.assertEqual(translations, [])
        p.get_by_role("button", name="Show translation").click()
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
