/* Supplementary teaching material. All source and model strings are untrusted. */
'use strict';
window.workbenchSupplements = ({
  el, list, button, badge, field, markdown, inline, readingTable, studyFlow, refs, url, api, state, toast, busy,
  context, currentBundle, chapters, chapterMode, focusKey, allQuestions, practiceLink,
  runCourseAction, refreshCourse, maybeOpenConsent, dateLabel, navigate,
}) => {
  const { ui, t, systemText } = window.workbenchI18n;
  const codeTypes = ['py', 'java', 'scala', 'sql', 'hql', 'c', 'cpp', 'cc', 'h', 'hpp', 'sh', 'bash', 'js', 'ts', 'ipynb'];
  const readable = [...codeTypes, 'ppt', 'pptx', 'pdf', 'docx', 'txt', 'md', 'markdown', 'png', 'jpg', 'jpeg', 'webp',
    'bmp', 'tif', 'tiff', 'mp3', 'm4a', 'wav', 'aac', 'flac', 'ogg', 'mp4', 'webm', 'srt', 'vtt'];
  const accept = readable.map(ext => '.' + ext).join(',');
  const extension = name => String(name).split('.').at(-1).toLowerCase();
  const codeFile = name => codeTypes.includes(extension(name)) && String(name).includes('.');
  // Mirror the local import rules before any bytes are uploaded.
  function fileSkipReason(file) {
    const parts = (file.webkitRelativePath || file.name).split(/[\\/]/);
    const name = parts.at(-1);
    for (const part of parts) {
      if (/^(?:node_modules|venv|env|vendor|site-packages|bower_components)$/i.test(part)) return '依赖目录';
      if (/^(?:__pycache__|build|dist|target|out|bin|obj|coverage|cmakefiles)$|^cmake-build-|\.(?:min\.js|bundle\.js|d\.ts|class|pyc|o|obj)$/i.test(part)) return '编译或构建产物';
      if (/^(?:configs|keys)$|(?:^|[._-])(?:secrets?|credentials?|private[-_]?key|api[-_]?keys?|passwords?|tokens?|env|environment|settings|config(?:uration)?|id_rsa|id_ed25519)(?:[._-]|$)/i.test(part)) return '敏感配置文件';
      if (part.startsWith('.')) return '隐藏目录或文件';
    }
    return name.includes('.') && readable.includes(extension(name)) ? '' : '不支持的文件格式';
  }

  const empty = {};
  const classroom = () => currentBundle()?.classroom || empty;
  const items = () => list(classroom().items).filter(item => item.alignment !== 'unverified');
  const isCode = item => item.kind === 'code';
  const belongs = (item, ids) => list(item.chapter_ids).some(id => ids.includes(id));
  const panelKey = (...values) => JSON.stringify([state.courseId, currentBundle()?.manifest?.id, ...values]);
  const studyText = text => inline(el('span', { 'data-study-text': '' }), text, false);
  const short = item => item.brief || (isCode(item) ? item.topic : item.text);
  const quickMode = () => chapterMode() === 'pass';

  // A package snapshot is replaced atomically. Index its links once for maps and long practice lists.
  const links = new WeakMap();
  function index() {
    const data = classroom();
    if (!links.has(data)) {
      const byId = new Map(), topics = new Map(), chapters = new Map(), question_ids = new Map(), comparison_ids = new Map();
      const add = (map, key, value) => {
        if (!key) return;
        if (!map.has(key)) map.set(key, []);
        map.get(key).push(value);
      };
      for (const item of items()) {
        byId.set(item.id, item);
        add(topics, focusKey(item.topic), item);
        for (const id of list(item.chapter_ids)) add(chapters, id, item);
        for (const id of list(item.question_ids)) add(question_ids, id, item);
        for (const id of list(item.comparison_ids)) add(comparison_ids, id, item);
      }
      links.set(data, { byId, topics, chapters, question_ids, comparison_ids });
    }
    return links.get(data);
  }

  // Keep disclosure state across background updates, but never across a change of course.
  function fold(key, label, className, draw, initial = false) {
    const memory = context().disclosures;
    const open = memory.get(key) ?? initial;
    let drawn = false;
    const detail = el('details', { class: className, open, ontoggle: () => {
      if (!detail.isConnected) return;
      memory.set(key, detail.open);
      if (detail.open) show();
    } }, el('summary', {}, label));
    function show() {
      if (drawn) return;
      drawn = true;
      const contents = draw();
      if (contents) detail.append(contents);
    }
    if (open) show();
    return detail;
  }

  function stats(value) {
    if (!value) return null;
    const fields = [
      ['updated_chapters', ui('更新章节', 'Chapters updated')],
      ['reused_chapters', ui('复用章节', 'Chapters reused')],
      ['reused_items', ui('复用片段', 'Excerpts reused')],
      ['cache_hits', ui('缓存命中', 'Cache hits')],
      ['filtered_count', ui('已过滤', 'Filtered')],
      ['duplicate_count', ui('已合并', 'Merged')],
      ['elapsed_seconds', ui('任务用时（秒）', 'Elapsed (s)')],
      ['input_tokens', ui('输入 Token', 'Input tokens')],
      ['output_tokens', ui('输出 Token', 'Output tokens')],
    ];
    const cells = fields.filter(([key]) => Number.isFinite(value[key])).map(([key, title]) =>
      el('div', {}, el('dt', { text: title }), el('dd', { text: value[key].toLocaleString(window.workbenchI18n.locale) })));
    return cells.length ? el('dl', { class: 'supplement-stats' }, cells) : null;
  }

  function lineLabel(locator) {
    const { cell, line, line_end: end } = locator;
    const range = end > line ? line + '–' + end : line;
    return [cell && ui('单元格 ' + cell, 'Cell ' + cell),
      line && ui('第 ' + range + ' 行', (end > line ? 'Lines ' : 'Line ') + range)].filter(Boolean).join(' · ');
  }

  // Lightweight lexical highlighting. Only text nodes are created. Never interpret a snippet as markup.
  const keywords = /^(?:def|class|return|raise|break|continue|try|finally|except|pass|while|if|else|elif|for|do|in|as|from|import|lambda|yield|or|and|not|null|None|True|False|with|self|void|new|public|private|static|final|int|float|double|long|char|bool|String|package|extends|implements|throws|throw|catch|interface|object|case|switch|function|let|const|var|val|async|await|export|default|then|fi|done|echo|select|where|having|inner|left|right|outer|join|on|group|by|limit|order|desc|asc|create|table|into|insert|partition|values|update|set|when|end|union|all|distinct|is|between|like)$/i;
  function colorize(row, text, language) {
    const sql = /sql|hive|hql/i.test(language);
    const hash = /python|^py$|shell|bash|^sh$/i.test(language);
    const pattern = /"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[\x60](?:\\.|[^\x60\\])*[\x60]|\/\/|--|#|[a-zA-Z_$][\w$]*|\b\d+(?:\.\d+)?\b/g;
    let offset = 0;
    for (const match of text.matchAll(pattern)) {
      const token = match[0];
      const comment = (hash && token === '#') || (sql && token === '--') || (!sql && !hash && token === '//');
      const category = comment ? 'comment' : /^["'\x60]/.test(token) ? 'string'
        : /^\d/.test(token) ? 'number' : keywords.test(token) ? 'keyword' : '';
      if (!category) continue;
      if (offset < match.index) row.append(text.slice(offset, match.index));
      row.append(el('span', { class: 'token-' + category, text: comment ? text.slice(match.index) : token }));
      if (comment) return;
      offset = match.index + token.length;
    }
    if (offset < text.length) row.append(text.slice(offset));
  }

  function codeBlock(source, language, firstLine, highlight, label) {
    const code = el('code');
    const pre = el('pre', { class: 'source-code', tabindex: 0, 'aria-label': label }, code);
    const lines = source.split(/\r\n?|\n/);
    if (lines.at(-1) === '' && lines.length > 1) lines.pop();
    const lineHeight = 25;
    const visible = 160;
    // Very large files are painted in windows to avoid tens of thousands of token nodes.
    let paintedStart = -1;
    let active;
    function draw(start) {
      start = Math.max(0, Math.min(lines.length - visible, start));
      if (start === paintedStart) return;
      paintedStart = start;
      const stop = Math.min(lines.length, start + visible);
      const fragment = document.createDocumentFragment();
      for (let i = start; i < stop; i++) {
        const n = firstLine + i;
        const marked = highlight && n >= highlight.line && n <= (highlight.line_end || highlight.line);
        const row = el('span', { class: 'source-line' + (marked ? ' cited' : '') + (n === active ? ' current' : ''), 'data-line': n });
        colorize(row, lines[i], language);
        if (i < lines.length - 1) row.append('\n');
        fragment.append(row);
      }
      code.replaceChildren(fragment);
      code.style.paddingBlock = start * lineHeight + 'px ' + (lines.length - stop) * lineHeight + 'px';
    }
    function locate(n) {
      if (!Number.isInteger(n) || n < firstLine || n >= firstLine + lines.length) return;
      const index = n - firstLine;
      const top = index * lineHeight;
      if (top < pre.scrollTop || top + lineHeight > pre.scrollTop + pre.clientHeight) {
        pre.scrollTop = Math.max(0, top - 2 * lineHeight);
        draw(index - 40);
      }
    }
    function mark(n) {
      active = n;
      code.querySelector('.current')?.classList.remove('current');
      locate(n);
      code.querySelector('[data-line="' + Number(n) + '"]')?.classList.add('current');
    }
    draw((highlight?.line || firstLine) - firstLine - 40);
    if (lines.length > visible) pre.addEventListener('scroll', () => {
      const index = Math.floor(pre.scrollTop / lineHeight);
      if (index < paintedStart + 20 || index > paintedStart + visible - 40) draw(index - 60);
    }, { passive: true });
    const copy = button(ui('复制代码', 'Copy code'), event => busy(event.currentTarget, async () => {
      await navigator.clipboard.writeText(source);
      toast(ui('已复制代码。', 'Code copied.'));
    }), 'text small');
    const head = el('div', { class: 'source-code-head' }, el('span', { text: label }), copy);
    const block = el('div', { class: 'code-surface', translate: 'no' }, head, pre);
    // A block may initially be in a closed parent disclosure. Re-position once it has a layout.
    if (highlight || lines.length > 1) {
      const observer = new ResizeObserver(() => {
        if (pre.clientHeight) { locate(active || highlight?.line); observer.disconnect(); }
      });
      observer.observe(pre);
    }
    return { block, mark };
  }

  async function loadSource(query) {
    const course = context();
    const cache = course.codeCache ??= new Map();
    if (cache.has(query)) return cache.get(query);
    const response = api(query);
    cache.set(query, response);
    try {
      const data = await response;
      if (data.text.length > 1_000_000) cache.delete(query);
      while (cache.size > 8) cache.delete(cache.keys().next().value);
      return data;
    } catch (error) {
      cache.delete(query);
      throw error;
    }
  }

  function codeCitation(ref, filename, groupKey) {
    const loc = ref.locator || ref;
    const label = [filename, lineLabel(loc)].filter(Boolean).join(' · ');
    const original = ui('查看原始代码', 'Original code');
    return fold(panelKey('code-ref', groupKey, ref.source_id, loc.cell, loc.line, loc.line_end),
      [el('span', { translate: 'no', text: label }), ' · ' + original], 'source-quote code-citation', () => {
        const body = el('div', { class: 'source-code-body' });
        const query = url('/api/code', { source_id: ref.source_id, cell: loc.cell });
        async function load() {
          body.replaceChildren(el('p', { role: 'status', text: ui('正在读取原文…', 'Reading original…') }));
          try {
            const data = await loadSource(query);
            const language = data.language || extension(filename);
            const note = loc.cell && ui('单元格 ' + loc.cell, 'Cell ' + loc.cell);
            const name = [filename, note, language].filter(Boolean).join(' · ');
            body.replaceChildren(codeBlock(data.text, language, 1, loc, name).block);
          } catch (error) {
            body.replaceChildren(el('p', { role: 'alert', text: error.message }), button(t('重试'), load, 'secondary small'));
          }
        }
        load();
        return body;
      });
  }

  function lectureKind(item) {
    return ({
      example: ui('课堂例子', 'Example'), tip: ui('解题方法', 'Technique'),
      pitfall: ui('易错提醒', 'Common mistake'), extension: ui('课堂拓展', 'Further reading'),
      exam_info: ui('考试说明', 'Exam details'), history: ui('往年情况', 'Earlier exams'),
      priority: item.claim_type === 'exam_assured' && item.teacher_explicit ? t('教师明确会考') : ui('复习提示', 'Study tip'),
      exclude: ui('不考范围', 'Outside the exam'), uncertain: ui('待核对', 'To verify'),
    })[item.kind] || ui('知识补充', 'Explanation');
  }

  function relatedQuestions(item) {
    const ids = new Set(list(item.question_ids));
    if (!ids.size) return null;
    const related = allQuestions().filter(question => ids.has(question.id));
    return related.length ? el('div', { class: 'inline-row supplement-practice' }, el('strong', { text: ui('关联练习', 'Related practice') }),
      related.map((question, index) => practiceLink(question, ui('练习 ' + (index + 1), 'Question ' + (index + 1)),
        'text small', item.id))) : null;
  }

  function relatedCode(item, key) {
    if (quickMode()) return null;
    const code = list(item.code_ids).map(id => index().byId.get(id)).filter(row => row && isCode(row) && row !== item);
    if (!code.length) return null;
    const title = isCode(item) ? ui('关联调用', 'Related calls') : ui('关联代码', 'Related code');
    return fold(panelKey('code-links', key, item.id), title + ' · ' + code.length, 'linked-source', () =>
      el('div', {}, code.map(row => el('div', { class: 'linked-code-ref' }, studyText(row.topic),
        codeCitation(row.source_refs[0], row.source_refs[0].filename, panelKey(key, item.id, row.id))))));
  }

  function noteBody(item, key) {
    return el('div', { class: 'classroom-note' },
      el('div', { class: 'inline-row' }, badge(lectureKind(item), item.kind === 'pitfall' ? 'orange' : 'teal'),
        item.topic && inline(el('strong', { 'data-study-text': '' }), item.topic, false)),
      markdown(quickMode() ? short(item) : item.text, { studyVisuals: true }),
      refs(item.source_refs, panelKey(key, item.id)), relatedCode(item, key), relatedQuestions(item));
  }

  // Old PDF imports can have one reviewed explanation per physical line.
  // Collapse only within this panel, after matching the chapter, slide or exercise.
  function distinctNotes(rows) {
    const visible = [], groups = new Map();
    for (const item of rows) {
      if (item.kind !== 'knowledge' || !item.reviewed || item.topic_reviewed || item.user_confirmed ||
          item.teacher_explicit || item.claim_type || !item.text || item.text.length < 16) {
        visible.push(item); continue;
      }
      const key = JSON.stringify([item.text, item.brief, item.pitfall, list(item.chapter_ids)]);
      let note = groups.get(key);
      if (!note) {
        note = { ...item, source_refs: list(item.source_refs).slice() };
        groups.set(key, note); visible.push(note);
        continue;
      }
      // Prefer a specific name to a repetition of the short explanation.
      if ((!note.topic || note.brief?.startsWith(note.topic)) && item.topic && !item.brief?.startsWith(item.topic)) {
        note.topic = item.topic;
      }
      for (const ref of list(item.source_refs)) {
        if (!note.source_refs.some(r => r.source_id === ref.source_id && r.quote === ref.quote &&
            JSON.stringify(r.locator) === JSON.stringify(ref.locator))) note.source_refs.push(ref);
      }
      for (const field of ['question_ids', 'code_ids']) {
        note[field] = [...new Set([...list(note[field]), ...list(item[field])])];
      }
    }
    return visible;
  }

  function notes(rows, key, asCard = false, title = t('课堂补充')) {
    if (!rows.length) return null;
    rows = distinctNotes(rows);
    const count = el('span', { class: 'supplement-count', text: rows.length });
    const label = el(asCard ? 'h2' : 'span', {}, title, count);
    return fold(panelKey('class-notes', key), label, 'classroom-notes' + (asCard ? ' card' : ''), () =>
      el('div', { class: 'supplement-list' }, rows.map(item => noteBody(item, key))));
  }

  // Topic and page ownership come from the package. The reader only chooses
  // where in that approved passage the new paragraph reads most naturally.
  const foldedText = value => String(value || '').replace(/[\s，。！？；、]/gu, '');
  function canFollow(node) {
    const next = node.nextElementSibling;
    if (!next) return true;
    if (/[:：]$/.test(node.textContent.trim()) || /^(PRE|TABLE|OL|UL|MATH)$/.test(next.tagName)) return false;
    // Do not interrupt a derivation, an example, or a reference to the preceding result.
    return !/^(?:这(?:个|一|种|些|里|时|样|说明|意味着|就是|相当于)|该(?:式|结论|结果|定理|例|步骤)|上(?:面|述|式|例)|因此|所以|由此|其中|例如|比如|接着|然后|第[一二三四五六七八九十\d]+步|(?:this|these|therefore|hence|for example|in this case)\b)/i.test(next.textContent.trim());
  }
  function terms(value) {
    const words = new Set();
    for (const word of String(value).toLowerCase().match(/[a-z][a-z0-9_]+|[\u3400-\u9fff]+/g) || []) {
      if (/^[a-z]/.test(word)) words.add(word);
      else for (let i = 1; i < word.length; i++) words.add(word.slice(i - 1, i + 1));
    }
    return words;
  }

  function uniqueRefs(rows) {
    const seen = new Set(), result = [];
    for (const item of rows) {
      // A wrapped PDF passage can start with its middle line in a legacy
      // record. Only combine consecutive lines of that same cited passage.
      const refs = [...list(item.source_refs)];
      if (refs.every(r => r.source_id === refs[0].source_id && r.locator?.page && r.locator?.paragraph)) {
        refs.sort((a, b) => a.locator.page - b.locator.page || a.locator.paragraph - b.locator.paragraph);
      }
      let previous;
      for (const ref of refs) {
        const loc = ref.locator || {};
        const key = JSON.stringify([ref.source_id || ref.filename, loc, ref.quote]);
        if (seen.has(key)) continue;
        seen.add(key);
        if (previous && ref.quote && previous.quote && ref.source_id && ref.source_id === previous.source_id &&
            loc.page && loc.page === previous.locator.page && loc.start == null && previous.locator.start == null &&
            Number.isInteger(loc.paragraph) && loc.paragraph === (previous.locator.paragraph_end || previous.locator.paragraph) + 1) {
          previous.locator.paragraph_end = loc.paragraph;
          previous.quote += '\n' + ref.quote;
        } else {
          previous = { ...ref, locator: { ...loc } };
          result.push(previous);
        }
      }
    }
    return result;
  }

  function integrate(body, rows, key, kind) {
    if (!body) return rows;
    const groups = new Map(), remaining = [];
    for (const item of rows) {
      if (!item.reviewed || !['page', 'chapter'].includes(item.alignment) || !item.text) {
        remaining.push(item); continue;
      }
      const text = quickMode() ? short(item) : item.text;
      const signature = text.trim().replace(/[ \t]+/g, ' ');
      if (!groups.has(signature)) groups.set(signature, []);
      groups.get(signature).push(item);
    }
    if (!groups.size) return remaining;
    const paragraphs = [...body.children].filter(p => p.tagName === 'P' && canFollow(p))
      .map(node => ({ node, words: terms(node.textContent) }));
    let original = foldedText(body.textContent);
    const tails = new Map(), used = [];
    for (const [text, group] of groups) {
      used.push(...group);
      const prose = markdown(text, { studyVisuals: true });
      const signature = foldedText(prose.textContent);
      if (!signature || original.includes(signature)) continue;
      original += '\n' + signature;
      // Keep the structure of tables, code, numbered steps and worked examples intact.
      const query = terms(prose.textContent);
      let anchor, best = 0;
      for (const {node, words} of paragraphs) {
        let overlap = 0;
        for (const word of query) if (words.has(word)) overlap++;
        const score = overlap / Math.sqrt(words.size * query.size || 1);
        if (overlap >= 2 && score > best) { best = score; anchor = node; }
      }
      const end = prose.lastElementChild;
      if (!end) continue;
      for (const node of prose.children) node.classList.add('lesson-integration');
      if (anchor) {
        (tails.get(anchor) || anchor).after(...prose.childNodes);
        tails.set(anchor, end);
      } else body.append(...prose.childNodes);
    }
    // One collapsed provenance control for the whole passage, including lines
    // already woven into the original explanation by the agent.
    const evidence = uniqueRefs(used);
    if (evidence.length) {
      const sources = refs(evidence, panelKey('evidence', key));
      sources.classList.add('lesson-evidence');
      sources.querySelector('summary').textContent = ui('课堂出处', 'Class sources') + ' (' + evidence.length + ')';
      if (kind !== 'question_ids') {
        const related = relatedQuestions({ id: used[0].id, question_ids: used.flatMap(i => list(i.question_ids)) });
        if (related) sources.append(related);
      }
      const code = relatedCode({ id: used[0].id, code_ids: [...new Set(used.flatMap(i => list(i.code_ids)))] }, key);
      if (code) sources.append(code);
      body.append(sources);
    }
    return remaining;
  }

  function decision(item, key, directory) {
    const pending = ui('修改范围', 'Edit scope');
    const drafts = state.candidateDrafts;
    const draftId = panelKey('classroom', item.id);
    const input = el('input', { type: 'text', maxlength: 200, value: drafts.get(draftId) ?? item.topic ?? '',
      oninput: () => drafts.set(draftId, input.value) });
    const edit = el('details', { class: 'supplement-edit', open: drafts.has(draftId) },
      el('summary', { text: pending }), field(ui('按修改后的范围确认', 'Apply your decision to this topic'), input));
    const controls = el('div', { class: 'inline-row supplement-options' });
    const packageId = currentBundle().manifest.id;
    let saving = false;
    function choose(action, label, style = 'secondary small') {
      return button(label, event => runCourseAction(event.currentTarget, async session => {
        if (saving) return;
        const topic = edit.open && action !== 'dismiss' ? input.value.trim() : undefined;
        if (topic === '') { input.focus(); throw new Error(ui('请填写知识点范围。', 'Enter the topic first.')); }
        saving = true;
        controls.setAttribute('aria-busy', 'true');
        try {
          await api('/api/classroom/decision', { course_id: session.id, package_id: packageId,
            candidate_id: item.id, action, topic });
          if (session !== context()) return;
          drafts.delete(draftId);
          toast(ui('已更新课堂信息。', 'Class details updated.'));
          await refreshCourse();
        } finally {
          saving = false;
          controls.removeAttribute('aria-busy');
        }
      }), style);
    }
    controls.append(
      choose('focus', ui('确认为我的重点', 'Mark as my priority')),
      choose('exclude', ui('确认不考', 'Exclude from exam')),
      choose('keep', ui('仍需复习', 'Keep for review')),
      choose('accept', ui('仅作补充', 'Keep as a note')),
      choose('dismiss', ui('忽略', 'Dismiss'), 'text small'));
    const linked = directory.filter(chapter => list(item.chapter_ids).includes(chapter.id));
    return el('article', { class: 'classroom-note', 'data-candidate-id': item.id },
      item.topic && inline(el('strong', { 'data-study-text': '' }), item.topic, false),
      linked.length > 0 && el('div', { class: 'inline-row pending-chapters' },
        el('span', { class: 'small-text muted', text: ui('关联章节', 'Related chapters') }),
        linked.map(chapter => button(studyText(chapter.title), () => {
          context().disclosures.set(key, false);
          navigate('chapters', chapter.id);
        }, 'text small'))),
      item.reason && el('p', { class: 'small-text muted', 'data-study-text': '', text: systemText(item.reason) }),
      item.text && markdown(item.text), refs(item.source_refs, panelKey('confirm', key, item.id)), edit, controls);
  }

  function candidates() {
    const rows = list(classroom().candidates);
    if (!rows.length) return null;
    const key = panelKey('pending');
    const panel = fold(key, el('h2', {}, t('课堂信息待确认'), el('span', { class: 'supplement-count', text: rows.length })),
      'card classroom-notes classroom-pending', () => {
        const directory = chapters();
        return el('div', { class: 'supplement-list' }, rows.map(item => decision(item, key, directory)));
      });
    panel.id = 'classroom-pending';
    return panel;
  }

  function questionForm(item) {
    const id = panelKey('ask-code', item.id);
    const responses = list(state.detail.responses).filter(r => r.code_id === item.id
      && (!r.package_id || r.package_id === currentBundle()?.manifest?.id));
    const pending = list(state.detail.jobs).find(job => job.settings?.code_id === item.id &&
      ['queued', 'running', 'waiting_agent'].includes(job.status));
    const label = ui('追问这段代码', 'Ask about this code');
    const drafts = state.candidateDrafts;
    return fold(id, [label, responses.length ? ' (' + responses.length + ')' : ''], 'code-followup', () => {
      const area = el('textarea', { rows: 3, maxlength: 2000, value: drafts.get(id) || '',
        'aria-label': label, placeholder: ui('换一组输入再推演，或重新解释某一行', 'Try different input or explain a line again'),
        oninput: () => drafts.set(id, area.value) });
      const submit = button(t('提交答疑问题'), event => runCourseAction(event.currentTarget, async session => {
        const draft = area.value;
        if (!draft.trim()) { area.focus(); throw new Error(t('请输入问题。')); }
        const job = await api('/api/jobs', {
          course_id: session.id, kind: 'question', request: draft.trim(),
          source_ids: [...new Set(list(item.source_refs).map(ref => ref.source_id).filter(Boolean))],
          settings: { package_id: item.standalone ? undefined : currentBundle()?.manifest?.id, code_id: item.id, chapter_id: item.chapter_ids?.[0] },
        });
        if (session !== context()) return;
        if (area.value === draft) { drafts.delete(id); area.value = ''; }
        toast(job.authorization_required ? t('问题已保存，等待资料处理授权。') : t('问题已保存，等待 Agent 回答。'));
        await refreshCourse({ quiet: true });
        if (session === context()) maybeOpenConsent(job);
      }), 'secondary small');
      return el('div', { class: 'chapter-responses' }, area, submit,
        pending && el('p', { role: 'status', text: ui('答疑处理中', 'Reply pending') }),
        ...responses.slice().reverse().map(response => el('details', { class: 'section-spacer' },
          el('summary', { text: response.request || t('已完成的答疑') }),
          el('div', { class: 'solution' }, markdown(response.text || response.answer, { studyVisuals: true }),
            el('span', { class: 'subtle', text: dateLabel(response.at) })))));
    });
  }

  function codeBody(item, key, interactive = true) {
    const ref = item.source_refs?.[0] || {};
    const loc = ref.locator || {};
    const label = [ref.filename, lineLabel(loc), item.language].filter(Boolean).join(' · ');
    const sample = typeof item.snippet === 'string' && item.snippet.length &&
      codeBlock(item.snippet, item.language || extension(ref.filename), loc.line || 1, null, label);
    let full, activeLine;
    if (sample && ref.source_id) {
      const originalLabel = loc.cell ? ui('展开整个单元格', 'Expand cell') : ui('展开全文', 'Full file');
      const query = url('/api/code', { source_id: ref.source_id, cell: loc.cell });
      const expand = button(originalLabel, event => busy(event.currentTarget, async () => {
        if (!full) {
          const source = await loadSource(query);
          if (!sample.block.isConnected) return;
          full = codeBlock(source.text, item.language || source.language, 1, loc, label);
          const collapse = button(ui('返回片段', 'Back to snippet'), () => {
            full.block.replaceWith(sample.block);
            if (activeLine) sample.mark(activeLine);
            expand.focus({ preventScroll: true });
          }, 'text small');
          full.block.querySelector('.source-code-head').append(collapse);
        }
        sample.block.replaceWith(full.block);
        if (activeLine) full.mark(activeLine);
        full.block.querySelector('.source-code-head button:last-child').focus({ preventScroll: true });
      }), 'text small');
      sample.block.querySelector('.source-code-head').append(expand);
    }
    function highlight(line) {
      activeLine = line;
      if (sample) sample.mark(line);
      full?.mark(line);
    }
    const display = el('div', { class: 'code-reading' },
      item.brief && item.brief !== item.text && inline(el('p', { class: 'code-purpose', 'data-study-text': '' }), item.brief, false),
      sample && sample.block, markdown(item.text, { studyVisuals: true, lessonTitle: item.topic }));
    const steps = list(item.steps);
    if (item.conditions || steps.length) {
      const controls = el('section', { class: 'code-steps' }, el('h4', { text: ui('静态推演', 'Static walkthrough') }),
        item.conditions && markdown(Array.isArray(item.conditions) ? item.conditions.join('\n\n') : item.conditions));
      const headers = [ui('步骤', 'Step'), ui('代码位置', 'Location'), ui('状态变化', 'State')];
      const rows = steps.map(step => [String(step.label || item.topic),
        step.line ? lineLabel({ line: step.line }) : '—',
        typeof step.state === 'object' ? JSON.stringify(step.state) : String(step.state ?? '')]);
      if (steps.length > 1) {
        controls.append(studyFlow(headers, rows, readingTable(headers, rows, true, null, 2), index => {
          highlight(steps[index].line);
        }, 2));
      } else if (steps.length === 1) {
        controls.append(readingTable(headers, rows, true, null, 2));
        highlight(steps[0].line);
      }
      display.append(controls);
    }
    display.append(el('div', { class: 'code-extras' },
      item.pitfall && el('aside', { class: 'code-pitfall' }, el('strong', { text: ui('易错点', 'Common mistake') }),
        markdown(Array.isArray(item.pitfall) ? item.pitfall.join('\n\n') : item.pitfall)),
      interactive && notes(items().filter(other => !isCode(other) && list(other.code_ids).includes(item.id)),
        panelKey('linked', key, item.id)),
      relatedCode(item, key),
      refs(item.source_refs, panelKey('code', key, item.id), { previewPages: true }),
      relatedQuestions(item), interactive && !window.goodStudentOffline && questionForm(item)));
    return display;
  }

  function codePanel(entries, key, asCard = true) {
    if (!entries.length) return null;
    const label = el(asCard ? 'h2' : 'span', {}, t('代码讲解'), el('span', { class: 'supplement-count', text: entries.length }));
    return fold(panelKey('code-lessons', key), label, 'classroom-notes code-lessons' + (asCard ? ' card' : ''), () => {
      const topics = entries.map((item, index) => {
        const title = item.topic || item.source_refs?.[0]?.filename || item.id;
        return fold(panelKey('code-lesson', key, item.id), [studyText(title), item.language && badge(item.language, 'outlined')],
          'code-topic', () => codeBody(item, key, asCard), index === 0);
      });
      const select = el('select', { onchange: () => {
        const target = topics[Number(select.value)];
        if (!target) return;
        target.open = true;
        target.querySelector('summary').focus({ preventScroll: true });
        requestAnimationFrame(() => target.scrollIntoView({ block: 'start' }));
      } }, entries.map((item, i) => el('option', { value: i, 'data-study-text': '', text: item.topic || item.id })));
      return el('div', {}, entries.length > 1 && field(ui('按主题定位', 'Jump to topic'), select), topics);
    });
  }

  function compact(rows) {
    if (!rows.length) return null;
    rows = distinctNotes(rows);
    return el('section', { class: 'quick-supplement' },
      el('h3', { text: ui('得分提示', 'Study highlights') }),
      ...rows.map(item => el('div', { class: 'quick-entry' },
        el('div', { class: 'inline-row' }, badge(isCode(item) ? ui('代码要点', 'Code') : lectureKind(item), 'teal'),
          item.topic && item.topic !== short(item) && inline(el('strong', { 'data-study-text': '' }), item.topic, false)),
        markdown(short(item)), isCode(item) && item.pitfall && markdown(item.pitfall),
        refs(item.source_refs, panelKey('brief', item.id)), relatedQuestions(item))));
  }
  function quick(ids, body) {
    const rank = item => ({ exclude: 1, priority: 2, exam_info: 3, tip: 4, pitfall: 5, code: 6 }[item.kind] || 7);
    const rows = items().filter(item => belongs(item, ids) && !['example', 'extension', 'history'].includes(item.kind))
      .sort((a, b) => rank(a) - rank(b));
    return compact(integrate(body, rows, ['quick', ids], 'summary'));
  }

  function overview() {
    const data = items();
    const exams = data.filter(item => ['exam_info', 'priority', 'exclude'].includes(item.kind));
    const other = data.filter(item => !exams.includes(item) && !list(item.chapter_ids).length);
    const uncertain = quickMode() ? [] : list(classroom().items).filter(i => i.alignment === 'unverified');
    if (!(exams.length || other.length || uncertain.length)) return null;
    if (quickMode()) {
      const rows = [...exams, ...other.filter(item => !['example', 'extension', 'history'].includes(item.kind))];
      return rows.length ? el('div', { class: 'card overview-supplements' }, compact(rows)) : null;
    }
    return el('div', { class: 'overview-supplements' },
      notes(exams, 'exam-info', true, ui('课堂考试信息', 'Exam details from class')),
      notes(other.filter(item => !isCode(item)), 'unmatched', true),
      uncertain.length > 0 && fold(panelKey('raw-lectures'), ui('暂未对齐的课堂原文', 'Unmatched class excerpts'),
        'classroom-notes card', () => refs(uniqueRefs(uncertain), panelKey('raw-sources'))),
      codePanel(other.filter(isCode), 'unmatched'));
  }

  function chapter(ids, body) {
    const linked = integrate(body, items().filter(item => belongs(item, ids)), ids, 'chapter');
    return {
      notes: notes(linked.filter(item => !isCode(item)), ids, true),
      code: codePanel(linked.filter(isCode), ids),
    };
  }

  function forLink(field, id, body) {
    if (!id) return null;
    const rows = index()[field].get(id) || [];
    const key = panelKey(field, id);
    return attached(integrate(body, rows.filter(i => !quickMode() || !['example', 'extension', 'history'].includes(i.kind)), key, field), key);
  }
  function forSlides(sourceId, start, end, body) {
    const rows = items().filter(item => list(item.page_refs).some(ref =>
      ref.source_id === sourceId && ref.page >= start && ref.page <= end));
    const key = panelKey('slide', sourceId, start, end);
    return attached(integrate(body, rows, key, 'slide'), key);
  }
  function attached(rows, key) {
    if (!rows.length) return null;
    if (quickMode()) return compact(rows.filter(item => !['example', 'extension', 'history'].includes(item.kind)));
    return el('div', { class: 'supplement-linked' }, notes(rows.filter(item => !isCode(item)), key),
      codePanel(rows.filter(isCode), key, false));
  }

  function markNode(node, labels) {
    const match = focusKey(node.label);
    const { chapters, topics } = index();
    const related = [...(chapters.get(node.chapter_id) || []), ...(topics.get(match) || [])];
    if (!related.length) return;
    if (related.some(isCode)) labels.append(badge(ui('代码', 'Code'), 'blue'));
    if (related.some(item => !isCode(item))) labels.append(badge(t('课堂补充'), 'teal'));
  }

  return { accept, codeFile, fileSkipReason, stats, codeCitation, lineLabel, overview, chapter, quick, candidates, forLink, forSlides, markNode,
    codeBlock, codePanel, compact };
};
