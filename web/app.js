/* Local-first revision workspace. Course content is always rendered as data. */
(() => {
  'use strict';

  const { t, msg, ui, systemText } = window.workbenchI18n;
  let connectionKey = '正在连接本地服务';
  function setConnection(key) {
    connectionKey = key;
    document.getElementById('connection-state').textContent = t(key);
  }

  const $ = (query, root = document) => root.querySelector(query);
  const list = value => Array.isArray(value) ? value : value && typeof value === 'object'
    ? Object.entries(value).map(([id, item]) => typeof item === 'object' && item !== null ? { id, ...item } : { id, title: String(item) }) : [];
  const plain = value => value == null ? '' : typeof value === 'string' ? value : typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
  const stored = (key, fallback = '') => { try { return localStorage.getItem(`goodstudent_${key}`) || fallback; } catch { return fallback; } };
  const remember = (key, value) => { try { localStorage.setItem(`goodstudent_${key}`, value); } catch { /* private browser */ } };
  const icons = {
    overview: ['M3 3h7v7H3z', 'M14 3h7v7h-7z', 'M3 14h7v7H3z', 'M14 14h7v7h-7z'],
    materials: ['M3 7h7l2 2h9v11H3z', 'M3 7V4h7l2 3'],
    map: ['M12 3v6', 'M5 15v-4h14v4', 'M2 16h6v5H2z', 'M9 3h6v5H9z', 'M16 16h6v5h-6z', 'M12 11v9'],
    focus: ['m12 3 2.8 5.7 6.2.9-4.5 4.4 1 6.2-5.5-2.9-5.5 2.9 1-6.2L3 9.6l6.2-.9z'],
    chapters: ['M3 4h7l2 2 2-2h7v16h-7l-2 2-2-2H3z', 'M12 6v16', 'M6 9h3', 'M15 9h3', 'M6 13h3', 'M15 13h3'],
    practice: ['M8 3h9l4 4v14H3V3h2', 'M15 3v5h6', 'm7 13 2 2 4-5', 'M7 19h10'],
    records: ['M3 11a9 9 0 1 1 2.5 7', 'M3 4v7h7', 'M12 7v5l3 2'],
    search: ['M17 17l4 4', 'M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14'],
    arrow: ['M4 12h16', 'm14 6 6 6-6 6'],
    download: ['M12 3v12', 'm7 10 5 5 5-5', 'M4 17v4h16v-4'],
    check: ['m5 12 4 4L19 6'],
    clock: ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18', 'M12 7v5l3 2'],
    plus: ['M12 5v14', 'M5 12h14'],
    book: ['M3 5c3-1 6-1 9 2 3-3 6-3 9-2v15c-3-1-6-1-9 2-3-3-6-3-9-2z', 'M12 7v15'],
    files: ['M8 3h9l4 4v13H8z', 'M17 3v5h4', 'M4 7H2v15h12'],
  };
  function icon(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true');
    for (const d of icons[name] || icons.book) { const path = document.createElementNS(svg.namespaceURI, 'path'); path.setAttribute('d', d); svg.append(path); }
    return svg;
  }
  function el(tag, props, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props || {})) {
      if (value == null || value === false) continue;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = plain(value);
      else if (key.startsWith('on') && typeof value === 'function') node.addEventListener(key.slice(2), value);
      else if (key === 'value') node.value = value;
      else if (key === 'checked' || key === 'disabled' || key === 'hidden' || key === 'open') node[key] = Boolean(value);
      else node.setAttribute(key, String(value));
    }
    for (const child of children.flat(Infinity)) if (child != null && child !== false) node.append(child instanceof Node ? child : document.createTextNode(plain(child)));
    return node;
  }
  const button = (text, action, style = 'secondary', iconName) => el('button', { type: 'button', class: `button ${style}`, onclick: action }, iconName && icon(iconName), text);
  const badge = (text, color = '') => el('span', { class: `badge ${color}`, text });
  const field = (label, input) => el('label', { class: 'field-label' }, label, input);
  const dateLabel = value => {
    if (!value) return t('尚未记录');
    const date = new Date(value); return Number.isNaN(date.valueOf()) ? plain(value) : date.toLocaleString(window.workbenchI18n.locale, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false });
  };
  function toast(message, error = false) {
    const node = $('#toast'); node.textContent = plain(message); node.className = `toast${error ? ' error' : ''}`; node.hidden = false;
    clearTimeout(toast.timer); toast.timer = setTimeout(() => { node.hidden = true; }, error ? 6500 : 4000);
  }
  function report(error) { toast(error.message || plain(error), true); }
  async function busy(node, action) {
    if (node && node.disabled) return;
    if (node) node.disabled = true;
    try { return await action(); } catch (error) { report(error); } finally { if (node && node.isConnected) node.disabled = false; }
  }

  // A deliberately small Markdown renderer. No source HTML is interpreted.
  function inline(target, text) {
    const source = plain(text); const regex = /(`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|\[[^\]\n]+\]\([^\s)]+\))/g;
    let index = 0; let match;
    while ((match = regex.exec(source))) {
      if (match.index > index) target.append(document.createTextNode(source.slice(index, match.index)));
      const token = match[0];
      if (token.startsWith('`')) target.append(el('code', { text: token.slice(1, -1) }));
      else if (token.startsWith('**') || token.startsWith('__')) target.append(el('strong', { text: token.slice(2, -2) }));
      else {
        const parts = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(token);
        let safe = false; try { const uri = new URL(parts[2], location.origin); safe = /^https?:$/.test(uri.protocol); } catch { /* show the label */ }
        target.append(safe ? el('a', { href: parts[2], target: '_blank', rel: 'noopener noreferrer', text: parts[1] }) : document.createTextNode(parts[1]));
      }
      index = regex.lastIndex;
    }
    if (index < source.length) target.append(document.createTextNode(source.slice(index)));
    return target;
  }
  function markdown(value) {
    const out = el('div', { class: 'markdown' });
    if (!value) return out;
    if (typeof value === 'object') value = value.text || value.content || plain(value);
    const lines = plain(value).replace(/\r\n?/g, '\n').split('\n');
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      if (/^\s*```/.test(line)) {
        const language = line.trim().slice(3).trim().toLowerCase(); const code = []; i++;
        while (i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i++]);
        if (i < lines.length) i++;
        if (language === 'mermaid') out.append(mindmap(code.join('\n')));
        else out.append(el('pre', {}, el('code', { text: code.join('\n') })));
        continue;
      }
      const heading = /^\s{0,3}(#{1,6})\s+(.+)$/.exec(line);
      if (heading) { out.append(inline(el(`h${heading[1].length}`), heading[2])); i++; continue; }
      if (/^\s*(?:---+|___+|\*\*\*+)\s*$/.test(line)) { out.append(el('hr')); i++; continue; }
      if (line.includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*$/.test(lines[i + 1])) {
        const cells = row => row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(x => x.trim());
        const table = el('table'); const head = el('tr'); cells(line).forEach(cell => head.append(inline(el('th'), cell))); table.append(el('thead', {}, head));
        const tbody = el('tbody'); i += 2;
        while (i < lines.length && lines[i].includes('|') && lines[i].trim()) { const tr = el('tr'); cells(lines[i++]).forEach(cell => tr.append(inline(el('td'), cell))); tbody.append(tr); }
        table.append(tbody); out.append(el('div', { class: 'table-scroll' }, table)); continue;
      }
      if (/^\s*>/.test(line)) {
        const quote = []; while (i < lines.length && /^\s*>/.test(lines[i])) quote.push(lines[i++].replace(/^\s*>\s?/, ''));
        out.append(el('blockquote', {}, markdown(quote.join('\n')))); continue;
      }
      if (/^\s*(?:[-*+]\s+|\d+[.)]\s+)/.test(line)) {
        const ordered = /^\s*\d/.test(line); const ul = ordered ? el('ol', { start: Number(line.trim().match(/^\d+/)[0]) }) : el('ul');
        while (i < lines.length && /^\s*(?:[-*+]\s+|\d+[.)]\s+)/.test(lines[i])) ul.append(inline(el('li'), lines[i++].replace(/^\s*(?:[-*+]\s+|\d+[.)]\s+)/, '')));
        out.append(ul); continue;
      }
      const paragraph = [];
      while (i < lines.length && lines[i].trim() && !/^\s*(?:```|#{1,6}\s|>|[-*+]\s|\d+[.)]\s)/.test(lines[i])) { paragraph.push(lines[i++]); if (i < lines.length && lines[i].includes('|') && i + 1 < lines.length && /[-|]{3}/.test(lines[i + 1])) break; }
      if (!paragraph.length) paragraph.push(lines[i++]);
      const p = el('p'); paragraph.forEach((text, n) => { if (n) p.append(el('br')); inline(p, text); }); out.append(p);
    }
    return out;
  }

  const modules = [
    ['materials', '资料与设置'], ['overview', '复习总览'], ['map', '知识脉络导图'], ['focus', '重点清单'],
    ['chapters', '章节讲解'], ['practice', '练习与解析'], ['records', '学习记录与导出'],
  ];
  const practiceTabs = [['provided', '原题'], ['agent', '模拟题库'], ['key', '重点模拟题'], ['paper', '全仿真例题']];
  const newPracticeScopes = () => Object.fromEntries(practiceTabs.map(([key]) => [key, { chapter: 'all', mistakesOnly: false }]));
  const folds = {
    sidebar: stored('sidebar_collapsed') === 'true',
    chapters: stored('chapters_collapsed') === 'true',
    review: stored('review_collapsed') === 'true',
  };
  let reviewGroupNumber = 0;
  function toggleFold(key) {
    folds[key] = !folds[key];
    remember(key + '_collapsed', String(folds[key]));
  }
  function syncSidebar() {
    const control = $('#sidebar-toggle');
    const label = folds.sidebar ? ui('展开功能区', 'Expand navigation') : ui('收起功能区', 'Collapse navigation');
    $('#workbench-sidebar').hidden = folds.sidebar;
    control.setAttribute('aria-expanded', String(!folds.sidebar));
    control.setAttribute('aria-label', label);
    control.title = label;
  }
  const state = {
    token: '', courses: [], defaults: {}, courseId: stored('course'), page: stored('page', 'overview'),
    detail: null, preview: false, chapterId: '', mapChapter: '', focusFilter: 'all',
    practiceOrigin: null, practiceScopes: newPracticeScopes(), paperSourceId: '', openAnswers: new Set(), answerLoads: new Map(), answers: new Map(), answerDrafts: new Map(), revealed: new Map(), challenges: new Map(), challengeReasons: new Map(), answerRevisions: new Map(),
    files: [], selectedFiles: new Set(), sourceSelection: new Set(), knownSourceIds: new Set(), examSources: new Set(), fileKinds: {}, materialPath: '', request: '', customQuestion: '', focusDraft: {},
    search: '', searchResults: null, exportResult: null, consentJob: null, consentQueue: [], revokeCourseId: '', refreshing: false, needsRender: false, poll: null, generation: 0,
    isbnDraft: null, isbnResult: null, candidateDrafts: new Map(),
    goalDraft: null, chapterModeChange: null, chapterInsights: null, chapterInsightsRequest: null,
    slideDetails: new Set(), slidePages: new Map(), chapterReadings: new Map(), openReferenceGroups: new Set(), missingSlidesNotices: new Set(),
  };
  if (!modules.some(x => x[0] === state.page)) state.page = 'overview';
  const launchParams = new URLSearchParams(location.search);
  const hash = new URLSearchParams(location.hash.slice(1));
  try { state.token = hash.get('token') || sessionStorage.getItem('goodstudent_session_token') || ''; if (state.token) sessionStorage.setItem('goodstudent_session_token', state.token); } catch { state.token = hash.get('token') || ''; }
  if (hash.has('token')) history.replaceState(null, '', location.pathname + location.search);
  let shortcutStatus = hash.get('token') ? hash.get('shortcut') : null;
  function showShortcutNotice() {
    const notice = $('#desktop-shortcut-note');
    const name = hash.get('shortcut_name') || '好学生工作台';
    const message = {
      created: ui(`已在桌面创建「${name}」。下次双击这个图标即可打开工作台。`,
        `Your desktop shortcut “${name}” is ready. Double-click it to open the workbench next time.`),
      updated: ui(`桌面快捷方式「${name}」已更新。下次双击这个图标即可打开工作台。`,
        `Your desktop shortcut “${name}” has been updated. Double-click it to open the workbench next time.`),
      failed: ui('这次未能设置桌面快捷方式。下次双击项目中的「启动工作台.cmd」时会重试。',
        'The desktop shortcut could not be set up. Double-click 启动工作台.cmd in the project folder to try again.'),
    };
    notice.hidden = !Object.hasOwn(message, shortcutStatus);
    if (!notice.hidden) {
      $('#desktop-shortcut-message').textContent = message[shortcutStatus];
      notice.classList.toggle('shortcut-warning', shortcutStatus === 'failed');
    }
  }
  $('#desktop-shortcut-dismiss').addEventListener('click', () => {
    shortcutStatus = null;
    showShortcutNotice();
  });
  showShortcutNotice();

  async function api(path, payload, signal) {
    if (payload && ['/api/jobs', '/api/mode', '/api/answer', '/api/challenge', '/api/export'].includes(path)) {
      payload = { ...payload, study_locale: window.workbenchI18n.locale };
    }
    const response = await fetch(path, { method: payload === undefined ? 'GET' : 'POST', credentials: 'same-origin', signal, headers: { 'X-Session-Token': state.token, ...(payload !== undefined ? { 'Content-Type': 'application/json' } : {}) }, ...(payload !== undefined ? { body: JSON.stringify(payload) } : {}) });
    let body; try { body = await response.json(); } catch { throw new Error(msg`本地服务返回异常（${response.status}），请重新打开工作台。`); }
    if (!response.ok || body.ok === false) {
      const error = new Error(t(plain(body.error && typeof body.error === 'object' ? body.error.message || body.error : body.error)) || msg`请求未完成（${response.status}）`);
      error.code = body.code;
      error.data = body.data;
      throw error;
    }
    return Object.hasOwn(body, 'data') ? body.data : body;
  }
  const url = (path, params = {}) => { const query = new URLSearchParams({ course_id: state.courseId, ...Object.fromEntries(Object.entries(params).filter(([, value]) => value != null && value !== '')) }); return `${path}?${query}`; };
  const currentCourse = () => state.detail?.course || state.courses.find(c => c.id === state.courseId) || {};
  const currentBundle = () => state.preview ? state.detail?.preview || state.detail?.package : state.detail?.package || state.detail?.preview;
  const isPreview = () => !!currentBundle() && (state.preview || !state.detail?.package);
  const chapters = () => {
    const bundle = currentBundle(); const completed = list(bundle?.chapters); const plans = list(bundle?.manifest?.chapters);
    return (plans.length ? plans.map(plan => ({ ...plan, ...completed.find(c => c.id === plan.id) })) : completed).map((chapter, n) => ({ ...chapter, id: chapter.id || `chapter_${n + 1}`, title: chapter.title || msg`第 ${n + 1} 章` }));
  };
  const activeChapter = () => chapters().find(c => c.id === state.chapterId) || chapters()[0];
  function chapterReadings(material) {
    if (material?.status !== 'source' || material.explanation || material.content) return [];
    const saved = new Map(list(currentBundle()?.chapters).map(chapter => [chapter.id, chapter]));
    return list(material.related_chapter_ids).map(id => saved.get(id)).filter(chapter => chapter?.explanation || chapter?.content);
  }
  const chapterViewKey = chapter => JSON.stringify([state.courseId, currentBundle()?.manifest?.id, chapter?.id]);
  function readingChapter(material, readings = chapterReadings(material)) {
    if (readings.length < 2) return readings[0] || material;
    const key = chapterViewKey(material);
    const selected = state.chapterReadings.get(key) || stored('chapter_reading_' + key);
    return readings.find(chapter => chapter.id === selected) || readings[0];
  }
  function readingSelector(material, readings, reading) {
    if (!readings.length) return null;
    const label = ui('关联章节讲解', 'Linked chapter notes');
    if (readings.length === 1) return el('p', { class: 'chapter-reading-choice' }, label, ' · ', el('strong', { 'data-study-text': '', text: reading.title }));
    const select = el('select', { 'aria-label': label, onchange: event => {
      const key = chapterViewKey(material);
      state.chapterReadings.set(key, event.target.value);
      remember('chapter_reading_' + key, event.target.value);
      render();
      $('.chapter-reading-choice select')?.focus({ preventScroll: true });
    } }, ...readings.map(chapter => el('option', { value: chapter.id, 'data-study-text': '', text: chapter.title })));
    select.value = reading.id;
    return el('label', { class: 'chapter-reading-choice' }, label, select);
  }
  function sourceStatus(chapter) {
    if (chapter.status !== 'source') return '';
    const bindings = list(chapter.material_bindings);
    return bindings.length && bindings.every(binding => binding.format === 'book')
      ? ui('教材', 'Textbook') : ui('课件', 'Course material');
  }
  const sources = () => list(state.detail?.sources);
  const jobs = () => list(state.detail?.jobs).slice().sort((a, b) => plain(b.updated_at || b.created_at || b.at).localeCompare(plain(a.updated_at || a.created_at || a.at)));
  const jobStatus = job => {
    const status = job.status || job.state || 'waiting_agent';
    return job.authorization_required && !['cancelled', 'completed', 'complete'].includes(status) ? 'awaiting_authorization' : status;
  };
  const runningJob = job => ['running', 'processing'].includes(jobStatus(job));
  const cancellableJob = job => ['awaiting_authorization', 'waiting_agent', 'queued', 'pending', 'running', 'processing'].includes(jobStatus(job));
  const jobKindLabel = job => ({ build: t('章节整理'), media: t('资料识别'), paper: t('独立出卷'), slides: t('课件原页索引'), slide_explain: t('课件主题讲解'), slide_batch: t('安排课件讲解'), question: t('知识答疑'), review: t('作答评阅'), challenge: t('答案重审') }[job.kind] || t('课程任务'));
  const progressFor = id => state.detail?.workbench?.reading?.[id] || state.detail?.progress?.[id] || {};
  const hasRead = id => ['read', 'self_assessed', 'practice_passed', 'explained'].includes(progressFor(id).status);
  function directoryProgress(chapter) {
    const linked = chapterReadings(chapter);
    if (!linked.length || !linked.some(item => progressFor(item.id).status)) {
      return { read: hasRead(chapter.id), label: t(progressLabels[progressFor(chapter.id).status]) };
    }
    if (linked.length === 1) return { read: hasRead(linked[0].id), label: t(progressLabels[progressFor(linked[0].id).status]) };
    const count = linked.filter(item => hasRead(item.id)).length;
    return { read: count === linked.length, label: ui(`关联讲解已读 ${count}/${linked.length}`, `Linked notes read: ${count}/${linked.length}`) };
  }
  const modeText = mode => mode === 'pass' ? t('速通模式') : mode === 'high' ? t('全面模式') : t('尚未选择模式');
  const jobLabels = { awaiting_authorization: '等待授权', waiting_agent: '等待 Agent 处理', queued: '等待处理', pending: '等待处理', running: '正在处理', processing: '正在处理', interrupted: '任务已中断 · 可继续', partial: '已结束 · 部分成果', complete: '已完成', completed: '已完成', not_completed: '未完成', failed: '处理未完成', error: '处理未完成', cancelled: '已取消', skipped: '已跳过' };
  const jobLabel = job => {
    const status = jobStatus(job);
    if (status === 'partial' && job.review_only) return t('已整理 · 资料待核对');
    if (['running', 'processing'].includes(status)) {
      return { paper: t('正在出卷'), media: t('正在识别'), build: t('正在整理'), slides: t('正在分析'), slide_explain: t('正在生成详解') }[job.kind] || t(jobLabels[status]);
    }
    return t(jobLabels[status]) || status;
  };
  const progressLabels = { read: '已读', self_assessed: '自评已理解', explained: '已讲解', needs_review: '待复习', practice_passed: '独立练习通过' };

  function navigate(page, chapterId) {
    searchSequence++;
    window.workbenchDictation?.cancel();
    $('#missing-slides-dialog').close();
    state.page = page; state.searchResults = null; state.search = ''; $('#global-search').value = '';
    if (chapterId) { state.chapterId = chapterId; remember(`chapter_${state.courseId}`, chapterId); }
    remember('page', page); render(); $('#main').focus({ preventScroll: true }); window.scrollTo({ top: 0, behavior: 'instant' });
  }
  async function chooseCourse(id, { launchChapter } = {}) {
    if (!id) return;
    window.workbenchDictation?.cancel();
    $('#missing-slides-dialog').close();
    state.courseId = id; remember('course', id); state.detail = null; state.chapterId = stored(`chapter_${id}`); state.preview = false;
    restoreSourceSelection(id);
    state.practiceOrigin = null; state.practiceScopes = newPracticeScopes(); state.paperSourceId = ''; state.answers.clear(); state.answerDrafts.clear(); state.revealed.clear(); state.challenges.clear(); state.challengeReasons.clear(); state.answerRevisions.clear(); state.exportResult = null; state.files = []; state.selectedFiles.clear(); state.searchResults = null; state.focusDraft = {}; state.request = ''; state.customQuestion = ''; state.isbnDraft = null; state.isbnResult = null; state.candidateDrafts.clear();
    state.openAnswers = new Set(); state.answerLoads = new Map(); state.openReferenceGroups.clear();
    state.goalDraft = null; state.chapterModeChange = null; state.chapterInsights = null; state.chapterInsightsRequest = null; state.slideDetails.clear(); state.slidePages.clear();
    $('#main').replaceChildren(el('div', { class: 'loading-screen' }, el('div', { class: 'spinner' }), el('p', { text: t('正在打开课程…') })));
    clearDetachedPagePreviews();
    await refreshCourse({ launchChapter });
  }
  const editingText = () => ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName) || window.workbenchDictation?.isActive();
  async function refreshCourse({ quiet = false, launchChapter } = {}) {
    if (!state.courseId || quiet && state.refreshing) return;
    state.refreshing = true; const id = state.courseId; const generation = ++state.generation;
    try {
      const detail = await api(url('/api/course'));
      if (id !== state.courseId || generation !== state.generation) return;
      const previousVersions = new Map(allQuestions().map(question => [question.id, question.reference_version]));
      const changed = JSON.stringify(detail) !== JSON.stringify(state.detail);
      state.detail = detail;
      for (const question of allQuestions()) if (previousVersions.get(question.id) && question.reference_version && previousVersions.get(question.id) !== question.reference_version) {
        state.answerRevisions.set(question.id, { previous: previousVersions.get(question.id), current: question.reference_version, at: new Date().toISOString() });
        state.challenges.delete(question.id);
      }
      syncSourceSelection();
      if (changed) state.needsRender = true;
      const directory = chapters();
      const positions = [launchChapter, state.chapterId, detail.workbench?.last_chapter];
      state.chapterId = positions.find(id => id && directory.some(chapter => chapter.id === id)) || directory[0]?.id || '';
      setConnection(state.detail.runner?.available ? '已连接本地服务 · 自动 Agent 已连接' : '已连接本地服务 · 等待当前对话 Agent 接手');
      if (!quiet || state.needsRender && !editingText()) render();
      else if (changed) {
        if (state.page === 'materials') {
          $('#background-jobs')?.replaceWith(backgroundJobsCard());
          const status = $('#runner-status-message');
          if (status) status.textContent = runnerStatusMessage(state.detail.runner);
        } else {
          updateJobBanner($('#main').firstElementChild);
        }
      }
      if (state.page === 'chapters') loadChapterInsights({ fresh: true });
    } catch (error) { if (!quiet) { report(error); render(); } setConnection('本地服务暂时未连接'); }
    finally { if (generation === state.generation) { state.refreshing = false; schedulePoll(); } }
  }
  function schedulePoll() {
    clearTimeout(state.poll);
    if (jobs().some(job => ['waiting_agent', 'queued', 'pending', 'running', 'processing'].includes(jobStatus(job)))) {
      state.poll = setTimeout(() => refreshCourse({ quiet: true }), 3000);
    }
  }
  function heading(title, subtitle, actions = []) {
    return el('div', { class: 'page-heading' }, el('div', {}, el('h1', { text: title }), subtitle && el('p', { text: subtitle })), actions.length > 0 && el('div', { class: 'page-heading-actions' }, ...actions));
  }
  function section(title, subtitle, action) { return el('div', { class: 'section-heading' }, el('div', {}, el('h2', { text: title }), subtitle && el('p', { text: subtitle })), action); }
  function empty(title, subtitle, action, name = 'book') { return el('div', { class: 'empty-state' }, el('div', { class: 'empty-icon' }, icon(name)), el('h3', { text: title }), subtitle && el('p', { text: subtitle }), action); }
  function notice(text, type = '') { return el('div', { class: `notice ${type}`, text }); }
  function refs(value, groupKey) {
    const entries = list(value).filter(Boolean);
    if (!entries.length) return document.createDocumentFragment();
    const chips = entries.map(ref => {
      const source = sources().find(s => s.id === ref.source_id); const locator = ref.locator || {};
      const name = ref.file || ref.filename || ref.source || source?.filename || ref.source_id || '';
      const page = ref.page || ref.page_number || locator.page || locator.slide; const time = ref.timestamp ?? locator.timestamp ?? locator.start;
      const position = [page && (locator.slide ? msg`幻灯片 ${page}` : msg`第 ${page} 页`), locator.paragraph && msg`第 ${locator.paragraph} 段`, locator.text_block && msg`文本块 ${locator.text_block}`, time != null && time !== false && msg`时间 ${plain(time)}`, ref.question_label && msg`题号 ${ref.question_label}`].filter(Boolean);
      const text = [name, ...position, ref.position_pending && !position.length && t('位置待核对')].filter(Boolean).join(' · ') || ref.text || t('课程资料');
      return el('span', { class: 'source-ref', text, title: text });
    });
    const label = ui(`资料引用（${chips.length}）`, `Source references (${chips.length})`);
    return el('details', { class: 'source-ref-group', open: state.openReferenceGroups.has(groupKey),
      ontoggle: event => {
        const group = event.currentTarget;
        if (!group.isConnected) return;
        if (group.open) state.openReferenceGroups.add(groupKey);
        else state.openReferenceGroups.delete(groupKey);
      } }, el('summary', { text: label }), el('div', { class: 'source-refs' }, chips));
  }
  function render() {
    state.needsRender = false;
    syncSidebar();
    const nav = $('#navigation'); nav.replaceChildren(...modules.map(([id, label]) => el('button', { type: 'button', class: `nav-button${state.page === id && state.searchResults === null ? ' active' : ''}`, 'aria-current': state.page === id && state.searchResults === null ? 'page' : null, onclick: () => navigate(id) }, icon(id), t(label))));
    const courseSelect = $('#course-select'); courseSelect.replaceChildren(...(state.courses.length ? state.courses.map(c => el('option', { value: c.id, text: c.name || t('课程记录异常'), disabled: !!c.error })) : [el('option', { value: '', text: t('还没有课程') })])); courseSelect.value = state.courseId;
    $('#breadcrumb-course').textContent = currentCourse().name || t('我的课程'); $('#global-search').disabled = !state.courseId;
    const main = $('#main');
    if (!state.token) { main.replaceChildren(el('div', { class: 'no-auth card' }, empty(t('请从本地启动器打开'), t('会话已失效，请重新打开工作台。'), button(t('重新连接'), () => location.reload(), 'primary')))); return; }
    if (!state.courseId || !state.detail) { main.replaceChildren(welcome()); return; }
    const content = state.searchResults !== null ? searchPage() : ({ materials: materialsPage, overview: overviewPage, map: mapPage, focus: focusPage, chapters: chaptersPage, practice: practicePage, records: recordsPage }[state.page] || overviewPage)();
    main.replaceChildren(content);
    clearDetachedPagePreviews();
    updateJobBanner(content);
    if (state.page === 'chapters' && state.searchResults === null) {
      if (!state.chapterModeChange && state.chapterInsights?.key === chapterInsightsKey()) showMissingSlidesNotice(state.chapterInsights.data?.slides);
      loadChapterInsights();
    }
  }
  function welcome() {
    return el('div', {}, heading(t('复习工作台')), el('div', { class: 'card' }, empty(t('暂无课程'), null, button(t('新建课程'), openCourseDialog, 'primary', 'plus'))));
  }
  function updateJobBanner(content) {
    if (!content || state.searchResults !== null || state.page === 'materials' || (state.page === 'practice' && state.practiceOrigin === 'paper')) return;
    const previous = content.querySelector(':scope > .job-banner');
    const sorted = jobs();
    const active = sorted.find(runningJob) || sorted.find(cancellableJob);
    if (!active) previous?.remove();
    else if (previous) previous.replaceWith(jobBanner(active));
    else content.insertBefore(jobBanner(active), content.children[1] || null);
  }
  function jobBanner(job) {
    const status = jobStatus(job); const authorization = status === 'awaiting_authorization'; const waiting = ['waiting_agent', 'pending', 'queued'].includes(status);
    const message = authorization ? t('允许 Codex 处理本轮资料后开始。') : waiting ? (job.kind === 'media' || state.detail?.runner?.available ? t('等待后台接单。') : t('等待当前对话接手。')) : systemText(job.message || job.progress_message);
    return el('div', { class: 'notice job-banner' }, el('div', { class: 'job-icon' }, runningJob(job) ? el('div', { class: 'spinner' }) : icon('clock')),
      el('div', { class: 'job-banner-body' }, el('strong', { text: jobLabel(job) }), message && el('p', { text: message }), jobProgress(job), jobErrors(job)),
      authorization ? button(t('允许 Codex 处理'), () => openConsentDialog(job), 'primary small') : button(t('查看任务'), () => navigate('materials'), 'secondary small'));
  }
  function jobDuration(seconds, approximate = false) {
    const time = Math.max(0, Math.floor(seconds));
    if (time < 60) return approximate ? t('不到 1 分钟') : msg`${time} 秒`;
    const minutes = approximate ? Math.ceil(time / 60) : Math.floor(time / 60);
    if (minutes < 60) return msg`${minutes} 分钟`;
    const remainder = minutes % 60;
    return msg`${Math.floor(minutes / 60)} 小时${remainder ? msg` ${remainder} 分钟` : ''}`;
  }
  function jobProgress(job) {
    const status = jobStatus(job);
    const waiting = ['awaiting_authorization', 'waiting_agent', 'pending', 'queued'].includes(status);
    const running = runningJob(job);
    const complete = ['complete', 'completed'].includes(status) && !job.error && !job.error_details;
    const progress = job.progress || {};
    const total = Number(progress.total_steps ?? progress.total);
    const done = Number(progress.completed_steps ?? progress.completed);
    const counted = total > 0 && Number.isFinite(done);
    const measured = progress.percent ?? job.percent ?? (counted ? 100 * done / total : null);
    const percent = complete ? 100 : measured == null || !Number.isFinite(Number(measured)) ? null : Math.round(Math.max(0, Math.min(100, Number(measured))) * 10) / 10;
    const count = counted ? `${done}/${total}${progress.unit ? ` ${t(progress.unit)}` : t(' 项')}` : '';
    const label = [count, percent != null && `${percent}%`].filter(Boolean).join(' · ');
    let eta = waiting ? t('等待接单后估算') : '';
    if (running) {
      const seconds = progress.eta_seconds;
      const estimateAt = progress.estimated_completion_at;
      if (estimateAt && Number.isFinite(seconds)) eta = msg`本阶段预计 ${dateLabel(estimateAt)} 完成（${jobDuration(seconds, true)}）`;
      else if (Number.isFinite(seconds)) eta = msg`本阶段预计还需 ${jobDuration(seconds, true)}`;
      else eta = {
        stalled: t('本阶段耗时超过以往，暂无法估算'),
        variable: t('各项用时差异较大，暂无法估算'),
        finalizing: t('正在保存或校验成果'),
      }[progress.eta_status] || t('正在累计用时，暂无法估算');
    }
    const timing = [
      Number.isFinite(job.elapsed_seconds) && msg`已用 ${jobDuration(job.elapsed_seconds)}`,
      running && job.last_progress_at && msg`最近进度 ${dateLabel(job.last_progress_at)}`,
      running && job.heartbeat_at && msg`执行器在线 · ${dateLabel(job.heartbeat_at)}`,
      job.finished_at && !running && !waiting && msg`结束 ${dateLabel(job.finished_at)}`,
    ].filter(Boolean);
    const phase = systemText(job.stage || progress.phase);
    return el('div', { class: 'job-progress' },
      (label || eta) && el('div', { class: 'inline-row space-between' }, label && el('span', { class: 'job-percent', text: label }), eta && el('span', { class: 'job-eta', text: eta })),
      (percent != null || running) && el('div', { class: `job-progress-track${percent == null ? ' indeterminate' : ''}`, role: 'progressbar', 'aria-label': progress.phase ? msg`${systemText(progress.phase)}进度` : t('当前阶段进度'), 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': percent, 'aria-valuetext': label || t('进行中') }, el('span', { style: percent == null ? null : `width:${percent}%` })),
      phase && el('div', { class: 'job-stage', text: phase }),
      timing.length > 0 && el('div', { class: 'job-timing' }, ...timing.map(text => el('span', { text }))));
  }
  function jobSteps(job) {
    const steps = list(job.steps);
    if (!steps.length) return null;
    const completed = steps.filter(step => ['complete', 'completed'].includes(step.status)).length;
    return el('details', { class: 'job-steps', open: cancellableJob(job) },
      el('summary', { text: msg`子任务 ${completed}/${steps.length}` }),
      el('ul', { class: 'job-step-list' }, ...steps.map(step => {
        const status = step.status || 'pending';
        const detail = step.progress && typeof step.progress === 'object' ? step.progress : null;
        const counted = detail?.total > 0 && Number.isFinite(detail.completed);
        const progress = detail ? detail.percent ?? (counted ? 100 * detail.completed / detail.total : null) : step.progress;
        const measured = progress != null && progress !== '' && Number.isFinite(Number(progress));
        const percent = measured ? Math.round(Math.max(0, Math.min(100, Number(progress)))) : null;
        const count = counted ? `${detail.completed}/${detail.total} ${t(detail.unit) || t('项')}` : '';
        return el('li', {}, el('span', { class: 'break-anywhere', text: step.title || step.label || step.id || t('子任务') }),
          badge([t(jobLabels[status]) || status, count || (percent != null && `${percent}%`)].filter(Boolean).join(' · '), ['completed', 'complete'].includes(status) ? 'teal' : ['failed', 'error'].includes(status) ? 'orange' : 'outlined'),
          percent != null && ['running', 'processing'].includes(status) && el('div', { class: 'job-progress-track job-step-track', role: 'progressbar', 'aria-label': msg`${step.title || step.id || t('子任务')}进度`, 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': percent },
            el('span', { style: `width:${percent}%` })),
          step.message && el('p', { text: systemText(step.message) }));
      })));
  }
  function cancelJobButton(job) {
    if (!cancellableJob(job)) return null;
    return button(msg`取消${jobKindLabel(job)}`, event => busy(event.currentTarget, async () => {
      const courseId = state.courseId;
      await api('/api/jobs/cancel', { course_id: courseId, job_id: job.id });
      if (state.courseId !== courseId) return;
      toast(msg`已取消${jobKindLabel(job)}。`);
      await refreshCourse();
    }), 'secondary small');
  }
  async function submitMissingSlideLessons(sourceIds) {
    const courseId = state.courseId;
    const job = await api('/api/jobs', { course_id: courseId, kind: 'slide_batch', source_ids: sourceIds });
    if (state.courseId !== courseId) return;
    await refreshCourse();
    if (state.courseId !== courseId) return;
    toast(job.authorization_required ? t('任务已保存，等待你授权 Codex 处理选中资料。') : t('课件补齐任务已提交。'));
    maybeOpenConsent(job);
  }
  function slideCoverage() {
    const coverage = state.detail?.slide_coverage;
    const decks = list(coverage?.decks);
    if (!coverage?.total || !decks.length) return null;
    const remaining = decks.filter(deck => ['pending', 'partial', 'failed', 'cancelled', 'awaiting_authorization'].includes(deck.status))
      .map(deck => deck.source_id);
    const key = 'slide-coverage:' + state.courseId;
    const heading = el('div', { class: 'inline-row space-between' },
      el('strong', { text: msg`课件讲解已完成 ${coverage.completed}/${coverage.total} 份` }),
      remaining.length > 0 && button(t('补齐课件讲解'), event => busy(event.currentTarget, () => submitMissingSlideLessons(remaining)), 'secondary small'));
    const details = el('details', { class: 'job-steps', open: state.openReferenceGroups.has(key), ontoggle: ({ currentTarget }) => {
      if (!currentTarget.isConnected) return;
      if (currentTarget.open) state.openReferenceGroups.add(key);
      else state.openReferenceGroups.delete(key);
    } }, el('summary', { text: t('查看各份课件的进度') }),
    el('ul', { class: 'job-step-list' }, ...decks.map(deck => {
      const label = { pending: t('待讲解'), blocked: t('资料待处理') }[deck.status] || t(jobLabels[deck.status]) || t('待讲解');
      const count = deck.total_pages > 0 && msg`${deck.completed_pages}/${deck.total_pages} 页`;
      return el('li', {}, el('span', { text: deck.filename, class: 'break-anywhere', translate: 'no' }),
        badge([label, count].filter(Boolean).join(' · '), deck.status === 'completed' ? 'teal' : 'outlined'),
        deck.message && el('p', { text: systemText(deck.message) }));
    })));
    return el('div', { class: 'slide-coverage section-spacer' }, heading, details);
  }
  function backgroundJobsCard() {
    const allJobs = jobs();
    const running = allJobs.filter(runningJob);
    const waiting = allJobs.filter(job => !runningJob(job) && cancellableJob(job));
    const finished = allJobs.filter(job => !cancellableJob(job));
    const sorted = [...running, ...waiting, ...finished.slice(0, 8)];
    const total = [running.length && msg`${running.length} 项运行中`, waiting.length && msg`${waiting.length} 项等待`].filter(Boolean).join(' · ');
    const card = el('section', { id: 'background-jobs', class: 'card background-jobs' }, section(t('后台任务'), total || t('当前没有运行或等待的任务')), slideCoverage());
    if (!allJobs.length) { card.append(el('p', { class: 'small-text muted', text: t('暂无后台任务。') })); return card; }
    card.append(el('div', { class: 'job-list' }, ...sorted.map(job => {
      const status = jobStatus(job);
      const message = job.authorization_required ? t('等待本轮资料处理授权。') : systemText(job.message || job.progress_message) || job.request;
      const color = job.review_only || ['completed', 'complete'].includes(status) ? 'teal' : ['interrupted', 'failed', 'error', 'cancelled'].includes(status) ? 'orange' : 'blue';
      return el('div', { class: 'job-item' }, el('div', { class: 'inline-row' }, el('h4', { text: jobKindLabel(job) }), badge(jobLabel(job), color)),
        message && el('p', { text: message }), jobProgress(job), jobSteps(job), jobErrors(job),
        el('div', { class: 'job-actions inline-row' }, el('span', { class: 'subtle', text: dateLabel(job.updated_at || job.created_at || job.at) }),
          job.authorization_required && button(t('允许 Codex 处理'), () => openConsentDialog(job), 'primary small'), cancelJobButton(job),
          job.kind === 'build' && !job.review_only && ['interrupted', 'partial', 'error', 'failed'].includes(status) && button(t('继续整理'), event => busy(event.currentTarget, () => submitBuild(job)), 'secondary small')));
    })));
    return card;
  }
  function locatorLabel(locator) {
    if (locator == null || locator === '') return '';
    if (typeof locator !== 'object') return plain(locator);
    return [locator.page && msg`第 ${locator.page} 页`, locator.slide && msg`幻灯片 ${locator.slide}`, locator.text_block && msg`文本块 ${locator.text_block}`, locator.paragraph && msg`第 ${locator.paragraph} 段`, (locator.timestamp ?? locator.start ?? locator.time_start) != null ? msg`时间 ${locator.timestamp ?? locator.start ?? locator.time_start}` : '', locator.sheet && msg`工作表 ${locator.sheet}`].filter(Boolean).join(' · ') || plain(locator);
  }
  function jobErrors(job) {
    const raw = job.error_details; const items = Array.isArray(raw) ? raw : raw ? [raw] : job.error ? [job.error] : [];
    if (!items.length) return null;
    return el('details', { class: 'job-errors', open: ['failed', 'error', 'partial', 'interrupted'].includes(jobStatus(job)) }, el('summary', { text: t('查看处理问题与位置') }),
      ...items.map(item => typeof item === 'object' && item !== null ? el('div', { class: 'job-error-item' }, item.stage && el('p', { text: msg`阶段：${systemText(item.stage)}` }), item.filename && el('p', { class: 'break-anywhere', text: msg`文件：${item.filename}` }), item.locator && el('p', { text: msg`位置：${locatorLabel(item.locator)}` }), el('p', { text: systemText(item.message || item.error || item.reason || plain(item)) })) : el('p', { class: 'job-error-item', text: systemText(plain(item)) })));
  }
  function runnerStatusMessage(runner = {}) {
    const active = jobs().find(job => job.id === runner.active_job_id);
    if (runner.message && (runner.status !== 'running' || (active && jobStatus(active) === 'running'))) return systemText(runner.message);
    return runner.available ? t('提交任务后，已授权资料可以自动处理。') : t('自动 Agent 暂未连接，任务将等待当前对话接手。');
  }
  function previewRibbon() {
    if (!isPreview()) return null;
    const manifest = currentBundle()?.manifest;
    const reviewOnly = manifest?.review_only;
    if (reviewOnly && !state.detail.package) return null;
    return el('div', { class: 'preview-ribbon' }, icon(reviewOnly ? 'check' : 'clock'),
      el('span', { text: reviewOnly ? ui('当前复习版本', 'Current study edition') : ui('章节尚未全部整理完成。', 'Some chapters are still incomplete.') }),
      !reviewOnly && button(ui('查看资料与任务', 'View materials and tasks'), () => navigate('materials'), 'secondary small'),
      state.detail.package && button(t('返回已完成版本'), () => { state.preview = false; render(); }, 'secondary small'));
  }
  function reviewPageRanges(detail) {
    const ranges = list(detail.ranges).filter(r => Array.isArray(r) && Number.isSafeInteger(r[0]) &&
      Number.isSafeInteger(r[1]) && r[0] > 0 && r[1] >= r[0]);
    if (ranges.length) return ranges;
    const pages = list(detail.evidence).map(e => e.locator?.slide || e.locator?.page);
    return [...new Set(pages.filter(n => Number.isSafeInteger(n) && n > 0))].map(n => [n, n]);
  }
  function reviewPageLabel(ranges) {
    if (!ranges.length) return '';
    const label = ranges.map(([a, b]) => a === b ? String(a) : `${a}–${b}`).join(ui('、', ', '));
    return ui(`第 ${label} 页`, `${ranges.length === 1 && ranges[0][0] === ranges[0][1] ? 'Page' : 'Pages'} ${label}`);
  }
  function reviewPreview(detail, ranges, crop) {
    const deck = /\.pptx?$/i.test(detail.filename);
    if (!detail.source_id || !ranges.length || !deck && !/\.(pdf|jpe?g|png|bmp|tiff?|webp)$/i.test(detail.filename)) return null;
    const courseId = state.courseId;
    const citedPage = list(detail.evidence).map(e => e.locator?.slide || e.locator?.page)
      .find(page => Number.isSafeInteger(page) && ranges.some(([a,b]) => page >= a && page <= b));
    const firstPage = citedPage || ranges[0][0];
    const label = crop ? ui('查看原图局部', 'Show original detail') : ui('查看整页', 'Show full page');
    function original(page) {
      const location = reviewPageLabel([[page, page]]);
      const caption = `${detail.filename} · ${location}${crop ? ' · ' + locatorLabel({paragraph: crop.paragraph}) : ''}`;
      const path = url(deck ? '/api/slide-image' : '/api/source-page-image',
        { course_id: courseId, source_id: detail.source_id, page, ...(crop ? { paragraph: crop.paragraph } : {}) });
      const image = pageImage(path, caption);
      return { node: el('figure', {}, el('figcaption', { text: caption, translate: 'no' }), image.node), load: image.load };
    }
    const slides = deck || list(currentBundle()?.manifest?.chapters).some(chapter => list(chapter.material_bindings).some(
      binding => binding.source_id === detail.source_id && binding.format === 'pdf'));
    if (!crop && slides) {
      // Review notes may cite the same page for different passages. Keep their disclosures separate.
      const key = JSON.stringify(['review', courseId, detail.source_id, ranges, detail.message, firstPage]);
      const source = sources().find(item => item.id === detail.source_id);
      const pageCount = source?.status === 'complete' ? source.page_count : 0;
      const bounded = pageCount > 0 ? ranges.map(([a, b]) => [a, Math.min(b, pageCount)]).filter(([a, b]) => a <= b) : ranges;
      // Keep the numeric preview usable if an old note cites an implausibly large range.
      const total = bounded.reduce((sum, [a, b]) => sum + b - a + 1, 0);
      if (total > 0 && total <= 5000) {
        const pages = [...new Set(bounded.flatMap(([a, b]) => Array.from({ length: b - a + 1 }, (_, i) => a + i)))]
          .sort((a, b) => a - b);
        return originalPageReader(pages, key, label, original, { firstPage, review: true });
      }
    }
    const body = el('div', { class: 'review-preview-body' });
    function show(page) {
      const preview = original(page);
      body.replaceChildren(preview.node);
      preview.load();
    }
    const details = el('details', { class: 'review-preview', ontoggle: e => {
      if (e.currentTarget.open && !body.childElementCount) show(firstPage);
    } }, el('summary', { text: label }));
    if (ranges.length > 1 || ranges[0][0] !== ranges[0][1]) {
      const input = el('input', { type: 'number', step: 1, min: Math.min(...ranges.map(r => r[0])),
        max: Math.max(...ranges.map(r => r[1])), value: firstPage, required: true,
        'aria-label': ui('核对页码', 'Page to check'), oninput: e => e.target.setCustomValidity('') });
      const form = el('form', { class: 'review-page-picker', onsubmit: e => {
        e.preventDefault();
        const page = input.valueAsNumber;
        if (!ranges.some(([a, b]) => page >= a && page <= b)) {
          input.setCustomValidity(ui('请选择标注范围内的页码', 'Choose a page within the cited range'));
          input.reportValidity(); return;
        }
        show(page);
      } }, input, el('button', { type: 'submit', class: 'button secondary small', text: ui('转到此页', 'Go to page') }));
      details.append(form);
    }
    details.append(body);
    return details;
  }
  function reviewEntry(detail, shownSlide) {
    const ranges = reviewPageRanges(detail);
    const evidence = list(detail.evidence);
    const location = reviewPageLabel(ranges) || (evidence.length ? '' : ui('具体位置待定位', 'Location unconfirmed'));
    const onlyShownPage = ranges.length === 1 && ranges[0][0] === shownSlide && ranges[0][1] === shownSlide;
    const title = el('div', { class: 'review-location' },
      el('strong', { text: detail.filename || ui('来源文件待确认', 'Source file unconfirmed'), translate: 'no' }),
      location && el('span', { text: location }));
    return el('section', { class: 'review-issue' }, title, el('p', { text: systemText(detail.message) }),
      ...evidence.map(item => {
        const loc = item.locator || {};
        const hasPosition = ['slide','page','text_block','paragraph','timestamp','start','time_start','sheet'].some(key => loc[key] != null);
        const line = loc.line ? ui(`第 ${loc.line} 行`, `Line ${loc.line}`) : '';
        const position = [hasPosition ? locatorLabel(loc) : '', line].filter(Boolean).join(' · ');
        const crop = Number.isSafeInteger(loc.paragraph) && loc.paragraph > 0 && Array.isArray(loc.box) && loc.box.length === 4
          && loc.box.every(point => Array.isArray(point) && point.length === 2 && point.every(Number.isFinite))
          && Number.isSafeInteger(loc.page) && loc.page > 0;
        const description = item.kind === 'page_context' ? ui('原页节选（具体语句待定位）', 'Page excerpt (exact passage unconfirmed)')
          : item.kind === 'unavailable' ? ui('未提取到可引用文字', 'No text excerpt available')
          : loc.ocr_confidence != null || crop ? ui('OCR 识别片段', 'OCR transcription') : ui('相关原文', 'Source passage');
        return el('div', { class: 'review-evidence' },
          el('div', { class: 'review-evidence-label', text: [position, description].filter(Boolean).join(' · ') }),
          item.excerpt && el('blockquote', { translate: 'no', text: item.excerpt }),
          crop && reviewPreview(detail, [[loc.page, loc.page]], loc));
      }), !onlyShownPage && reviewPreview(detail, ranges));
  }
  function reviewNotes(items, details, shownSlide) {
    const records = list(details).filter(record => record && typeof record.message === 'string');
    const located = new Set(records.map(record => record.message));
    const fallback = [...new Set(list(items).filter(note => typeof note === 'string' && note.trim())
      .flatMap(note => {
        if (located.has(note.trim())) return [];
        const sentences = note.trim().split(/(?<=[。！？])\s*/u);
        return sentences.some(text => located.has(text)) ? sentences.filter(text => text && !located.has(text)) : [note];
      }))];
    if (!records.length && !fallback.length) return null;
    const bodyId = 'review-notes-' + ++reviewGroupNumber;
    const group = el('aside', { class: 'source-review-notes' },
      el('div', { class: 'review-note-heading' }, el('strong', { text: ui('核对原资料', 'Check the source') }),
        el('button', { type: 'button', class: 'button text small review-note-toggle', 'aria-controls': bodyId, onclick: () => {
          toggleFold('review');
          document.querySelectorAll('.source-review-notes').forEach(syncReviewNotes);
        } })),
      el('div', { class: 'review-note-body', id: bodyId }, ...records.map(record => reviewEntry(record, shownSlide)),
        ...fallback.map(note => el('p', { text: systemText(note) }))));
    syncReviewNotes(group);
    return group;
  }
  function syncReviewNotes(group) {
    const control = group.querySelector('.review-note-toggle');
    group.querySelector('.review-note-body').hidden = folds.review;
    control.setAttribute('aria-expanded', String(!folds.review));
    control.textContent = folds.review ? ui('显示全部待核对内容', 'Show all review notes') : ui('隐藏全部待核对内容', 'Hide all review notes');
  }
  function overviewPage() {
    const course = currentCourse(); const items = chapters().filter(chapter => chapter.chapter_kind !== 'topic');
    const readCount = items.filter(c => directoryProgress(c).read).length; const percent = items.length ? Math.round(readCount / items.length * 100) : 0;
    const active = activeChapter(); const focus = allFocus(); const attempts = list(state.detail.attempts); const hasSources = sources().length > 0;
    const hero = el('div', { class: 'hero' }, el('div', { class: 'hero-copy' }, el('h2', { text: active ? active.title : hasSources ? t('待整理') : t('暂无资料') }), active?.summary && el('p', { text: active.summary }), button(active?.chapter_kind === 'topic' ? ui('继续旧专题', 'Continue earlier topic') : active ? t('继续学习') : hasSources ? t('整理资料') : t('导入资料'), () => navigate(active ? 'chapters' : 'materials'), 'primary', 'arrow')),
      el('div', { class: 'progress-ring', style: `--progress:${percent}%` }, el('div', {}, el('strong', { text: `${percent}%` }), el('small', { text: t('章节阅读进度') }))));
    const stats = el('div', { class: 'stat-grid' }, ...[[sources().length, t('课程资料'), ui('份', sources().length === 1 ? 'file' : 'files'), 'files', ''], [items.length, t('复习章节'), ui('章', items.length === 1 ? 'chapter' : 'chapters'), 'chapters', 'blue'], [focus.length, t('重点知识'), ui('项', focus.length === 1 ? 'item' : 'items'), 'focus', 'orange'], [attempts.length, t('累计练习'), ui('次', attempts.length === 1 ? 'attempt' : 'attempts'), 'practice', 'purple']].map(([value, label, unit, ico, color]) => el('div', { class: 'stat-card' }, el('div', {}, el('div', { class: 'stat-label', text: label }), el('div', { class: 'stat-value' }, value, ui('', ' '), el('small', { text: unit }))), el('div', { class: `stat-icon ${color}` }, icon(ico)))));
    const chapterList = el('section', { class: 'card' }, section(t('章节'), msg`${readCount} / ${items.length} 章已读或自评理解`, button(t('全部章节 →'), () => navigate('chapters'), 'text')),
      items.length ? el('div', {}, ...items.slice(0, 6).map(chapterRow)) : el('p', { class: 'small-text muted', text: t('暂无章节') }));
    const priorities = el('section', { class: 'card' }, section(t('重点'), null, button(t('重点清单 →'), () => navigate('focus'), 'text')),
      focus.length ? el('div', {}, ...focus.slice(0, 4).map(item => el('div', { class: 'chapter-row' }, el('div', { class: 'chapter-row-body' }, el('div', { class: 'chapter-row-title', text: focusTitle(item) }), focusNote(item) && el('div', { class: 'chapter-meta', text: focusNote(item) })), badge(t(focusTypes[focusType(item)].short), focusType(item))))) : el('p', { class: 'small-text muted', text: t('暂无重点') }));
    const body = el('div', {}, heading(t('复习总览'), null, [badge(modeText(course.mode), course.mode || 'teal')]), previewRibbon(), hero, stats,
      el('div', { class: 'grid-two' }, chapterList, el('div', { class: 'stack' }, priorities)));
    if (currentBundle()?.overview) body.append(el('section', { class: 'card section-spacer' }, section(t('课程知识概览')), markdown(currentBundle().overview)));
    return body;
  }
  function chapterRow(chapter, index) {
    const progress = directoryProgress(chapter); const pending = ['pending', 'waiting', 'not_started'].includes(chapter.status);
    return el('div', { class: 'chapter-row' }, el('div', { class: 'chapter-number', text: String(index + 1).padStart(2, '0') }), el('div', { class: 'chapter-row-body' }, el('div', { class: 'chapter-row-title', text: chapter.title }), el('div', { class: 'chapter-meta', text: progress.label || (pending ? t('整理中') : sourceStatus(chapter) || t('未读')) })), button(t('查看'), () => navigate('chapters', chapter.id), 'secondary small'));
  }

  function humanSize(bytes) { if (!Number.isFinite(Number(bytes))) return ''; const n = Number(bytes); return n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : n > 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`; }
  function restoreSourceSelection(courseId) {
    let saved; try { saved = JSON.parse(stored(`source_scope_${courseId}`, 'null')); } catch { saved = null; }
    state.sourceSelection = new Set(Array.isArray(saved?.selected) ? saved.selected.filter(x => typeof x === 'string') : []);
    state.knownSourceIds = new Set(Array.isArray(saved?.known) ? saved.known.filter(x => typeof x === 'string') : []);
    state.examSources = new Set(Array.isArray(saved?.exam) ? saved.exam.filter(x => typeof x === 'string') : []);
  }
  function saveSourceSelection() {
    if (!state.courseId) return;
    remember(`source_scope_${state.courseId}`, JSON.stringify({ selected: [...state.sourceSelection], known: [...state.knownSourceIds], exam: [...state.examSources] }));
  }
  function syncSourceSelection() {
    // Newly discovered sources start selected. An existing deselection survives
    // polling, page reloads and switching back from another course.
    for (const source of sources()) if (source.id && !state.knownSourceIds.has(source.id)) {
      state.knownSourceIds.add(source.id); state.sourceSelection.add(source.id);
    }
    saveSourceSelection();
  }
  function selectedSourceIds() { return sources().filter(source => source.id && state.sourceSelection.has(source.id)).map(source => source.id); }
  function updateScopeSummary() {
    const node = $('#build-scope-summary');
    if (node) node.textContent = msg`本轮范围：已归档资料 ${selectedSourceIds().length} 份 + 待导入文件 ${state.selectedFiles.size} 份`;
    const count = $('#archive-selection-count');
    if (count) count.textContent = msg`本轮已选 ${selectedSourceIds().length} / ${sources().length} 份`;
    const all = $('#archive-select-all');
    if (all) { all.checked = sources().length > 0 && selectedSourceIds().length === sources().length; all.indeterminate = selectedSourceIds().length > 0 && selectedSourceIds().length < sources().length; }
  }
  const kindNames = { auto: '自动识别', material: '课件 / 教材', course_focus: '课程重点', exam: '往年试卷', exercise: '练习 / 自测题', audio: '课堂录音', solution: '参考答案', transcript: '课堂逐字记录', summary: '课堂纪要' };
  const selectableKindNames = Object.fromEntries(Object.entries(kindNames).filter(([kind]) => !['solution', 'transcript', 'summary'].includes(kind)));
  function kindFor(file) {
    if (state.fileKinds[file.path]) return state.fileKinds[file.path];
    if (file.kind && selectableKindNames[file.kind]) return file.kind;
    if (/\.(m4a|mp3|wav|ogg|flac|aac|wma|mp4|webm)$/i.test(file.path || file.name)) return 'audio';
    return 'auto';
  }
  function archivedKind(source) {
    const kind = t(kindNames[source.kind]) || source.kind || t('课程资料');
    if (['exam', 'audio'].includes(source.kind)) return kind;
    const marked = state.examSources.has(source.id);
    return el('div', { class: 'archive-kind' }, el('span', { text: marked ? t('往年试卷（本轮）') : kind }), el('button', {
      type: 'button', class: 'button text small', text: marked ? t('取消标记') : t('设为往年卷'),
      'aria-label': `${marked ? t('取消往年卷标记') : t('设为往年卷')} ${source.filename || source.name || ''}`,
      'aria-pressed': String(marked), onclick: () => {
        if (marked) state.examSources.delete(source.id);
        else { state.examSources.add(source.id); state.sourceSelection.add(source.id); }
        saveSourceSelection(); render();
      },
    }));
  }
  function isbnCard() {
    const lookup = state.isbnResult || state.detail?.workbench?.book_lookup;
    const form = el('form', { class: 'isbn-form' });
    const isbn = el('input', { type: 'text', maxlength: 28, autocomplete: 'off', required: true, value: state.isbnDraft ?? currentCourse().isbn ?? lookup?.isbn ?? '',
      placeholder: t('ISBN-10 或 ISBN-13'), 'aria-label': t('ISBN 书号'), oninput: event => { state.isbnDraft = event.target.value; } });
    const submit = el('button', { type: 'submit', class: 'button primary small', text: t('查找电子书') });
    form.append(field(t('ISBN 书号'), isbn), submit);
    form.addEventListener('submit', event => { event.preventDefault(); busy(submit, async () => {
      const courseId = state.courseId;
      const result = await api('/api/isbn', { isbn: isbn.value.trim(), course_id: courseId });
      if (state.courseId !== courseId) return;
      state.isbnResult = result;
      if (state.page === 'materials') render();
    }); });
    const card = el('section', { class: 'card' }, section(t('按 ISBN 查找电子书'), t('搜索时仅向书目服务发送 ISBN。')), form);
    if (lookup) {
      const results = list(lookup.results);
      card.append(el('p', { class: 'small-text muted section-spacer', text: msg`${lookup.isbn || currentCourse().isbn || isbn.value} · ${results.length} 条结果` }));
      if (!results.length) card.append(el('p', { class: 'small-text muted', text: t('未查到可用电子书或书目入口。') }));
      else card.append(el('ul', { class: 'isbn-results' }, ...results.map(result => {
        let link;
        try { const parsed = new URL(result.url); if (/^https?:$/.test(parsed.protocol) && !parsed.username && !parsed.password) link = parsed.href; } catch { /* A missing link still leaves a useful title. */ }
        const authors = Array.isArray(result.authors) ? result.authors.join(ui('、', ', ')) : result.authors;
        return el('li', {}, link ? el('a', { href: link, text: result.title || t('查看书目'), target: '_blank', rel: 'noopener noreferrer' }) : el('strong', { text: result.title || t('书目') }),
          authors && el('p', { class: 'small-text muted', text: authors }),
          el('div', { class: 'inline-row' }, result.access && badge(t(result.access), 'outlined'), result.source && el('span', { class: 'subtle', text: result.source })));
      })));
    }
    return card;
  }
  const focusCandidates = () => list(state.detail?.focus_candidates).filter(item => item.id && !item.confirmed && !['confirmed', 'accepted', 'dismissed'].includes(item.status));
  function focusCandidatesCard() {
    const items = focusCandidates();
    if (!items.length) return null;
    return el('section', { class: 'card' }, section(t('待确认手写重点'), msg`${items.length} 项 · 核对识别内容后加入重点清单`),
      el('div', { class: 'focus-candidate-list' }, ...items.map(item => {
        const recognized = item.text || item.quote || item.title || item.topic_title;
        const editor = el('input', { type: 'text', maxlength: 200, 'aria-label': t('校对重点标题'), value: state.candidateDrafts.get(item.id) ?? item.title ?? item.topic_title ?? plain(recognized),
          oninput: event => state.candidateDrafts.set(item.id, event.target.value) });
        return el('article', {}, el('p', { class: 'small-text focus-candidate-text', text: recognized }), refs([{ ...item, position_pending: true }], `candidate:${item.id}`),
          el('div', { class: 'focus-candidate-actions' }, field(t('重点标题'), editor), button(t('确认重点'), event => busy(event.currentTarget, async () => {
            const courseId = state.courseId; const title = editor.value.trim();
            if (!title) throw new Error(t('请输入核对后的重点标题。'));
            await api('/api/focus-confirm', { course_id: courseId, candidate_id: item.id, title });
            if (state.courseId !== courseId) return;
            state.candidateDrafts.delete(item.id); toast(t('重点已保存。')); await refreshCourse();
          }), 'secondary small')));
      })));
  }
  function materialStatus(source) {
    if (source.status === 'partial' && source.page_count && Number.isInteger(source.readable_page_count)) {
      const pages = `${source.readable_page_count} / ${source.page_count}`;
      return ui(`已提取文字 ${pages} 页，待核对`, `Text on ${pages} pages · check source`);
    }
    return { complete: t('已导入'), partial: t('部分已导入'), pending: t('待处理'), failed: t('未完成'),
      error: t('需要检查') }[source.status] || source.status || t('已留存');
  }
  function materialsPage() {
    const course = currentCourse(); const path = el('input', { value: state.materialPath, placeholder: t('选择课程资料所在的文件夹'), 'aria-label': t('资料文件夹路径'), oninput: e => { state.materialPath = e.target.value; } });
    const fileContainer = el('div', { class: 'card' }, section(t('添加课程资料'), t('支持课件、文档、试题、课堂文字记录和录音文件')),
      el('div', { class: 'path-row' }, path, button(t('选择文件夹'), e => busy(e.currentTarget, () => pickFiles('directory')), 'secondary'), button(t('扫描文件'), e => busy(e.currentTarget, () => scanDirectory(path.value)), 'primary')),
      el('div', { class: 'inline-row' }, button(t('选择文件'), e => busy(e.currentTarget, () => pickFiles('files')), 'secondary small', 'files'), button(t('添加课堂录音'), e => busy(e.currentTarget, () => pickFiles('audio')), 'secondary small', 'plus')));
    if (state.files.length) {
      const allCheck = el('input', { type: 'checkbox', checked: state.selectedFiles.size === state.files.length, 'aria-label': t('全选资料'), onchange: e => { state.files.forEach(f => e.target.checked ? state.selectedFiles.add(f.path) : state.selectedFiles.delete(f.path)); render(); } });
      fileContainer.append(el('div', { class: 'file-toolbar' }, el('label', { class: 'inline-row' }, allCheck, msg`已选择 ${state.selectedFiles.size} / ${state.files.length} 份`), button(t('清空选择列表'), () => { state.files = []; state.selectedFiles.clear(); render(); }, 'text')),
        el('div', { class: 'file-list' }, ...state.files.map(file => {
          const select = el('select', { 'aria-label': msg`${file.name} 的资料类型`, onchange: e => { state.fileKinds[file.path] = e.target.value; } }, ...Object.entries(selectableKindNames).map(([value, title]) => el('option', { value, text: t(title) }))); select.value = kindFor(file);
          return el('div', { class: 'file-item' }, el('label', {}, el('input', { type: 'checkbox', checked: state.selectedFiles.has(file.path), onchange: e => { e.target.checked ? state.selectedFiles.add(file.path) : state.selectedFiles.delete(file.path); const line = fileContainer.querySelector('.file-toolbar label'); if (line) line.lastChild.textContent = msg`已选择 ${state.selectedFiles.size} / ${state.files.length} 份`; updateScopeSummary(); } }), el('span', { class: 'type-icon', text: (file.name || file.path).split('.').pop().slice(0, 4).toUpperCase() }), el('span', {}, el('span', { class: 'file-name', text: file.name || file.path.split(/[\\/]/).pop(), title: file.path }), el('span', { class: 'file-size', text: humanSize(file.size) }))), select);
        })));
    } else fileContainer.append(empty(t('未选择文件'), '', null, 'materials'));
    const request = el('textarea', { placeholder: t('可选，例：优先整理期末考试范围'), value: state.request, oninput: e => { state.request = e.target.value; }, 'aria-label': t('补充整理要求') });
    fileContainer.append(field(t('整理要求'), request), el('p', { id: 'build-scope-summary', class: 'build-scope-summary', text: msg`本轮范围：已归档资料 ${selectedSourceIds().length} 份 + 待导入文件 ${state.selectedFiles.size} 份` }), el('div', { class: 'inline-row section-spacer' }, button(t('提交整理任务'), e => busy(e.currentTarget, () => submitBuild()), 'primary', 'arrow'), badge(state.detail?.runner?.available ? t('自动 Agent 已连接') : t('等待当前对话 Agent 接手'), state.detail?.runner?.available ? 'teal' : 'outlined')), el('p', { class: 'action-note', text: t('勾选资料并提交，工作台会一起处理课件、扫描页、手写重点和试题。') }),
      focusCandidates().length > 0 && button(msg`校对手写重点（${focusCandidates().length}）`, () => navigate('focus'), 'text small'));
    const settings = settingsCard(course);
    const runner = state.detail?.runner || {}; const runnerCard = el('section', { class: 'card' }, section(t('Agent 状态')), el('div', { class: 'inline-row' }, badge(runner.available ? t('已连接自动 Agent') : t('等待当前对话接手'), runner.available ? 'teal' : 'orange')), el('p', { id: 'runner-status-message', class: 'small-text muted section-spacer', text: runnerStatusMessage(runner) }), el('p', { class: 'settings-description', text: t('新增资料或更换课程时需要授权。') }), el('div', { class: 'section-spacer' }, button(t('撤销本课程授权'), () => openRevokeConsentDialog(), 'text')));
    const sourceCard = el('section', { class: 'card' }, section(t('已归档资料'), msg`${sources().length} 份`));
    if (sources().length) {
      const all = el('input', { id: 'archive-select-all', type: 'checkbox', checked: selectedSourceIds().length === sources().length, 'aria-label': t('本轮全选已归档资料'), onchange: e => {
        sources().forEach(source => e.target.checked ? state.sourceSelection.add(source.id) : state.sourceSelection.delete(source.id));
        saveSourceSelection(); sourceCard.querySelectorAll('input[data-source-id]').forEach(input => { input.checked = state.sourceSelection.has(input.dataset.sourceId); }); updateScopeSummary();
      } }); all.indeterminate = selectedSourceIds().length > 0 && selectedSourceIds().length < sources().length;
      sourceCard.append(el('div', { class: 'file-toolbar' }, el('label', { class: 'inline-row' }, all, t('本轮全选')), el('span', { id: 'archive-selection-count', text: msg`本轮已选 ${selectedSourceIds().length} / ${sources().length} 份` })),
        el('div', { class: 'table-scroll' }, el('table', { class: 'source-table' }, el('thead', {}, el('tr', {}, el('th', { text: t('本轮') }), el('th', { text: t('资料名称') }), el('th', { text: t('类型') }), el('th', { text: t('状态') }))), el('tbody', {}, ...sources().map(source => el('tr', {}, el('td', {}, el('input', { type: 'checkbox', 'data-source-id': source.id, 'aria-label': msg`本轮整理 ${source.filename || source.name || source.id}`, checked: state.sourceSelection.has(source.id), onchange: e => {
          e.target.checked ? state.sourceSelection.add(source.id) : state.sourceSelection.delete(source.id); saveSourceSelection(); updateScopeSummary();
        } })), el('td', { text: source.filename || source.name || source.id }), el('td', {}, archivedKind(source)), el('td', { class: `source-status-${source.status}`, text: materialStatus(source) })))))));
    }
    else sourceCard.append(el('p', { class: 'small-text muted', text: t('暂无已归档资料。') }));
    const concerns = sources().filter(source => list(source.warnings).length || list(source.review_details).length);
    if (concerns.length) sourceCard.append(el('details', { class: 'section-spacer' },
      el('summary', { text: ui('查看各文件的读取情况', 'View file reading notes') }),
      ...concerns.map(source => el('section', { class: 'file-reading-note' }, el('strong', { text: source.filename, translate: 'no' }),
        reviewNotes(list(source.warnings).map(plain), source.review_details)))));
    const pending = currentBundle()?.manifest;
    if (pending?.status === 'partial' && !pending.review_only && list(pending.warnings).length)
      sourceCard.append(el('details', { class: 'section-spacer' }, el('summary', { text: ui('未完成的整理事项', 'Unfinished processing items') }),
        ...list(pending.warnings).map(note => el('p', { text: systemText(plain(note)) }))));
    return el('div', {}, heading(t('资料与设置'), '', [badge(modeText(course.mode), course.mode)]),
      el('div', { class: 'grid-two' }, el('div', { class: 'stack' }, fileContainer, sourceCard, isbnCard(), focusCandidatesCard()),
        el('div', { class: 'stack' }, backgroundJobsCard(), settings, runnerCard)));
  }
  function settingsCard(course) {
    const goal = state.goalDraft?.courseId === course.id ? state.goalDraft : course;
    const form = el('form'); let mode = goal.mode || 'high';
    const radioOptions = el('div', { class: 'mode-grid' });
    for (const [value, title, subtitle] of [['high', t('全面模式'), t('完整复习')], ['pass', t('速通模式'), t('优先重点')]]) {
      const label = el('label', { class: `mode-option${mode === value ? ' selected' : ''}` });
      label.append(el('input', { type: 'radio', name: 'mode', value, checked: mode === value, onchange: () => { mode = value; radioOptions.querySelectorAll('.mode-option').forEach(x => x.classList.remove('selected')); label.classList.add('selected'); } }), el('span', {}, el('strong', { text: title }), el('small', { text: subtitle }))); radioOptions.append(label);
    }
    const max = el('input', { type: 'number', min: 1, step: 'any', value: goal.score_max ?? 100, required: true }); const pass = el('input', { type: 'number', min: 1, step: 'any', value: goal.passing_score ?? 60, required: true });
    form.addEventListener('input', () => {
      state.goalDraft = { courseId: course.id, mode: form.querySelector('[name=mode]:checked')?.value, score_max: max.value, passing_score: pass.value };
    });
    const save = el('button', { type: 'submit', class: 'button secondary small', text: t('保存复习目标') });
    form.append(radioOptions, el('div', { class: 'form-grid' }, el('label', {}, t('卷面满分'), max), el('label', {}, t('卷面及格线'), pass)), save, el('p', { class: 'settings-description', text: t('速通模式优先整理教师重点和基础知识。') }));
    form.addEventListener('submit', e => { e.preventDefault(); busy(save, async () => {
      if (!(+pass.value > 0 && +max.value >= +pass.value)) throw new Error(t('及格线应大于零且不超过卷面满分。'));
      await api('/api/mode', { course_id: state.courseId, mode, score_max: +max.value, passing_score: +pass.value }); state.goalDraft = null; toast(t('复习目标已保存，后续整理将使用新目标。')); await refreshCourse();
    }); });
    return el('section', { class: 'card' }, section(t('复习目标'), ''), form);
  }
  function mergeFiles(files) {
    for (const value of list(files)) { const file = typeof value === 'string' ? { path: value, name: value.split(/[\\/]/).pop() } : value; if (!file.path) continue; if (!state.files.some(f => f.path === file.path)) state.files.push(file); state.selectedFiles.add(file.path); }
  }
  async function pickFiles(kind) {
    const input = el('input', { type: 'file', multiple: true, hidden: true });
    if (kind === 'directory') { input.setAttribute('webkitdirectory', ''); input.setAttribute('directory', ''); }
    else input.accept = kind === 'audio' ? '.mp3,.m4a,.wav,.aac,.flac,.ogg,.mp4' : '.ppt,.pptx,.pdf,.docx,.txt,.md,.markdown,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff';
    const selected = await new Promise(resolve => {
      input.addEventListener('change', () => { const files = [...input.files]; input.remove(); resolve(files); }, { once: true });
      input.addEventListener('cancel', () => { input.remove(); resolve([]); }, { once: true });
      document.body.append(input); input.click();
    });
    const files = selected.filter(file => /\.(pptx?|pdf|docx|txt|md|markdown|png|jpe?g|webp|bmp|tiff?|mp3|m4a|wav|aac|flac|ogg|mp4)$/i.test(file.name));
    for (let n = 0; n < files.length; n++) {
      const file = files[n]; toast(msg`正在添加资料 ${n + 1} / ${files.length}…`);
      const address = `/api/upload?${new URLSearchParams({ course_id: state.courseId, filename: file.name })}`;
      const response = await fetch(address, { method: 'POST', headers: { 'X-Session-Token': state.token, 'Content-Type': 'application/octet-stream' }, body: file });
      const result = await response.json(); if (!response.ok || !result.ok) throw new Error(result.error || t('文件添加失败'));
      const saved = result.data; if (kind === 'audio') saved.kind = 'audio'; mergeFiles([saved]);
    }
    if (selected.length) { toast(msg`已在本地添加 ${files.length} 份资料${kind === 'directory' ? t('，无需再次扫描') : ''}。`); render(); }
  }
  async function scanDirectory(path) {
    if (!path.trim()) throw new Error(t('请先选择资料文件夹。'));
    state.materialPath = path.trim(); const response = await api('/api/scan', { path: state.materialPath }); mergeFiles(response.files || response); toast(msg`找到 ${list(response.files || response).length} 份文件，请勾选本次要整理的资料。`); render();
  }
  async function submitBuild(resumeJob = null) {
    if (resumeJob && typeof resumeJob === 'object') {
      const job = await api('/api/jobs', { course_id: state.courseId, kind: 'build', settings: { resume_job_id: resumeJob.id } });
      toast(job.review_only ? ui('章节已整理。需核实之处已标在相应讲解或题目中。', 'Chapters organized. Check the notes beside the relevant explanations and questions.') : job.authorization_required ? t('续做任务已保留，等待资料处理授权。') : t('已提交续做，已完成的章节会继续保留。'));
      await refreshCourse(); maybeOpenConsent(job); return;
    }
    const files = Array.from(state.selectedFiles); const sourceIds = selectedSourceIds();
    const examSourceIds = sourceIds.filter(id => state.examSources.has(id));
    if (!files.length && !sourceIds.length) throw new Error(t('本轮尚未选择资料。请勾选已归档资料，或扫描并选择待导入文件。'));
    const job = await api('/api/jobs', { course_id: state.courseId, files, source_ids: sourceIds, request: state.request.trim(), kind: 'build', settings: { exam_source_ids: examSourceIds, file_kinds: Object.fromEntries(state.files.filter(f => state.selectedFiles.has(f.path)).map(f => [f.path, kindFor(f)])) } });
    if (!job.reused && Array.isArray(job.source_ids)) {
      for (const id of examSourceIds) if (!job.source_ids.includes(id)) {
        state.examSources.delete(id); state.sourceSelection.delete(id);
      }
      saveSourceSelection();
    }
    toast(job.authorization_required ? t('任务已保存，等待你授权 Codex 处理选中资料。') : job?.reused ? t('已有整理任务正在等待或处理中，继续沿用该任务原有范围；本轮选择已保留。') : msg`任务已保存：已归档 ${sourceIds.length} 份 + 待导入 ${files.length} 份，${state.detail?.runner?.available ? t('自动 Agent 正在接单') : t('等待当前对话 Agent 接手')}。`); await refreshCourse(); maybeOpenConsent(job);
  }

  const focusTypes = {
    exam: { title: '教师明确会考', short: '明确会考', description: '保留教师的明确表述和原始来源' },
    priority: { title: '教师强调重点', short: '教师重点', description: '教师要求重点掌握，不等同于保证会考' },
    user: { title: '你指定的重点', short: '用户指定', description: '按你的复习目标主动关注' },
    agent: { title: 'Agent 识别', short: 'Agent 识别', description: '依据课程资料给出的复习建议' },
    suggested: { title: '建议优先学习', short: '建议先学', description: '依据资料与知识依赖给出的复习建议' },
  };
  function focusType(item) {
    if (item.source_type === 'agent_inferred') return 'agent';
    const kind = item.category || item.type || item.source_type || item.level || item.label || '';
    if (['user', 'user_priority', 'user_designated', '用户指定'].includes(kind) || item.claim_type === 'user_priority') return 'user';
    if (['teacher_exam', 'exam', 'teacher_explicit_exam', '教师明确会考', '必考'].includes(kind) || kind === 'teacher_explicit' && ['exam', 'exam_assured', 'exam_claim', 'will_exam', 'guaranteed'].includes(item.claim_type)) return 'exam';
    if (['teacher_priority', 'priority', 'teacher_explicit', 'teacher_focus', '教师重点', '教师强调重点'].includes(kind)) return 'priority';
    return 'suggested';
  }
  const focusTitle = item => item.topic_title || item.title || item.topic || item.name || list(state.detail?.topics).find(t => t.id === item.topic_id)?.title || t('待确认知识点');
  const focusNote = item => {
    const note = item.reason || item.note || item.description || item.rationale || '';
    return item.source_type === 'agent_inferred' && (/^(?:章节例题 · |在 \d+ 份资料中)/.test(note) || note === '这部分有课程资料可供复习，适合作为自测起点。') ? systemText(note) : note;
  };
  const focusKey = text => plain(text).normalize('NFKC').toLowerCase().replace(/[\s：:·、。]/g, '');
  const confirmedFocus = item => item.status === 'active' && ['teacher_explicit', 'user_designated'].includes(item.source_type);
  function allFocus() {
    const authoritative = list((state.preview && state.detail?.preview_focus) || state.detail?.focus);
    const byId = new Map(authoritative.map(item => [item.id, item]));
    const items = [...authoritative, ...list(currentBundle()?.focus)]; const seen = new Set();
    return items.filter(item => {
      const status = byId.get(item.id)?.status || item.status;
      if (['cancelled', 'revoked', 'retracted', 'conflicted', 'inactive', 'superseded', 'withdrawn'].includes(status)) return false;
      const key = `${focusType(item)}:${focusTitle(item)}`; if (seen.has(key)) return false; seen.add(key); return true;
    }).sort((a, b) => Object.keys(focusTypes).indexOf(focusType(a)) - Object.keys(focusTypes).indexOf(focusType(b)));
  }
  function focusPage() {
    const kinds = ['exam', 'user', 'agent'];
    const all = allFocus().filter(item => kinds.includes(focusType(item)));
    const bank = new Map(allQuestions().map(question => [question.id, question]));
    const filtered = state.focusFilter === 'all' ? all : all.filter(f => focusType(f) === state.focusFilter);
    const filters = el('div', { class: 'chip-row' }, ...[['all', t('全部重点')], ...kinds.map(key => [key, t(focusTypes[key].title)])].map(([key, text]) => el('button', { type: 'button', class: `filter-chip${state.focusFilter === key ? ' active' : ''}`, onclick: () => { state.focusFilter = key; render(); }, text: `${text} ${key === 'all' ? all.length : all.filter(f => focusType(f) === key).length}` })));
    const cards = el('div', {}, ...filtered.map(item => {
      const type = focusType(item);
      const evidence = list(item.evidence);
      const sourceRefs = evidence.length ? evidence.filter(ref => !ref.quote) : list(item.source_refs || item.references);
      const remove = item.id && el('button', {
        type: 'button', class: 'button danger small focus-remove', text: t('删除重点'), 'aria-label': msg`删除重点：${focusTitle(item)}`,
        onclick: event => busy(event.currentTarget, async () => {
          const courseId = state.courseId;
          await api('/api/focus-delete', { course_id: courseId, focus_id: item.id, package_id: currentBundle()?.manifest?.id });
          if (state.courseId !== courseId) return;
          toast(t('重点已删除。'));
          await refreshCourse();
        }),
      });
      return el('article', { class: `focus-card ${type}` },
        el('div', { class: 'section-heading' }, el('h3', { text: focusTitle(item) }),
          el('div', { class: 'focus-card-actions' }, badge(t(focusTypes[type].title), type), remove)),
        focusNote(item) && markdown(focusNote(item)),
        ...evidence.filter(ref => ref.quote).slice(0, 4).map((ref, index) => el('div', {}, el('blockquote', { text: item.candidate_context && ref.quote === '用户核对并确认了图片重点' ? t(ref.quote) : ref.quote }), refs([ref], `focus:${item.id}:quote:${index}`))),
        sourceRefs.length > 0 && refs(sourceRefs, `focus:${item.id}`), focusPractice(item, bank));
    }));
    if (!filtered.length) cards.append(el('div', { class: 'card' }, empty(t('暂无该类重点'), '', null, 'focus')));
    const addForm = el('form');
    const title = el('input', { placeholder: t('例如：二叉树的遍历'), required: true, maxlength: 200, value: state.focusDraft.title || '', 'aria-label': t('重点知识点'), oninput: event => { state.focusDraft.title = event.target.value; } });
    const note = el('textarea', { placeholder: t('重点依据'), required: true, value: state.focusDraft.note || '', 'aria-label': t('重点依据'), oninput: event => { state.focusDraft.note = event.target.value; } });
    const save = el('button', { type: 'submit', class: 'button primary small', text: t('保存重点') });
    addForm.append(field(t('知识点'), title), field(t('补充说明'), note), el('div', { class: 'section-spacer' }, save));
    addForm.addEventListener('submit', e => { e.preventDefault(); busy(save, async () => { await api('/api/focus', { course_id: state.courseId, title: title.value.trim(), note: note.value.trim() }); state.focusDraft = {}; toast(t('已保存重点。')); await refreshCourse(); }); });
    return el('div', {}, heading(t('重点清单')), el('div', { class: 'grid-two' }, el('div', { class: 'stack' }, filters, cards), el('div', { class: 'stack' }, focusCandidatesCard(), el('section', { class: 'card' }, section(t('添加重点')), addForm))));
  }
  function jumpToPracticeQuestion(question) {
    state.practiceOrigin = questionOriginKey(question);
    Object.assign(state.practiceScopes[state.practiceOrigin], { chapter: 'all', mistakesOnly: false });
    navigate('practice');
    const card = $(`[data-practice-question="${CSS.escape(question.id)}"]`);
    if (card) { card.scrollIntoView({ block: 'center' }); card.focus({ preventScroll: true }); }
  }

  function focusPractice(item, bank, key = item.id) {
    if (item.subpoints?.length) {
      return el('div', { class: 'focus-subpoints' },
        el('h4', { text: ui('本章练习考点', 'Practice topics in this chapter') }),
        ...item.subpoints.map((part, index) => el('section', {}, el('h4', { text: part.topic_title }), focusPractice(part, bank, `${key}:${index}`))));
    }
    const related = (item.question_ids || []).map(id => bank.get(id)).filter(Boolean);
    const steps = item.method_steps || [];
    const method = el('details', { class: 'focus-method' },
      el('summary', { text: ui('做题方法', 'Solving method') }),
      item.example_prompt && markdown(item.example_prompt),
      steps.length ? el('ol', { class: 'method-steps' }, ...steps.map(step =>
        el('li', {}, markdown(typeof step === 'string' ? step : step.text || step.description))))
        : el('p', { class: 'muted', text: ui('现有资料不足以总结做题方法。', 'The available materials do not establish a solution method.') }),
      item.method_source_refs?.length > 0 && refs(item.method_source_refs, `focus:${key}:method`));
    return el('div', { class: 'focus-practice' }, method, el('h4', { text: ui('关联练习', 'Related practice') }),
      related.length ? el('ul', { class: 'focus-question-links' }, ...related.map(question =>
        el('li', {}, button(plain(question.question).replace(/^(基础|应用|综合)[｜|：:]\s*/, ''), () => jumpToPracticeQuestion(question), 'text'))))
        : el('p', { class: 'muted', text: ui('题库暂未收录匹配题目', 'No matching questions in the bank yet') }));
  }

  function cleanNodeLabel(text) { return plain(text).trim().replace(/^[-*#]+\s*/, '').replace(/^([\w\u4e00-\u9fff-]+)?\(\((.+)\)\)$/, '$2').replace(/^[\w-]+\["?(.*?)"?\]$/, '$1').replace(/^"|"$/g, '').replace(/<[^>]*>/g, '').trim(); }
  function mapTree(source, fallbackTitle) {
    if (source && typeof source === 'object') {
      const convert = item => ({ label: item.label || item.title || item.text || item.name || t('知识点'), chapter_id: item.chapter_id, focus_ids: list(item.focus_ids), importance: item.importance, children: list(item.children).map(convert) });
      if (Array.isArray(source)) return { label: fallbackTitle || currentCourse().name, children: source.map(convert) };
      return convert(source);
    }
    let text = plain(source).replace(/^\s*```(?:mermaid)?\s*\n?/i, '').replace(/\n?\s*```\s*$/, '').replace(/\r\n?/g, '\n');
    if (/^\s*(?:flowchart|graph)\b/m.test(text)) {
      const nodes = new Map(); const edges = []; const children = new Set();
      const pattern = /([\w\u4e00-\u9fff-]+)\s*(?:\[([^\]]+)\]|\(\(([^)]+)\)\)|\(([^)]+)\)|\{([^}]+)\})/g; let match;
      while ((match = pattern.exec(text))) nodes.set(match[1], cleanNodeLabel(match[2] || match[3] || match[4] || match[5]));
      for (const row of text.split(/[\n;]/)) {
        if (!/(?:-->|---|-.->|==>)/.test(row)) continue;
        const ids = row.split(/-->|---|-.->|==>/).map(part => part.trim().replace(/^\|[^|]*\|\s*/, '').match(/^([\w\u4e00-\u9fff-]+)/)?.[1]).filter(Boolean);
        for (let n = 0; n < ids.length - 1; n++) {
          const [from, to] = [ids[n], ids[n + 1]];
          if (!edges.some(edge => edge[0] === from && edge[1] === to)) edges.push([from, to]); children.add(to);
          if (!nodes.has(from)) nodes.set(from, from); if (!nodes.has(to)) nodes.set(to, to);
        }
      }
      if (nodes.size) {
        const roots = [...nodes.keys()].filter(id => !children.has(id)); if (!roots.length) roots.push(nodes.keys().next().value);
        // A dependency graph may give one node several parents. Draw each node once
        // in this tree and preserve the extra edges as explicit related-node labels.
        const allocated = new Map(); const queue = []; const forest = [];
        function allocate(id) { const node = { label: nodes.get(id) || id, children: [], related: [] }; allocated.set(id, node); queue.push(id); return node; }
        roots.forEach(id => { if (!allocated.has(id)) forest.push(allocate(id)); });
        function drain() {
          while (queue.length) {
            const id = queue.shift(); const node = allocated.get(id);
            for (const [, to] of edges.filter(edge => edge[0] === id)) {
              if (!allocated.has(to)) node.children.push(allocate(to));
              else if (to !== id) node.related.push(nodes.get(to) || to);
            }
          }
        }
        drain();
        for (const id of nodes.keys()) if (!allocated.has(id)) { forest.push(allocate(id)); drain(); }
        return forest.length === 1 ? forest[0] : { label: fallbackTitle || currentCourse().name || t('课程知识脉络'), children: forest };
      }
    }
    const rows = text.split('\n').filter(line => line.trim() && !/^\s*(?:mindmap|%%|flowchart|graph|style|classDef|class |linkStyle|direction )\b/.test(line));
    const root = { label: fallbackTitle || currentCourse().name || t('知识脉络'), children: [] }; const stack = [{ indent: -1, node: root }];
    rows.forEach(line => {
      const indent = (line.match(/^\s*/)[0].replace(/\t/g, '    ').length) + (line.match(/^\s*(#+)/)?.[1].length || 0);
      const label = cleanNodeLabel(line); if (!label || label.startsWith('%%') || label.startsWith('}%%')) return; const node = { label, children: [] };
      while (stack.length > 1 && indent <= stack[stack.length - 1].indent) stack.pop(); stack[stack.length - 1].node.children.push(node); stack.push({ indent, node });
    });
    if (root.children.length === 1) return root.children[0];
    if (root.children.length) return root;
    return root;
  }
  function mindmap(source, title = '', courseChapters = []) {
    const root = mapTree(source, title);
    const known = new Map();
    function indexNodes(node) {
      known.set(node.chapter_id || focusKey(node.label), node);
      for (const child of node.children) indexNodes(child);
    }
    function mergeNodes(target, additions) {
      const byLabel = new Map(target.map(node => [focusKey(node.label), node]));
      for (const item of additions) {
        const label = focusKey(item.label);
        const existing = byLabel.get(label);
        if (!existing) { target.push(item); byLabel.set(label, item); continue; }
        existing.focus_ids = [...new Set([...list(existing.focus_ids), ...list(item.focus_ids)])];
        existing.related = [...new Set([...list(existing.related), ...list(item.related)])];
        existing.importance ||= item.importance;
        mergeNodes(existing.children, item.children);
      }
    }
    indexNodes(root);
    for (const chapter of courseChapters) {
      const tree = mapTree(chapter.mindmap_nodes || chapter.mindmap, chapter.title);
      const chapterNodes = focusKey(tree.label) === focusKey(chapter.title) ? tree.children : [tree];
      const existing = known.get(chapter.id) || known.get(focusKey(chapter.title));
      if (existing && existing !== root) {
        existing.chapter_id = chapter.id;
        mergeNodes(existing.children, chapterNodes);
      } else root.children.push({ label: chapter.title, chapter_id: chapter.id, children: chapterNodes });
    }
    const focus = allFocus().filter(item => confirmedFocus(item) || ['suggested', 'agent'].includes(focusType(item)));
    const branches = [];
    function buildNode(node, depth) {
      const children = list(node.children);
      const keys = new Set(focus.filter(item => list(node.focus_ids).includes(item.id) || focusKey(focusTitle(item)) === focusKey(node.label)).map(focusType));
      if (node.importance === 'suggested') keys.add('suggested');
      const labels = el('span', { class: 'map-labels' }, ...(keys.size ? [...keys].map(key => badge(t(focusTypes[key].short), key)) : [badge(t('普通'), 'outlined')]));
      const content = [el('span', { text: node.label || t('知识点') }), labels];
      const row = el('li');
      if (children.length) {
        const group = el('ul', {}, ...children.map(child => buildNode(child, depth + 1)));
        const fold = el('span', { class: 'fold-indicator', 'aria-hidden': 'true' });
        const toggle = el('button', { class: 'map-node', type: 'button', onclick: () => show(group.hidden) }, content, fold);
        function show(open) { group.hidden = !open; toggle.setAttribute('aria-expanded', String(open)); fold.textContent = open ? '−' : `+${children.length}`; }
        branches.push({ depth, show }); show(true);
        row.append(toggle);
        if (node.chapter_id) row.append(button(t('章节讲解'), () => navigate('chapters', node.chapter_id), 'text small map-navigation'));
        if (list(node.related).length) row.append(el('span', { class: 'map-related', text: t('关联：') + node.related.join('、') }));
        row.append(group);
      } else {
        const leaf = node.chapter_id ? el('button', { class: 'map-node', type: 'button', onclick: () => navigate('chapters', node.chapter_id) }, content) : el('span', { class: 'map-node' }, content);
        row.append(leaf);
        if (list(node.related).length) row.append(el('span', { class: 'map-related', text: t('关联：') + node.related.join('、') }));
      }
      return row;
    }
    const tree = el('ul', { class: 'map-tree' }, buildNode(root, 0));
    const controls = branches.length ? el('div', { class: 'map-toolbar' }, el('div', { class: 'inline-row' },
      button(t('展开全部'), () => branches.forEach(branch => branch.show(true)), 'secondary small'),
      button(t('收起分支'), () => branches.forEach(branch => branch.show(branch.depth === 0)), 'secondary small'))) : null;
    return el('div', {}, controls, el('div', { class: 'mindmap' }, tree));
  }
  function mapPage() {
    const bundle = currentBundle(); const all = chapters(); const selected = all.find(c => c.id === state.mapChapter);
    const select = el('select', { class: 'scope-select', 'aria-label': t('选择导图范围'), onchange: e => { state.mapChapter = e.target.value; render(); } }, el('option', { value: '', text: t('全课程 · 知识脉络') }), ...all.map(c => el('option', { value: c.id, text: c.title }))); select.value = state.mapChapter;
    const page = el('div', {}, heading(t('知识脉络导图')), previewRibbon());
    if (!bundle) page.append(el('div', { class: 'card' }, empty(t('暂无导图'), t('整理资料后显示导图。'), button(t('导入资料'), () => navigate('materials'), 'primary'), 'map')));
    else {
      const source = selected ? selected.mindmap_nodes || selected.mindmap : bundle.mindmap_nodes || bundle.mindmap;
      const diagram = selected && !source ? notice(t('这一章的导图尚未生成。')) : mindmap(source, selected?.title || currentCourse().name, selected ? [] : all);
      page.append(el('div', { class: 'card course-map-card' }, section(selected?.title || currentCourse().name || t('课程知识脉络'), null, select), diagram));
      if (selected) page.append(button(t('去学习这一章'), () => navigate('chapters', selected.id), 'primary spacious', 'arrow'));
    }
    return page;
  }

  function chapterMenu() {
    const active = activeChapter();
    const menu = el('nav', { id: 'chapter-index', class: 'chapter-menu', hidden: folds.chapters, 'aria-label': t('章节列表') });
    const entries = chapters();
    const tabs = entries.map((chapter, n) => {
      const status = sourceStatus(chapter) || (chapter.status === 'pending' ? t('正在整理') : t('未开始'));
      const progress = directoryProgress(chapter);
      return el('button', { class: 'chapter-tab' + (active?.id === chapter.id ? ' active' : ''), type: 'button',
        'aria-current': active?.id === chapter.id ? 'page' : null, onclick: () => {
          state.chapterId = chapter.id;
          remember('chapter_' + state.courseId, chapter.id);
          render();
          window.scrollTo({ top: 0, behavior: 'instant' });
        } }, el('span', {}, chapter.chapter_kind === 'topic' ? '' : String(n + 1).padStart(2, '0') + '  ', el('span', { text: chapter.title })), el('br'),
        badge(progress.label || status, progress.read ? 'teal' : ''));
    });
    if (entries.some(chapter => chapter.chapter_kind === 'topic') && entries.some(chapter => chapter.chapter_kind === 'material')) {
      for (const [topics, label] of [[false, ui('资料章节', 'Material chapters')], [true, ui('旧专题与练习', 'Earlier topics and exercises')]]) {
        const group = el('div', { class: 'chapter-menu-group', role: 'group', 'aria-label': label },
          el('strong', { class: 'chapter-group-title', text: label }));
        group.append(...tabs.filter((_, i) => (entries[i].chapter_kind === 'topic') === topics));
        menu.append(group);
      }
    } else menu.append(...tabs);
    return el('aside', { class: 'card chapter-directory' },
      el('div', { class: 'chapter-directory-heading' }, el('strong', { text: ui('章节目录', 'Chapter list') }), chapterIndexToggle(menu)),
      menu);
  }
  function chapterIndexToggle(menu) {
    const label = () => folds.chapters ? ui('展开章节目录', 'Show chapter list') : ui('收起章节目录', 'Hide chapter list');
    const text = () => folds.chapters ? ui('展开', 'Show') : ui('收起', 'Hide');
    return el('button', { class: 'button secondary small', type: 'button', text: text(),
      'aria-label': label(), 'aria-controls': menu.id, 'aria-expanded': String(!folds.chapters), onclick: event => {
        toggleFold('chapters');
        menu.hidden = folds.chapters;
        event.currentTarget.setAttribute('aria-label', label());
        event.currentTarget.setAttribute('aria-expanded', String(!folds.chapters));
        event.currentTarget.textContent = text();
      } });
  }
  const chapterMode = () => state.chapterModeChange?.mode || currentCourse().mode || 'pass';
  function topicSlideMaterials(topic) {
    if (topic?.chapter_kind !== 'topic') return [];
    return chapters().filter(chapter => list(chapter.related_chapter_ids).includes(topic.id) &&
      list(chapter.material_bindings).some(binding => ['ppt', 'pptx', 'pdf'].includes(binding.format)));
  }
  function topicSlideSource(topic, materials) {
    if (!materials.length) return topic;
    const key = chapterViewKey(topic) + ':ppt';
    const selected = state.chapterReadings.get(key) || stored('chapter_deck_' + key);
    return materials.find(material => material.id === selected) || materials[0];
  }
  const insightsChapter = () => {
    const material = activeChapter();
    return chapterMode() === 'pass' ? readingChapter(material) : topicSlideSource(material, topicSlideMaterials(material));
  };
  const chapterInsightsKey = () => JSON.stringify([state.courseId, currentBundle()?.manifest?.id, activeChapter()?.id, chapterMode(), insightsChapter()?.id]);
  function chapterModeControls() {
    return el('div', { class: 'chapter-modes', role: 'group', 'aria-label': t('章节复习模式'), 'aria-busy': String(!!state.chapterModeChange) },
      ...['pass', 'high'].map(mode => el('button', { type: 'button', class: `chapter-mode${mode === chapterMode() ? ' active' : ''}`, disabled: !!state.chapterModeChange,
        'aria-pressed': String(mode === chapterMode()), 'data-chapter-mode': mode, text: modeText(mode), onclick: () => switchChapterMode(mode) })));
  }
  async function switchChapterMode(mode) {
    if (mode === chapterMode() || state.chapterModeChange) return;
    const change = { courseId: state.courseId, mode };
    state.chapterModeChange = change;
    $('#missing-slides-dialog').close();
    render();
    try {
      await api('/api/mode', { course_id: change.courseId, mode });
      if (state.chapterModeChange !== change) return;
      state.detail.course.mode = mode;
      if (state.goalDraft?.courseId === change.courseId) state.goalDraft.mode = mode;
      state.chapterModeChange = null;
      render();
    } catch (error) {
      if (state.chapterModeChange !== change) return;
      state.chapterModeChange = null;
      render(); report(error);
    } finally {
      if (state.courseId === change.courseId && state.page === 'chapters' && !$('#missing-slides-dialog').open) {
        $(`[data-chapter-mode="${chapterMode()}"]`)?.focus({ preventScroll: true });
      }
    }
  }
  async function loadChapterInsights({ fresh = false } = {}) {
    if (!state.detail || state.page !== 'chapters' || state.searchResults !== null || state.chapterModeChange) return;
    const key = chapterInsightsKey();
    if (state.chapterInsightsRequest?.key === key || !fresh && state.chapterInsights?.key === key) return;
    const request = { key };
    state.chapterInsightsRequest = request;
    try {
      const data = await api(url('/api/chapter-insights', { package_id: currentBundle()?.manifest?.id, chapter_id: insightsChapter()?.id }));
      if (state.chapterInsightsRequest !== request || key !== chapterInsightsKey()) return;
      // Keep an open original and its focused page picker in place during polling.
      if (state.chapterInsights?.key === key && !state.chapterInsights.error
          && JSON.stringify(state.chapterInsights.data) === JSON.stringify(data)) return;
      state.chapterInsights = { key, data };
      if (state.page === 'chapters' && state.searchResults === null && !state.chapterModeChange) {
        refreshInsightCards();
        showMissingSlidesNotice(data.slides);
      }
    } catch (error) {
      if (state.chapterInsightsRequest !== request || key !== chapterInsightsKey()) return;
      const cached = state.chapterInsights?.key === key ? state.chapterInsights.data : null;
      state.chapterInsights = { key, data: cached, error: error.message || plain(error) };
      if (state.page === 'chapters' && state.searchResults === null) refreshInsightCards();
    } finally {
      if (state.chapterInsightsRequest === request) state.chapterInsightsRequest = null;
    }
  }
  function showMissingSlidesNotice(slides) {
    if (chapterMode() !== 'high' || slides?.status !== 'missing' || state.missingSlidesNotices.has(state.courseId)) return;
    const hasPpt = chapters().some(chapter => list(chapter.material_bindings).some(binding => ['pdf', 'ppt', 'pptx'].includes(binding.format)))
      || sources().some(source => /\.pptx?$/i.test(source.filename || source.name || ''));
    const dialog = $('#missing-slides-dialog');
    if (hasPpt || dialog.open || $('#consent-dialog').open) return;
    $('#missing-slides-message').textContent = t(slides.message) || t('导入 PPT 后可使用逐页分析。');
    state.missingSlidesNotices.add(state.courseId);
    dialog.showModal();
  }
  function chapterReadingActions(chapter, hasContent) {
    if (!chapter) return null;
    const mark = (label, value, style, iconName) => el('button', { class: `button ${style}`, type: 'button', disabled: !hasContent,
      onclick: event => busy(event.currentTarget, () => saveProgress(chapter.id, value)) }, iconName && icon(iconName), label);
    return el('div', { class: 'reading-toolbar' }, mark(t('标记已读'), 'read', 'secondary small', 'check'), mark(t('我已理解'), 'self_assessed', 'ghost small'), mark(t('仍需复习'), 'needs_review', 'secondary small'),
      button(t('练习这一章 →'), () => { Object.values(state.practiceScopes).forEach(scope => { scope.chapter = chapter.id; scope.mistakesOnly = false; }); state.practiceOrigin = null; navigate('practice'); }, 'text'));
  }
  function focusSummaryCard(chapter, data, error) {
    const summary = data?.text ?? chapter?.summary;
    const references = data?.text ? data.refs : chapter?.source_refs;
    let body;
    if (Array.isArray(data?.sections)) {
      body = data.sections.length ? data.sections.map(part => part.items
        ? el('ul', {}, ...part.items.map(item => el('li', {}, t(item.label), ' · ', item.topic)))
        : el('div', { class: 'summary-section' }, part.heading && el('h3', { text: t(part.heading) }), markdown(part.text)))
        : el('p', { class: 'small-text muted', text: t('暂无可用于总结的资料文字。') });
    } else body = summary ? markdown(summary) : el('p', { class: 'small-text muted', role: 'status',
      text: data || error ? t('暂无可展示的重点总结。') : t('正在读取重点总结…') });
    return el('article', { class: 'card chapter-focus-summary' }, section(t('重点总结'), chapter?.title || t('全课程')),
      body,
      reviewNotes(chapter?.summary_review_notes, chapter?.summary_review_details), list(references).length > 0 && refs(references, `chapter:${chapter?.id || 'all'}:summary`), chapterReadingActions(chapter, !!summary));
  }
  const slideImageCache = new Map();
  const pendingPagePreviews = new Map();
  const pagePreviewObserver = typeof IntersectionObserver === 'function' ? new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.target.isConnected) { stopPagePreview(entry.target); continue; }
      if (!entry.isIntersecting) continue;
      const load = pendingPagePreviews.get(entry.target);
      stopPagePreview(entry.target);
      load?.();
    }
  }, { rootMargin: '100px' }) : null;
  function stopPagePreview(node) {
    if (pendingPagePreviews.delete(node)) pagePreviewObserver.unobserve(node);
  }
  function clearDetachedPagePreviews() {
    for (const node of pendingPagePreviews.keys()) if (!node.isConnected) stopPagePreview(node);
  }
  function watchPagePreview(preview) {
    if (!pagePreviewObserver) return preview.load();
    pendingPagePreviews.set(preview.node, preview.load);
    pagePreviewObserver.observe(preview.node);
  }
  async function slideBlob(path) {
    const response = await fetch(path, { headers: { 'X-Session-Token': state.token } });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(t(error.error || '原页预览暂不可用'));
    }
    return response.blob();
  }
  function cachedSlide(path) {
    if (!slideImageCache.has(path)) {
      const promise = slideBlob(path).catch(error => { slideImageCache.delete(path); throw error; });
      slideImageCache.set(path, promise);
      if (slideImageCache.size > 36) slideImageCache.delete(slideImageCache.keys().next().value);
    }
    return slideImageCache.get(path);
  }
  function pageImage(path, caption) {
    const node = el('div', { class: 'source-page-image', role: 'status' });
    let loading = false;
    function failed(message) {
      loading = false;
      node.replaceChildren(el('span', { class: 'slide-preview-status', text: message }), button(t('重试'), load, 'text'));
    }
    async function load() {
      if (loading || !node.isConnected) return;
      loading = true;
      node.replaceChildren(el('span', { class: 'slide-preview-status', text: t('正在读取原页…') }));
      try {
        const blob = await cachedSlide(path);
        if (!node.isConnected) { loading = false; return; }
        const objectUrl = URL.createObjectURL(blob);
        const img = el('img', { alt: caption, decoding: 'async' });
        img.onload = () => URL.revokeObjectURL(objectUrl);
        img.onerror = () => {
          URL.revokeObjectURL(objectUrl);
          slideImageCache.delete(path);
          failed(t('原页预览暂不可用'));
        };
        img.src = objectUrl;
        node.replaceChildren(img);
      } catch (error) { failed(error.message || t('原页预览暂不可用')); }
    }
    return {node, load};
  }
  async function downloadDeck(path, filename) {
    const objectUrl = URL.createObjectURL(await slideBlob(path));
    const link = el('a', { href: objectUrl, download: filename });
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 30000);
  }
  const isPdfDeck = deck => deck.format === 'pdf' || /\.pdf$/i.test(deck.filename || '');
  function slideOriginal(page, deck) {
    const number = page.number;
    const label = msg`第 ${number} 页`;
    const preview = url(isPdfDeck(deck) ? '/api/source-page-image' : '/api/slide-image', { source_id: deck.source_id, page: number });
    const file = url('/api/slide-original', { source_id: deck.source_id });
    const caption = `${deck.filename} · ${label}`;
    const image = pageImage(preview, caption);
    const figure = el('figure', { class: 'slide-original' }, el('figcaption', {},
      el('span', { text: caption, translate: 'no' }),
      button(t(isPdfDeck(deck) ? '下载 PDF 原件' : '下载 PPT 原件'), event => busy(event.currentTarget, () => downloadDeck(file, deck.filename)), 'text')), image.node);
    const excerpt = page.source_text && el('details', { class: 'source-transcript' },
      el('summary', { text: t('查看原页提取文字') }), el('p', { translate: 'no', text: page.source_text }));
    return { node: el('div', { class: 'slide-original-page' }, figure, excerpt, reviewNotes(page.review_notes, page.review_details, number)), load: image.load };
  }
  function originalPageReader(pages, key, label, makePreview, { firstPage = pages[0], review = false } = {}) {
    if (!pages.length) return null;
    const body = el('div', { class: review ? 'review-preview-body' : 'slide-details-body' });
    const frame = el('div', { class: 'slide-reader-page' });
    let index = Math.max(0, pages.indexOf(state.slidePages.get(key) ?? firstPage));
    let stacked = stored('original_page_mode') === 'stack';
    const previous = button(t('上一页'), () => show(index - 1), 'secondary small');
    const next = button(t('下一页'), () => show(index + 1), 'secondary small');
    const arrows = el('div', { class: 'slide-reader-arrows' }, previous, next);
    const singleMode = button(t('单页模式'), () => setMode(false), 'secondary small');
    const stackMode = button(t('上下模式'), () => setMode(true), 'secondary small');
    const modes = el('div', { class: 'slide-reader-modes', role: 'group', 'aria-label': t('原页浏览方式') }, singleMode, stackMode);
    const picker = review
      ? el('input', { type: 'number', step: 1, min: pages[0], max: pages[pages.length - 1], required: true,
        'aria-label': ui('核对页码', 'Page to check'), oninput: e => e.target.setCustomValidity('') })
      : el('select', { 'aria-label': t('选择原页'), onchange: e => show(e.target.selectedIndex) },
        ...pages.map(page => el('option', { value: page, text: msg`第 ${page} 页` })));
    const jump = review ? el('form', { class: 'review-page-picker', onsubmit: e => {
      e.preventDefault();
      const selected = pages.indexOf(picker.valueAsNumber);
      if (selected < 0) {
        picker.setCustomValidity(ui('请选择标注范围内的页码', 'Choose a page within the cited range'));
        picker.reportValidity();
      } else show(selected);
    } }, picker, el('button', { type: 'submit', class: 'button secondary small', text: ui('转到此页', 'Go to page') }))
      : el('label', { class: 'slide-page-picker' }, t('选择原页'), picker);

    function show(selected) {
      if (selected < 0 || selected >= pages.length) return;
      index = selected;
      const page = pages[index];
      state.slidePages.set(key, page);
      if (review) picker.setCustomValidity('');
      picker.value = String(page);
      previous.disabled = index === 0;
      next.disabled = index === pages.length - 1;
      if (stacked) {
        frame.scrollTop = frame.children[index].offsetTop;
      } else {
        const preview = makePreview(page);
        frame.replaceChildren(preview.node);
        preview.load();
      }
    }
    function draw() {
      const continuous = stacked && pages.length > 1;
      stacked = continuous;
      singleMode.setAttribute('aria-pressed', String(!continuous));
      stackMode.setAttribute('aria-pressed', String(continuous));
      arrows.hidden = continuous;
      frame.classList.toggle('slide-reader-stack', continuous);
      if (continuous) {
        frame.tabIndex = 0;
        frame.setAttribute('role', 'region');
        frame.setAttribute('aria-label', t('原页列表'));
      } else {
        frame.removeAttribute('tabindex');
        frame.removeAttribute('role');
        frame.removeAttribute('aria-label');
      }
      for (const node of frame.children) stopPagePreview(node);
      frame.replaceChildren();
      if (continuous) {
        const previews = pages.map(makePreview);
        frame.append(...previews.map(preview => preview.node));
        for (const preview of previews) watchPagePreview(preview);
      }
      show(index);
    }
    function setMode(continuous) {
      if (stacked === continuous) return;
      stacked = continuous;
      remember('original_page_mode', stacked ? 'stack' : 'single');
      draw();
    }
    return el('details', {
      class: review ? 'review-preview' : 'slide-details',
      open: state.slideDetails.has(key),
      ontoggle: ({ currentTarget }) => {
        if (!currentTarget.isConnected) return;
        if (!currentTarget.open) { state.slideDetails.delete(key); return; }
        state.slideDetails.add(key);
        if (body.childElementCount) return;
        if (pages.length > 1) body.append(el('div', { class: 'slide-reader-controls' }, modes, arrows, jump));
        body.append(frame);
        draw();
      },
    }, el('summary', { text: label }), body);
  }
  function slidePageViewer(deck, pages, key, label) {
    const originals = new Map(pages.map(page => [page.number, page]));
    return originalPageReader([...originals.keys()], key, label, number => {
      const reason = list(deck.skipped).find(item => item.start <= number && number <= item.end)?.reason;
      const preview = slideOriginal(originals.get(number), deck);
      if (reason) preview.node.prepend(el('p', { class: 'source-page-note', 'data-study-text': '', text: reason }));
      return preview;
    });
  }
  function slideGuidedCard(lesson, deck, allPages) {
    const range = lesson.start === lesson.end ? msg`第 ${lesson.start} 页` : msg`第 ${lesson.start}–${lesson.end} 页`;
    const key = `${deck.source_id}:lesson:${lesson.start}:${lesson.end}`;
    const pages = allPages.filter(page => page.number >= lesson.start && page.number <= lesson.end);
    return el('section', { class: 'slide-lesson' },
      el('h3', {}, el('span', { class: 'lesson-range', text: range }), lesson.title && el('span', { 'data-study-text': '', text: lesson.title })),
      markdown(lesson.text), slidePageViewer(deck, pages, key, msg`对照原页（${range}）`),
      list(lesson.refs).length > 0 && refs(lesson.refs, key));
  }
  async function prepareDeck(deck) {
    const courseId = state.courseId;
    const job = await api('/api/jobs', { course_id: courseId, kind: 'slide_explain', source_ids: [deck.source_id] });
    if (state.courseId !== courseId) return;
    await refreshCourse();
    if (state.courseId === courseId) maybeOpenConsent(job);
  }
  function slideDeckCard(deck) {
    const pages = list(deck.pages).map(page => page.number == null ? { ...page, number: page.page } : page)
      .filter(page => Number.isInteger(page.number) && page.number > 0);
    const guided = list(deck.guided);
    const ready = deck.guidance_ready ?? guided.length > 0;
    const relevant = jobs().filter(item => list(item.source_ids).includes(deck.source_id));
    const job = relevant.find(item => item.kind === 'slide_explain' && cancellableJob(item)) || relevant.find(item => item.kind === 'slide_explain');
    const active = job && cancellableJob(job);
    const build = relevant.find(item => item.kind === 'build' && cancellableJob(item));
    const actions = el('div', { class: 'inline-row slide-actions' });
    if (active) actions.append(cancelJobButton(job));
    if (job?.authorization_required && active) actions.append(button(t('授权生成详解'), () => openConsentDialog(job), 'primary small'));
    if (!ready && !active && !build && pages.length) actions.append(button(t('生成这份课件的讲解'), e => busy(e.currentTarget, () => prepareDeck(deck)), 'secondary small'));
    return el('article', { class: 'slide-deck' }, section(deck.filename || t('课件'), msg`${pages.length} 页`, actions.childElementCount > 0 && actions),
      job && (active || !ready && !['complete', 'completed'].includes(jobStatus(job))) &&
        el('div', { class: 'slide-job-info' }, badge(jobLabel(job), active ? 'blue' : 'outlined'), jobProgress(job), jobErrors(job)),
      !ready && !active && el('p', { class: 'small-text muted', text: build ? t('本轮整理将生成课件讲解。') :
        t(guided.length ? '部分主题尚未生成讲解。' : '这份课件尚未生成主题讲解。') }),
      ready && !guided.length && el('p', { class: 'small-text muted', text: t('这段课件没有单独的讲解主题，可查看原页。') }),
      guided.length > 0 && el('div', { class: 'slide-guided' }, ...guided.map(lesson => slideGuidedCard(lesson, deck, pages))),
      slidePageViewer(deck, pages, `${deck.source_id}:originals:${pages[0]?.number}:${pages.at(-1)?.number}`,
        msg`查看课件原页（${pages.length} 页）`));
  }
  function slideInsightsCard(slides, embedded = false) {
    if (slides?.status === 'hidden') return null;
    const decks = list(slides?.decks);
    const missing = slides?.status === 'missing';
    const latest = jobs().find(job => job.kind === 'slides');
    const active = latest && cancellableJob(latest);
    const waiting = !slides || slides.status === 'waiting';
    const actions = el('div', { class: 'inline-row slide-actions' });
    if (active) actions.append(cancelJobButton(latest));
    return el('section', { class: embedded ? 'chapter-slide-insights' : 'card chapter-slide-insights', 'aria-live': 'polite' },
      embedded ? actions.childElementCount > 0 && actions : section(t('PPT 讲解'), null, actions.childElementCount > 0 && actions),
      missing && el('p', { class: 'small-text muted', text: t(slides.message) || t('暂无对应的 PPT。') }),
      waiting && el('p', { class: 'small-text muted', role: 'status', text: t(slides?.message) || (active ? t('PPT 基础分析进行中。') : t('正在读取逐页分析…')) }),
      slides?.status === 'ready' && slides.message && el('p', { class: 'small-text muted', text: t(slides.message) }),
      latest && (active || waiting) && el('div', { class: 'slide-job-info' }, badge(jobLabel(latest), active ? 'blue' : 'outlined'), jobProgress(latest), jobSteps(latest), jobErrors(latest)),
      ...decks.map(slideDeckCard));
  }
  function chapterInsightsContent(chapter) {
    const current = state.chapterInsights?.key === chapterInsightsKey() ? state.chapterInsights : null;
    const full = chapterMode() === 'high';
    const card = full ? slideInsightsCard(current?.data?.slides || (current?.error ? { status: 'waiting', message: t('未能读取逐页分析。') } : null), !!chapter)
      : focusSummaryCard(chapter, current?.data?.focus, current?.error);
    return el('div', { id: 'chapter-insights', class: 'stack' }, card, current?.error && el('div', { class: 'notice error inline-row' }, current.error,
      button(t('重试'), () => loadChapterInsights({ fresh: true }), 'secondary small')));
  }
  function sourceSummary(chapter) {
    const current = state.chapterInsights?.key === chapterInsightsKey() ? state.chapterInsights : null;
    return focusSummaryCard(chapter, current?.data?.focus, current?.error);
  }
  function refreshInsightCards() {
    $('#chapter-insights')?.replaceWith(chapterInsightsContent(insightsChapter()));
    $('#chapter-section-summary[data-source-summary]')?.replaceChildren(sourceSummary(activeChapter()));
    clearDetachedPagePreviews();
  }
  function chapterJump(label, target) {
    target.tabIndex = -1;
    target.classList.add('chapter-jump-target');
    return el('button', { type: 'button', 'aria-controls': target.id, text: label, onclick: () => {
      if (target.tagName === 'DETAILS') target.open = true;
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: 'start' });
    } });
  }
  function chaptersPage() {
    const material = activeChapter();
    const readings = chapterReadings(material);
    const chapter = readingChapter(material, readings);
    const choice = readingSelector(material, readings, chapter);
    const mode = chapterMode();
    const page = el('div', {}, heading(t('章节讲解'), '', [chapterModeControls()]), mode === 'high' && previewRibbon());
    if (mode === 'pass' || !chapter) {
      const insight = chapterInsightsContent(chapter);
      const child = mode === 'high' && !chapter ? el('div', { class: 'chapter-content stack' }, el('div', { class: 'card' }, empty(t('暂无已整理的章节'), t('可先阅读课件分析。'), button(t('整理资料'), () => navigate('materials'), 'secondary'), 'chapters')), insight) : insight;
      page.append(chapter ? el('div', { class: 'chapter-layout' }, chapterMenu(), el('div', { class: 'stack' }, choice, child)) : child);
      return page;
    }
    const content = el('div', { class: 'chapter-content' }); const chapterNumber = Math.max(1, chapters().findIndex(item => item.id === material.id) + 1);
    const menu = el('nav', { class: 'chapter-section-nav', 'aria-label': ui('本章导航', 'Chapter navigation') });
    const links = el('div', { class: 'chapter-section-links' });
    menu.append(links);
    const mark = (name, label, target) => {
      target.id = 'chapter-section-' + name;
      links.append(chapterJump(label, target));
      return target;
    };
    const sectionLabel = material.chapter_kind === 'topic' ? ui('旧专题与练习', 'Earlier topics and exercises') :
      material.chapter_kind === 'material' ? ui('资料章节', 'Material chapter') : msg`第 ${chapterNumber} 章`;
    const card = el('article', { class: 'card' }, el('div', { class: 'inline-row space-between' }, el('p', { class: 'eyebrow', text: sectionLabel }), badge(t(progressLabels[progressFor(chapter.id).status]) || sourceStatus(chapter) || t('尚未记录阅读'), hasRead(chapter.id) ? 'teal' : '')), el('h2', { text: material.title }), choice);
    if (chapter.summary) card.append(mark('summary', t('重点总结'), el('div', { class: 'chapter-summary' }, el('h3', {text: t('重点总结')}), markdown(chapter.summary))));
    else if (chapter.status === 'source') card.append(mark('summary', t('重点总结'), el('div', { 'data-source-summary': '' }, sourceSummary(chapter))));
    if (chapter.explanation || chapter.content) {
      const body = markdown(chapter.explanation || chapter.content);
      card.append(mark('lecture', ui('知识讲解', 'Chapter notes'), el('section', {}, el('h3', {text: ui('知识讲解', 'Chapter notes')}), body)));
      const topics = [...body.querySelectorAll('h2, h3, h4')];
      if (topics.length) menu.append(el('details', { class: 'chapter-topic-menu' }, el('summary', { text: ui('讲解小节', 'Sections in these notes') }),
        el('div', { class: 'chapter-topic-links' }, ...topics.map((topic, index) => {
          topic.id = 'chapter-topic-' + index;
          const jump = chapterJump(topic.textContent, topic);
          jump.addEventListener('click', () => { menu.querySelector('details').open = false; topic.scrollIntoView({ block: 'start' }); });
          return jump;
        }))));
    }
    else {
      const pending = jobs().some(job => job.kind === 'build' && cancellableJob(job) && list(job.source_ids).some(id => list(material.source_ids).includes(id)));
      card.append(mark('lecture', ui('知识讲解', 'Chapter notes'), el('section', {},
        el('h3', { text: ui('知识讲解', 'Chapter notes') }), notice(pending ? ui('本轮章节讲解正在整理。', 'Chapter notes are being prepared.') : t('章节讲解待整理。')),
        button(pending ? t('查看任务') : ui('去资料页整理章节', 'Prepare chapter notes'), () => navigate('materials'), 'text'))));
    }
    const chapterNotes = reviewNotes(chapter.review_notes, chapter.review_details);
    if (chapterNotes) card.append(chapterNotes);
    if (chapter.source_refs) card.append(refs(chapter.source_refs, `chapter:${chapter.id}:explanation`));
    if (chapter.status !== 'source' || chapter.summary || chapter.explanation || chapter.content) {
      card.append(chapterReadingActions(chapter, !!(chapter.explanation || chapter.content)), el('p', { class: 'action-note', text: t('“我已理解”保存为自评；独立练习是否通过会另外记录。') }));
    }
    const slidesKey = chapterViewKey(material) + ':slides';
    const matchingDecks = topicSlideMaterials(material);
    let deckChoice;
    if (matchingDecks.length > 1) {
      const key = chapterViewKey(material) + ':ppt';
      const select = el('select', { onchange: event => {
        const id = event.target.value;
        state.chapterReadings.set(key, id); remember('chapter_deck_' + key, id);
        state.slideDetails.add(slidesKey);
        render();
        $('.chapter-slides select.chapter-deck-choice')?.focus({preventScroll: true});
      }, class: 'chapter-deck-choice' }, ...matchingDecks.map(deck => el('option', { value: deck.id, 'data-study-text': '', text: deck.title })));
      select.value = topicSlideSource(material, matchingDecks).id;
      deckChoice = el('label', {class: 'chapter-reading-choice'}, ui('对应资料章', 'Source chapter'), select);
    }
    const slides = el('details', { class: 'card chapter-slides', open: state.slideDetails.has(slidesKey), ontoggle: ({currentTarget}) => {
      if (!currentTarget.isConnected) return;
      if (currentTarget.open) state.slideDetails.add(slidesKey);
      else state.slideDetails.delete(slidesKey);
    } }, el('summary', {}, el('h2', { text: t('PPT 讲解') })), deckChoice, chapterInsightsContent(material));
    content.append(menu, card, mark('slides', t('PPT 讲解'), slides));
    if (list(chapter.examples).length) content.append(el('section', { class: 'card' }, section(t('例题')), ...list(chapter.examples).map((example, n) => el('div', { class: 'example-card' }, el('h4', { text: example.title || msg`例题 ${n + 1}` }), markdown(example.question || example.description || example.problem), el('details', { class: 'section-spacer' }, el('summary', { text: t('展开解题过程') }), el('div', { class: 'solution' }, markdown(example.solution || example.explanation || example.answer || t('暂无解析。'))))))));
    if (list(chapter.pitfalls).length) content.append(el('section', { class: 'card' }, section(t('易错点')), el('ul', { class: 'pitfall-list' }, ...list(chapter.pitfalls).map(p => el('li', { text: typeof p === 'string' ? p : p.warning || p.description || p.title || plain(p) })))));
    if (chapter.mindmap_nodes || chapter.mindmap) content.append(el('section', { class: 'card' }, section(t('章节导图')), mindmap(chapter.mindmap_nodes || chapter.mindmap, chapter.title)));
    for (const item of content.querySelectorAll(':scope > section.card')) {
      const title = item.querySelector('h2');
      if (title) mark('part-' + links.childElementCount, title.textContent, item);
    }
    content.append(mark('questions', t('课程答疑'), questionRequestCard(chapter)));
    page.append(el('div', { class: 'chapter-layout' }, chapterMenu(), content)); return page;
  }
  async function saveProgress(chapterId, status) {
    await api('/api/progress', { course_id: state.courseId, package_id: currentBundle()?.manifest?.id, chapter_id: chapterId, status }); toast(status === 'self_assessed' ? t('已保存你的理解自评。') : status === 'needs_review' ? t('已加入待复习记录。') : t('本章已标记为读过。')); await refreshCourse();
  }
  function questionRequestCard(chapter) {
    const area = el('textarea', { placeholder: t('输入课程问题'), value: state.customQuestion, 'aria-label': t('向 Agent 提交问题'), oninput: e => { state.customQuestion = e.target.value; } });
    const send = button(t('提交答疑问题'), e => busy(e.currentTarget, async () => {
      if (!area.value.trim()) throw new Error(t('请输入问题。'));
      const job = await api('/api/jobs', { course_id: state.courseId, kind: 'question', request: `${chapter ? '当前章节：' + chapter.title + '\n' : ''}${area.value.trim()}`, settings: { chapter_id: chapter?.id, package_id: currentBundle()?.manifest?.id } }); state.customQuestion = ''; toast(job.authorization_required ? t('问题已保存，等待资料处理授权。') : t('问题已保存，等待 Agent 回答。')); await refreshCourse(); maybeOpenConsent(job);
    }), 'secondary small');
    const responses = list(state.detail.responses).filter(r => !chapter || !r.chapter_id || r.chapter_id === chapter.id);
    return el('section', { class: 'card chapter-responses' }, section(t('课程答疑'), ''), area, el('div', { class: 'section-spacer' }, send),
      ...responses.slice(-4).reverse().map(response => el('details', { class: 'section-spacer' }, el('summary', { text: response.request || t('已完成的答疑') }), el('div', { class: 'solution' }, markdown(response.text || response.answer || response.response), el('span', { class: 'subtle', text: dateLabel(response.at) })))));
  }

  function questionPackageId(question) {
    const bundle = currentBundle();
    const inPackage = list(bundle?.practice).find(item => item.id === question.id);
    if (!inPackage || question.paper_id && (plain(inPackage.answer) !== plain(question.answer) || plain(inPackage.explanation) !== plain(question.explanation))) return undefined;
    return bundle.manifest?.id;
  }
  function questionReference(question) {
    return {
      question_id: question.id, reference_version: question.reference_version,
      ...(question.paper_id ? { paper_id: question.paper_id } : { package_id: questionPackageId(question) }),
    };
  }
  function questionKey(question) { return `${question.id}:${question.reference_version || ''}:${question.paper_id || questionPackageId(question) || ''}`; }
  const attemptPaper = attempt => attempt.reference_paper_id || attempt.paper_id || '';
  function allQuestions() {
    const bundle = currentBundle(); const seen = new Set(); const values = [...list(bundle?.practice), ...chapters().flatMap(c => list(c.questions).map(q => ({ chapter_id: c.id, ...q }))), ...list(state.detail?.original_questions)];
    return values.filter(q => { if (!q.id || seen.has(q.id)) return false; seen.add(q.id); return true; });
  }
  const questionOriginKey = question => question.origin === 'ai_generated' ? 'agent' : 'provided';
  function questionSource(question, bank) {
    if (question.question_source?.label) {
      const source = question.question_source;
      const standardLabels = ['试卷原题', '练习原题', '资料原题', 'Agent 变式', 'Agent 编写'];
      return standardLabels.includes(source.label) ? { ...source, label: t(source.label) } : source;
    }
    if (questionOriginKey(question) === 'provided') {
      const source = question.source || {};
      const record = sources().find(item => item.id === question.source_id);
      const label = source.kind === 'exam' || record?.kind === 'exam' ? t('往年试卷') : source.kind === 'homework' || record?.kind === 'exercise' ? t('练习题') : t('资料原题');
      const location = { ...source, source_id: question.source_id, question_label: question.label, position_pending: true };
      return { label, refs: source.file || record?.filename ? [location] : [] };
    }
    const originals = list(question.reference_ids).map(id => bank.get(id)).filter(item => item && questionOriginKey(item) === 'provided');
    return originals.length ? { label: t('Agent 变式'), refs: originals.flatMap(item => questionSource(item, bank).refs || []) }
      : { label: t('Agent 编写'), refs: question.source_refs || [] };
  }
  function questionFocus(question, active, bank) {
    const ids = new Set([...list(question.focus_ids), ...list(question.reference_ids).flatMap(id => list(bank.get(id)?.focus_ids))]);
    const topics = new Set([question.topic_title, ...list(question.reference_ids).map(id => bank.get(id)?.topic_title)].filter(Boolean).map(focusKey));
    return active.filter(item => item.question_ids?.includes(question.id) || ids.has(item.id) || topics.has(focusKey(focusTitle(item))));
  }
  function paperLayout(paper, bank) {
    const sections = [];
    const questions = [];
    for (const section of list(paper?.sections)) {
      const ids = list(section.question_ids).filter(id => bank.has(id));
      if (!ids.length) continue;
      sections.push({ ...section, start: questions.length, count: ids.length });
      questions.push(...ids.map(id => bank.get(id)));
    }
    return { sections, questions };
  }
  function recognizedExams() {
    return list(state.detail?.exam_sources).filter(item => item.id && item.filename);
  }
  async function submitPaper(sampleId) {
    const courseId = state.courseId;
    const sourceIds = [...new Set([...selectedSourceIds(), sampleId])];
    const result = await api('/api/jobs', { course_id: courseId, kind: 'paper', source_ids: sourceIds, settings: { exam_source_id: sampleId } });
    if (state.courseId !== courseId) return;
    await refreshCourse();
    if (state.courseId === courseId) maybeOpenConsent(jobs().find(job => job.id === result.id) || result);
  }
  function paperDuration(seconds) {
    const elapsed = Number(seconds);
    if (seconds == null || !Number.isFinite(elapsed) || elapsed < 0) return '';
    if (elapsed < 60) return msg`${elapsed < 10 ? Number(elapsed.toFixed(2)) : Math.round(elapsed)} 秒`;
    if (elapsed < 3600) return msg`${Math.floor(elapsed / 60)} 分 ${Math.floor(elapsed % 60)} 秒`;
    return msg`${Math.floor(elapsed / 3600)} 小时 ${Math.floor(elapsed % 3600 / 60)} 分`;
  }
  function paperRunCard(current, legacyPaper) {
    const exams = recognizedExams();
    const latestJob = jobs().find(job => job.kind === 'paper');
    const latestBuild = jobs().find(job => job.kind === 'build');
    const displayedJob = current && jobs().find(job => job.id === current.id);
    const olderPaper = (current || legacyPaper) && latestBuild && displayedJob?.settings?.parent_build_id !== latestBuild.id
      && (!displayedJob || displayedJob.created_at < latestBuild.created_at);
    if (!exams.length && !latestJob && !current) return null;
    const status = latestJob && jobStatus(latestJob);
    const active = ['awaiting_authorization', 'waiting_agent', 'queued', 'pending', 'running', 'processing'].includes(status);
    const sampleId = [state.paperSourceId, latestJob?.settings?.exam_source_id, current?.paper?.source_refs?.[0]?.source_id, legacyPaper?.source_refs?.[0]?.source_id]
      .find(id => exams.some(exam => exam.id === id)) || exams[0]?.id;
    const actions = el('div', { class: 'inline-row paper-run-actions' });
    if (exams.length) {
      const selector = el('select', { class: 'scope-select', 'aria-label': t('样卷'), disabled: active, onchange: event => { state.paperSourceId = event.target.value; } },
        ...exams.map(exam => el('option', { value: exam.id, text: exam.filename })));
      selector.value = sampleId;
      const submit = button(current || legacyPaper ? t('重新出卷') : t('生成仿真卷'), event => busy(event.currentTarget, () => submitPaper(selector.value)), 'primary small');
      submit.disabled = active;
      actions.append(field(t('样卷'), selector), submit);
    }
    if (latestJob?.authorization_required && active) actions.append(button(t('授权补充解析'), () => openConsentDialog(latestJob), 'secondary small'));
    if (active) actions.append(cancelJobButton(latestJob));
    const gaps = list(latestJob?.paper_missing).filter(gap => Number(gap.count) > 0);
    const gapSummary = gaps.map(gap => msg`${gap.title}缺 ${gap.count} 题`).join(ui('、', ', '));
    const metrics = current?.metrics || (current && latestJob?.id === current.id ? latestJob.paper_metrics : null);
    const elapsed = paperDuration(metrics?.elapsed_seconds);
    const added = metrics?.added ?? metrics?.generated;
    const stats = [metrics?.reused != null && msg`复用 ${metrics.reused} 题`, added != null && msg`补齐 ${added} 题`, elapsed && msg`用时 ${elapsed}`].filter(Boolean);
    return el('section', { class: 'card practice-paper paper-run', 'aria-label': t('独立出卷') },
      section(t('独立出卷'), t('按所选往年卷原题编排，缺答案或解析时补齐。')),
      olderPaper && el('p', { class: 'action-note', text: t('下方显示的是上次保存的仿真卷。') }),
      actions.children.length > 0 && actions,
      latestJob && el('div', { class: 'paper-run-status', 'aria-live': 'polite' },
        badge(jobLabel(latestJob), ['complete', 'completed'].includes(status) ? 'teal' : ['failed', 'error'].includes(status) ? 'orange' : 'blue'),
        active && jobProgress(latestJob), jobSteps(latestJob),
        gapSummary && !['complete', 'completed'].includes(status) && el('p', { class: 'small-text muted section-spacer', text: gapSummary }),
        jobErrors(latestJob)),
      stats.length > 0 && el('p', { class: 'small-text muted section-spacer', text: stats.join(' · ') }));
  }
  function paperEmpty(bundle) {
    const status = bundle?.mock_exam_status;
    if (recognizedExams().length) return [t('全仿真卷尚未生成'), t('提交整理任务后，会按选中的往年卷原题出卷。')];
    const selected = sources().filter(source => state.sourceSelection.has(source.id) && (source.kind === 'exam' || state.examSources.has(source.id)));
    const pendingFiles = state.files.some(file => state.selectedFiles.has(file.path) && kindFor(file) === 'exam');
    if (status === 'needs_structure') return [t('试卷结构待确认'), t('请选择题型和题号清晰的往年卷。')];
    if (status === 'available') return [t('全仿真卷尚未生成'), t('已识别往年卷，可按原卷题目重新编排。')];
    if (selected.length || pendingFiles) return [t('全仿真卷尚未生成'), t('整理时会识别选中的往年卷，并按原题出卷。')];
    return [t('未识别到往年卷'), t('可在资料页选择往年卷并识别。')];
  }
  const attemptIndexes = new WeakMap();
  function questionAttempts(question) {
    const detail = state.detail;
    if (!detail) return [];
    if (!attemptIndexes.has(detail)) {
      const index = new Map();
      for (const attempt of list(detail.attempts)) {
        const key = `${attemptPaper(attempt)}:${attempt.question_id}`;
        if (!index.has(key)) index.set(key, []);
        index.get(key).push(attempt);
      }
      attemptIndexes.set(detail, index);
    }
    const attempts = attemptIndexes.get(detail).get(`${question.paper_id || ''}:${question.id}`) || [];
    return question.reference_version ? attempts.filter(attempt => attempt.reference_version === question.reference_version) : attempts;
  }
  function alreadyViewed(question) {
    const view = state.detail?.question_views?.[question.id];
    const key = questionKey(question);
    if (state.revealed.has(key) || state.answers.has(key)) return true;
    if (question.reference_version && view?.versions) return !!view.versions[question.reference_version]?.answer_viewed || questionAttempts(question).length > 0;
    if (view && question.reference_version && view.reference_version && view.reference_version !== question.reference_version) return false;
    return !!(view?.answer_viewed || questionAttempts(question).length);
  }
  function safeQuestionText(question) {
    // Keep the original wording. If the stem contains an answer, mark this as a walkthrough.
    return question.question || question.prompt || question.stem || t('题面尚未整理');
  }
  function challengeJobs(question) {
    return jobs().filter(job => {
      const settings = job.settings || {};
      return (job.kind === 'challenge' || settings.action === 'challenge' || settings.review_type === 'answer_challenge' || settings.challenge === true)
        && (settings.question_id === question.id || job.question_id === question.id)
        && (!settings.package_id || settings.package_id === currentBundle()?.manifest?.id);
    });
  }
  function pendingChallenge(question) {
    if (question.paper_id && !questionPackageId(question)) return null;
    const live = challengeJobs(question).find(job => ['awaiting_authorization', 'waiting_agent', 'queued', 'pending', 'running', 'processing'].includes(jobStatus(job)));
    if (live) return live;
    const local = state.challenges.get(question.id);
    if (!local) return null;
    const current = jobs().find(job => job.id === local.id);
    if (current && ['complete', 'completed', 'failed', 'error', 'cancelled'].includes(jobStatus(current))) return null;
    return local;
  }
  function answerProvenance(question) {
    const value = question.answer_origin || (typeof question.answer_provenance === 'object' ? question.answer_provenance?.origin || question.answer_provenance?.type || question.answer_provenance?.source_type : question.answer_provenance);
    if (['source', 'material', 'provided', 'user_provided', 'teacher', 'official', '资料提供'].includes(value)) return { label: t('资料提供'), color: 'teal', source: true };
    if (value === 'agent_rechecked') return { label: t('Agent 重审 · 本次核对结论'), color: 'blue', source: false };
    if (['agent_generated', 'ai_generated', 'agent', 'ai'].includes(value)) return { label: t('Agent 生成 · 非资料原答案'), color: 'orange', source: false };
    if (question.answer_source || question.answer_source_id) return { label: t('资料提供'), color: 'teal', source: true };
    if (questionOriginKey(question) === 'agent') return { label: t('Agent 生成 · 模拟题参考答案'), color: 'orange', source: false };
    return { label: t('答案来源待核对'), color: 'outlined', source: false };
  }
  function answerChallengeCard(question) {
    if (!questionPackageId(question)) return null;
    const pending = pendingChallenge(question); const reason = el('textarea', { placeholder: t('可选：指出哪一步有问题，或给出你认为正确的答案与依据。'), 'aria-label': t('质疑答案的原因（可选）'), value: state.challengeReasons.get(question.id) || '', oninput: event => state.challengeReasons.set(question.id, event.target.value) });
    const body = el('div', { class: 'challenge-form', hidden: true }, el('p', { class: 'small-text muted', text: t('重审会核对现有资料与解题过程。原资料答案和旧作答记录保留，不会被覆盖。') }), reason);
    const submit = button(t('提交答案重审'), event => busy(event.currentTarget, async () => {
      const result = await api('/api/challenge', { course_id: state.courseId, package_id: questionPackageId(question), question_id: question.id, reason: reason.value.trim() });
      state.challenges.set(question.id, result.job || result); state.challengeReasons.delete(question.id);
      toast((result.job || result).authorization_required ? t('答案质疑已保存，授权后开始核对。') : t('答案质疑已提交，等待重审。原资料与历史版本会保留。')); await refreshCourse(); maybeOpenConsent(result.job || result);
    }), 'secondary small'); submit.disabled = !!pending; body.append(submit);
    const toggle = button(pending ? t('答案待重审') : t('质疑答案'), () => { body.hidden = !body.hidden; if (!body.hidden) reason.focus(); }, 'secondary small');
    return el('div', { class: 'answer-challenge' }, el('div', { class: 'inline-row space-between' }, el('span', { class: 'subtle', text: t('对参考答案或推导过程有疑问，可以提出核对。') }), toggle), body);
  }
  function answerVersionCard(question) {
    const oldAttempts = list(state.detail?.attempts).filter(attempt => attempt.question_id === question.id && attemptPaper(attempt) === (question.paper_id || '') && question.reference_version && attempt.reference_version !== question.reference_version);
    const history = list(question.answer_reviews || question.answer_history || question.reference_history || question.revisions);
    const revision = state.answerRevisions.get(question.id); const reviewed = challengeJobs(question).filter(job => ['complete', 'completed'].includes(jobStatus(job)));
    const details = el('details', { class: 'answer-versions' }, el('summary', { text: t('本次答案版本与历史说明') }),
      el('p', { class: 'small-text muted', text: question.reference_version ? msg`当前答案版本：${String(question.reference_version).slice(0, 12)}。判分与已看解析记录按这个版本保存。` : t('当前为资料中的参考版本，后续核对将保留原资料与已有作答记录。') }),
      el('p', { class: 'action-note', text: t('题目来自用户资料与“答案由谁提供”分别标记。Agent 补充或重审的答案只更新复习包中的核对版本，不覆写原资料。') }));
    if (revision) details.append(el('p', { class: 'small-text muted', text: msg`本次会话检测到版本更新：${String(revision.previous).slice(0, 8)} → ${String(revision.current).slice(0, 8)}，${dateLabel(revision.at)}。` }));
    if (oldAttempts.length) details.append(el('p', { class: 'small-text muted', text: msg`保留 ${oldAttempts.length} 次旧版本作答，未直接计作本版本的独立通过。` }));
    if (reviewed.length) details.append(el('p', { class: 'small-text muted', text: msg`已完成 ${reviewed.length} 次答案重审，最近一次：${dateLabel(reviewed[0].updated_at || reviewed[0].completed_at)}。` }));
    if (question.answer_review) details.append(el('p', { class: 'small-text muted', text: msg`本次重审：${question.answer_review.decision === 'revise' ? t('已修订参考答案与解析') : t('已核对并保留参考答案')} · ${dateLabel(question.answer_review.reviewed_at)}` }), markdown(question.answer_review.reason), refs(question.answer_review.source_refs, `review:${questionKey(question)}`));
    if (history.length) details.append(el('ul', { class: 'version-history' }, ...history.map((item, index) => {
      if (typeof item === 'string') return el('li', { text: item });
      const row = el('li', {}, el('span', { text: [item.title || (item.decision === 'revise' ? t('修订参考答案') : item.decision === 'keep' ? t('保留答案并记录核对说明') : item.note || t('历史核对版本')), item.reference_version && String(item.reference_version).slice(0, 12), (item.reviewed_at || item.at) && dateLabel(item.reviewed_at || item.at)].filter(Boolean).join(' · ') }), item.reason && markdown(item.reason));
      if (item.previous_answer != null || item.answer != null) row.append(el('details', { class: 'section-spacer' }, el('summary', { text: t('查看这次重审前后的参考答案') }), el('div', { class: 'solution' }, el('h4', { text: t('重审前版本') }), markdown(item.previous_answer ?? t('未记录')), el('h4', { class: 'section-spacer', text: t('本次核对版本') }), markdown(item.answer ?? t('未记录')), refs(item.source_refs, `history:${questionKey(question)}:${item.reference_version || index}`))));
      return row;
    })));
    return details;
  }
  function practicePage() {
    const questions = allQuestions(); const courseChapters = chapters(); const bundle = currentBundle();
    const bank = new Map(questions.map(question => [question.id, question]));
    const active = allFocus().filter(item => ['exam', 'user', 'agent'].includes(focusType(item)));
    const focusByQuestion = new Map(questions.map(question => [question.id, questionFocus(question, active, bank)]));
    const currentPaper = state.detail?.paper?.id ? state.detail.paper : null;
    const paperSheet = currentPaper?.paper || bundle?.mock_exam;
    const paperBank = currentPaper ? new Map(list(currentPaper.questions).map(question => [question.id, { ...question, paper_id: currentPaper.id }])) : bank;
    const paper = paperLayout(paperSheet, paperBank);
    const groups = {
      provided: questions.filter(q => questionOriginKey(q) === 'provided'),
      agent: questions.filter(q => questionOriginKey(q) === 'agent'),
      key: questions.filter(q => questionOriginKey(q) === 'agent' && focusByQuestion.get(q.id).length),
      paper: paper.questions,
    };
    if (!state.practiceScopes[state.practiceOrigin]) {
      const scope = state.practiceScopes.provided;
      state.practiceOrigin = groups.provided.some(q => scope.chapter === 'all' || q.chapter_id === scope.chapter || q.chapter === scope.chapter) || !groups.agent.length ? 'provided' : 'agent';
    }
    const tab = state.practiceOrigin;
    const scope = state.practiceScopes[tab];
    const originQuestions = groups[tab];
    let filtered = tab === 'paper' || scope.chapter === 'all' ? originQuestions : originQuestions.filter(q => q.chapter_id === scope.chapter || q.chapter === scope.chapter);
    if (scope.mistakesOnly) filtered = filtered.filter(q => questionAttempts(q).some(a => ['wrong', 'unsure', 'review_required', 'incorrect'].includes(a.result || a.status)));
    const tabs = el('div', { class: 'practice-tabs', role: 'tablist', 'aria-label': t('练习题组') }, ...practiceTabs.map(([origin, title], index) => {
      function show(target) { state.practiceOrigin = target; render(); $(`#practice-tab-${target}`)?.focus(); }
      return el('button', { id: `practice-tab-${origin}`, type: 'button', role: 'tab', tabindex: tab === origin ? 0 : -1,
        class: `practice-tab${tab === origin ? ' active' : ''}`, 'aria-selected': String(tab === origin), 'aria-controls': 'practice-content', onclick: () => show(origin),
        onkeydown: event => {
          const next = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: practiceTabs.length - 1 }[event.key];
          if (next === undefined) return;
          event.preventDefault(); show(practiceTabs[(next + practiceTabs.length) % practiceTabs.length][0]);
        },
      }, t(title), el('span', { text: groups[origin].length }));
    }));
    const filter = el('select', { class: 'scope-select', 'aria-label': t('按章节筛选当前来源的题目'), onchange: e => { scope.chapter = e.target.value; render(); } }, el('option', { value: 'all', text: msg`全部章节（${originQuestions.length} 题）` }), ...courseChapters.map(c => el('option', { value: c.id, text: c.title }))); filter.value = scope.chapter;
    const toolbar = el('div', { class: 'practice-filter-row' }, filter, el('button', { type: 'button', class: `filter-chip${scope.mistakesOnly ? ' active' : ''}`, 'aria-pressed': String(scope.mistakesOnly), onclick: () => { scope.mistakesOnly = !scope.mistakesOnly; render(); }, text: t('错题与待评阅') }));
    const paperRun = tab === 'paper' ? paperRunCard(currentPaper, bundle?.mock_exam) : null;
    const page = el('div', {}, heading(t('练习与解析')), (tab !== 'paper' || !paperRun) && previewRibbon(), tabs, tab === 'paper' ? paperRun : toolbar);
    const panelProps = { id: 'practice-content', role: 'tabpanel', 'aria-labelledby': `practice-tab-${tab}` };
    if (!filtered.length) {
      const [title, description] = tab === 'paper' ? paperEmpty(bundle) : scope.mistakesOnly ? [t('暂无错题或待评阅题'), ''] : {
        provided: [t('暂无原题'), t('导入往年试卷或练习题。')],
        agent: [t('模拟题库为空'), t('整理资料后生成模拟题。')],
        key: [t('暂无重点模拟题'), t('题目须关联已确认的教师或用户重点。')],
      }[tab];
      const action = tab === 'paper' ? !recognizedExams().length && button(t('去资料页添加往年卷'), () => navigate('materials'), 'primary') : !scope.mistakesOnly && button(tab === 'key' ? t('查看重点') : t('查看资料'), () => navigate(tab === 'key' ? 'focus' : 'materials'), 'secondary');
      page.append(el('div', { ...panelProps, class: 'card' }, empty(title, description, action, 'practice')));
      return page;
    }
    const panel = el('div', { ...panelProps, class: 'practice-question-list' });
    const drawQuestion = (question, index, paperSection = null) => questionCard(question, {
      number: index + 1, paperSection, source: questionSource(question, bank),
      focus: question.paper_id ? questionFocus(question, active, bank) : focusByQuestion.get(question.id) || [],
    });
    if (tab === 'paper') {
      const sectionSelect = el('select', { class: 'scope-select', 'aria-label': t('跳转到试卷分区'), onchange: event => {
        const number = event.target.value;
        if (number) $(`#practice-section-${number}`)?.scrollIntoView({ block: 'start' });
        event.target.value = '';
      } }, el('option', { value: '', text: t('跳转到试卷分区') }), ...paper.sections.map((item, index) => el('option', { value: index + 1, text: msg`${item.title} · ${item.count} 题${item.points != null ? msg` · ${item.points} 分` : ''}` })));
      const amount = msg`${paper.questions.length} 题${paperSheet.total_points != null ? msg` · ${paperSheet.total_points} 分` : ''}`;
      page.append(el('section', { class: 'card practice-paper' }, section(paperSheet.title, amount, sectionSelect), refs(paperSheet.source_refs, `paper:${currentPaper?.id || bundle?.manifest?.id}`)));
      for (const [index, part] of paper.sections.entries()) {
        const partQuestions = paper.questions.slice(part.start, part.start + part.count);
        panel.append(el('section', { id: `practice-section-${index + 1}`, class: 'practice-section', 'aria-labelledby': `practice-section-title-${index + 1}` },
          el('div', { class: 'practice-section-heading' }, el('h2', { id: `practice-section-title-${index + 1}`, text: part.title }), el('span', { text: msg`${part.count} 题${part.points != null ? msg` · ${part.points} 分` : ''}` })),
          ...partQuestions.map((question, offset) => drawQuestion(question, part.start + offset, part))));
      }
    } else {
      panel.append(...filtered.map((question, index) => drawQuestion(question, index)));
    }
    page.append(panel); return page;
  }

  function latestAttempt(question) {
    const attempts = questionAttempts(question);
    return state.answers.get(questionKey(question)) || attempts[attempts.length - 1];
  }
  function answerStatus(latest, leaked) {
    const result = latest?.result || latest?.status;
    if (!latest) return t('已查看解析');
    if (['unsure', 'review_required', 'pending_review'].includes(result)) return latest.reference_paper_id && !latest.review_job ? t('作答已保存 · 参照解析自评') : t('作答待评阅');
    if (['wrong', 'incorrect'].includes(result)) return t('作答有误');
    if (['right', 'correct', 'passed'].includes(result)) return latest.independent === false || leaked ? t('辅助作答通过') : t('独立作答通过');
    return t('作答已保存');
  }
  function loadAnswerReference(question, key) {
    const loads = state.answerLoads;
    if (!loads.has(key)) {
      const request = api('/api/reveal', { course_id: state.courseId, ...questionReference(question) }).then(result => {
        if (state.answerLoads !== loads) return;
        state.revealed.set(key, result);
        refreshCourse({ quiet: true });
      }).finally(() => loads.delete(key));
      loads.set(key, request);
    }
    return loads.get(key);
  }
  function questionCard(question, { number, paperSection, source, focus }) {
    const key = questionKey(question); const latest = latestAttempt(question); const viewed = alreadyViewed(question);
    const leaked = question.answer_visible_in_stem === true || typeof question.answer_visible_in_stem !== 'boolean' && (/(?:\([A-Fa-f]\)|\[[A-Fa-f]\]|（[A-Fa-f]）|【[A-Fa-f]】)/.test(plain(question.question)) || /(?:参考答案|正确答案|答案)\s*[:：]\s*\S/.test(plain(question.question)));
    const status = el('span', { class: 'badge outlined', hidden: !latest && !viewed, text: latest || viewed ? answerStatus(latest, leaked) : '' });
    const top = el('div', { class: 'question-topline' }, el('div', { class: 'inline-row' }, badge(question.type === 'choice' || list(question.options).length ? t('选择题') : question.type === 'true_false' ? t('判断题') : question.type === 'fill_blank' ? t('填空题') : t('开放题'), 'outlined'), ...focus.map(item => badge(t(focusTypes[focusType(item)].short), focusType(item))), status),
      el('span', { class: 'question-number', text: msg`第 ${number} 题${paperSection && question.points != null ? msg` · ${question.points} 分` : ''}` }));
    const pendingReview = pendingChallenge(question);
    const sourceRefs = list(source.refs).map(ref => ({ ...ref, position_pending: true }));
    const stem = el('div', { class: 'question-stem' }, markdown(safeQuestionText(question)));
    const practiceNote = question.practice_note?.split(/(?<=。)\s+/u).map(systemText).join(' ') || (question.requires_original_page ? t('本题需要参照来源页的图表或共用材料。') : t('题干已含答案，按讲解题记录。'));
    const card = el('article', { class: 'card question-card', 'data-practice-question': question.id, 'aria-label': msg`第 ${number} 题`, tabindex: -1 }, top, el('div', { class: 'question-source' }, el('strong', { text: msg`题目出处：${source.label}` }), sourceRefs.length ? refs(sourceRefs, `question:${key}`) : questionOriginKey(question) === 'provided' && el('span', { class: 'subtle', text: t(' · 位置待核对') })), (leaked || question.requires_original_page) && notice(practiceNote, 'warning'), question.answer_status === 'needs_review' && notice(t('资料答案有疑点，待复核。'), 'warning'), state.answerRevisions.has(question.id) && notice(t('答案已更新，请重新查看解析。'), 'warning'), pendingReview && notice(pendingReview.authorization_required ? t('答案重审等待授权。') : t('答案待重审。'), 'warning'), stem);
    const checks = list(question.review_details);
    const answerMessages = new Set(checks.filter(item => item.scope === 'answer').map(item => item.message));
    const sourceNotes = reviewNotes(list(question.review_notes).filter(note => !answerMessages.has(note)),
      checks.filter(item => item.scope !== 'answer'));
    if (sourceNotes) card.append(sourceNotes);
    const form = el('form'); let getResponse;
    const draft = state.answerDrafts.get(key) || {};
    function saveDraft(changes) { Object.assign(draft, changes); state.answerDrafts.set(key, draft); }
    if (list(question.options).length) {
      const opts = list(question.options); const optionBox = el('div', { class: 'question-options' });
      opts.forEach((option, index) => {
        const text = typeof option === 'string' ? option : option.text || option.label || option.value || plain(option); const letter = /^[A-H][.、．:：)）\s]/.test(text) ? text.charAt(0) : String.fromCharCode(65 + index);
        const radio = el('input', { type: 'radio', name: 'response', value: letter, checked: draft.response === letter, required: true, onchange: () => saveDraft({ response: letter }) });
        const prefix = text.match(/^[A-H][.、．:：)）\s]+/);
        optionBox.append(el('label', { class: 'question-option' }, radio, el('span', {}, el('span', { translate: 'no', text: prefix?.[0] || `${letter}. ` }), inline(el('span'), prefix ? text.slice(prefix[0].length) : text))));
      }); form.append(optionBox); getResponse = () => form.querySelector('input[name=response]:checked')?.value || '';
    } else if (question.type === 'true_false') {
      const select = el('select', { 'aria-label': t('选择判断结果'), required: true, onchange: event => saveDraft({ response: event.target.value }) }, el('option', { value: '', text: t('请选择判断结果') }), el('option', { value: '正确', text: t('正确') }), el('option', { value: '错误', text: t('错误') })); select.value = draft.response || '';
      form.append(el('div', { class: 'section-spacer' }, select)); getResponse = () => select.value;
    } else { const answer = el('textarea', { class: 'answer-area', placeholder: t('输入答案'), 'aria-label': t('我的作答'), value: draft.response || '', required: true, oninput: event => saveDraft({ response: event.target.value }) }); form.append(answer); getResponse = () => answer.value.trim(); }
    const hint = el('input', { type: 'checkbox', checked: viewed || leaked || draft.usedHint, onchange: event => saveDraft({ usedHint: event.target.checked }) });
    const submit = el('button', { type: 'submit', class: 'button primary small', text: leaked ? t('保存作答记录') : t('提交作答') });
    const summary = el('summary', {}, el('span', { class: 'answer-show-label', text: t('查看答案与解析') }), el('span', { class: 'answer-hide-label', text: t('隐藏答案与解析') }));
    const body = el('div', { class: 'answer-dropdown-content' });
    const openAnswers = state.openAnswers;
    const disclosure = el('details', { class: 'answer-dropdown', 'data-answer-key': key, open: openAnswers.has(key) }, summary, body);
    function markCard(attempt) {
      status.textContent = answerStatus(attempt, leaked); status.hidden = false;
      hint.checked = true;
      hint.nextSibling.textContent = t('此前已查看过解析');
    }
    async function showExplanation() {
      if (!latestAttempt(question) && !state.revealed.has(key)) {
        body.replaceChildren(el('p', { class: 'small-text muted', role: 'status', text: t('正在读取答案与解析…') }));
        try {
          await loadAnswerReference(question, key);
        } catch (error) {
          if (disclosure.isConnected && disclosure.open) body.replaceChildren(notice(error.message || plain(error), 'error'), button(t('重试'), showExplanation, 'secondary small'));
          return;
        }
      }
      if (!disclosure.isConnected || openAnswers !== state.openAnswers) return;
      markCard(latestAttempt(question));
      if (disclosure.open) body.replaceChildren(answerExplanationPanel(question, leaked));
    }
    disclosure.addEventListener('toggle', () => {
      if (!disclosure.isConnected) return;
      if (disclosure.open) {
        openAnswers.add(key);
        showExplanation();
      } else openAnswers.delete(key);
    });
    stem.addEventListener('click', event => {
      if (event.target instanceof Element && event.target.closest('a, button, input, summary') || window.getSelection()?.toString()) return;
      disclosure.open = true;
    });
    form.append(el('div', { class: 'question-actions' }, el('label', { class: 'hint-check' }, hint, viewed ? t('此前已查看过参考解析') : leaked ? t('题干已含答案，按讲解题记录') : t('这次借助了提示 / 资料')), submit));
    form.addEventListener('submit', e => { e.preventDefault(); busy(submit, async () => {
      const response = getResponse(); if (!response) throw new Error(t('请先写下答案或选择一个选项。'));
      const courseId = state.courseId;
      const result = await api('/api/answer', { course_id: courseId, ...questionReference(question), response, used_hint: hint.checked || alreadyViewed(question) || leaked });
      if (state.courseId !== courseId || openAnswers !== state.openAnswers) return;
      state.answers.set(key, result); markCard(result);
      if (state.page === 'practice') {
        const visible = disclosure.isConnected ? disclosure : $(`.answer-dropdown[data-answer-key="${CSS.escape(key)}"]`);
        if (visible) {
          openAnswers.add(key);
          if (visible === disclosure && visible.open) showExplanation();
          visible.open = true;
          visible.querySelector('summary').scrollIntoView({ block: 'nearest' });
        }
      }
      refreshCourse({ quiet: true });
    }); });
    card.append(form, disclosure);
    return card;
  }
  function originalAnswerPanel(answer) {
    return el('details', { class: 'source-answer-original' }, el('summary', { text: ui('核对资料原文', 'Check the original answer') }),
      el('div', { translate: 'no' }, markdown(answer)));
  }
  function answerExplanationPanel(question, leaked) {
      const latest = latestAttempt(question);
      const full = { ...question, ...(state.revealed.get(questionKey(question)) || {}), ...(latest?.reference || {}) }; const feedback = latest?.feedback || {}; const result = latest?.result || latest?.status;
      const reviewing = ['unsure', 'review_required', 'pending_review'].includes(result); const wrong = ['wrong', 'incorrect'].includes(result);
      const panel = el('section', { class: `answer-panel${reviewing ? ' review' : wrong ? ' wrong' : ''}`, 'data-question-id': question.id, tabindex: -1 }, el('strong', { class: 'feedback-title', text: answerStatus(latest, leaked) }));
      if (latest?.response) panel.append(el('p', { class: 'small-text muted', text: msg`你的作答：${latest.response}` }));
      if (feedback.reason || feedback.message) panel.append(markdown(systemText(feedback.reason || feedback.message)));
      const reviewJob = latest?.review_job && (jobs().find(job => job.id === latest.review_job.id) || latest.review_job);
      if (reviewJob?.authorization_required) panel.append(button(t('授权评阅'), () => openConsentDialog(reviewJob), 'secondary small'));
      const reference = full.answer ?? full.reference_answer ?? feedback.reference_answer ?? feedback.answer; const provenance = answerProvenance(full);
      if (full.original_reference_answer != null && plain(full.original_reference_answer) && plain(full.original_reference_answer) !== plain(reference)) {
        const originalFromSource = full.original_reference_origin === 'source' || full.original_answer_origin === 'source' || !!(full.answer_source || full.answer_source_id);
        panel.append(el('div', { class: 'inline-row section-spacer' }, el('h4', { text: originalFromSource ? t('资料提供的原始答案') : t('原先的参考答案') }), badge(originalFromSource ? t('资料提供 · 原样留存') : t('历史版本 · 原样留存'), originalFromSource ? 'teal' : 'outlined')), markdown(full.original_reference_answer));
        if (window.workbenchStudyLanguage.needsTranslation(plain(full.original_reference_answer), window.workbenchI18n.locale)) {
          panel.append(originalAnswerPanel(full.original_reference_answer));
        }
      }
      if (reference != null && plain(reference)) {
        panel.append(el('div', { class: 'inline-row section-spacer' }, el('h4', { text: full.original_reference_answer && !provenance.source ? t('本次核对参考答案') : t('参考答案') }), badge(provenance.label, provenance.color)), markdown(reference));
        if (provenance.source && window.workbenchStudyLanguage.needsTranslation(plain(reference), window.workbenchI18n.locale)) {
          panel.append(originalAnswerPanel(reference));
        }
        if (full.answer_source) panel.append(refs([full.answer_source], `answer:${questionKey(question)}:source`));
      }
      if (list(full.answer_source_refs).length) panel.append(el('h4', { class: 'section-spacer', text: full.answer_basis === 'source_answer' ? t('资料答案出处') : t('答案依据 · 本课程资料') }), refs(full.answer_source_refs, `answer:${questionKey(question)}:basis`));
      if (full.answer_reference_precision === 'chapter') panel.append(notice(t('当前为章节级资料出处，具体知识位置仍需核对。'), 'info'));
      if (['needs_support', 'pending_generation'].includes(full.answer_status) || full.answer_basis === 'insufficient_material') panel.append(notice(t('参考答案依据不足，尚未确认。'), 'warning'));
      if (full.explanation || feedback.explanation) panel.append(el('div', { class: 'inline-row section-spacer' }, el('h4', { text: t('解题思路') }), badge(full.explanation_origin === 'source' ? t('资料提供') : t('Agent 整理'), full.explanation_origin === 'source' ? 'teal' : 'outlined')), markdown(full.explanation || feedback.explanation));
      const answerChecks = reviewNotes([], list(full.review_details).filter(item => item.scope === 'answer'));
      if (answerChecks) panel.append(answerChecks);
      if (full.answer_status === 'needs_review' && full.candidate_answer != null) panel.append(el('details', { class: 'candidate-answer section-spacer' }, el('summary', { text: t('查看 Agent 候选疑点（待核对，尚未采纳）') }), el('div', { class: 'solution' }, notice(t('资料答案仍优先保留。以下仅为 Agent 提出的候选答案，不是已确认的正确答案。'), 'warning'), markdown(full.candidate_answer), full.candidate_explanation && markdown(full.candidate_explanation))));
      if (!reference && !full.explanation && !['needs_support', 'pending_generation'].includes(full.answer_status) && full.answer_basis !== 'insufficient_material') panel.append(el('p', { class: 'small-text muted', text: t('暂无可核对的参考解析。') }));
      const challenge = answerChallengeCard(full); if (challenge) panel.append(challenge);
      panel.append(answerVersionCard(full));
      return panel;
  }

  function recordsPage() {
    const attempts = list(state.detail.attempts).slice().reverse(); const read = chapters().filter(c => hasRead(c.id)); const responses = list(state.detail.responses).slice().reverse(); const notes = list(state.detail.notes).slice().reverse();
    const history = el('section', { class: 'card' }, section(t('练习与学习记录'), ''));
    if (attempts.length || read.length) {
      read.forEach(chapter => history.append(el('div', { class: 'record-row' }, el('span', { class: 'record-dot' }), el('div', { class: 'record-body' }, el('h4', { text: chapter.title }), el('p', { text: t(progressLabels[progressFor(chapter.id).status]) || t('已读') })), el('time', { text: dateLabel(progressFor(chapter.id).at) }))));
      attempts.slice(0, 30).forEach(attempt => { const question = allQuestions().find(q => q.id === attempt.question_id); const result = attempt.result || attempt.status; const title = ({ right: t('答案核对通过'), correct: t('答案核对通过'), wrong: t('需要回看与练习'), incorrect: t('需要回看与练习'), unsure: t('开放题 · 等待评阅'), review_required: t('开放题 · 等待评阅') }[result] || t('作答已保存')); history.append(el('div', { class: 'record-row' }, el('span', { class: 'record-dot' }), el('div', { class: 'record-body' }, el('h4', { text: title }), el('p', { text: plain(question?.question || attempt.question_id).slice(0, 110) }), el('p', { text: msg`你的作答：${plain(attempt.response).slice(0, 160)}` }), badge(attempt.independent ? t('独立作答') : t('借助提示 / 看过解析'), attempt.independent ? 'teal' : '')), el('time', { text: dateLabel(attempt.at || attempt.created_at) }))); });
    } else history.append(empty(t('暂无学习记录'), '', button(t('去学习章节'), () => navigate('chapters'), 'ghost small'), 'records'));
    const exportCard = el('section', { class: 'card' }, section(t('导出复习包'), t('包含重点、讲解、练习和记录')), el('div', { class: 'section-spacer' }, button(t('导出课程复习包'), e => busy(e.currentTarget, async () => { state.exportResult = await api('/api/export', { course_id: state.courseId, package_id: currentBundle()?.manifest?.id }); toast(t('复习资料已经导出。')); render(); }), 'primary', 'download')));
    if (state.exportResult) {
      const output = state.exportResult; const files = output.files || output.file_paths || [];
      exportCard.append(el('div', { class: 'export-result section-spacer' }, el('strong', { text: t('导出完成') }), el('p', { class: 'section-spacer', text: output.directory || t('文件已保存到本地课程空间') }), el('ul', {}, ...(Array.isArray(files) ? files : Object.keys(files)).map(file => el('li', { text: typeof file === 'string' ? file : file.name || file.path || plain(file) }))), output.download_url && button(t('下载压缩包'), e => busy(e.currentTarget, () => downloadExport(output.download_url)), 'secondary small', 'download')));
    }
    const answerCard = el('section', { class: 'card notes-list' }, section(t('已完成的答疑'), msg`${responses.length} 条`));
    if (responses.length) answerCard.append(...responses.slice(0, 12).map(response => el('details', { class: 'section-spacer' }, el('summary', { text: response.request || (response.kind === 'review' ? t('开放题作答评阅') : t('课程答疑')) }), el('div', { class: 'solution' }, markdown(response.text || response.answer || response.response), el('p', { class: 'subtle', text: dateLabel(response.at) })))));
    else answerCard.append(el('p', { class: 'small-text muted', text: t('暂无答疑。') }));
    const noteCard = el('section', { class: 'card notes-list' }, section(t('学习笔记'), ''));
    if (notes.length) noteCard.append(...notes.slice(0, 10).map(note => el('div', { class: 'record-row' }, el('span', { class: 'record-dot' }), el('div', { class: 'record-body' }, markdown(typeof note === 'string' ? note : note.text || note.content || note.summary || note.note || note.title || t('学习记录'))), typeof note === 'object' && el('time', { text: dateLabel(note.at || note.created_at) }))));
    else noteCard.append(el('p', { class: 'small-text muted', text: t('暂无笔记。') }));
    return el('div', {}, heading(t('学习记录与导出'), ''), el('div', { class: 'grid-two' }, el('div', { class: 'stack' }, history, answerCard), el('div', { class: 'stack' }, exportCard, noteCard)));
  }
  async function downloadExport(path) {
    const parsed = new URL(path, location.origin); if (parsed.origin !== location.origin) throw new Error(t('下载地址不属于当前本地工作台。'));
    const response = await fetch(parsed.href, { headers: { 'X-Session-Token': state.token }, credentials: 'same-origin' }); if (!response.ok) throw new Error(t('压缩包下载未完成，请重新导出后再试。'));
    const link = document.createElement('a'); const blob = URL.createObjectURL(await response.blob()); link.href = blob; link.download = msg`${currentCourse().name || t('课程')}_复习资料.zip`; document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(blob), 10000);
  }
  let searchSequence = 0;
  async function searchCourse(input) {
    const query = input.trim();
    if (!query || !state.courseId) return;
    const request = ++searchSequence, courseId = state.courseId, packageId = currentBundle()?.manifest?.id;
    const current = () => state.courseId === courseId && searchSequence === request && $('#global-search').value.trim() === query;
    const lookup = async q => {
      const result = await api(url('/api/search', { q, package_id: packageId }));
      return list(result.results || result);
    };
    let results = await lookup(query);
    if (!current()) return;
    if (!results.length) {
      const other = /[\u3400-\u9fff\uf900-\ufaff]/u.test(query) ? 'en' : 'zh-CN';
      try {
        let equivalent = studyReader.sourceFor(query);
        if (!equivalent && window.workbenchStudyLanguage.needsTranslation(query, other)) {
          const translated = await api('/api/study-translation', { course_id: courseId, locale: other, texts: [query] });
          equivalent = translated.translations?.[0]?.trim();
        }
        if (current() && equivalent && equivalent.toLowerCase() !== query.toLowerCase()) results = await lookup(equivalent);
      } catch { /* A missing translator does not prevent searching the course in its source language. */ }
    }
    if (!current()) return;
    state.search = query; state.searchResults = results; render();
  }
  function searchPage() {
    const results = state.searchResults || [];
    return el('div', {}, heading(msg`搜索「${state.search}」`, msg`在这门课程中找到 ${results.length} 条相关内容`, [button(t('返回课程'), () => navigate(state.page), 'secondary small')]), results.length ? el('div', { class: 'search-results' }, ...results.map(result => el('button', { class: 'search-result', type: 'button', onclick: () => {
      if (result.chapter_id) navigate('chapters', result.chapter_id);
      else if (result.type === 'focus' || result.kind === 'focus') navigate('focus');
      else if (result.question_id || result.type === 'question') {
        const question = allQuestions().find(q => q.id === (result.question_id || result.id));
        if (question) jumpToPracticeQuestion(question);
      }
      else navigate('chapters');
    } }, el('h3', { text: result.title || result.chapter_title || result.filename || t('相关课程内容') }), el('p', { text: result.snippet || result.excerpt || result.text || result.content || '' }), el('small', { text: [result.type || result.kind, result.source || result.filename, result.page && msg`第 ${result.page} 页`].filter(Boolean).join(' · ') })))) : el('div', { class: 'card' }, empty(t('暂时没有找到匹配内容'), t('试试更短的知识点名称，或确认相关资料已经导入并完成整理。'), null, 'search')));
  }

  function openConsentDialog(job) {
    if (!job?.id) return;
    state.consentJob = job;
    const scope = job.authorization || {};
    $('#consent-error').textContent = '';
    $('#consent-scope').replaceChildren(el('strong', { text: scope.course_name || currentCourse().name }), el('p', { text: msg`本次选中 ${scope.source_count ?? list(job.input_sources).length} 份资料及整理所需的学习记录。` }), el('ul', {}, ...list(scope.source_names || list(job.input_sources).map(source => source.filename)).map(name => el('li', { text: typeof name === 'string' ? name : plain(name) }))));
    if (!$('#consent-dialog').open) $('#consent-dialog').showModal();
  }
  function maybeOpenConsent(job) { if (job?.authorization_required) openConsentDialog(job); }
  function openRevokeConsentDialog() {
    state.revokeCourseId = state.courseId;
    $('#revoke-consent-error').textContent = '';
    $('#revoke-consent-description').textContent = msg`撤销「${currentCourse().name}」的资料处理授权。已有本地成果保留，正在运行的后续模型处理会停止。`;
    $('#revoke-consent-dialog').showModal();
  }
  $('#consent-later').addEventListener('click', () => { $('#consent-dialog').close(); state.consentJob = null; });
  $('#consent-dialog').addEventListener('cancel', () => { state.consentJob = null; });
  $('#consent-allow').addEventListener('click', async event => {
    const job = state.consentJob; if (!job) return;
    event.currentTarget.disabled = true;
    try { await api('/api/consent', { course_id: job.course_id || state.courseId, job_id: job.id, allow: true }); $('#consent-dialog').close(); state.consentJob = null; toast(t('已允许处理本课程这些资料，自动 Agent 可以接单。')); await refreshCourse(); }
    catch (error) { $('#consent-error').textContent = error.message || plain(error); }
    finally { event.currentTarget.disabled = false; }
  });
  $('#revoke-consent-cancel').addEventListener('click', () => $('#revoke-consent-dialog').close());
  $('#revoke-consent-confirm').addEventListener('click', async event => {
    event.currentTarget.disabled = true;
    try { await api('/api/consent', { course_id: state.revokeCourseId, allow: false }); $('#revoke-consent-dialog').close(); toast(t('本课程授权已撤销，已生成资料继续保留。')); await refreshCourse(); }
    catch (error) { $('#revoke-consent-error').textContent = error.message || plain(error); }
    finally { event.currentTarget.disabled = false; }
  });

  function openCourseDialog() { $('#course-form-error').textContent = ''; $('#course-dialog').showModal(); setTimeout(() => $('#new-course-name').focus(), 50); }
  $('#sidebar-toggle').addEventListener('click', () => { toggleFold('sidebar'); syncSidebar(); });
  syncSidebar();
  $('#new-course').addEventListener('click', openCourseDialog);
  $('#close-dialog').addEventListener('click', () => $('#course-dialog').close());
  $('#cancel-course').addEventListener('click', () => $('#course-dialog').close());
  $('#course-dialog').addEventListener('click', e => { if (e.target === $('#course-dialog')) { const rect = e.target.getBoundingClientRect(); if (e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom) e.target.close(); } });
  $('#course-form').addEventListener('submit', async e => {
    e.preventDefault(); const form = e.currentTarget; const data = new FormData(form); const submit = form.querySelector('[type=submit]');
    if (+data.get('passing_score') > +data.get('score_max')) { $('#course-form-error').textContent = t('及格线不能超过卷面满分。'); return; }
    submit.disabled = true;
    try {
      const created = await api('/api/courses', { name: data.get('name').trim(), mode: data.get('mode'), score_max: +data.get('score_max'), passing_score: +data.get('passing_score') });
      const course = created.course || created; state.courses = list(await api('/api/courses')); $('#course-dialog').close(); form.reset(); state.page = 'materials'; await chooseCourse(course.id); toast(t('课程已创建，可以添加学习资料了。'));
    } catch (error) { $('#course-form-error').textContent = error.message || plain(error); } finally { submit.disabled = false; }
  });
  $('#course-select').addEventListener('change', e => chooseCourse(e.target.value).catch(report));
  $('#refresh-button').addEventListener('click', e => busy(e.currentTarget, () => refreshCourse()));
  $('#language-toggle').addEventListener('click', () => {
    window.workbenchDictation?.cancel();
    window.workbenchI18n.setLanguage(window.workbenchI18n.locale === 'en' ? 'zh-CN' : 'en');
    showShortcutNotice();
    window.workbenchDictation?.refreshLabels();
    setConnection(connectionKey);
    render();
  });
  $('#search-form').addEventListener('submit', e => { e.preventDefault(); searchCourse($('#global-search').value).catch(report); });
  $('.brand').addEventListener('click', e => { e.preventDefault(); navigate('overview'); });
  window.addEventListener('focus', () => { if (state.detail) refreshCourse({ quiet: true }); });
  document.addEventListener('focusout', () => {
    if (state.needsRender) setTimeout(() => { if (state.needsRender && !editingText()) render(); }, 150);
  });

  async function initialize() {
    if (!state.token) { render(); setConnection('需要从本地启动器重新打开'); return; }
    try {
      const results = await Promise.allSettled([api('/api/courses'), api('/api/defaults')]);
      if (results[0].status === 'rejected') throw results[0].reason;
      state.courses = list(results[0].value);
      if (results[1].status === 'fulfilled') state.defaults = results[1].value || {};
      state.materialPath = state.defaults.material_directory || '';
      const available = state.courses.filter(course => !course.error);
      const requested = launchParams.get('course');
      if (available.some(course => course.id === requested)) state.courseId = requested;
      else if (!available.some(course => course.id === state.courseId)) state.courseId = available.find(course => course.id === state.defaults.course_id)?.id || available[0]?.id || '';
      const page = launchParams.get('page');
      if (modules.some(([id]) => id === page)) state.page = page;
      setConnection('已连接 · 学习记录保存在本地');
      if (state.courseId) {
        await chooseCourse(state.courseId, { launchChapter: state.page === 'chapters' ? launchParams.get('chapter') : null });
        const practice = launchParams.get('practice');
        if (state.page === 'practice' && practiceTabs.some(([id]) => id === practice)) { state.practiceOrigin = practice; render(); }
      } else render();
    } catch (error) {
      setConnection('本地服务暂时未连接');
      $('#main').replaceChildren(el('div', { class: 'no-auth card' }, empty(t('学习空间暂时没有连接上'), error.message || t('请确认本地启动器仍在运行，然后重新连接。'), button(t('重新连接'), initialize, 'primary'))));
    }
  }
  if (state.token) window.workbenchDictation?.setup(() => state.token, toast);
  const studyReader = window.workbenchStudyLanguage.start(api, () => state.detail?.course?.id === state.courseId ? state.courseId : '');
  initialize();
})();
