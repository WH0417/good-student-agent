/* Code catalogue. File contents are fetched only after an explicit user action. */
window.workbenchCodeLibrary = ({
  el, button, ui, state, api, url, context, refreshCourse, runCourseAction, maybeOpenConsent,
  toast, supplements, currentBundle, chapterMode, markdown, cancelJobButton, updateScopeSummary, handleSkipped,
}) => {
  const library = () => state.detail?.code_library || { mode: 'reference', files: [] };
  const mode = () => context()?.pendingCodeMode || library().mode;
  const isCode = file => supplements.codeFile(file.path);
  const modes = () => [
    ['reference', ui('仅供查阅', 'Browse only'), ui('登记文件位置，点击原文时读取。', 'Index paths and load source when opened.')],
    ['on_demand', ui('按需匹配', 'Match to topics'), ui('先按目录和练习编号关联章节、PPT，再参考文件名。线索不足时在本机提取代码特征，讲解按需生成。', 'Match folders and exercise numbers to chapters and slides, then check filenames. If needed, inspect local code symbols. Explanations are optional.')],
    ['full', ui('完整讲解', 'Full explanations'), ui('本轮勾选的代码会与课件一起整理，耗时和用量随文件增加。', 'Process selected code alongside materials. Larger selections take longer and use more tokens.')],
  ];
  function modePicker(saved) {
    const choices = modes();
    const label = saved ? ui('课程代码偏好', 'Course code preference') : ui('本轮代码处理', 'Code handling');
    const select = el('select', { 'aria-label': label, class: 'code-mode' },
      choices.map(([value, text]) => el('option', { value, text })));
    select.value = saved ? library().mode : mode();
    const hint = el('p', { class: 'small-text muted' });
    const describe = () => { hint.textContent = choices.find(([key]) => key === select.value)[2]; };
    describe();
    select.onchange = () => {
      if (!saved) {
        context().pendingCodeMode = select.value;
        describe();
        updateScopeSummary();
        return;
      }
      runCourseAction(select, async session => {
        const next = select.value;
        try {
          await api('/api/code-library/mode', { course_id: session.id, mode: next });
          if (session !== context()) return;
          delete session.pendingCodeMode;
          await refreshCourse();
        } finally { if (select.isConnected) { select.value = library().mode; describe(); } }
      });
    };
    return el('div', { class: 'code-mode-picker' }, el('label', {}, label, select), hint);
  }
  const selected = () => state.files.filter(f => isCode(f) && state.selectedFiles.has(f.path));
  function updateCount() {
    const status = document.getElementById('pending-code-count');
    if (!status) return;
    const count = selected().length;
    const total = mode() === 'full' ? count : 0;
    status.textContent = ui('选中 ' + count + ' 份代码 · 本次讲解 ' + total + ' 份',
      count + ' code files selected · ' + total + ' to explain');
    const warn = document.getElementById('pending-code-warning');
    warn.hidden = total <= 100;
    document.getElementById('index-code-only').hidden = !count || mode() === 'full';
    const all = document.querySelector('.pending-code-files input[data-all-code]');
    if (all) {
      const totalFiles = state.files.filter(isCode).length;
      all.checked = count === totalFiles;
      all.indeterminate = count > 0 && count < totalFiles;
    }
  }
  function clearSubmitted(paths) {
    const submitted = new Set(paths);
    state.files = state.files.filter(f => !submitted.has(f.path));
    for (const p of submitted) { state.selectedFiles.delete(p); delete state.fileKinds[p]; }
    delete context().pendingCodeMode;
  }
  async function indexOnly(session) {
    if (session.uploading.size) throw new Error(ui('请等文件添加完成。', 'Wait for uploads to finish.'));
    const files = selected().map(f => f.path);
    if (!files.length || mode() === 'full') return;
    const result = await api('/api/jobs', { course_id: session.id, files, source_ids: [],
      kind: 'build', settings: {code_mode: mode()} });
    if (handleSkipped(session, result) || result.kind !== 'code_index') return;
    clearSubmitted(files);
    toast(ui('已登记代码，课程内容保持不变。', 'Code indexed. Course content is unchanged.'));
    await refreshCourse();
  }
  function pending(rows, makeRow) {
    const files = rows.filter(isCode);
    if (!files.length) return null;
    const all = el('input', { type: 'checkbox', 'data-all-code': '', 'aria-label': ui('全选代码', 'Select all code') });
    const body = el('div', { class: 'file-list' });
    const fill = () => { if (!body.childElementCount) body.append(...files.map(makeRow)); };
    if (files.length < 30) fill();
    const group = el('details', { class: 'pending-code-files', ontoggle: e => { if (e.currentTarget.open) fill(); } },
      el('summary', { text: ui('代码文件', 'Code files') + ' (' + files.length + ')' }),
      el('label', { class: 'inline-row' }, all, ui('全选代码', 'Select all code')), body);
    all.onchange = () => {
      for (const f of files) all.checked ? state.selectedFiles.add(f.path) : state.selectedFiles.delete(f.path);
      for (const input of body.querySelectorAll('[data-pending-path]')) input.checked = all.checked;
      updateScopeSummary();
    };
    const index = button(ui('只登记代码', 'Index code only'), e => runCourseAction(e.currentTarget, indexOnly), 'secondary small');
    index.id = 'index-code-only';
    queueMicrotask(() => { if (group.isConnected) updateCount(); });
    return el('div', { class: 'pending-code' }, modePicker(false),
      el('div', { class: 'inline-row space-between' }, el('strong', { id: 'pending-code-count', role: 'status' }), index),
      el('p', { id: 'pending-code-warning', hidden: true, class: 'notice warning',
        text: ui('超过 100 份代码。建议先按需匹配，或缩小本轮选择。', 'Over 100 files. Consider matching to topics or selecting fewer files.') }), group);
  }
  function confirmFull(count) {
    return count <= 100 || window.confirm(ui('即将为 ' + count + ' 份代码生成完整讲解，耗时和 Token 用量可能很高。继续吗？',
      'Generate full explanations for ' + count + ' files? This may take considerable time and tokens.'));
  }
  function preview(data) {
    const holder = el('div', { class: 'library-source', translate: 'no' });
    const body = el('div');
    const draw = page => body.replaceChildren(supplements.codeBlock(page.text, page.language || data.language,
      1, null, data.filename + (page.cell_type ? ' · ' + ui('单元格 ', 'Cell ') + page.number : '')).block);
    if (data.pages.length > 1) {
      const picker = el('select', { 'aria-label': ui('选择单元格', 'Select cell'),
        onchange: () => draw(data.pages[Number(picker.value)]) }, data.pages.map((page, i) =>
        el('option', { value: i, text: ui('单元格 ', 'Cell ') + page.number + ' · ' + page.cell_type })));
      holder.append(picker);
    }
    if (data.pages.length) draw(data.pages[0]);
    holder.append(body);
    return holder;
  }
  function lesson(row) {
    if (!row.lesson) return null;
    const items = row.lesson.items.filter(i => i.kind === 'code').map(i => ({ ...i, standalone: true }));
    return el('div', { class: 'library-lesson' },
      chapterMode() === 'pass' ? supplements.compact(items) : supplements.codePanel(items, row.key),
      row.lesson.questions.map(q => el('details', { class: 'library-question' },
        el('summary', { text: ui('练习 · ', 'Practice · ') + q.question }),
        q.options?.length && Array.isArray(q.options) ? el('ul', {}, q.options.map(v => el('li', { text: v }))) : null,
        markdown(q.answer), markdown(q.explanation))));
  }
  function fileRow(row, slide) {
    const body = el('div', { class: 'library-preview' });
    const related = el('div', { class: 'code-dependencies' });
    const deps = new Set();
    const open = button(ui('查看原文', 'View source'), e => runCourseAction(e.currentTarget, async session => {
      if (body.childElementCount) {
        body.replaceChildren();
        open.textContent = ui('查看原文', 'View source');
        return;
      }
      const result = await api(url('/api/code-library/preview', { key: row.key }));
      if (session !== context() || !body.isConnected) return;
      open.textContent = ui('收起原文', 'Hide source');
      body.replaceChildren(preview(result));
      related.replaceChildren();
      deps.clear();
      if (result.dependencies.length) {
        related.append(el('small', { text: ui('可选的直接依赖，最多 3 份，仅在生成讲解时附带。', 'Optional direct dependencies. Include up to 3 for an explanation.') }));
        for (const key of result.dependencies) {
          const other = library().files.find(f => f.key === key);
          if (!other) continue;
          const input = el('input', { type: 'checkbox', onchange: () => {
            if (input.checked && deps.size >= 3) {
              input.checked = false;
              toast(ui('最多选择 3 个依赖文件。', 'Select up to 3 dependencies.'));
            } else if (input.checked) deps.add(key);
            else deps.delete(key);
          } });
          related.append(el('label', { class: 'inline-row' }, input, el('span', { translate: 'no', text: other.name })));
        }
      }
    }), 'secondary small');
    const job = state.detail.jobs?.find(j => j.id === row.active_job);
    const generate = button(row.lesson ? ui('检查并更新讲解', 'Check for updates') : ui('生成讲解', 'Explain'),
      e => runCourseAction(e.currentTarget, async session => {
        const result = await api('/api/jobs', { course_id: session.id, kind: 'code_lesson',
          settings: {code_key: row.key, dependencies: [...deps]} });
        if (session !== context()) return;
        toast(result.status === 'completed' ? ui('已复用原讲解。', 'Reused saved explanation.') :
          ui('已提交单独的代码讲解任务。', 'Code explanation queued separately.'));
        await refreshCourse();
        if (session === context() && result.status !== 'completed') maybeOpenConsent(result);
      }), 'text small');
    const titles = (currentBundle()?.chapters || []).filter(ch => row.chapter_ids.includes(ch.id)).map(ch => ch.title);
    const links = (row.page_refs || []).filter(ref => !slide || onSlide(ref, slide));
    const reasons = {
      directory: ui('目录', 'Folder'), exercise: ui('练习编号', 'Exercise number'),
      filename: ui('文件名', 'Filename'), symbol: ui('代码特征推测', 'Inferred from code'),
    };
    const label = links.map(ref => ui('第 ' + ref.page + ' 页', 'Page ' + ref.page) + ' · ' + reasons[ref.basis]).join(' / ');
    return el('article', { class: 'library-file', 'data-code-key': row.key },
      el('strong', { text: row.name, translate: 'no' }),
      !slide && titles.length ? el('small', { text: [reasons[row.match_basis], titles.join(' / ')].filter(Boolean).join(' · ') }) : null,
      label && el('small', { class: 'code-page-evidence', text: label }),
      (row.missing || row.stale) && el('small', { class: 'notice warning', text: row.missing
        ? ui('找不到文件或依赖，保留原讲解。', 'File or dependency missing. Saved explanation retained.')
        : ui('文件已变化，当前展示上次讲解。', 'File changed. Showing the last saved explanation.') }),
      el('div', { class: 'inline-row' }, open, job ? [ui('讲解任务中', 'In progress'), cancelJobButton(job)] : generate),
      body, related, lesson(row));
  }
  function onSlide(ref, slide) {
    return ref.source_id === slide.sid && ref.page >= slide.start && ref.page <= slide.end;
  }
  function forSlides(sid, start, end) {
    if (!sid || library().mode !== 'on_demand') return null;
    return panel(null, {sid, start, end});
  }
  function panel(ids, slide = null) {
    const rows = library().files.filter(row => slide
      ? row.page_refs?.some(ref => onSlide(ref, slide))
      : !ids || row.chapter_ids.some(id => ids.includes(id)));
    if (!rows.length) return null;
    const title = (ids || slide ? ui('相关代码', 'Related code') : ui('代码资料', 'Code library')) + ' (' + rows.length + ')';
    if (slide || ids) {
      const collator = new Intl.Collator(undefined, { numeric: true });
      rows.sort((a, b) => collator.compare(a.name, b.name));
    }
    const holder = el('details', { class: slide ? 'code-library slide-code-links' : 'code-library card',
      open: !ids && !slide && rows.length <= 10 },
      el('summary', {}, el(slide ? 'strong' : 'h2', { text: title })));
    const search = el('input', { type: 'search', 'aria-label': ui('搜索代码资料', 'Search code library'),
      placeholder: ui('搜索文件名、目录或关联章节', 'File name, folder or chapter') });
    const list = el('div', { class: 'library-list' });
    const pageSize = 20;
    let matches = [];
    const more = button('', appendPage, 'secondary small library-more');
    const count = el('small', { role: 'status' });
    function appendPage() {
      const start = list.childElementCount;
      list.append(...matches.slice(start, start + pageSize).map(row => fileRow(row, slide)));
      const shown = list.childElementCount;
      count.textContent = shown + ' / ' + matches.length;
      const next = Math.min(pageSize, matches.length - shown);
      if (next <= 0) {
        more.remove();
        return;
      }
      more.textContent = ui(`再看 ${next} 份代码`, `Show ${next} more ${next === 1 ? 'file' : 'files'}`);
      if (!more.parentNode) holder.append(more);
    }
    function draw() {
      const term = search.value.trim().toLowerCase();
      const chapterIds = new Set((currentBundle()?.chapters || []).filter(c => c.title.toLowerCase().includes(term)).map(c => c.id));
      matches = term ? rows.filter(r => r.name.toLowerCase().includes(term) || r.chapter_ids.some(id => chapterIds.has(id))) : rows;
      list.replaceChildren();
      appendPage();
    }
    search.oninput = draw;
    if (!slide || rows.length > 6) holder.append(el('div', { class: 'library-toolbar' }, search, count));
    holder.append(list);
    if (holder.open) draw();
    holder.ontoggle = () => { if (holder.open && !list.childElementCount) draw(); };
    return holder;
  }
  function controls() {
    if (!library().files.length) return null;
    const full = button(ui('整理已登记的全部代码', 'Process all indexed code'), e =>
      runCourseAction(e.currentTarget, async session => {
        const keys = library().files.map(row => row.key);
        if (!confirmFull(keys.length)) return;
        const job = await api('/api/jobs', { course_id: session.id, kind: 'build',
          source_ids: [], settings: { code_mode: 'full', code_keys: keys } });
        if (handleSkipped(session, job)) return;
        await refreshCourse();
        if (session === context()) maybeOpenConsent(job);
      }), 'secondary small');
    return el('section', { class: 'library-settings' }, modePicker(true),
      library().mode === 'full' && full, panel());
  }
  return { mode, isCode, selected, pending, controls, updateCount, clearSubmitted, confirmFull, panel, forSlides };
};
