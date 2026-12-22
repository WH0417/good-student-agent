/* Local-first revision workspace. Course content is always rendered as data. */
(() => {
  'use strict';

  const { t, msg, ui, systemText } = window.workbenchI18n;
  const offline = window.goodStudentOffline;
  let connectionKey = '正在连接本地服务';
  function setConnection(key) {
    connectionKey = key;
    const node = document.getElementById('connection-state');
    const label = offline ? offline.progress.persistent
      ? ui('离线阅读 · 学习记录保存在此浏览器', 'Offline · Progress saved in this browser')
      : ui('离线阅读 · 浏览器不允许保存，进度仅本次有效', 'Offline · Storage unavailable, session only') : t(key);
    if (node.textContent !== label) node.textContent = label;
  }

  const $ = (query, root = document) => root.querySelector(query);
  const list = value => Array.isArray(value) ? value : value && typeof value === 'object'
    ? Object.entries(value).map(([id, item]) => typeof item === 'object' && item !== null ? { id, ...item } : { id, title: String(item) }) : [];
  const plain = value => value == null ? '' : typeof value === 'string' ? value : typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
  const preference = key => offline ? offline.key + ':' + key : 'goodstudent_' + key;
  const stored = (key, fallback = '') => { try { return localStorage.getItem(preference(key)) || fallback; } catch { return fallback; } };
  const remember = (key, value) => { try { localStorage.setItem(preference(key), value); } catch { /* private browser */ } };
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
  // Match math before interpreting underscores, asterisks or table separators.
  // Keep \$ and prices such as "$5 and $10" literal.
  const mathSyntax = /(?<!\\)(?:\$\$(?:\\[^\n]|[^\\$\n]|\$(?!\$))+\$\$|\\\[(?:\\[^\]\n]|[^\\\n])+\\\]|\\\((?:\\[^)\n]|[^\\\n])+\\\)|\$(?![\s$]|\d+(?:\.\d+)?[、，。！？；：])(?:\\[^\n]|[^\\$\n])+(?<!\s)\$(?![\d$]))/;
  const markupSyntax = /`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|\[[^\]\n]+\]\([^\s)]+\)/;
  function formula(source, inferred) {
    const displayMode = !inferred && (source.startsWith('$$') || source.startsWith('\\['));
    const width = displayMode || source.startsWith('\\(') ? 2 : 1;
    const tex = inferred || source.slice(width, -width).trim();
    if (!tex || tex.length > 8192 || !window.katex) return document.createTextNode(source);
    const box = el('span', { class: displayMode ? 'study-math display-math' : 'study-math', translate: 'no' });
    try {
      window.katex.render(tex, box, {
        output: 'mathml', displayMode, trust: false, throwOnError: true,
        strict: 'ignore', maxExpand: 500, maxSize: 12,
      });
      return box;
    } catch {
      return document.createTextNode(source);
    }
  }

  function displayBlock(lines, start) {
    const opener = lines[start].trim();
    if (opener !== '$$' && opener !== '\\[') return null;
    const closer = opener === '$$' ? '$$' : '\\]';
    let size = 0;
    for (let j = start + 1; j < lines.length && size <= 8192; j++) {
      if (lines[j].trim() === closer) {
        return { node: formula(lines.slice(start, j + 1).join('\n').trim()), next: j + 1 };
      }
      if (/^\s*```/.test(lines[j])) break;
      size += lines[j].length + 1;
    }
    return null;
  }

  // Plain-text controls cannot render MathML. Omit the hidden TeX annotation
  // from their labels, but keep it in the lesson for accessible copy/paste.
  function readingLabel(node) {
    if (!node.querySelector('math annotation')) return node.textContent;
    const copy = node.cloneNode(true);
    copy.querySelectorAll('math annotation').forEach(item => item.remove());
    return copy.textContent;
  }

  function appendProse(target, text) {
    let cursor = 0;
    for (const {start, end, tex} of window.workbenchMath?.scan(text) || []) {
      if (cursor < start) target.append(text.slice(cursor, start));
      target.append(formula(text.slice(start, end), tex));
      cursor = end;
    }
    if (cursor < text.length) target.append(text.slice(cursor));
  }
  function inline(target, text, allowLinks = true) {
    const source = plain(text);
    const regex = new RegExp('(' + mathSyntax.source + ')|' + markupSyntax.source, 'g');
    let index = 0; let match;
    while ((match = regex.exec(source))) {
      if (match.index > index) appendProse(target, source.slice(index, match.index));
      const token = match[0];
      if (match[1]) target.append(formula(token));
      else if (token.startsWith('`')) target.append(el('code', { text: token.slice(1, -1) }));
      else if (token.startsWith('**') || token.startsWith('__')) target.append(inline(el('strong'), token.slice(2, -2), allowLinks));
      else {
        const parts = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(token);
        let safe = false; try { const uri = new URL(parts[2], location.origin); safe = /^https?:$/.test(uri.protocol); } catch { /* show the label */ }
        const label = safe && allowLinks ? el('a', { href: parts[2], target: '_blank', rel: 'noopener noreferrer' }) : document.createDocumentFragment();
        target.append(inline(label, parts[1], false));
      }
      index = regex.lastIndex;
    }
    if (index < source.length) appendProse(target, source.slice(index));
    return target;
  }
  function tableCells(row) {
    const text = row.trim(); const cells = []; let cell = '';
    const math = new RegExp(mathSyntax.source, 'y');
    // A conditional probability may contain an unescaped | in a legacy table.
    const probability = /[Pp]\([^()\n|]*\|[^()\n]*\)/y;
    for (let i = text.startsWith('|') ? 1 : 0; i < text.length; i++) {
      const ch = text[i];
      if (ch === 'P' || ch === 'p') {
        probability.lastIndex = i;
        const found = probability.exec(text);
        if (found) { cell += found[0]; i = probability.lastIndex - 1; continue; }
      }
      if (ch === '$' || ch === '\\') {
        math.lastIndex = i;
        const matched = math.exec(text);
        if (matched) { cell += matched[0]; i = math.lastIndex - 1; continue; }
      }
      if (ch === '\\' && (text[i + 1] === '|' || text[i + 1] === '\\')) cell += text[++i];
      else if (ch === '|') { cells.push(cell.trim()); cell = ''; }
      else cell += ch;
    }
    if (cell || !text.endsWith('|')) cells.push(cell.trim());
    return cells;
  }

  function readingTable(headers, rows, withRowHeaders, caption, literalColumn) {
    const head = el('tr', {}, ...headers.map(text => inline(el('th', { scope: 'col' }), text)));
    const body = el('tbody');
    for (const row of rows) body.append(el('tr', {}, ...row.map((text, column) =>
      column === literalColumn ? el('td', { translate: 'no', text })
        : inline(withRowHeaders && !column ? el('th', { scope: 'row' }) : el('td'), text))));
    return el('div', { class: 'table-scroll', tabindex: 0, role: 'region', 'aria-label': caption || t('数据表格') },
      el('table', {}, caption && el('caption', { class: 'sr-only', text: caption }), el('thead', {}, head), body));
  }

  let stopPlayingFlow = null;
  function studyFlow(headers, rows, table, onStep, literalColumn) {
    let index = 0; let timer; let observer;
    const progress = el('progress', { max: rows.length, 'aria-hidden': 'true' });
    const count = el('span', { class: 'study-flow-count', translate: 'no' });
    const title = el('strong', { class: 'study-flow-step' });
    const stage = el('div', { class: 'study-flow-grid' });
    const frame = el('div', { class: 'study-flow-frame', 'aria-live': 'polite', 'aria-atomic': 'true' },
      el('div', { class: 'study-flow-heading' }, count, title), progress, stage);
    const previous = control('previous', '上一步', () => { pause(); draw(index - 1); });
    const play = control('play', '播放', togglePlayback);
    const next = control('next', '下一步', () => { pause(); draw(index + 1); });
    const flow = el('figure', { class: 'study-flow' }, el('figcaption', { text: t('分步演示'), translate: 'no' }), frame,
      el('div', { class: 'study-flow-controls', translate: 'no' }, previous, play, next),
      el('details', {}, el('summary', { text: t('查看全部步骤'), translate: 'no' }), table));
    draw(0);
    return flow;

    function control(action, label, handler) {
      return el('button', { type: 'button', class: 'button secondary small', 'data-flow-action': action,
        text: t(label), onclick: handler });
    }
    function updatePlayLabel() {
      play.textContent = t(stopPlayingFlow === pause ? '暂停' : index === rows.length - 1 ? '重播' : '播放');
    }
    function draw(number) {
      index = number;
      count.textContent = `${index + 1} / ${rows.length}`;
      progress.value = index + 1;
      title.replaceChildren(); inline(title, rows[index][0]);
      const cells = headers.slice(1).map((label, offset) => {
        const column = offset + 1;
        const changed = index > 0 && rows[index][column] !== rows[index - 1][column];
        return el('div', { class: `study-flow-cell${changed ? ' has-change' : ''}` },
          inline(el('dt'), label), column === literalColumn ? el('dd', { translate: 'no', text: rows[index][column] }) : inline(el('dd'), rows[index][column]),
          changed && el('dd', { class: 'study-flow-change', translate: 'no', text: t('本步变化') }));
      });
      stage.replaceChildren(el('dl', {}, ...cells));
      onStep?.(index);
      previous.disabled = index === 0; next.disabled = index === rows.length - 1;
      updatePlayLabel();
    }
    function pause() {
      if (stopPlayingFlow !== pause) return;
      clearTimeout(timer); observer?.disconnect(); observer = null;
      stopPlayingFlow = null; frame.setAttribute('aria-live', 'polite'); updatePlayLabel();
    }
    function advance() {
      if (!flow.isConnected || document.hidden || flow.closest('details:not([open]), [hidden]')) { pause(); return; }
      draw(index + 1);
      if (index === rows.length - 1) pause();
      else timer = setTimeout(advance, 3000);
    }
    function togglePlayback() {
      if (stopPlayingFlow === pause) { pause(); return; }
      stopPlayingFlow?.(); stopPlayingFlow = pause;
      frame.setAttribute('aria-live', 'off');
      if (index === rows.length - 1) draw(0);
      updatePlayLabel();
      if ('IntersectionObserver' in window) {
        observer = new IntersectionObserver(entries => { if (!entries.at(-1)?.isIntersecting) pause(); });
        observer.observe(flow);
      }
      timer = setTimeout(advance, 3000);
    }
  }

  function markdown(value, options = {}) {
    const { studyVisuals = false, lessonTitle = '' } = options;
    const out = el('div', { class: 'markdown' });
    if (!value) return out;
    if (typeof value === 'object') value = value.text || value.content || plain(value);
    const lines = plain(value).replace(/\r\n?/g, '\n').split('\n');
    let i = 0;
    let sectionTitle = lessonTitle;
    let firstHeadingDepth;
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      const block = displayBlock(lines, i);
      if (block) { out.append(block.node); i = block.next; continue; }
      if (/^\s*```/.test(line)) {
        const language = line.trim().slice(3).trim().toLowerCase(); const code = []; i++;
        while (i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i++]);
        if (i < lines.length) i++;
        if (language === 'mermaid') out.append(mindmap(code.join('\n')));
        else {
          const pre = el('pre', {}, el('code', { text: code.join('\n') }));
          if (lessonTitle && /^[a-z0-9+#.-]{1,20}$/.test(language)) {
            out.append(el('figure', { class: 'lesson-code' }, el('figcaption', { translate: 'no', text: language }), pre));
          } else out.append(pre);
        }
        continue;
      }
      const heading = /^\s{0,3}(#{1,6})\s+(.+)$/.exec(line);
      if (heading) {
        firstHeadingDepth ??= heading[1].length;
        const depth = lessonTitle ? Math.max(4, Math.min(6, 4 + heading[1].length - firstHeadingDepth)) : heading[1].length;
        const title = inline(el(`h${depth}`), heading[2]);
        sectionTitle = readingLabel(title);
        out.append(title); i++; continue;
      }
      if (/^\s*(?:---+|___+|\*\*\*+)\s*$/.test(line)) { out.append(el('hr')); i++; continue; }
      if (line.includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*$/.test(lines[i + 1])) {
        const headers = tableCells(line); const columns = tableCells(lines[i + 1]).length;
        const rows = []; i += 2;
        while (i < lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(tableCells(lines[i++]));
        const marked = studyVisuals && headers[0]?.startsWith('▶');
        if (marked) headers[0] = headers[0].slice(1).trim() || t('步骤');
        const playable = marked && columns === headers.length && columns >= 2 && columns <= 6 && headers.every(Boolean)
          && rows.length >= 2 && rows.length <= 24 && rows.every(row => row.length === columns && row[0])
          && rows.slice(1).some(row => row.slice(1).some((value, col) => value !== rows[0][col + 1]));
        const table = readingTable(headers, rows, marked || Boolean(lessonTitle), lessonTitle && sectionTitle);
        out.append(playable ? studyFlow(headers, rows, table) : table); continue;
      }
      if (/^\s*>/.test(line)) {
        const quote = []; while (i < lines.length && /^\s*>/.test(lines[i])) quote.push(lines[i++].replace(/^\s*>\s?/, ''));
        out.append(el('blockquote', {}, markdown(quote.join('\n'), options))); continue;
      }
      if (/^\s*(?:[-*+]\s+|\d+[.)]\s+)/.test(line)) {
        const ordered = /^\s*\d/.test(line);
        const marker = ordered ? /^(\s*\d+[.)]\s+)(.*)$/ : /^(\s*[-*+]\s+)(.*)$/;
        const items = ordered ? el('ol', { start: Number(line.trim().match(/^\d+/)[0]) }) : el('ul');
        let match;
        while (i < lines.length && (match = marker.exec(lines[i]))) {
          const item = inline(el('li'), match[2]);
          items.append(item); i++;
          // A step may own a code fence, paragraph or nested list at its content indent.
          const indent = ' '.repeat(match[1].length);
          const continuation = [];
          while (i < lines.length && (!lines[i].trim() || lines[i].startsWith(indent))) {
            continuation.push(lines[i++].slice(indent.length));
          }
          if (continuation.some(part => part.trim())) item.append(...markdown(continuation.join('\n'), options).childNodes);
        }
        out.append(items); continue;
      }
      const paragraph = [];
      while (i < lines.length && lines[i].trim() && !/^\s*(?:```|#{1,6}\s|>|[-*+]\s|\d+[.)]\s|(?:\$\$|\\\[)\s*$)/.test(lines[i])) { paragraph.push(lines[i++]); if (i < lines.length && lines[i].includes('|') && i + 1 < lines.length && /[-|]{3}/.test(lines[i + 1])) break; }
      if (!paragraph.length) paragraph.push(lines[i++]);
      const p = el('p'); paragraph.forEach((text, n) => { if (n) p.append(el('br')); inline(p, text); }); out.append(p);
    }
    return out;
  }

  const modules = [
    ['materials', '资料与设置'], ['overview', '复习总览'], ['map', '知识总结'], ['focus', '重点清单'],
    ['chapters', '章节讲解'], ['practice', '练习与解析'], ['records', '学习记录与导出'],
  ];
  if (offline) modules.shift(); // Imports and background jobs require the local workbench.
  const practiceTabs = [['provided', '原题'], ['agent', '模拟题库'], ['key', '重点模拟题'], ['paper', '全仿真例题']];
  const newPracticeScopes = () => Object.fromEntries(practiceTabs.map(([key]) => [key, { chapter: 'all', status: 'all', indexOpen: false, retained: new Set() }]));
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
    const sidebar = $('#workbench-sidebar');
    const focused = document.activeElement === control;
    // Keep the same keyboard-accessible control outside the sidebar while hidden.
    const host = folds.sidebar ? $('.topbar') : $('.sidebar-heading');
    if (control.parentElement !== host) {
      if (folds.sidebar) host.prepend(control);
      else host.append(control);
    }
    sidebar.hidden = folds.sidebar;
    control.setAttribute('aria-expanded', String(!folds.sidebar));
    control.setAttribute('aria-label', label);
    control.title = label;
    if (focused && document.activeElement !== control) control.focus({ preventScroll: true });
  }
  const state = {
    token: '', courses: [], defaults: {}, courseId: stored('course'), page: stored('page', 'overview'),
    detail: null, preview: false, chapterId: '', focusFilter: 'all', focusQuery: '',
    practiceOrigin: null, practiceScopes: newPracticeScopes(), paperSourceId: '', openAnswers: new Set(), answerLoads: new Map(), answers: new Map(), answerDrafts: new Map(), revealed: new Map(), challenges: new Map(), challengeReasons: new Map(), answerRevisions: new Map(),
    files: [], selectedFiles: new Set(), sourceSelection: new Set(), knownSourceIds: new Set(), examSources: new Set(), fileKinds: {}, materialPath: '', request: '', customQuestion: '', focusDraft: {},
    search: '', searchResults: null, exportResult: null, consentJob: null, revokeCourse: null,
    courseLoadError: '', needsRender: false, needsActivityRefresh: false, poll: null,
    isbnDraft: null, isbnResult: null, candidateDrafts: new Map(),
    goalDraft: null, chapterModeChange: null, chapterInsights: null, chapterInsightsRequest: null,
    slideDetails: new Set(), slideReaderPositions: new Map(), chapterReadings: new Map(), openReferenceGroups: new Set(), visitedCitationGroups: new Set(), missingSlidesNotices: new Set(),
  };
  if (!modules.some(x => x[0] === state.page)) state.page = 'overview';
  const launchParams = new URLSearchParams(location.search);
  const hash = new URLSearchParams(location.hash.slice(1));
  if (!offline) {
    try { state.token = hash.get('token') || sessionStorage.getItem('goodstudent_session_token') || ''; if (state.token) sessionStorage.setItem('goodstudent_session_token', state.token); } catch { state.token = hash.get('token') || ''; }
  }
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
    if (offline) return offline.api(path, payload);
    if (payload && ['/api/jobs', '/api/mode', '/api/answer', '/api/challenge', '/api/export'].includes(path)) {
      payload = { ...payload, study_locale: window.workbenchI18n.locale };
    }
    const response = await fetch(path, { method: payload === undefined ? 'GET' : 'POST', credentials: 'same-origin', signal, headers: { 'X-Session-Token': state.token, ...(payload !== undefined ? { 'Content-Type': 'application/json' } : {}) }, ...(payload !== undefined ? { body: JSON.stringify(payload) } : {}) });
    let body; try { body = await response.json(); } catch { throw new Error(msg`本地服务返回异常（${response.status}），请重新打开工作台。`); }
    if (!response.ok || body.ok === false) {
      const error = new Error(t(plain(body.error && typeof body.error === 'object' ? body.error.message || body.error : body.error)) || msg`请求未完成（${response.status}）`);
      error.code = body.code;
      error.httpStatus = response.status;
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
    const excluded = new Set(list(bundle?.manifest?.excluded_chapter_ids));
    const saved = new Map(completed.map(chapter => [chapter.id, chapter]));
    return (plans.length ? plans.map(plan => saved.has(plan.id)
      ? { ...plan, ...saved.get(plan.id), status: 'complete' } : plan) : completed)
      .filter(chapter => !excluded.has(chapter.id)).map((chapter, n) => ({ ...chapter, id: chapter.id || `chapter_${n + 1}`, title: chapter.title || msg`第 ${n + 1} 章` }));
  };
  const missingChapter = chapter => ['pending', 'waiting', 'not_started', 'not_completed', 'failed', 'interrupted', 'running'].includes(chapter?.status);
  function chapterBuild() {
    const manifest = currentBundle()?.manifest;
    return list(state.detail?.jobs).find(job => job.kind === 'build' && (job.id === manifest?.job_id ||
      (manifest?.id && job.package_id === manifest.id)));
  }
  function chapterWorkLabel(chapter) {
    const build = chapterBuild();
    if (build && runningJob(build) && build.active_chapter_id === chapter.id) return t('正在整理');
    return build && cancellableJob(build) ? ui('等待整理', 'Queued') : ui('待整理', 'Not yet prepared');
  }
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
  const sources = () => list(state.detail?.sources).filter(s => !s.library_copy);
  const jobs = () => list(state.detail?.jobs).slice().sort((a, b) => plain(b.updated_at || b.created_at || b.at).localeCompare(plain(a.updated_at || a.created_at || a.at)));
  const jobStatus = job => {
    const status = job.status || job.state || 'waiting_agent';
    return job.authorization_required && !['cancelled', 'completed', 'complete'].includes(status) ? 'awaiting_authorization' : status;
  };
  const runningJob = job => ['running', 'processing'].includes(jobStatus(job));
  const cancellableJob = job => ['awaiting_authorization', 'waiting_agent', 'queued', 'pending', 'running', 'processing'].includes(jobStatus(job));
  const jobKindLabel = job => job.settings?.exam_reread ? ui('原题重读', 'Reread question')
    : ({ build: t('章节整理'), code_lesson: t('代码讲解'), media: t('资料识别'), paper: t('独立出卷'), slides: t('课件原页索引'), slide_explain: t('课件主题讲解'), slide_batch: t('安排课件讲解'), question: t('知识答疑'), review: t('作答评阅'), challenge: t('答案重审') }[job.kind] || t('课程任务'));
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

  function navigate(page, chapterId, returnPoint = null) {
    state.practiceReturn = returnPoint;
    resetSearch();
    window.workbenchDictation?.cancel();
    $('#missing-slides-dialog').close();
    state.page = page;
    if (chapterId) { state.chapterId = chapterId; remember(`chapter_${state.courseId}`, chapterId); }
    remember('page', page); render(); $('#main').focus({ preventScroll: true }); window.scrollTo({ top: 0, behavior: 'instant' });
  }
  async function chooseCourse(id, { launchChapter } = {}) {
    courseRead?.abort();
    courseRead = null;
    resetCourseActions(id);
    resetSearch();
    window.workbenchDictation?.cancel();
    $('#missing-slides-dialog').close();
    state.courseId = id; remember('course', id); state.detail = null; state.chapterId = stored(`chapter_${id}`); state.preview = false;
    restoreSourceSelection(id);
    state.practiceOrigin = null; state.practiceScopes = newPracticeScopes(); state.paperSourceId = ''; state.answers.clear(); state.revealed.clear(); state.challenges.clear(); state.challengeReasons.clear(); state.answerRevisions.clear(); state.exportResult = null; state.files = []; state.selectedFiles.clear(); state.searchResults = null; state.focusDraft = {}; state.request = ''; state.customQuestion = ''; state.isbnDraft = null; state.isbnResult = null; state.candidateDrafts.clear();
    state.openAnswers = new Set(); state.answerLoads = new Map(); state.openReferenceGroups.clear(); state.visitedCitationGroups.clear();
    state.goalDraft = null; state.chapterModeChange = null; state.chapterInsights = null; state.chapterInsightsRequest = null; state.slideDetails.clear(); state.slideReaderPositions.clear();
    state.focusFilter = 'all'; state.focusQuery = '';
    state.courseLoadError = ''; state.needsRender = false; state.needsActivityRefresh = false;
    clearTimeout(state.poll);
    syncWorkspaceHeader();
    if (!id) {
      render();
      clearDetachedPagePreviews();
      return;
    }
    $('#main').replaceChildren(el('div', { class: 'loading-screen' }, el('div', { class: 'spinner' }), el('p', { text: t('正在打开课程…') })));
    clearDetachedPagePreviews();
    await refreshCourse({ launchChapter });
  }
  const editingText = () => ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName) || window.workbenchDictation?.isActive();
  function blocksBackgroundRender() {
    const active = document.activeElement;
    return !!stopPlayingFlow || !!active?.closest('.study-flow, .slide-outline-dialog[open], #background-jobs, .job-banner') || editingText() || active?.matches('button:focus-visible, a[href]:focus-visible, summary:focus-visible') && !!active.closest('#main, #navigation');
  }
  let courseRead = null;
  const activityFields = new Set(['jobs', 'runner', 'slide_coverage', 'slide_version', 'content_version']);
  const separateActivityViews = new Set(['overview', 'materials', 'focus', 'map', 'records']);
  function replaceActivityNode(previous, next) {
    const focus = document.activeElement;
    if (!previous.contains(focus)) { previous.replaceWith(next); return; }
    const item = focus.closest('[data-job-id]');
    const scope = !item || item === previous && next.dataset.jobId === item.dataset.jobId ? next
      : next.querySelector(`[data-job-id="${CSS.escape(item.dataset.jobId)}"]`);
    const disclosure = focus.closest('details');
    const matching = scope && (disclosure && focus.matches('summary')
      ? scope.querySelector(`details.${CSS.escape(disclosure.classList[0])} > summary`)
      : [...scope.querySelectorAll('button')].find(control => control.textContent === focus.textContent));
    if (matching?.matches('summary')) {
      // Retain the connected disclosure and keyboard focus while replacing its changing siblings.
      let oldPart = focus, newPart = matching;
      oldPart.replaceChildren(...newPart.childNodes);
      while (oldPart !== previous) {
        const oldParent = oldPart.parentElement, newParent = newPart.parentElement;
        if (!newParent || oldParent.tagName !== newParent.tagName) break;
        const siblings = [...newParent.childNodes], position = siblings.indexOf(newPart);
        for (const child of [...oldParent.childNodes]) if (child !== oldPart) child.remove();
        oldPart.before(...siblings.slice(0, position)); oldPart.after(...siblings.slice(position + 1));
        oldPart = oldParent; newPart = newParent;
      }
      if (oldPart === previous) return;
    }
    previous.replaceWith(next);
    const target = matching?.isConnected ? matching : scope?.querySelector('summary, button') || next;
    if (!target.matches('summary, button')) target.tabIndex = -1;
    target.focus({ preventScroll: true });
  }
  function updateActivityDisplay() {
    state.needsActivityRefresh = false;
    updateTaskIndicator();
    for (const log of document.querySelectorAll('#comparison-section [data-comparison-log]')) {
      if (log.contains(document.activeElement)) continue;
      const history = comparisonConversation(log.dataset.packageId, log.dataset.comparisonLog);
      log.replaceChildren(...(history ? [history] : []));
    }
    if (state.page === 'materials' && state.searchResults === null) {
      const background = $('#background-jobs');
      if (background) replaceActivityNode(background, backgroundJobsCard());
      const status = $('#runner-status-message');
      const message = runnerStatusMessage(state.detail?.runner);
      if (status && status.textContent !== message) status.textContent = message;
    } else {
      const content = $('#main').firstElementChild;
      updateJobBanner(content);
      // Keep inline monitors current even when editing prevents a full page refresh.
      for (const node of document.querySelectorAll('.slide-job-info .job-progress, .paper-run-status .job-progress')) {
        const job = list(state.detail?.jobs).find(item => item.id === node.dataset.progressId);
        if (job) node.replaceWith(jobProgress(job));
      }
    }
  }
  async function refreshCourse({ quiet = false, activityOnly = false, launchChapter } = {}) {
    if (!state.courseId || quiet && courseRead) return;
    courseRead?.abort();
    const read = new AbortController(); courseRead = read;
    const id = state.courseId;
    const current = () => id === state.courseId && courseRead === read;
    let pollTimeout;
    try {
      const previous = state.detail || {};
      let detail;
      if (activityOnly && previous.content_version) {
        // A hung status request must not leave a green indicator on screen forever.
        pollTimeout = setTimeout(() => read.abort(), 12000);
        const activity = await api(url('/api/activity', { content_version: previous.content_version, slide_version: previous.slide_version }), undefined, read.signal);
        clearTimeout(pollTimeout);
        if (!current()) return;
        if (activity.content_version === previous.content_version) detail = { ...previous, ...activity };
        else {
          // Publishing can make the content request large. Show the observed job state first.
          state.detail = { ...previous, jobs: activity.jobs, runner: activity.runner };
          updateActivityDisplay();
        }
      }
      if (!detail) {
        if (activityOnly) pollTimeout = setTimeout(() => read.abort(), 45000);
        detail = await api(url('/api/course'), undefined, read.signal);
      }
      if (!current()) return;
      const tracked = detail.content_version ? activityFields : new Set([...Object.keys(previous), ...Object.keys(detail)]);
      const changed = [...tracked]
        .filter(key => previous[key] !== detail[key] && JSON.stringify(previous[key]) !== JSON.stringify(detail[key]));
      const contentChanged = detail.content_version ? previous.content_version !== detail.content_version
        : changed.some(key => !activityFields.has(key));
      const onComparisons = state.page === 'map' && !!document.getElementById('comparison-section');
      const separateActivity = ((separateActivityViews.has(state.page) && !onComparisons) || state.searchResults !== null)
        && previous.runner?.available === detail.runner?.available;
      const previousVersions = contentChanged ? reviewVersions() : null;
      state.detail = detail;
      const recovered = Boolean(state.courseLoadError);
      state.courseLoadError = '';
      if (changed.includes('jobs') && previous.jobs) {
        const oldJobs = new Map(previous.jobs.map(job => [job.id, job]));
        const finished = detail.jobs.filter(job => oldJobs.has(job.id) && cancellableJob(oldJobs.get(job.id)) && !cancellableJob(job));
        if (finished.length) $('#job-updates').textContent = finished.map(job => `${jobKindLabel(job)} · ${jobLabel(job)}`).join(' / ');
      }
      if (previousVersions) {
        for (const [key, version] of reviewVersions()) if (previousVersions.get(key) && version && previousVersions.get(key) !== version) {
          state.answerRevisions.set(key, { previous: previousVersions.get(key), current: version, at: new Date().toISOString() });
        }
        syncSourceSelection();
        const directory = chapters();
        const positions = [launchChapter, state.chapterId, detail.workbench?.last_chapter];
        state.chapterId = positions.find(id => id && directory.some(chapter => chapter.id === id)) || directory[0]?.id || '';
      }
      if (contentChanged || changed.length && !separateActivity) state.needsRender = true;
      setConnection(state.detail.runner?.available ? '已连接本地服务 · 自动 Agent 已连接' : '已连接本地服务 · 等待当前对话 Agent 接手');
      // The reader may have returned to an answer while a manual refresh was in flight.
      // Replacing its textarea interrupts native IME composition, even if a draft was saved.
      const editingAnswer = state.page === 'practice' && editingText() &&
        (document.activeElement?.closest('.question-card') || window.workbenchDictation?.isActive());
      if (!quiet && !editingAnswer) render();
      else if (state.needsRender && !blocksBackgroundRender()) renderBackgroundUpdate();
      else if (changed.length || recovered || (activityOnly && jobs().some(cancellableJob))) updateActivityDisplay();
      if (state.page === 'chapters' && (!quiet || contentChanged || changed.includes('slide_version'))) loadChapterInsights({ fresh: true });
    } catch (error) {
      if (!current()) return;
      if (error.code === 'course_deleted') {
        await afterCourseChange(id);
        toast(error.message);
        return;
      }
      setConnection('本地服务暂时未连接');
      state.courseLoadError = read.signal.aborted ? ui('进度请求超时，正在重试。', 'Progress request timed out. Retrying.') : error.message || plain(error);
      if (!state.detail) render();
      else {
        updateActivityDisplay();
        if (!quiet) report(error);
      }
    } finally {
      clearTimeout(pollTimeout);
      if (courseRead === read) { courseRead = null; schedulePoll(); }
    }
  }
  function schedulePoll() {
    clearTimeout(state.poll);
    if (offline) return;
    if (!document.hidden && state.detail) {
      const active = jobs().some(job => cancellableJob(job) && !job.authorization_required);
      state.poll = setTimeout(() => refreshCourse({ quiet: true, activityOnly: true }), active ? 3000 : 30000);
    }
  }
  function heading(title, subtitle, actions = []) {
    return el('div', { class: 'page-heading' }, el('div', {}, el('h1', { text: title }), subtitle && el('p', { text: subtitle })), actions.length > 0 && el('div', { class: 'page-heading-actions' }, ...actions));
  }
  function section(title, subtitle, action) { return el('div', { class: 'section-heading' }, el('div', {}, el('h2', { text: title }), subtitle && el('p', { text: subtitle })), action); }
  function empty(title, subtitle, action, name = 'book') { return el('div', { class: 'empty-state' }, el('div', { class: 'empty-icon' }, icon(name)), el('h3', { text: title }), subtitle && el('p', { text: subtitle }), action); }
  function notice(text, type = '') { return el('div', { class: `notice ${type}`, text }); }
  function citationDeckReader(deck, groupKey, openFirst) {
    const pages = [...deck.pages].sort((a, b) => a - b);
    if (!pages.length) {
      return el('div', { class: 'citation-file' }, el('strong', { text: deck.filename, translate: 'no' }),
        el('span', { class: 'muted', text: ui('引用页码待定位', 'Cited page not specified') }), originalDeckDownload(deck));
    }
    const key = JSON.stringify(['question-references', groupKey, deck.source_id]);
    const pageList = pages.length <= 8 ? reviewPageLabel(pages.map(n => [n, n]))
      : ui(`引用 ${pages.length} 页`, `${pages.length} cited pages`);
    const label = el('span', {}, el('span', { text: deck.filename, translate: 'no' }), ' · ', pageList);
    const reader = originalPageReader(pages, key, label, number => slideOriginal({ number }, deck, key));
    if (openFirst) reader.open = true;
    return reader;
  }
  function refs(value, groupKey, { previewPages = false } = {}) {
    const entries = list(value).filter(Boolean);
    if (!entries.length) return document.createDocumentFragment();
    const decks = new Map();
    const chips = [];
    for (const ref of entries) {
      const source = sources().find(s => s.id === ref.source_id);
      const locator = ref.locator || ref;
      const name = ref.file || ref.filename || ref.source || source?.filename || ref.source_id || '';
      const slide = locator.slide || ref.slide;
      const page = slide || locator.page || ref.page || ref.page_number;
      const time = ref.timestamp ?? locator.timestamp ?? locator.start;
      if (locator.line && (source?.kind === 'code' || supplements.codeFile(name) || locator.line_end || locator.cell)) {
        if (offline && !offline.code(ref.source_id)) {
          const range = locator.line + (locator.line_end && locator.line_end !== locator.line ? '–' + locator.line_end : '');
          chips.push(el('span', { translate: 'no', text: [name, locator.cell && ui('单元格 ', 'Cell ') + locator.cell,
            ui('第 ' + range + ' 行', 'Line ' + range)].filter(Boolean).join(' · ') }));
        } else chips.push(supplements.codeCitation(ref, name, groupKey));
        continue;
      }
      const stamp = value => Number.isFinite(value) && value >= 0
        ? Math.floor(value / 60) + ':' + String(Math.floor(value % 60)).padStart(2, '0') : plain(value);
      const timing = time != null && time !== false ? stamp(time) + (locator.end != null ? '–' + stamp(locator.end) : '') : '';
      const paragraph = locator.paragraph_end ? locator.paragraph + '–' + locator.paragraph_end : locator.paragraph;
      const position = [page && (slide ? msg`幻灯片 ${page}` : msg`第 ${page} 页`), paragraph && msg`第 ${paragraph} 段`, locator.text_block && msg`文本块 ${locator.text_block}`, timing && msg`时间 ${timing}`, ref.question_label && msg`题号 ${ref.question_label}`].filter(Boolean);
      if (previewPages) {
        // Older references sometimes identify a file by name alone. Duplicate names cannot identify an original.
        const matches = !ref.source_id && name ? sources().filter(item => item.filename === name) : [];
        const archived = source || (matches.length === 1 && matches[0]);
        if (archived?.id && (!offline || offline.deck(archived.id)) && /\.(pptx?|pdf)$/i.test(archived.filename)) {
          if (!decks.has(archived.id)) decks.set(archived.id, { source_id: archived.id, filename: archived.filename, pages: new Set() });
          if (/^[1-9]\d*$/.test(page) && Number.isSafeInteger(Number(page))) decks.get(archived.id).pages.add(Number(page));
          // Paragraph, question and time locators remain useful alongside the original slide.
          if (!locator.paragraph && !locator.text_block && time == null && !ref.question_label) continue;
        }
      }
      const text = [name, ...position, ref.position_pending && !position.length && t('位置待核对')].filter(Boolean).join(' · ') || ref.text || t('课程资料');
      chips.push(ref.quote && !previewPages && !String(groupKey).startsWith('focus:')
        ? el('details', { class: 'source-quote' }, el('summary', { class: 'source-ref', text: text + ui(' · 查看原文', ' · Original') }),
          el('blockquote', { translate: 'no', text: ref.quote }))
        : el('span', { class: 'source-ref', text, title: text }));
    }
    const readers = decks.size && el('div', { class: 'citation-decks' });
    const label = ui(`资料引用（${entries.length}）`, `Source references (${entries.length})`);
    return el('details', { class: 'source-ref-group', open: state.openReferenceGroups.has(groupKey),
      ontoggle: ({ currentTarget: group }) => {
        if (!group.isConnected) return;
        if (!group.open) { state.openReferenceGroups.delete(groupKey); return; }
        state.openReferenceGroups.add(groupKey);
        if (readers && !readers.childElementCount) {
          const first = !state.visitedCitationGroups.has(groupKey) && [...decks.values()].find(deck => deck.pages.size);
          for (const deck of decks.values()) readers.append(citationDeckReader(deck, groupKey, deck === first));
          state.visitedCitationGroups.add(groupKey);
        }
      } }, el('summary', { text: label }), readers || null, chips.length > 0 && el('div', { class: 'source-refs' }, chips));
  }
  const navControls = new Map();
  let courseSelectOptions = '';
  function syncWorkspaceHeader() {
    syncSidebar();
    if (offline) $('.sidebar-bottom span:last-child').textContent = ui('离线网页版', 'Offline edition');
    const nav = $('#navigation');
    for (const [id, label] of modules) {
      let control = navControls.get(id);
      if (!control) {
        control = el('button', { type: 'button', class: 'nav-button', onclick: () => navigate(id) }, icon(id), el('span'));
        navControls.set(id, control); nav.append(control);
      }
      const text = offline && id === 'records' ? t('学习记录') : t(label);
      if (control.lastElementChild.textContent !== text) control.lastElementChild.textContent = text;
      const active = state.page === id && state.searchResults === null;
      control.classList.toggle('active', active);
      if (active) control.setAttribute('aria-current', 'page');
      else control.removeAttribute('aria-current');
    }
    updateTaskIndicator();
    const select = $('#course-select');
    const options = state.courses.length ? state.courses.map(course => [course.id, course.name || t('课程记录异常'), !!course.error]) : [['', t('还没有课程'), false]];
    const signature = JSON.stringify(options);
    if (signature !== courseSelectOptions) {
      select.replaceChildren(...options.map(([value, text, disabled]) => el('option', { value, text, disabled })));
      courseSelectOptions = signature;
    }
    if (select.value !== state.courseId) select.value = state.courseId;
    select.title = select.selectedOptions[0]?.textContent || '';
    select.disabled = !state.courseId;
    $('#delete-course').disabled = !state.token || !state.courseId || !state.detail;
    $('#deleted-courses').disabled = !state.token;
    $('#storage-manager').disabled = !state.token;
    const breadcrumb = $('#breadcrumb-course');
    const courseName = currentCourse().name || t('我的课程');
    if (breadcrumb.textContent !== courseName) breadcrumb.textContent = courseName;
    $('#global-search').disabled = $('.global-search-submit').disabled = !state.detail;
  }
  function render() {
    stopPlayingFlow?.();
    state.needsRender = false; state.needsActivityRefresh = false;
    syncWorkspaceHeader();
    const main = $('#main');
    if (!offline && !state.token) { main.replaceChildren(el('div', { class: 'no-auth card' }, empty(t('请从本地启动器打开'), t('会话已失效，请重新打开工作台。'), button(t('重新连接'), () => location.reload(), 'primary')))); return; }
    if (!state.courseId) { main.replaceChildren(welcome()); return; }
    if (!state.detail) {
      if (state.courseLoadError) main.replaceChildren(el('div', { class: 'card', role: 'alert' }, empty(ui('课程加载未完成', 'Could not load the course'), state.courseLoadError,
        button(t('重试'), event => busy(event.currentTarget, () => refreshCourse()), 'primary'), 'book')));
      return;
    }
    const content = state.searchResults !== null ? searchPage() : ({ materials: materialsPage, overview: overviewPage, map: mapPage, focus: focusPage, chapters: chaptersPage, practice: practicePage, records: recordsPage }[state.page] || overviewPage)();
    const pending = supplements.candidates();
    if (pending) content.insertBefore(pending, content.querySelector(':scope > .page-heading')?.nextSibling || content.firstChild);
    main.replaceChildren(content);
    clearDetachedPagePreviews();
    updateJobBanner(content);
    if (state.page === 'chapters' && state.searchResults === null) {
      if (!state.chapterModeChange && state.chapterInsights?.key === chapterInsightsKey()) showMissingSlidesNotice(state.chapterInsights.data?.slides);
      loadChapterInsights();
    }
  }
  function renderBackgroundUpdate() {
    const list = document.querySelector('.practice-question-list');
    if (!list) { render(); return; }
    // Anchor to what is being read now, even if the reader scrolled during the request.
    const focused = document.activeElement;
    const summary = focused?.matches('.answer-dropdown > summary') ? focused : null;
    const bounds = summary?.getBoundingClientRect();
    const onSummary = bounds && bounds.bottom > 0 && bounds.top < innerHeight;
    const area = list.getBoundingClientRect();
    const y = (Math.max(0, area.top) + Math.min(innerHeight, area.bottom)) / 2;
    const card = (onSummary ? summary : document.elementFromPoint(area.left + area.width / 2, y))?.closest('.question-card');
    if (!card || !list.contains(card)) { render(); return; }
    const top = (onSummary ? summary : card).getBoundingClientRect().top;
    const id = card.dataset.practiceQuestion;
    render();
    const restored = document.querySelector(`.practice-question-list [data-practice-question="${CSS.escape(id)}"]`);
    if (!restored) return;
    const anchor = onSummary ? restored.querySelector('.answer-dropdown > summary') : restored;
    if (onSummary) anchor.focus({ preventScroll: true });
    window.scrollBy({ top: anchor.getBoundingClientRect().top - top, behavior: 'instant' });
  }
  function welcome() {
    return el('div', {}, heading(t('复习工作台')), el('div', { class: 'card' }, empty(t('暂无课程'), null, button(t('新建课程'), openCourseDialog, 'primary', 'plus'))));
  }
  function updateJobBanner(content) {
    if (offline) return;
    if (!content || state.searchResults !== null || state.page === 'materials' || (state.page === 'practice' && state.practiceOrigin === 'paper')) return;
    const previous = content.querySelector(':scope > .job-banner');
    const sorted = jobs();
    const active = priorityTasks(sorted)[0];
    if (!active) {
      if (previous?.contains(document.activeElement)) $('#main').focus({ preventScroll: true });
      previous?.remove();
    }
    else if (previous) replaceActivityNode(previous, jobBanner(active));
    else {
      const anchor = content.querySelector(':scope > #classroom-pending') || content.querySelector(':scope > .page-heading');
      content.insertBefore(jobBanner(active), anchor ? anchor.nextSibling : content.firstChild);
    }
  }
  function priorityTasks(sorted) {
    const rank = { danger: 0, warn: 1, live: 2, waiting: 3 };
    return sorted.filter(cancellableJob).map(job => ({ job, rank: rank[jobSignal(job)?.level] ?? 3 }))
      .sort((a, b) => a.rank - b.rank).map(item => item.job);
  }
  function updateTaskIndicator() {
    const control = navControls.get('materials');
    if (!control) return;
    const job = priorityTasks(jobs())[0];
    const signal = job && jobSignal(job);
    const previous = control.dataset.taskSignal;
    if (!signal) {
      delete control.dataset.taskSignal;
      control.removeAttribute('title');
      return;
    }
    const message = jobKindLabel(job) + ' · ' + signal.title;
    control.dataset.taskSignal = signal.level;
    control.title = message;
    // One notification on a change of severity, never on each heartbeat.
    if (signal.alert && previous && previous !== signal.level) toast(message, true);
  }
  function jobBanner(job) {
    const authorization = jobStatus(job) === 'awaiting_authorization';
    const signal = jobSignal(job);
    const message = authorization ? consentNotice(job) : !signal?.alert && systemText(job.message || job.progress_message);
    return el('div', { class: 'notice job-banner', 'data-job-id': job.id }, el('div', { class: 'job-icon' }, signal?.level === 'live' ? el('div', { class: 'spinner' }) : icon('clock')),
      el('div', { class: 'job-banner-body' }, el('strong', { text: jobKindLabel(job) }), message && el('p', { text: message }), jobProgress(job, signal), jobErrors(job)),
      authorization ? button(consentAction(job), () => openConsentDialog(job), 'primary small') : button(t('查看任务'), () => {
        navigate('materials');
        const target = $('#background-jobs [data-job-id="' + CSS.escape(job.id) + '"]') || $('#background-jobs');
        target?.scrollIntoView({ block: 'center' });
      }, 'secondary small'));
  }
  function jobDuration(seconds, approximate = false) {
    const time = Math.max(0, Math.floor(seconds));
    if (time < 60) return approximate ? t('不到 1 分钟') : msg`${time} 秒`;
    const minutes = approximate ? Math.ceil(time / 60) : Math.floor(time / 60);
    if (minutes < 60) return msg`${minutes} 分钟`;
    const remainder = minutes % 60;
    return msg`${Math.floor(minutes / 60)} 小时${remainder ? msg` ${remainder} 分钟` : ''}`;
  }
  // Heartbeats confirm a worker is alive. Only saved checkpoints count as forward progress.
  function jobSignal(job) {
    if (!cancellableJob(job) || jobStatus(job) === 'awaiting_authorization') return null;
    const now = Date.now();
    const age = stamp => {
      const time = Date.parse(stamp);
      return Number.isFinite(time) ? Math.max(0, Math.floor((now - time) / 1000)) : null;
    };
    const ago = seconds => ui(jobDuration(seconds) + '前', jobDuration(seconds) + ' ago');
    const signal = (level, title, detail) => ({ level, title, detail, alert: ['warn', 'danger'].includes(level) });
    if (state.courseLoadError) return signal('danger', ui('进度刷新失败', 'Progress unavailable'),
      ui('以下为上次状态，正在重新连接。', 'Showing the previous status while reconnecting.'));
    const pulse = age(job.heartbeat_at || job.last_heartbeat_at);
    const heartbeat = pulse == null ? '' : ui('最近心跳 ', 'Last heartbeat ') + ago(pulse);
    if (job.heartbeat_expired || (job.status === 'waiting_agent' && job.error?.includes?.('执行器已失联'))) {
      return signal('danger', ui('执行器已失联', 'Worker disconnected'),
        [heartbeat, ui('等待重新接手，已保存的进度保留。', 'Waiting for a worker to resume from saved progress.')].filter(Boolean).join(' · '));
    }
    if (!runningJob(job)) {
      const wait = age(job.updated_at || job.created_at);
      const runner = state.detail?.runner;
      const local = ['media', 'slides'].includes(job.kind);
      const manual = !local && runner?.available === false;
      const delayed = !manual && wait >= 120 && !runner?.active_job_id && !state.detail?.jobs?.some?.(runningJob);
      const hint = manual ? t('等待当前对话接手。') : delayed ? ui('请检查后台连接。', 'Check the worker connection.') : t('等待后台接单。');
      return signal(delayed ? 'warn' : 'waiting', delayed ? ui('长时间未接单', 'Pickup delayed') : ui('尚未开始', 'Not started'),
        [wait != null && ui('已等待 ', 'Queued for ') + jobDuration(wait), hint].filter(Boolean).join(' · '));
    }
    const elapsed = age(job.attempt_started_at || job.started_at) ?? job.elapsed_seconds;
    const checkpoint = age(job.last_progress_at);
    const idle = Math.min(checkpoint ?? Infinity, elapsed ?? Infinity);
    // The built-in workers report every 20–30 s. Lease expiry is decided by the server.
    if ((pulse ?? elapsed) >= 75) return signal('danger', ui('心跳延迟，可能已中断', 'Heartbeat overdue'),
      [heartbeat, ui('正在核实执行器状态。', 'Checking the worker connection.')].filter(Boolean).join(' · '));
    if (pulse == null) return signal('waiting', ui('等待执行器报告', 'Waiting for worker status'), '');
    if (Number.isFinite(idle) && idle >= 180) return signal('warn',
      ui('进度停留 ' + jobDuration(idle), 'No progress for ' + jobDuration(idle)),
      ui('执行器仍在线', 'Worker still online') + ' · ' + heartbeat);
    const change = checkpoint != null && checkpoint <= (elapsed ?? Infinity)
      ? ui('进度更新 ', 'Progress updated ') + ago(checkpoint) : ui('等待本轮首次进展', 'Waiting for the first update');
    return signal('live', ui('执行中', 'Running'), heartbeat + ' · ' + change);
  }
  function jobProgress(job, signal = jobSignal(job)) {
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
    let eta = '';
    if (signal?.level === 'live') {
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
      ...list(job.model_runs).map(run => [modelRole(run.role), frameworkName(run.framework), run.model, run.effort].join(' · ')),
      running && job.last_progress_at && signal?.alert && msg`最近进度 ${dateLabel(job.last_progress_at)}`,
      job.finished_at && !running && !waiting && msg`结束 ${dateLabel(job.finished_at)}`,
    ].filter(Boolean);
    const phase = job.last_stage ? ui('中断前 · ', 'Before disconnect · ') + systemText(job.last_stage) : systemText(job.stage || progress.phase);
    const steps = list(job.steps);
    const current = running && steps.find(step => ['running', 'processing'].includes(step.status));
    const unit = current?.title || current?.label || (job.kind === 'slide_explain' && job.input_sources?.[0]?.filename);
    const part = current?.progress;
    const currentCount = part?.total > 0 && Number.isFinite(part.completed) ? part.completed + '/' + part.total + ' ' + (t(part.unit) || t('项')) : '';
    const position = current && steps.length > 1 && ui('第 ' + (steps.indexOf(current) + 1) + '/' + steps.length + ' 项', 'Item ' + (steps.indexOf(current) + 1) + '/' + steps.length);
    const stepLabel = [position, unit && !phase?.includes(unit) && unit, currentCount].filter(Boolean).join(' · ');
    const showBar = percent != null || signal?.level === 'live';
    return el('div', { class: 'job-progress', 'data-signal': signal?.level, 'data-progress-id': job.id },
      signal && el('div', { class: 'job-signal' }, el('strong', { text: signal.title }), signal.detail && el('span', { text: signal.detail })),
      signal && phase && el('div', { class: 'job-stage', text: phase }),
      signal && stepLabel && el('div', { class: 'job-current', text: stepLabel, translate: 'no' }),
      (label || eta) && el('div', { class: 'inline-row space-between' }, label && el('span', { class: 'job-percent', text: label }), eta && el('span', { class: 'job-eta', text: eta })),
      showBar && el('div', { class: `job-progress-track${percent == null ? ' indeterminate' : ''}`, role: 'progressbar', 'aria-label': progress.phase ? msg`${systemText(progress.phase)}进度` : t('当前阶段进度'), 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': percent, 'aria-valuetext': label || t('进行中') }, el('span', { style: percent == null ? null : `width:${percent}%` })),
      !signal && phase && el('div', { class: 'job-stage', text: phase }),
      supplements.stats(job.classroom_stats),
      timing.length > 0 && el('div', { class: 'job-timing' }, ...timing.map(text => el('span', { text }))));
  }
  function jobDisclosure(job, className, defaultOpen, label, ...content) {
    const disclosures = courseActionContext?.disclosures;
    const key = `${job.id}:${className}`;
    return el('details', { class: className, open: disclosures?.get(key) ?? defaultOpen },
      el('summary', { text: label, onclick: ({ currentTarget }) => {
        if (job.id) disclosures?.set(key, !currentTarget.parentElement.open);
      } }), ...content);
  }
  function jobSteps(job) {
    const steps = list(job.steps);
    if (!steps.length) return null;
    const completed = steps.filter(step => ['complete', 'completed'].includes(step.status)).length;
    return jobDisclosure(job, 'job-steps', cancellableJob(job), msg`子任务 ${completed}/${steps.length}`,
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
    return button(msg`取消${jobKindLabel(job)}`, event => runCourseAction(event.currentTarget, async context => {
      await api('/api/jobs/cancel', { course_id: context.id, job_id: job.id });
      if (context !== courseActionContext) return;
      toast(msg`已取消${jobKindLabel(job)}。`);
      await refreshCourse();
    }), 'secondary small');
  }
  async function cancelCourseJobs(courseId) {
    const payload = { course_id: courseId };
    try { return await api('/api/jobs/cancel-all', payload); }
    catch (error) {
      // An older service can serve the updated UI while finishing a long build.
      if (![404, 405].includes(error.httpStatus)) throw error;
    }
    const read = () => api(url('/api/jobs', payload));
    const pending = (await read()).filter(cancellableJob);
    const parents = new Set(pending.flatMap(job => [job.id, job.settings?.parent_build_id]).filter(Boolean));
    const stopped = new Set();
    const cancel = async job => {
      try {
        await api('/api/jobs/cancel', { ...payload, job_id: job.id });
        stopped.add(job.id);
      } catch (error) {
        // A task may have completed since the snapshot. Check it below.
        if (error.httpStatus !== 400) throw error;
      }
    };
    // Clear the queue before releasing its running worker. A legacy media
    // cancellation may itself schedule slides or a paper under this build.
    for (const job of pending.sort((a, b) => Number(runningJob(a)) - Number(runningJob(b)))) await cancel(job);
    const related = job => cancellableJob(job) && (parents.has(job.id) || parents.has(job.settings?.parent_build_id));
    const remaining = (await read()).filter(related);
    if (remaining.length) {
      for (const job of remaining) await cancel(job);
      if ((await read()).some(related)) throw new Error(t('部分任务仍在运行或等待，请重试。'));
    }
    return { cancelled: stopped.size };
  }
  function cancelAllButton() {
    const control = button(t('全部取消整理'), event => runCourseAction(event.currentTarget, async context => {
      if (context.cancellingAll) return;
      context.cancellingAll = true;
      control.textContent = t('正在取消…');
      try {
        const result = await cancelCourseJobs(context.id);
        if (context !== courseActionContext) return;
        toast(result.cancelled ? msg`已取消 ${result.cancelled} 项任务，进度已保留。` : t('当前没有运行或等待的任务'));
        await refreshCourse();
      } finally {
        context.cancellingAll = false;
        if (context === courseActionContext) {
          const current = $('#cancel-all-jobs');
          if (current) { current.disabled = false; current.textContent = t('全部取消整理'); }
        }
      }
    }), 'danger small');
    control.id = 'cancel-all-jobs';
    control.title = t('取消本课程所有运行中和等待中的任务，保留已保存的内容。');
    if (courseActionContext?.cancellingAll) {
      control.disabled = true;
      control.textContent = t('正在取消…');
    }
    return control;
  }
  async function submitMissingSlideLessons(context, sourceIds) {
    const job = await api('/api/jobs', { course_id: context.id, kind: 'slide_batch', source_ids: sourceIds });
    if (context !== courseActionContext) return;
    await refreshCourse();
    if (context !== courseActionContext) return;
    toast(job.authorization_required ? consentNotice(job) : t('课件补齐任务已提交。'));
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
      remaining.length > 0 && button(t('补齐课件讲解'), event => runCourseAction(event.currentTarget, context => submitMissingSlideLessons(context, remaining)), 'secondary small'));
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
    const sorted = [...priorityTasks(allJobs), ...finished.slice(0, 8)];
    const total = [running.length && msg`${running.length} 项运行中`, waiting.length && msg`${waiting.length} 项等待`].filter(Boolean).join(' · ');
    const card = el('section', { id: 'background-jobs', class: 'card background-jobs' },
      section(t('后台任务'), total || t('当前没有运行或等待的任务'), total ? cancelAllButton() : null), slideCoverage());
    if (state.courseLoadError) card.append(notice(ui(`进度未刷新，以下为上次读取的状态。${state.courseLoadError}`,
      `Showing the last known job status. Refresh failed: ${state.courseLoadError}`), 'warning'));
    for (const issue of list(state.detail?.runner?.queue_errors)) {
      const label = state.courses.find(course => course.id === issue.course_id)?.name || issue.course_id;
      card.append(notice(ui(`课程「${label}」队列异常：${issue.message}`, `Queue issue in ${label}: ${issue.message}`), 'warning'));
    }
    if (!allJobs.length) { card.append(el('p', { class: 'small-text muted', text: t('暂无后台任务。') })); return card; }
    card.append(el('div', { class: 'job-list' }, ...sorted.map(job => {
      const status = jobStatus(job);
      const signal = jobSignal(job);
      const message = job.authorization_required ? t('等待本轮资料处理授权。') : systemText(job.message || job.progress_message);
      const color = job.review_only || ['completed', 'complete'].includes(status) ? 'teal' : ['interrupted', 'failed', 'error', 'cancelled'].includes(status) ? 'orange' : 'blue';
      return el('div', { class: 'job-item', 'data-job-id': job.id }, el('div', { class: 'inline-row' }, el('h4', { text: jobKindLabel(job) }), !signal && badge(jobLabel(job), color)),
        jobProgress(job, signal),
        message && el('p', { text: message }),
        !message && job.request && jobDisclosure(job, 'job-request', false, ui('整理要求', 'Task instructions'), el('p', { text: job.request })),
        ['build', 'paper'].includes(job.kind) && job.settings?.exam_exclusions && jobDisclosure(job, 'job-exclusions', false, ui('本次不考范围', 'Excluded from this task'),
          el('p', { class: 'exam-scope-text', translate: 'no', text: job.settings.exam_exclusions })),
        jobSteps(job), jobErrors(job),
        el('div', { class: 'job-actions inline-row' }, el('span', { class: 'subtle', text: dateLabel(job.updated_at || job.created_at || job.at) }),
          job.authorization_required && button(consentAction(job), () => openConsentDialog(job), 'primary small'), cancelJobButton(job),
          job.kind === 'build' && !job.review_only && ['interrupted', 'partial', 'error', 'failed'].includes(status) && button(t('继续整理'), event => runCourseAction(event.currentTarget, context => submitBuild(context, job)), 'secondary small')));
    })));
    return card;
  }
  function locatorLabel(locator) {
    if (locator == null || locator === '') return '';
    if (typeof locator !== 'object') return plain(locator);
    if (locator.line && (locator.line_end || locator.cell)) return supplements.lineLabel(locator);
    return [locator.page && msg`第 ${locator.page} 页`, locator.slide && msg`幻灯片 ${locator.slide}`, locator.text_block && msg`文本块 ${locator.text_block}`, locator.paragraph && msg`第 ${locator.paragraph} 段`, (locator.timestamp ?? locator.start ?? locator.time_start) != null ? msg`时间 ${locator.timestamp ?? locator.start ?? locator.time_start}` : '', locator.sheet && msg`工作表 ${locator.sheet}`].filter(Boolean).join(' · ') || plain(locator);
  }
  function jobErrors(job) {
    const raw = job.error_details; const items = Array.isArray(raw) ? raw : raw ? [raw] : job.error ? [job.error] : [];
    if (!items.length) return null;
    return jobDisclosure(job, 'job-errors', ['failed', 'error', 'partial', 'interrupted'].includes(jobStatus(job)), t('查看处理问题与位置'),
      ...items.map(item => typeof item === 'object' && item !== null ? el('div', { class: 'job-error-item' }, item.stage && el('p', { text: msg`阶段：${systemText(item.stage)}` }), item.filename && el('p', { class: 'break-anywhere', text: msg`文件：${item.filename}` }), item.locator && el('p', { text: msg`位置：${locatorLabel(item.locator)}` }), el('p', { text: systemText(item.message || item.error || item.reason || plain(item)) })) : el('p', { class: 'job-error-item', text: systemText(plain(item)) })));
  }
  function runnerStatusMessage(runner = {}) {
    if (runner.framework && runner.framework !== 'codex') {
      const name = frameworkName(runner.framework);
      if (runner.status === 'unavailable') return ui(name + ' 未就绪，请检查本机安装。任务保留在队列中。',
        name + ' is unavailable. Check your local installation. Jobs remain queued.');
      if (runner.status === 'idle') return ui('已检测到 ' + name + '，运行时验证账号和模型权限。',
        name + ' detected. Account and model access will be checked when the job runs.');
    }
    const active = jobs().find(job => job.id === runner.active_job_id);
    if (runner.message && (runner.status !== 'running' || (active && jobStatus(active) === 'running'))) return systemText(runner.message);
    return runner.available ? t('提交任务后，已授权资料可以自动处理。') : t('自动 Agent 暂未连接，任务将等待当前对话接手。');
  }
  function previewRibbon() {
    if (offline) return null;
    if (!isPreview()) return null;
    const manifest = currentBundle()?.manifest;
    // A preview may be fully written but have unreadable figures or unverified answers.
    // Only actual chapter plans count here. Source-only directory entries are not plans.
    const missing = chapters().filter(missingChapter);
    const back = state.detail.package && button(t('返回已完成版本'), () => { state.preview = false; render(); }, 'secondary small');
    if (!missing.length) return back ? el('div', { class: 'edition-switch' }, back) : null;
    const panel = jobDisclosure(manifest || {}, 'chapter-gaps', missing.length <= 3,
      ui(`还有 ${missing.length} 章待整理`, `Chapters to prepare: ${missing.length}`),
      el('div', { class: 'chapter-gap-links' }, missing.map(chapter =>
        button(chapter.title, () => {
          navigate('chapters', chapter.id);
          const target = $('#chapter-work-status');
          target?.focus({ preventScroll: true });
          target?.scrollIntoView({ block: 'center' });
        }, 'secondary small'))));
    panel.id = 'incomplete-chapters';
    return el('div', { class: 'chapter-notice' }, panel, back);
  }
  function locateSource(id, showReadingNote) {
    if (state.page !== 'materials') navigate('materials');
    const note = showReadingNote && $('.file-reading-note[data-reading-id="' + CSS.escape(id) + '"]');
    const target = note || $('.source-table [data-source-id="' + CSS.escape(id) + '"]')?.closest('tr');
    if (!target) return;
    if (note) note.closest('details').open = true;
    target.tabIndex = -1;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: note ? 'start' : 'center' });
  }
  function processingNotes() {
    if (offline) return null;
    const bundle = currentBundle(), manifest = bundle?.manifest;
    if (manifest?.status !== 'partial' || manifest.review_only) return null;
    const archive = new Map(sources().map((source, index) => [source.id, { source, index }]));
    const files = new Map();
    for (const item of list(bundle.source_issues)) {
      const row = files.get(item.source_id) || { ...item, labels: [] };
      const source = archive.get(item.source_id)?.source;
      if (['review', 'incomplete'].includes(item.kind) && list(source?.review_details).length) {
        row.readingNote = true;
        const ranges = list(source.review_details).flatMap(reviewPageRanges);
        if (ranges.length) row.location = reviewPageLabel(ranges.slice(0, 3)) + (ranges.length > 3 ? '…' : '');
      }
      const label = {
        changed: ui('资料版本有变化', 'Source changed'),
        unlinked: ui('尚未关联章节', 'Not linked to a chapter'),
        review: row.location ? ui(`${row.location}待核对`, `Check ${row.location}`) : source ? materialStatus(source) : ui('原页待核对', 'Check original pages'),
        incomplete: ui('文件未完整读取', 'File partially read'),
      }[item.kind];
      row.labels.push(label || systemText(item.message));
      files.set(item.source_id, row);
    }
    const original = new Set(list(manifest.original_question_ids));
    const saved = new Set(list(bundle.practice).map(q => q.id));
    const questions = allQuestions().filter(q => (saved.has(q.id)
      ? ['pending_generation', 'needs_support'].includes(q.answer_status) : original.has(q.id)));
    const modules = [
      manifest.overview_ready === false && ui('课程概览或总导图待整理', 'Course outline or mind map pending'),
      manifest.comparisons_ready === false && ui('重点对比总结待整理', 'Key comparisons pending'),
    ].filter(Boolean);
    if (!files.size && !questions.length && !modules.length) return null;
    const summary = [
      ui('整理明细', 'Processing details'),
      files.size && ui(`${files.size} 份资料`, `${files.size} files`),
      questions.length && ui(`${questions.length} 道题待核对`, `${questions.length} questions to check`),
      ...modules,
    ].filter(Boolean).join(' · ');
    const panel = jobDisclosure(manifest, 'processing-notes', false, summary);
    const show = () => {
      if (!panel.open || panel.childElementCount > 1) return;
      const rows = el('ul', {});
      for (const file of files.values()) {
        const entry = archive.get(file.source_id);
        const label = (entry ? '#' + (entry.index + 1) + ' ' : '') + file.filename;
        rows.append(el('li', {}, el('span', { text: file.labels.join(' · ') }),
          entry ? button(el('span', { translate: 'no', text: label }), () => locateSource(file.source_id, file.readingNote), 'text small')
            : el('strong', { translate: 'no', text: label })));
      }
      for (const q of questions) {
        const reason = q.answer_status === 'needs_support' ? ui('答案依据不足', 'Answer lacks evidence')
          : ui('答案与解析待补充', 'Solution pending');
        rows.append(el('li', {}, el('span', { text: [q.chapter_title, reason].filter(Boolean).join(' · ') }),
          practiceLink(q, inline(el('span', { 'data-study-text': '' }), safeQuestionText(q), false), 'text small', 'pending')));
      }
      if (rows.childElementCount) panel.append(rows);
      for (const label of modules) panel.append(el('p', { text: label }));
    };
    panel.addEventListener('toggle', show);
    show();
    return panel;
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
    if (offline && (!offline.deck(detail.source_id) || crop)) return null;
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
    const materialCount = sources().length + list(state.detail?.code_library?.files).length;
    const active = activeChapter(); const focus = allFocus(); const attempts = list(state.detail.attempts); const hasSources = materialCount > 0;
    const progress = items.length && el('div', { class: 'hero-progress' },
      el('div', { class: 'hero-progress-label' }, el('span', { id: 'reading-progress-label', text: t('章节阅读进度') }), el('strong', { text: `${percent}%`, 'aria-hidden': 'true' })),
      el('progress', { value: readCount, max: items.length, 'aria-labelledby': 'reading-progress-label' }));
    const hero = el('div', { class: 'hero' }, el('div', { class: 'hero-copy' }, inline(el('h2'), active ? active.title : hasSources && !sources().length ? ui('代码资料已登记', 'Code indexed') : hasSources ? t('待整理') : t('暂无资料'), false), active?.summary && inline(el('p'), active.summary, false), button(active?.chapter_kind === 'topic' ? ui('继续旧专题', 'Continue earlier topic') : active ? t('继续学习') : hasSources && !sources().length ? ui('查看代码', 'Browse code') : hasSources ? t('整理资料') : t('导入资料'), () => navigate(active ? 'chapters' : 'materials'), 'primary', 'arrow')), progress || null);
    const stats = el('div', { class: 'stat-grid' }, ...[[materialCount, t('课程资料'), ui('份', materialCount === 1 ? 'file' : 'files'), 'files', ''], [items.length, t('复习章节'), ui('章', items.length === 1 ? 'chapter' : 'chapters'), 'chapters', 'blue'], [focus.length, t('重点知识'), ui('项', focus.length === 1 ? 'item' : 'items'), 'focus', 'orange'], [attempts.length, t('累计练习'), ui('次', attempts.length === 1 ? 'attempt' : 'attempts'), 'practice', 'purple']].map(([value, label, unit, ico, color]) => el('div', { class: 'stat-card' }, el('div', {}, el('div', { class: 'stat-label', text: label }), el('div', { class: 'stat-value' }, value, ui('', ' '), el('small', { text: unit }))), el('div', { class: `stat-icon ${color}` }, icon(ico)))));
    const chapterList = el('section', { class: 'card' }, section(t('章节'), msg`${readCount} / ${items.length} 章已读或自评理解`, button(t('全部章节 →'), () => navigate('chapters'), 'text')),
      items.length ? el('div', {}, ...items.slice(0, 6).map(chapterRow)) : el('p', { class: 'small-text muted', text: t('暂无章节') }));
    const priorities = el('section', { class: 'card' }, section(t('重点'), null, button(t('重点清单 →'), () => navigate('focus'), 'text')),
      focus.length ? el('div', {}, ...focus.slice(0, 4).map(item => el('div', { class: 'chapter-row' }, el('div', { class: 'chapter-row-body' }, inline(el('div', { class: 'chapter-row-title' }), focusTitle(item), false), focusNote(item) && inline(el('div', { class: 'chapter-meta' }), focusNote(item), false)), badge(t(focusTypes[focusType(item)].short), focusType(item))))) : el('p', { class: 'small-text muted', text: t('暂无重点') }));
    const body = el('div', {}, heading(t('复习总览'), null, [badge(modeText(course.mode), course.mode || 'teal')]), previewRibbon(), processingNotes(), hero, stats, supplements.overview(),
      el('div', { class: 'grid-two' }, chapterList, el('div', { class: 'stack' }, priorities)));
    if (currentBundle()?.overview) body.append(el('section', { class: 'card section-spacer' }, section(t('课程知识概览')), markdown(currentBundle().overview)));
    return body;
  }
  function chapterRow(chapter, index) {
    const progress = directoryProgress(chapter);
    const label = missingChapter(chapter) ? chapterWorkLabel(chapter) : progress.label || sourceStatus(chapter) || t('未读');
    return el('div', { class: 'chapter-row' }, el('div', { class: 'chapter-number', text: String(index + 1).padStart(2, '0') }), el('div', { class: 'chapter-row-body' }, inline(el('div', { class: 'chapter-row-title' }), chapter.title, false), el('div', { class: 'chapter-meta', text: label })), button(t('查看'), () => navigate('chapters', chapter.id), 'secondary small'));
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
    codeLibrary.updateCount();
    const pending = $('#pending-select-all');
    if (pending) {
      pending.checked = state.files.length > 0 && state.selectedFiles.size === state.files.length;
      pending.indeterminate = state.selectedFiles.size > 0 && state.selectedFiles.size < state.files.length;
      $('#pending-selection-count').textContent = msg`已选择 ${state.selectedFiles.size} / ${state.files.length} 份`;
    }
    const node = $('#build-scope-summary');
    if (node) node.textContent = msg`本轮范围：已归档资料 ${selectedSourceIds().length} 份 + 待导入文件 ${state.selectedFiles.size} 份`;
    const count = $('#archive-selection-count');
    if (count) count.textContent = msg`本轮已选 ${selectedSourceIds().length} / ${sources().length} 份`;
    const all = $('#archive-select-all');
    if (all) { all.checked = sources().length > 0 && selectedSourceIds().length === sources().length; all.indeterminate = selectedSourceIds().length > 0 && selectedSourceIds().length < sources().length; }
  }
  const kindNames = { auto: '自动识别', material: '课件 / 教材', course_focus: '课程重点', exam: '往年试卷', exercise: '练习 / 自测题', classroom: '课堂记录', code: '代码文件', audio: '课堂录音', solution: '参考答案', transcript: '课堂逐字记录', summary: '课堂纪要' };
  const selectableKindNames = Object.fromEntries(Object.entries(kindNames).filter(([kind]) => !['solution', 'transcript', 'summary'].includes(kind)));
  function kindFor(file) {
    if (state.fileKinds[file.path]) return state.fileKinds[file.path];
    if (supplements.codeFile(file.name || file.path)) return 'code';
    if (file.kind && selectableKindNames[file.kind]) return file.kind;
    if (/\.(m4a|mp3|wav|ogg|flac|aac|wma|mp4|webm)$/i.test(file.path || file.name)) return 'audio';
    return 'auto';
  }
  function pdfRoleSelect(source) {
    const auto = source.pdf_role ? t('自动识别') : source.pdf_display === 'slides'
      ? ui('自动 · PPT 课件', 'Auto · Slides') : ui('自动 · 教材', 'Auto · Textbook');
    const choices = { auto, slides: t('按 PPT 讲解'), book: t('作为教材') };
    const select = el('select', { class: 'pdf-role', 'data-pdf-role': source.id,
      'aria-label': msg`${source.filename} 的资料类型` },
      ...Object.entries(choices).map(([value, text]) => el('option', { value, text })));
    select.value = source.pdf_role || 'auto';
    select.onchange = () => runCourseAction(select, async context => {
      try {
        await api('/api/pdf-role', { course_id: context.id, source_id: source.id, pdf_role: select.value });
      } catch (error) {
        select.value = source.pdf_role || 'auto';
        throw error;
      }
      if (context !== courseActionContext) return;
      state.chapterInsights = state.chapterInsightsRequest = null;
      await refreshCourse();
      if (context !== courseActionContext) return;
      const pending = list(state.detail?.slide_coverage?.decks).some(d => d.source_id === source.id && d.status === 'pending');
      toast(pending ? ui('已加入 PPT 讲解，可点「补齐课件讲解」生成。', 'Added to slides. Select “Finish missing slide explanations” to generate lessons.')
        : ui('已保存 PDF 用途。', 'PDF preference saved.'));
    });
    return select;
  }
  function archivedKind(source) {
    const kind = t(kindNames[source.kind]) || source.kind || t('课程资料');
    if (['exam', 'audio', 'code', 'classroom', 'summary', 'transcript'].includes(source.kind)) return kind;
    const marked = state.examSources.has(source.id);
    const pdf = source.kind === 'material' && /\.pdf$/i.test(source.filename);
    return el('div', { class: 'archive-kind' }, pdf && !marked ? pdfRoleSelect(source)
      : el('span', { text: marked ? t('往年试卷（本轮）') : kind }), el('button', {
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
    form.addEventListener('submit', event => { event.preventDefault(); runCourseAction(submit, async context => {
      const query = isbn.value.trim();
      const result = await api('/api/isbn', { isbn: query, course_id: context.id });
      if (context !== courseActionContext || isbn.value.trim() !== query) return;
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
          el('div', { class: 'focus-candidate-actions' }, field(t('重点标题'), editor), button(t('确认重点'), event => runCourseAction(event.currentTarget, async context => {
            const title = editor.value.trim();
            if (!title) throw new Error(t('请输入核对后的重点标题。'));
            await api('/api/focus-confirm', { course_id: context.id, candidate_id: item.id, title });
            if (context !== courseActionContext) return;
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
  function pendingFileRow(file) {
    const choices = { ...selectableKindNames };
    if (/\.pdf$/i.test(file.name || file.path)) {
      choices.material = '课件 / 教材（自动）';
      choices.pdf_slides = '按 PPT 讲解';
      choices.pdf_book = '作为教材';
    }
    const select = el('select', { 'aria-label': msg`${file.name} 的资料类型`, onchange: e => { state.fileKinds[file.path] = e.target.value; } },
      ...Object.entries(choices).map(([value, title]) => el('option', { value, text: t(title) })));
    select.value = kindFor(file);
    return el('div', { class: 'file-item' }, el('label', {}, el('input', { type: 'checkbox', 'data-pending-path': file.path, checked: state.selectedFiles.has(file.path), onchange: e => { e.target.checked ? state.selectedFiles.add(file.path) : state.selectedFiles.delete(file.path); updateScopeSummary(); } }), el('span', { class: 'type-icon', text: (file.name || file.path).split('.').pop().slice(0, 4).toUpperCase() }), el('span', {}, el('span', { class: 'file-name', text: file.name || file.path.split(/[\\/]/).pop(), title: file.path }), el('span', { class: 'file-size', text: humanSize(file.size) }))), select);
  }
  function pendingFilesPanel() {
    const ordinary = state.files.filter(f => !codeLibrary.isCode(f));
    const all = el('input', { id: 'pending-select-all', type: 'checkbox', checked: !!state.files.length && state.selectedFiles.size === state.files.length,
      'aria-label': t('全选资料'), onchange: () => {
        for (const file of state.files) all.checked ? state.selectedFiles.add(file.path) : state.selectedFiles.delete(file.path);
        for (const control of panel.querySelectorAll('[data-pending-path]')) control.checked = all.checked;
        updateScopeSummary();
      } });
    all.indeterminate = state.selectedFiles.size > 0 && state.selectedFiles.size < state.files.length;
    const panel = el('div', { id: 'pending-files' },
      el('div', { class: 'file-toolbar', hidden: !state.files.length }, el('label', { class: 'inline-row' }, all,
        el('span', { id: 'pending-selection-count', text: msg`已选择 ${state.selectedFiles.size} / ${state.files.length} 份` })),
        button(t('清空选择列表'), () => { state.files = []; state.selectedFiles.clear(); panel.replaceWith(pendingFilesPanel()); updateScopeSummary(); }, 'text')),
      codeLibrary.pending(state.files, pendingFileRow),
      el('div', { class: 'file-list', hidden: !ordinary.length }, ...ordinary.map(pendingFileRow)),
      !state.files.length && empty(t('未选择文件'), '', null, 'materials'));
    return panel;
  }
  function skipLabel(count) {
    return ui('已跳过 ' + count + ' 项', 'Skipped ' + count + (count === 1 ? ' item' : ' items'));
  }
  function skippedPanel(context) {
    const items = context.skippedFiles;
    const panel = el('details', { id: 'skipped-files', hidden: !items.size, open: context.skippedOpen ?? items.size <= 5 },
      el('summary', { text: skipLabel(items.size) }));
    if (!items.size) return panel;
    panel.addEventListener('toggle', () => { if (panel.isConnected) context.skippedOpen = panel.open; });
    const rows = el('ul', { class: 'skipped-file-list' });
    const iterator = items.entries();
    const more = button(t('显示更多'), appendRows, 'text small');
    function appendRows() {
      for (let i = 0; i < 50; i++) {
        const next = iterator.next();
        if (next.done) break;
        const [name, reason] = next.value;
        rows.append(el('li', {}, el('bdi', { text: name, translate: 'no' }), el('span', { text: t(reason) })));
      }
      more.hidden = rows.childElementCount >= items.size;
    }
    appendRows();
    const clear = button(t('清除提示'), () => {
      items.clear();
      delete context.skippedOpen;
      panel.replaceWith(skippedPanel(context));
    }, 'text small');
    clear.id = 'clear-skipped-files';
    panel.append(rows, el('div', { class: 'inline-row space-between' }, more, clear));
    return panel;
  }
  function showSkipped(context, items) {
    if (context !== courseActionContext || !items?.length) return;
    for (const item of items) context.skippedFiles.set(item.name, item.reason);
    $('#skipped-files')?.replaceWith(skippedPanel(context));
  }
  function handleSkipped(context, result) {
    if (context !== courseActionContext) return true;
    const skipped = list(result.skipped);
    showSkipped(context, skipped);
    const excluded = new Set(skipped.map(item => item.path).filter(Boolean));
    if (excluded.size) {
      state.files = state.files.filter(file => !excluded.has(file.path));
      for (const path of excluded) { state.selectedFiles.delete(path); delete state.fileKinds[path]; }
      $('#pending-files')?.replaceWith(pendingFilesPanel());
      updateScopeSummary();
    }
    if (result.kind !== 'skipped') return false;
    toast(t('没有可整理的文件，未创建任务。'));
    return true;
  }
  function uploadIssues(context) {
    const errors = [...context.failedUploads];
    return el('div', { id: 'upload-issues', hidden: !errors.length },
      ...errors.map(([file, issue]) => el('div', { class: 'notice warning' },
        el('span', { text: ui(`${file.name} 添加失败：${issue.message}`, `Could not add ${file.name}: ${issue.message}`) }),
        button(t('重试'), event => runCourseAction(event.currentTarget, active => uploadFiles(active, [file], issue.kind)), 'secondary small'))));
  }
  function examExclusionsForm(course) {
    const context = courseActionContext;
    const label = ui('不考范围（可选）', 'Excluded exam topics (optional)');
    const input = el('textarea', { id: 'exam-exclusions', name: 'exam_exclusions', rows: 2,
      value: context.examExclusionsDraft ?? course.exam_exclusions ?? '',
      placeholder: ui('例如：第 8 章整章、Hive 分桶表的建表语法', 'For example: all of Chapter 8 and the syntax for creating Hive bucketed tables'),
      'aria-describedby': 'exam-exclusions-help', oninput: event => { context.examExclusionsDraft = event.target.value; } });
    const save = el('button', { type: 'submit', class: 'button secondary small', text: ui('保存不考范围', 'Save exclusions') });
    return el('form', { class: 'exam-scope-form', 'aria-labelledby': 'exam-exclusions-label', onsubmit: event => {
      event.preventDefault();
      runCourseAction(save, async active => {
        const draft = input.value;
        const saved = await api('/api/exam-scope', { course_id: active.id, exam_exclusions: draft.trim() });
        if (active !== courseActionContext) return;
        state.detail.course.exam_exclusions = saved.exam_exclusions;
        if (active.examExclusionsDraft === draft) delete active.examExclusionsDraft;
        toast(saved.exam_exclusions ? ui('已保存本课程的不考范围。', 'Exclusions saved for this course.')
          : ui('已清除本课程的不考范围。', 'Exclusions cleared for this course.'));
      });
    } }, el('label', { class: 'field-label', for: input.id, id: 'exam-exclusions-label', text: label }), input,
    el('div', { class: 'inline-row space-between' },
      el('small', { class: 'muted', id: 'exam-exclusions-help', text: ui('提交整理时自动保存，本课程以后沿用。清空并保存可恢复全部范围。', 'Saved when you submit and reused for this course. Clear and save to include all topics.') }), save));
  }
  function materialsPage() {
    const course = currentCourse(); const path = el('input', { value: state.materialPath, placeholder: t('选择课程资料所在的文件夹'), 'aria-label': t('资料文件夹路径'), oninput: e => { state.materialPath = e.target.value; } });
    const fileContainer = el('div', { class: 'card' }, section(t('添加课程资料'), ui('课件、试题、课堂记录、录音、源代码和 Notebook', 'Slides, papers, class records, recordings, code and notebooks')),
      el('div', { class: 'path-row' }, path, button(t('选择文件夹'), e => runCourseAction(e.currentTarget, context => pickFiles(context, 'directory')), 'secondary'), button(t('扫描文件'), e => runCourseAction(e.currentTarget, context => scanDirectory(context, path.value)), 'primary')),
      el('div', { class: 'inline-row' }, button(t('选择文件'), e => runCourseAction(e.currentTarget, context => pickFiles(context, 'files')), 'secondary small', 'files'), button(t('添加课堂录音'), e => runCourseAction(e.currentTarget, context => pickFiles(context, 'audio')), 'secondary small', 'plus')));
    fileContainer.append(skippedPanel(courseActionContext), pendingFilesPanel(), uploadIssues(courseActionContext), examExclusionsForm(course));
    const request = el('textarea', { placeholder: ui('可选，例：用表格对比易混概念', 'For example: compare similar concepts in a table'), value: state.request, oninput: e => { state.request = e.target.value; }, 'aria-label': t('补充整理要求') });
    fileContainer.append(field(t('整理要求'), request), el('p', { id: 'build-scope-summary', class: 'build-scope-summary', text: msg`本轮范围：已归档资料 ${selectedSourceIds().length} 份 + 待导入文件 ${state.selectedFiles.size} 份` }), el('div', { class: 'inline-row section-spacer' }, button(t('提交整理任务'), e => runCourseAction(e.currentTarget, submitBuild), 'primary', 'arrow'), badge(state.detail?.runner?.available ? t('自动 Agent 已连接') : t('等待当前对话 Agent 接手'), state.detail?.runner?.available ? 'teal' : 'outlined')), el('p', { class: 'action-note', text: t('勾选资料并提交，工作台会一起处理课件、扫描页、手写重点和试题。') }));
    const candidateCount = focusCandidates().length;
    if (candidateCount) fileContainer.append(button(msg`校对手写重点（${candidateCount}）`, () => navigate('focus'), 'text small'));
    const settings = settingsCard(course);
    const runner = state.detail?.runner || {}; const runnerCard = el('section', { class: 'card' }, section(t('Agent 状态')), el('div', { class: 'inline-row' }, badge(runner.available ? t('已连接自动 Agent') : t('等待当前对话接手'), runner.available ? 'teal' : 'orange')), el('p', { id: 'runner-status-message', class: 'small-text muted section-spacer', text: runnerStatusMessage(runner) }), el('p', { class: 'settings-description', text: t('新增资料或更换课程时需要授权。') }), el('div', { class: 'section-spacer' }, button(t('撤销本课程授权'), () => openRevokeConsentDialog(), 'text')));
    const sourceCard = el('section', { class: 'card' }, section(t('已归档资料'), msg`${sources().length} 份`));
    const unlinked = new Set(list(currentBundle()?.source_issues).filter(issue => issue.kind === 'unlinked').map(issue => issue.source_id));
    if (sources().length) {
      const all = el('input', { id: 'archive-select-all', type: 'checkbox', checked: selectedSourceIds().length === sources().length, 'aria-label': t('本轮全选已归档资料'), onchange: e => {
        sources().forEach(source => e.target.checked ? state.sourceSelection.add(source.id) : state.sourceSelection.delete(source.id));
        saveSourceSelection(); sourceCard.querySelectorAll('input[data-source-id]').forEach(input => { input.checked = state.sourceSelection.has(input.dataset.sourceId); }); updateScopeSummary();
      } }); all.indeterminate = selectedSourceIds().length > 0 && selectedSourceIds().length < sources().length;
      sourceCard.append(el('div', { class: 'file-toolbar' }, el('label', { class: 'inline-row' }, all, t('本轮全选')), el('span', { id: 'archive-selection-count', text: msg`本轮已选 ${selectedSourceIds().length} / ${sources().length} 份` })),
        el('div', { class: 'table-scroll' }, el('table', { class: 'source-table' }, el('thead', {}, el('tr', {}, el('th', { text: t('本轮') }), el('th', { text: t('资料名称') }), el('th', { text: t('类型') }), el('th', { text: t('状态') }))), el('tbody', {}, ...sources().map(source => el('tr', {}, el('td', {}, el('input', { type: 'checkbox', 'data-source-id': source.id, 'aria-label': msg`本轮整理 ${source.filename || source.name || source.id}`, checked: state.sourceSelection.has(source.id), onchange: e => {
          e.target.checked ? state.sourceSelection.add(source.id) : state.sourceSelection.delete(source.id); saveSourceSelection(); updateScopeSummary();
        } })), el('td', { text: source.filename || source.name || source.id }), el('td', {}, archivedKind(source)), el('td', { class: `source-status-${source.status}` },
          materialStatus(source), unlinked.has(source.id) && el('div', { text: ui('尚未关联章节', 'Not linked to a chapter') }))))))));
    }
    else sourceCard.append(el('p', { class: 'small-text muted', text: t('暂无已归档资料。') }));
    const concerns = sources().filter(source => list(source.warnings).length || list(source.review_details).length);
    if (concerns.length) sourceCard.append(el('details', { class: 'section-spacer' },
      el('summary', { text: ui('查看各文件的读取情况', 'View file reading notes') }),
      ...concerns.map(source => el('section', { class: 'file-reading-note', 'data-reading-id': source.id }, el('strong', { text: source.filename, translate: 'no' }),
        reviewNotes(list(source.warnings).map(plain), source.review_details)))));
    const pending = currentBundle()?.manifest;
    const notes = list(pending?.warnings).filter(note => !/^章节未完成[：:]/.test(note));
    if (pending?.status === 'partial' && !pending.review_only && notes.length)
      sourceCard.append(el('details', { class: 'section-spacer' }, el('summary', { text: ui('整理时的核对记录', 'Notes from processing') }),
        ...notes.map(note => el('p', { text: systemText(plain(note)) }))));
    return el('div', {}, heading(t('资料与设置'), '', [badge(modeText(course.mode), course.mode),
      button(ui('模型与推理', 'Model settings'), openModelSettings, 'secondary small model-settings-open')]),
      previewRibbon(), processingNotes(),
      el('div', { class: 'grid-two' }, el('div', { class: 'stack' }, fileContainer, codeLibrary.controls(), sourceCard, isbnCard(), focusCandidatesCard()),
        el('div', { class: 'stack' }, backgroundJobsCard(), settings, runnerCard)));
  }
  function frameworkName(id = 'codex') {
    return { codex: 'Codex', claude: 'Claude Code', dsh: 'DeepSeek Harness' }[id] || id;
  }
  function consentNotice(job) {
    const name = frameworkName(job.authorization?.framework);
    return ui('任务已保存，等待你授权 ' + name + ' 处理选中资料。', 'Task saved. Authorize ' + name + ' to process the selected materials.');
  }
  function consentAction(job) {
    const name = frameworkName(job.authorization?.framework);
    return ui('允许 ' + name + ' 处理', 'Authorize ' + name);
  }
  function modelRole(role) {
    return {
      organize: ui('资料归类与目录', 'Summaries and outlines'),
      slides: ui('PPT 讲解', 'Slide explanations'),
      analysis: ui('章节、习题与答疑', 'Chapters, exercises and Q&A'),
      fixed: ui('所有模型任务', 'All model tasks')
    }[role] || role;
  }
  async function openModelSettings() {
    if ($('dialog[open]')) return;
    const dialog = el('dialog', { id: 'model-settings', 'aria-labelledby': 'model-settings-title' });
    const title = el('h2', { id: 'model-settings-title', text: ui('模型与推理', 'Model settings') });
    const error = el('p', { class: 'error-text', role: 'alert' });
    const body = el('div', { class: 'dialog-body' }, title,
      el('p', { class: 'settings-description', text: ui('只影响本工作台后续任务。各框架单独保存设置，切换后需核对资料授权。',
        'Applies to future jobs in this workspace. Each framework has separate settings and material consent.') }));
    const fields = el('div', {}, el('div', { class: 'spinner' }));
    const cancel = button(t('取消'), () => dialog.close(), 'secondary');
    const actions = el('div', { class: 'dialog-actions' }, cancel);
    body.append(fields, error, actions);
    dialog.append(body);
    document.body.append(dialog);
    dialog.addEventListener('close', () => dialog.remove(), { once: true });
    dialog.addEventListener('cancel', e => { if (dialog.getAttribute('aria-busy') === 'true') e.preventDefault(); });
    dialog.showModal();
    try {
      const info = await api('/api/model-settings');
      const { models, settings, defaults, warning } = info;
      if (!dialog.open) return;
      if (!models || !settings?.profiles || !defaults?.profiles) throw new Error(ui('请在当前任务结束后重启工作台，加载模型设置。', 'Restart the workbench after the current job to load model settings.'));
      error.textContent = warning || '';
      const frameworks = info.frameworks || { codex: info };
      let selected = settings.framework || 'codex';
      const drafts = Object.fromEntries(Object.entries(frameworks).map(([key, data]) => [key, structuredClone(data.settings)]));
      function select(name, choices, value, onChange) {
        const control = el('select', { name, onchange: event => onChange(event.target.value) },
          ...Object.entries(choices).map(([key, text]) => el('option', { value: key, text })));
        control.value = value;
        return control;
      }
      function draw() {
        const draft = drafts[selected];
        const { models, installed } = frameworks[selected];
        const modelNames = Object.fromEntries(Object.keys(models).map(id => [id, id]));
        const choices = Object.fromEntries(Object.entries(frameworks).map(([id, row]) => [id, row.label || frameworkName(id)]));
        const backend = select('framework', choices, selected, value => {
          selected = value;
          error.textContent = frameworks[value].warning || '';
          draw();
          fields.querySelector('[name=framework]').focus();
        });
        const mode = select('policy', { auto: ui('按任务自动调整', 'Automatic by task'), fixed: ui('统一使用一组设置', 'Use one setting for all tasks') },
          draft.mode, value => { draft.mode = value; draw(); fields.querySelector('[name=policy]').focus(); });
        fields.replaceChildren(field(ui('执行框架', 'Agent framework'), backend));
        if (installed === false) fields.append(el('p', { class: 'error-text', role: 'status', text: ui(
          '未检测到 ' + frameworkName(selected) + ' 命令。可先保存，任务会等待连接，不会自动改用其他框架。',
          frameworkName(selected) + ' CLI not detected. You can save settings. Jobs will wait without switching frameworks.') }));
        if (selected === 'dsh') fields.append(el('p', { class: 'settings-description', text: ui(
          '使用 dsh headless 的 deepseek-official 服务和已有凭据。框架会在本机保留会话。',
          'Uses dsh headless with the deepseek-official route and existing credentials. The framework saves local sessions.') }));
        if (selected === 'claude') fields.append(el('p', { class: 'settings-description', text: ui(
          '使用 Claude Code 已配置的服务。整理需要本地工作台命令权限。',
          'Uses the provider configured in Claude Code. Organization requires permission for local workbench commands.') }));
        fields.append(field(ui('使用方式', 'Routing'), mode));
        const roles = draft.mode === 'auto' ? ['organize', 'slides', 'analysis'] : ['fixed'];
        for (const role of roles) {
          const entry = draft.profiles[role];
          const levels = models[entry.model];
          const model = select(role + '-model', modelNames, entry.model, value => {
            entry.model = value;
            const supported = models[value];
            if (!supported.includes(entry.effort)) entry.effort = role === 'organize' ? supported[0] : supported.at(-1);
            draw();
            fields.querySelector('[name="' + role + '-model"]').focus();
          });
          const effort = select(role + '-effort', Object.fromEntries(levels.map(level => [level, level])),
            entry.effort, value => { entry.effort = value; });
          fields.append(el('fieldset', { class: 'model-row' }, el('legend', { text: modelRole(role) }),
            el('div', { class: 'model-pair' }, field(ui('模型', 'Model'), model), field(ui('推理强度', 'Reasoning effort'), effort))));
        }
        fields.append(el('p', { class: 'settings-description', text: ui(
          '完整章节包含习题解析。涉及试卷、代码或课堂记录的整合任务直接采用章节档位。本地识别和文件扫描不调用模型。',
          'Chapters include worked answers. Mixed builds with exams, code or class notes use the chapter setting. Local recognition and scans do not use a model.') }));
      }
      const reset = button(ui('恢复默认值', 'Reset defaults'), () => { drafts[selected] = structuredClone(frameworks[selected].defaults); error.textContent = ''; draw(); }, 'text small');
      const save = button(ui('保存设置', 'Save settings'), async () => {
        setDialogPending(dialog, true);
        error.textContent = '';
        try {
          await api('/api/model-settings', drafts[selected]);
          dialog.close();
          toast(ui('已保存，从下一项后台任务生效。', 'Saved. Applies from the next background job.'));
          if (settings.framework !== drafts[selected].framework) await refreshCourse({ quiet: true, activityOnly: true });
        } catch (err) { error.textContent = err.message; }
        finally { setDialogPending(dialog, false); }
      }, 'primary');
      actions.prepend(reset);
      actions.append(save);
      draw();
    } catch (err) {
      fields.replaceChildren();
      error.textContent = err.httpStatus === 404
        ? ui('请在当前任务结束后重启工作台，加载模型设置。', 'Restart the workbench after the current job to load model settings.')
        : err.message;
    }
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
    form.addEventListener('submit', e => { e.preventDefault(); runCourseAction(save, async context => {
      if (!(+pass.value > 0 && +max.value >= +pass.value)) throw new Error(t('及格线应大于零且不超过卷面满分。'));
      const draft = state.goalDraft;
      await api('/api/mode', { course_id: context.id, mode, score_max: +max.value, passing_score: +pass.value });
      if (context !== courseActionContext) return;
      if (state.goalDraft === draft) state.goalDraft = null;
      toast(t('复习目标已保存，后续整理将使用新目标。')); await refreshCourse();
    }); });
    return el('section', { class: 'card' }, section(t('复习目标'), ''), form);
  }
  function mergeFiles(files) {
    for (const value of list(files)) { const file = typeof value === 'string' ? { path: value, name: value.split(/[\\/]/).pop() } : value; if (!file.path) continue; if (!state.files.some(f => f.path === file.path)) state.files.push(file); state.selectedFiles.add(file.path); }
  }
  async function pickFiles(context, kind) {
    const input = el('input', { type: 'file', multiple: true, hidden: true });
    if (kind === 'directory') { input.setAttribute('webkitdirectory', ''); input.setAttribute('directory', ''); }
    else input.accept = kind === 'audio' ? '.mp3,.m4a,.wav,.aac,.flac,.ogg,.mp4,.webm' : supplements.accept;
    const selected = await new Promise(resolve => {
      input.addEventListener('change', () => { const files = [...input.files]; input.remove(); resolve(files); }, { once: true });
      input.addEventListener('cancel', () => { input.remove(); resolve([]); }, { once: true });
      document.body.append(input); input.click();
    });
    if (context !== courseActionContext) return;
    const files = [], skipped = [];
    for (const file of selected) {
      const reason = supplements.fileSkipReason(file);
      if (reason) skipped.push({ name: file.webkitRelativePath || file.name, reason });
      else files.push(file);
    }
    showSkipped(context, skipped);
    if (selected.length) await uploadFiles(context, files, kind, skipped.length);
  }
  async function uploadFiles(context, files, kind, skippedCount = 0) {
    let savedCount = 0;
    for (let n = 0; n < files.length; n++) {
      if (context !== courseActionContext) return;
      const file = files[n];
      if (context.uploading.has(file)) continue;
      context.uploading.add(file);
      try {
        toast(msg`正在添加资料 ${n + 1} / ${files.length}…`);
        const params = new URLSearchParams({ course_id: context.id, filename: file.name });
        if (file.webkitRelativePath) params.set('relative_path', file.webkitRelativePath);
        const address = `/api/upload?${params}`;
        const response = await fetch(address, { method: 'POST', headers: { 'X-Session-Token': state.token, 'Content-Type': 'application/octet-stream' }, body: file });
        const result = await response.json();
        if (!response.ok || !result.ok) throw new Error(result.error || t('文件添加失败'));
        if (context !== courseActionContext) return;
        const saved = result.data;
        if (saved.skipped?.length) {
          skippedCount += saved.skipped.length;
          showSkipped(context, saved.skipped);
          context.failedUploads.delete(file);
          continue;
        }
        if (file.webkitRelativePath) saved.name = file.webkitRelativePath;
        if (kind === 'audio') saved.kind = 'audio';
        mergeFiles([saved]); savedCount++;
        context.failedUploads.delete(file);
      } catch (error) {
        context.failedUploads.set(file, { kind, message: error.message || t('文件添加失败') });
      } finally {
        context.uploading.delete(file);
        if (context === courseActionContext) $('#upload-issues')?.replaceWith(uploadIssues(context));
      }
    }
    if (context === courseActionContext) {
      const panel = $('#pending-files');
      if (panel && savedCount) {
        panel.replaceWith(pendingFilesPanel());
        updateScopeSummary();
      }
      const added = msg`已在本地添加 ${savedCount} 份资料${kind === 'directory' ? t('，无需再次扫描') : ''}。`;
      toast(skippedCount ? (savedCount ? added + ' ' : '') + skipLabel(skippedCount) : added);
    }
  }
  async function scanDirectory(context, path) {
    if (!path.trim()) throw new Error(t('请先选择资料文件夹。'));
    state.materialPath = path.trim();
    const response = await api('/api/scan', { path: state.materialPath, include_skipped: true });
    if (context !== courseActionContext) return;
    const files = response.files || response;
    const skipped = list(response.skipped);
    showSkipped(context, skipped);
    mergeFiles(files);
    const found = msg`找到 ${list(files).length} 份文件，请勾选本次要整理的资料。`;
    toast(skipped.length ? (files.length ? found + ' ' : '') + skipLabel(skipped.length) : found);
    render();
  }
  async function submitBuild(context, resumeJob = null) {
    if (resumeJob && typeof resumeJob === 'object') {
      const job = await api('/api/jobs', { course_id: context.id, kind: 'build', settings: { resume_job_id: resumeJob.id } });
      if (context !== courseActionContext) return;
      toast(job.review_only ? ui('章节已整理。需核实之处已标在相应讲解或题目中。', 'Chapters organized. Check the notes beside the relevant explanations and questions.') : job.authorization_required ? t('续做任务已保留，等待资料处理授权。') : t('已提交续做，已完成的章节会继续保留。'));
      await refreshCourse(); if (context === courseActionContext) maybeOpenConsent(job); return;
    }
    if (context.uploading.size) throw new Error(ui('文件还在添加中，请在添加完成后提交。', 'Files are still being added. Submit once the import finishes.'));
    const files = Array.from(state.selectedFiles); const sourceIds = selectedSourceIds();
    const codePaths = codeLibrary.selected().map(f => f.path);
    if (codeLibrary.mode() === 'full' && !codeLibrary.confirmFull(codePaths.length)) return;
    const examSourceIds = sourceIds.filter(id => state.examSources.has(id));
    if (!files.length && !sourceIds.length) throw new Error(t('本轮尚未选择资料。请勾选已归档资料，或扫描并选择待导入文件。'));
    const exclusions = context.examExclusionsDraft;
    const job = await api('/api/jobs', { course_id: context.id, files, source_ids: sourceIds, request: state.request.trim(), kind: 'build',
      ...(exclusions != null ? { exam_exclusions: exclusions.trim() } : {}),
      settings: { ...(codePaths.length ? { code_mode: codeLibrary.mode() } : {}), exam_source_ids: examSourceIds,
        file_kinds: Object.fromEntries(state.files.filter(f => state.selectedFiles.has(f.path)).map(f => [f.path, kindFor(f)])) } });
    if (handleSkipped(context, job)) return;
    if (exclusions != null) {
      state.detail.course.exam_exclusions = exclusions.trim();
      if (context.examExclusionsDraft === exclusions) delete context.examExclusionsDraft;
    }
    if (!job.reused && Array.isArray(job.source_ids)) {
      if (codePaths.length) codeLibrary.clearSubmitted(codePaths);
      for (const id of examSourceIds) if (!job.source_ids.includes(id)) {
        state.examSources.delete(id); state.sourceSelection.delete(id);
      }
      saveSourceSelection();
    }
    if (job.kind === 'code_index') {
      toast(ui('代码已登记，可直接查看原文或按需讲解。', 'Code indexed. Browse the source or request an explanation.'));
      await refreshCourse();
      return;
    }
    const excludedPaths = new Set(list(job.skipped).map(item => item.path));
    const submittedCount = files.filter(path => !excludedPaths.has(path)).length;
    const notice = job.authorization_required ? consentNotice(job) : job?.reused ? t('已有整理任务正在等待或处理中，继续沿用该任务原有范围；本轮选择已保留。') : msg`任务已保存：已归档 ${sourceIds.length} 份 + 待导入 ${submittedCount} 份，${state.detail?.runner?.available ? t('自动 Agent 正在接单') : t('等待当前对话 Agent 接手')}。`;
    toast(job.skipped?.length ? notice + ' ' + skipLabel(job.skipped.length) : notice);
    await refreshCourse();
    if (context === courseActionContext) maybeOpenConsent(job);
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
    const excluded = new Set(list(currentBundle()?.manifest?.excluded_focus_ids));
    const byId = new Map(authoritative.map(item => [item.id, item]));
    const items = [...authoritative, ...list(currentBundle()?.focus)]; const seen = new Set();
    return items.filter(item => {
      if (excluded.has(item.id)) return false;
      const status = byId.get(item.id)?.status || item.status;
      if (['cancelled', 'revoked', 'retracted', 'conflicted', 'inactive', 'superseded', 'withdrawn'].includes(status)) return false;
      const key = `${focusType(item)}:${focusTitle(item)}`; if (seen.has(key)) return false; seen.add(key); return true;
    }).sort((a, b) => Object.keys(focusTypes).indexOf(focusType(a)) - Object.keys(focusTypes).indexOf(focusType(b)));
  }
  const listedFocusKinds = ['exam', 'user', 'agent'];
  const listedFocus = () => allFocus().filter(item => listedFocusKinds.includes(focusType(item)));
  const focusItemKey = item => item.id || `${focusType(item)}:${focusTitle(item)}`;
  const queryTerms = value => value.normalize('NFKC').toLowerCase().trim().split(/\s+/u).filter(Boolean);
  const searchableText = (...values) => values.map(plain).join(' ').normalize('NFKC').toLowerCase();
  function searchableFocus(item) {
    return searchableText(focusTitle(item), focusNote(item), ...list(item.subpoints).map(part => part.topic_title));
  }
  function jumpToFocus(key) {
    state.focusFilter = 'all';
    state.focusQuery = '';
    navigate('focus');
    $(`[data-focus-key="${CSS.escape(key)}"]`)?.focus();
  }
  function focusPage() {
    const all = listedFocus();
    const bank = new Map(allQuestions().map(question => [question.id, question]));
    const cards = el('div', { id: 'focus-list', class: 'focus-list' });
    const entries = all.map(item => {
      const type = focusType(item);
      const evidence = list(item.evidence);
      const sourceRefs = evidence.length ? evidence.filter(ref => !ref.quote) : list(item.source_refs || item.references);
      const remove = item.id && el('button', {
        type: 'button', class: 'button danger small focus-remove', text: t('删除重点'), 'aria-label': msg`删除重点：${focusTitle(item)}`,
        onclick: event => runCourseAction(event.currentTarget, async context => {
          await api('/api/focus-delete', { course_id: context.id, focus_id: item.id, package_id: currentBundle()?.manifest?.id });
          if (context !== courseActionContext) return;
          toast(t('重点已删除。'));
          await refreshCourse();
        }),
      });
      const card = el('article', { class: `focus-card ${type}`, 'data-focus-key': focusItemKey(item), tabindex: -1 },
        el('div', { class: 'section-heading' }, inline(el('h3'), focusTitle(item), false),
          el('div', { class: 'focus-card-actions' }, badge(t(focusTypes[type].title), type), !offline && remove)),
        focusNote(item) && markdown(focusNote(item)),
        ...evidence.filter(ref => ref.quote).slice(0, 4).map((ref, index) => el('div', {}, el('blockquote', { text: item.candidate_context && ref.quote === '用户核对并确认了图片重点' ? t(ref.quote) : ref.quote }), refs([ref], `focus:${item.id}:quote:${index}`))),
        sourceRefs.length > 0 && refs(sourceRefs, `focus:${item.id}`), focusPractice(item, bank));
      return { type, card, text: searchableFocus(item) };
    });
    const noMatches = el('div', { class: 'card' }, empty(all.length ? ui('没有匹配的重点', 'No matching key topics') : t('暂无重点'), null,
      all.length > 0 && button(ui('清除筛选', 'Clear filters'), () => {
        state.focusQuery = input.value = ''; state.focusFilter = 'all';
        updateFocusResults(); input.focus();
      }, 'secondary small'), 'focus'));
    cards.append(...entries.map(entry => entry.card), noMatches);
    const input = el('input', { id: 'focus-query', type: 'search', autocomplete: 'off', value: state.focusQuery,
      placeholder: ui('例如：循环队列', 'e.g. Circular queues'), 'aria-controls': cards.id, oninput: () => {
        state.focusQuery = input.value;
        updateFocusResults();
      } });
    const count = el('p', { class: 'focus-result-count', role: 'status' });
    const filters = [['all', t('全部重点')], ...listedFocusKinds.map(key => [key, t(focusTypes[key].title)])].map(([key, label]) => {
      const choice = el('button', { type: 'button', class: 'filter-chip', 'aria-controls': cards.id,
        onclick: () => { state.focusFilter = key; updateFocusResults(); } });
      return { key, label, choice };
    });
    function updateFocusResults() {
      const terms = queryTerms(state.focusQuery);
      const totals = { all: 0, exam: 0, user: 0, agent: 0 };
      let visible = 0;
      for (const entry of entries) {
        const matches = terms.every(term => entry.text.includes(term));
        if (matches) { totals.all++; totals[entry.type]++; }
        entry.card.hidden = !matches || state.focusFilter !== 'all' && state.focusFilter !== entry.type;
        if (!entry.card.hidden) visible++;
      }
      for (const { key, label, choice } of filters) {
        choice.classList.toggle('active', key === state.focusFilter);
        choice.setAttribute('aria-pressed', String(key === state.focusFilter));
        choice.textContent = `${label} ${totals[key]}`;
      }
      noMatches.hidden = visible !== 0;
      count.textContent = ui(`显示 ${visible} / ${all.length} 项重点`, `Showing ${visible} of ${all.length} key topics`);
    }
    const toolbar = el('div', { class: 'card focus-toolbar', role: 'search', 'aria-label': ui('筛选重点清单', 'Filter key topics') },
      el('label', { class: 'field-label', for: input.id, text: ui('查找重点', 'Find a key topic') }), input,
      el('div', { class: 'chip-row' }, ...filters.map(filter => filter.choice)), count);
    updateFocusResults();
    if (offline) return el('div', {}, heading(t('重点清单')), el('div', { class: 'stack' }, toolbar, cards));
    const addForm = el('form');
    const title = el('input', { placeholder: t('例如：二叉树的遍历'), required: true, maxlength: 200, value: state.focusDraft.title || '', 'aria-label': t('重点知识点'), oninput: event => { state.focusDraft.title = event.target.value; } });
    const note = el('textarea', { placeholder: t('重点依据'), required: true, value: state.focusDraft.note || '', 'aria-label': t('重点依据'), oninput: event => { state.focusDraft.note = event.target.value; } });
    const save = el('button', { type: 'submit', class: 'button primary small', text: t('保存重点') });
    addForm.append(field(t('知识点'), title), field(t('补充说明'), note), el('div', { class: 'section-spacer' }, save));
    addForm.addEventListener('submit', event => {
      event.preventDefault();
      runCourseAction(save, async context => {
        await api('/api/focus', { course_id: context.id, title: title.value.trim(), note: note.value.trim() });
        if (context !== courseActionContext) return;
        state.focusDraft = {};
        toast(t('已保存重点。'));
        await refreshCourse();
      });
    });
    return el('div', {}, heading(t('重点清单'), null, [button(t('添加重点'), () => title.focus(), 'secondary small', 'plus')]),
      el('div', { class: 'grid-two focus-layout' }, el('div', { class: 'stack' }, toolbar, cards),
        el('div', { class: 'stack' }, el('section', { class: 'card focus-add-card' }, section(t('添加重点')), addForm), focusCandidatesCard())));
  }
  // Use the clicked link as an anchor. Its absolute position can change after
  // submitting an answer, loading a slide, or resizing the reading window.
  function openPractice(trigger, question, chapterId) {
    const selector = '[data-practice-link="' + CSS.escape(trigger.dataset.practiceLink) + '"]';
    const point = {
      page: state.page, chapterId: state.chapterId, search: state.search, searchResults: state.searchResults,
      origin: state.practiceOrigin, scopes: state.practiceScopes, previous: state.practiceReturn,
      selector, index: [...document.querySelectorAll(selector)].indexOf(trigger),
      y: window.scrollY, offset: trigger.getBoundingClientRect().top,
      chapterScroll: $('#chapter-index')?.scrollTop,
      title: state.searchResults ? state.search : state.page === 'chapters' ? activeChapter()?.title : '',
    };
    state.practiceScopes = newPracticeScopes();
    if (chapterId) for (const scope of Object.values(state.practiceScopes)) scope.chapter = chapterId;
    state.practiceOrigin = question ? question.paper_id ? 'paper' : questionOriginKey(question) : null;
    navigate('practice', null, point);
    if (question) focusPracticeTarget($(`[data-practice-question="${CSS.escape(question.id)}"]`));
  }
  function practiceLink(question, label, style, source) {
    const content = typeof label === 'string' ? inline(el('span'), label, false) : label;
    const link = button(content, event => openPractice(event.currentTarget, question), style);
    link.dataset.practiceLink = JSON.stringify([source, question.id]);
    return link;
  }
  function returnToReading() {
    const point = state.practiceReturn;
    if (!point) return;
    cancelSearch();
    window.workbenchDictation?.cancel();
    Object.assign(state, { page: point.page, chapterId: point.chapterId, practiceOrigin: point.origin,
      practiceScopes: point.scopes, practiceReturn: point.previous, search: point.search, searchResults: point.searchResults });
    $('#global-search').value = point.search;
    remember('page', point.page);
    render();
    const main = $('#main');
    const content = main.firstElementChild;
    const index = $('#chapter-index');
    if (index && point.chapterScroll != null) index.scrollTop = point.chapterScroll;
    const target = () => main.querySelectorAll(point.selector)[point.index];
    (target() || main).focus({ preventScroll: true });
    const align = () => {
      const link = target();
      const offset = Math.min(point.offset, innerHeight - (link?.offsetHeight || 0));
      const y = link?.getClientRects().length ? window.scrollY + link.getBoundingClientRect().top - offset : point.y;
      window.scrollTo({ top: y, behavior: 'instant' });
    };
    align();
    // Lazy slide previews may shift the link. Stop following it as soon as
    // the student interacts with the page again.
    if (typeof ResizeObserver !== 'undefined' && content) {
      const controller = new AbortController();
      const observer = new ResizeObserver(() => content.isConnected ? align() : stop());
      const timer = setTimeout(stop, 3000);
      function stop() {
        controller.abort();
        clearTimeout(timer);
        observer.disconnect();
      }
      observer.observe(content);
      for (const type of ['pointerdown', 'keydown', 'wheel', 'touchstart']) {
        window.addEventListener(type, stop, { capture: true, passive: true, signal: controller.signal });
      }
    }
  }
  function practiceReturnBar() {
    const point = state.practiceReturn;
    if (!point) return null;
    const source = point.searchResults ? ui('搜索结果', 'Search results')
      : offline && point.page === 'records' ? t('学习记录') : t(modules.find(([id]) => id === point.page)?.[1]);
    const label = [source, point.title].filter(Boolean).join(' · ');
    return el('div', { class: 'practice-return-bar' },
      el('button', { id: 'practice-return', type: 'button', class: 'button ghost small', onclick: returnToReading },
        icon('arrow'), ui('返回阅读位置', 'Back to reading')),
      el('span', { class: 'muted small-text', title: label, text: label }));
  }

  function focusPractice(item, bank, key = item.id) {
    if (item.subpoints?.length) {
      return el('div', { class: 'focus-subpoints' },
        el('h4', { text: ui('本章练习考点', 'Practice topics in this chapter') }),
        ...item.subpoints.map((part, index) => el('section', {}, inline(el('h4'), part.topic_title, false), focusPractice(part, bank, `${key}:${index}`))));
    }
    const related = (item.question_ids || []).map(id => bank.get(id)).filter(Boolean);
    const steps = item.method_steps || [];
    const disclosure = 'focus-method:' + key;
    const memory = courseActionContext.disclosures;
    const method = el('details', { class: 'focus-method', open: memory.get(disclosure),
      ontoggle: ({ currentTarget }) => { if (currentTarget.isConnected) memory.set(disclosure, currentTarget.open); } },
      el('summary', { text: ui('做题方法', 'Solving method') }),
      item.example_prompt && markdown(item.example_prompt),
      steps.length ? el('ol', { class: 'method-steps' }, ...steps.map(step =>
        el('li', {}, markdown(typeof step === 'string' ? step : step.text || step.description))))
        : el('p', { class: 'muted', text: ui('现有资料不足以总结做题方法。', 'The available materials do not establish a solution method.') }),
      item.method_source_refs?.length > 0 && refs(item.method_source_refs, `focus:${key}:method`));
    return el('div', { class: 'focus-practice' }, method, el('h4', { text: ui('关联练习', 'Related practice') }),
      related.length ? el('ul', { class: 'focus-question-links' }, ...related.map(question =>
        el('li', {}, practiceLink(question, plain(question.question).replace(/^(基础|应用|综合)[｜|：:]\s*/, ''), 'text', key))))
        : el('p', { class: 'muted', text: ui('题库暂未收录匹配题目', 'No matching questions in the bank yet') }));
  }

  function comparisonCard(item, footer) {
    const concepts = list(item.concepts);
    const rows = list(item.rows);
    const key = JSON.stringify([currentBundle()?.manifest?.id, item.id]);
    const views = courseActionContext.comparisonViews ??= new Map();
    const previous = views.get(key);
    const groups = [...new Set(rows.map(row => row.group || row.dimension))];
    const left = concepts.includes(previous?.pair[0]) ? previous.pair[0] : concepts[0];
    const right = concepts.includes(previous?.pair[1]) && previous.pair[1] !== left
      ? previous.pair[1] : concepts.find(name => name !== left);
    const pair = [left, right].filter(Boolean);
    let group = groups.includes(previous?.group) ? previous.group : null;
    const filters = el('div', { class: 'comparison-filters', role: 'group', 'aria-label': ui('对比维度', 'Comparison dimensions') });
    const selectors = el('div', { class: 'comparison-selectors' });
    const panels = el('div', { class: 'comparison-panels' });
    const status = el('p', { class: 'sr-only', role: 'status' });
    const choices = new Map();
    const selects = [];

    function draw(announce = false) {
      const visible = group ? rows.filter(row => (row.group || row.dimension) === group) : rows;
      for (const [name, control] of choices) control.setAttribute('aria-pressed', String(name === group));
      selects.forEach((select, side) => { select.value = String(concepts.indexOf(pair[side])); });
      panels.style.setProperty('--comparison-stages', String(visible.length + 1));
      panels.replaceChildren(...pair.map(name => {
        const column = concepts.indexOf(name);
        return el('section', { class: 'comparison-lane' },
          inline(el('h4', { 'data-study-text': '' }), name, false),
          ...visible.map(row => el('div', { class: 'comparison-stage' },
            inline(el('h5', { 'data-study-text': '' }), row.group && !group ? `${row.group} · ${row.dimension}` : row.dimension, false), markdown(row.values[column]))));
      }));
      if (announce) {
        views.set(key, { pair: [...pair], group });
        status.textContent = [group || ui('全部维度', 'All dimensions'), ...pair].join(' · ');
      }
    }
    if (groups.length > 1) {
      for (const name of [null, ...groups]) {
        const control = el('button', { type: 'button', 'data-study-text': name ? '' : null,
          text: name || ui('全部维度', 'All dimensions'), onclick: () => { group = name; draw(true); } });
        choices.set(name, control);
        filters.append(control);
      }
    }
    if (concepts.length > 2) {
      for (const [side, label] of [ui('对比对象一', 'First concept'), ui('对比对象二', 'Second concept')].entries()) {
        const select = el('select', { onchange: () => {
          const next = concepts[select.selectedIndex];
          if (next === pair[1 - side]) pair[1 - side] = pair[side];
          pair[side] = next;
          draw(true);
        } }, ...concepts.map((name, i) => el('option', { value: i, 'data-study-text': '', text: name })));
        selects.push(select);
        selectors.append(field(label, select));
      }
    }
    draw();
    const summary = markdown(item.summary);
    const linked = supplements.forLink('comparison_ids', item.id, summary);
    return el('article', { class: 'card comparison-card', 'data-comparison-id': item.id },
      inline(el('h3', { class: 'comparison-title', 'data-study-text': '' }), item.title, false),
      summary.childElementCount > 0 && summary, choices.size > 0 && filters, selects.length > 0 && selectors, panels, status,
      item.example && el('section', { class: 'comparison-note' }, el('h4', { text: ui('例子', 'Example') }), markdown(item.example)),
      item.pitfall && el('section', { class: 'comparison-note comparison-pitfall' }, el('h4', { text: ui('易混点', 'Common confusion') }), markdown(item.pitfall)),
      refs(item.source_refs, `comparison:${key}`, { previewPages: true }), linked, footer);
  }

  function mapText(text) {
    // Decode a single layer of quoted Mermaid text, never as HTML.
    return plain(text).trim().replace(/&(?:#(?:x[\da-f]{1,6}|\d{1,7})|amp|lt|gt|apos|quot);/gi, match => {
      const name = match.slice(1, -1).toLowerCase();
      if (!name.startsWith('#')) return {amp: '&', lt: '<', gt: '>', quot: '"', apos: "'"}[name];
      const n = name[1] === 'x' ? parseInt(name.slice(2), 16) : Number(name.slice(1));
      return n >= 32 && n <= 0x10ffff && !(n >= 0xd800 && n <= 0xdfff) ? String.fromCodePoint(n) : match;
    });
  }
  function cleanNodeLabel(text) {
    return mapText(plain(text).trim().replace(/^[-*#]+\s+/, '').replace(/^([\w\u4e00-\u9fff-]+)?\(\((.+)\)\)$/, '$2')
      .replace(/^[\w-]+\["?(.*?)"?\]$/, '$1').replace(/^"|"$/g, '').replace(/<br\s*\/?>/gi, ' ')
      .replace(/<\/?(?:em|b|strong|i|u|span|code)>/gi, ''));
  }
  function mapTree(source, fallbackTitle) {
    if (source && typeof source === 'object') {
      const convert = item => ({
        label: mapText(typeof item === 'string' ? item : item.label || item.title || item.text || item.name || t('知识点')),
        takeaway: mapText(item.takeaway), distilled: item.distilled === true, chapter_id: item.chapter_id,
        focus_ids: list(item.focus_ids), importance: item.importance, related: list(item.related).map(mapText),
        children: list(item.children).filter(Boolean).map(convert),
      });
      if (Array.isArray(source)) return { label: fallbackTitle || currentCourse().name, children: source.filter(Boolean).map(convert) };
      return convert(source);
    }
    let text = plain(source).replace(/^\s*```(?:mermaid)?\s*\n?/i, '').replace(/\n?\s*```\s*$/, '').replace(/\r\n?/g, '\n');
    if (/^\s*(?:flowchart|graph)(?:\s+(?:TD|TB|BT|LR|RL))?\s*(?:;|$)/m.test(text)) {
      const nodes = new Map(); const edges = new Map(); const children = new Set();
      const pattern = /([\w\u4e00-\u9fff-]+)\s*(?:\[([^\]]+)\]|\(\(([^)]+)\)\)|\(([^)]+)\)|\{([^}]+)\})/g; let match;
      while ((match = pattern.exec(text))) nodes.set(match[1], cleanNodeLabel(match[2] || match[3] || match[4] || match[5]));
      for (const row of text.split(/[\n;]/)) {
        if (!/(?:-->|---|-\.->|==>)/.test(row)) continue;
        const ids = row.split(/-->|---|-\.->|==>/).map(part => part.trim().replace(/^\|[^|]*\|\s*/, '').match(/^([\w\u4e00-\u9fff-]+)/)?.[1]).filter(Boolean);
        for (let n = 0; n < ids.length - 1; n++) {
          const [from, to] = [ids[n], ids[n + 1]];
          if (!edges.has(from)) edges.set(from, new Set());
          edges.get(from).add(to); children.add(to);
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
          for (let i = 0; i < queue.length; i++) {
            const id = queue[i]; const node = allocated.get(id);
            for (const to of edges.get(id) || []) {
              if (!allocated.has(to)) node.children.push(allocate(to));
              else if (to !== id) node.related.push(nodes.get(to) || to);
            }
          }
          queue.length = 0;
        }
        drain();
        for (const id of nodes.keys()) if (!allocated.has(id)) { forest.push(allocate(id)); drain(); }
        const graph = forest.length === 1 ? forest[0] : { label: fallbackTitle || currentCourse().name || t('课程知识脉络'), children: forest };
        graph.flowchart = true;
        return graph;
      }
    }
    const rows = text.split('\n').filter(line => line.trim() && !/^\s*(?:mindmap\s*$|%%|classDef\s+\S+\s+|style\s+\S+\s+[^:]+:|linkStyle\s+\d+|direction\s+(?:LR|RL|BT|TD|TB)\s*$)/i.test(line));
    const root = { label: fallbackTitle || currentCourse().name || t('知识脉络'), children: [] }; const stack = [{ indent: -1, node: root }];
    rows.forEach(line => {
      const indent = (line.match(/^\s*/)[0].replace(/\t/g, '    ').length) + (line.match(/^\s*(#+)/)?.[1].length || 0);
      const label = cleanNodeLabel(line);
      if (!label || label.startsWith('%%') || label.startsWith('}%%')) return;
      const node = { label, children: [] };
      // Native Mermaid exports preserve the same title / takeaway distinction
      // as structured maps. Never split bars in a formula or an arbitrary graph.
      const split = label.indexOf('｜');
      if (split > 0 && split + 1 < label.length && /^\s*n\d+\["/.test(line)) {
        node.label = label.slice(0, split).trim();
        node.takeaway = label.slice(split + 1).trim();
      }
      while (stack.length > 1 && indent <= stack[stack.length - 1].indent) stack.pop(); stack[stack.length - 1].node.children.push(node); stack.push({ indent, node });
    });
    if (root.children.length === 1) return root.children[0];
    if (root.children.length) return root;
    return root;
  }
  // Preserve case, operators and subscripts in labels (Mb/MB, C/C++, H₂/H).
  const mapKey = text => plain(text).normalize('NFC').trim().replace(/\s+/g, ' ')
    .replace(/([\u4e00-\u9fff]) | (?=[\u4e00-\u9fff])/g, '$1').replace(/[。；]+$/, '');
  const mapChapterKey = text => plain(text).trim().replace(/\.(?:pdf|pptx?)$/i, '')
    .replace(/^(?:第\s*[一二三四五六七八九十百\d]+\s*[章节讲]|(?:chapter|ch)\s*\d+(?:[-_]\d+ed)?\b|\d+(?=[\s、_-]))[\s：:、._-]*/i, '')
    .replace(/\s+/g, '');
  function attachChapterMaps(root, chapters) {
    const byId = new Map(), byName = new Map(), claimed = new Map();
    function index(node) {
      if (node.chapter_id) byId.set(node.chapter_id, node);
      const key = mapChapterKey(node.label);
      if (key) byName.set(key, byName.has(key) ? null : node);
      node.children.forEach(index);
    }
    root.children.forEach(index);
    // Chapter navigation supplements the course outline; it does not expand
    // every chapter into it. Only fill missing legacy outlines, or link the
    // first concepts of a very sparse outline. All chapters remain selectable.
    const empty = !root.children.length && !root.takeaway;
    const outline = !empty && !root.distilled && !root.flowchart && root.children.every(n =>
      n.children.length <= 1 && n.children.every(child => !child.children.length));
    const links = chapters.map(chapter => {
      const key = mapChapterKey(chapter.title);
      if (byId.has(chapter.id)) return { chapter };
      const tree = mapTree(chapter.mindmap_nodes || chapter.mindmap, chapter.title);
      const candidate = byName.get(key) || byName.get(mapChapterKey(tree.label));
      if (candidate) claimed.set(candidate, (claimed.get(candidate) || 0) + 1);
      return { chapter, key, tree, candidate };
    });
    for (const { chapter, key, tree, candidate } of links) {
      if (!tree) continue;
      let anchor = candidate && claimed.get(candidate) === 1 && !candidate.chapter_id ? candidate : null;
      if (!anchor) {
        // Identically named chapters of an old outline must stay distinct.
        if (!empty && !(outline && claimed.get(candidate) > 1)) continue;
        anchor = { label: chapter.title, takeaway: tree.takeaway, children: [] };
        root.children.push(anchor);
      }
      anchor.chapter_id = chapter.id;
      if (root.distilled) continue;
      const rootKey = mapChapterKey(tree.label);
      if (rootKey !== key && rootKey !== mapChapterKey(anchor.label)) continue;
      anchor.focus_ids = [...list(anchor.focus_ids), ...list(tree.focus_ids)];
      anchor.importance ||= tree.importance;
      anchor.takeaway ||= tree.takeaway;
      if (outline && !tree.distilled && !tree.flowchart && !anchor.takeaway &&
          tree.children.length <= 3 && tree.children.every(n => n.children.length <= 1 && n.children.every(child => !child.children.length))) {
        anchor.children.push(...tree.children);
      }
    }
  }
  function mapBoilerplate(label) {
    return /^(?:封面|目录|本章目录|课程目录|学习目标|教学目标|本章小结|本章总结|课堂小结|参考文献|参考资料|谢谢(?:大家|聆听)?|感谢聆听|扫码关注|仅供学习交流|禁止转载|版权所有|table of contents|contents|thank you|references)[!！。:：\s]*$/i.test(label)
      || /^(?:第\s*)?\d+(?:\s*[-–~至]\s*\d+)?\s*页(?:\s*[/共]\s*\d+\s*页?)?$|^(?:page|slide|幻灯片|页码)\s*[:：]?\s*\d+(?:\s*(?:of|\/)\s*\d+)?$/i.test(label)
      || /^(?:https?:\/\/|www\.)\S+$|^(?:©|copyright\b|水印[：:])/i.test(label)
      || /^(?:知识点|要点|例题|示例|例子|练习题|步骤|标题|小节|内容)\s*[\d一二三四五六七八九十.-]*[:：]?$/.test(label)
      || /^[图表]\s*[\d一二三四五六七八九十][\d一二三四五六七八九十.-]*[:：]?$/.test(label)
      || /^[\s.…·•_|-]+$/.test(label);
  }
  const mapValue = label => /^\d+(?:[.,]\d+)*%?$/.test(label);
  function tidyMap(parent, focusLabels, summarize = !parent.distilled && !parent.flowchart, depth = 0) {
    const byKey = new Map(), details = new Set();
    const parentKey = mapKey(parent.label);
    const pinned = node => node.chapter_id || node.takeaway || node.importance || list(node.focus_ids).length ||
      list(node.related).length || focusLabels.has(mapKey(node.label));
    // A lone numeric leaf may be a threshold. Long lists of bare sample
    // values remain readable together, without spawning a node per value.
    const denseValues = parent.children.filter(child => !child.children.length && mapValue(child.label)).length >= 5;
    function add(node) {
      const label = mapKey(node.label);
      const marked = pinned(node);
      if (!marked && (!label || label === parentKey || mapBoilerplate(label))) {
        // Empty wrappers and page headings can still have valuable descendants.
        node.children.forEach(add);
        return;
      }
      if (!marked && !node.children.length && !list(node.related).length &&
          ((denseValues && mapValue(label)) || /^(?:例如|举例|示例|例题\s*\d*|e\.g\.|example)\s*[:：,，]/i.test(label)
           || /^\d{4}[-./年]\d{1,2}[-./月]\d{1,2}日?$/.test(label)
           || (label.length > 70 && /[。！？；.!?]/.test(label)))) {
        details.add(node.label);
        return;
      }
      const key = JSON.stringify([node.chapter_id, label, node.takeaway || '']);
      const existing = byKey.get(key);
      if (!existing) { byKey.set(key, node); return; }
      existing.focus_ids = [...new Set([...list(existing.focus_ids), ...list(node.focus_ids)])];
      existing.related = [...new Set([...list(existing.related), ...list(node.related)])];
      existing.importance ||= node.importance;
      existing.children.push(...node.children);
    }
    parent.children.forEach(add);
    parent.children = [...byKey.values()];
    parent.details = [...details];
    parent.related = list(parent.related).filter(label => focusLabels.has(mapKey(label)) || !mapBoilerplate(label));
    for (const child of parent.children) tidyMap(child, focusLabels, summarize, depth + 1);
    if (!summarize || !depth || parent.takeaway || parent.related.length) return;
    // Long lists of tiny examples remain available under the parent topic.
    // Do not infer duplicates by substring (e.g. C and C++ are distinct).
    const leaves = parent.children.filter(node => !node.children.length && !node.details.length && !pinned(node));
    if (leaves.length >= 5 && leaves.every(n => mapKey(n.label).length <= 4)) {
      const fragments = new Set(leaves);
      parent.details.push(...leaves.map(n => n.label));
      parent.children = parent.children.filter(n => !fragments.has(n));
    }
  }
  const mapExpansions = new Map();
  let mapBranchId = 0;
  function mindmap(source, title = '', courseChapters = [], scope = '') {
    const root = mapTree(source, title);
    if (courseChapters.length) attachChapterMaps(root, courseChapters);
    const byFocusId = new Map(), byFocusTitle = new Map();
    for (const item of allFocus()) {
      const type = focusType(item);
      if (!confirmedFocus(item) && !['suggested', 'agent'].includes(type)) continue;
      if (item.id) byFocusId.set(item.id, type);
      const titleKey = mapKey(focusTitle(item));
      if (!byFocusTitle.has(titleKey)) byFocusTitle.set(titleKey, new Set());
      byFocusTitle.get(titleKey).add(type);
    }
    // Leave embedded Mermaid examples in answers and lesson text untouched.
    if (scope) {
      if (title && mapBoilerplate(root.label) && !byFocusTitle.has(mapKey(root.label))) root.label = title;
      tidyMap(root, byFocusTitle);
    }
    const branches = [];
    const expanded = mapExpansions.get(scope) || new Map();
    if (scope) mapExpansions.set(scope, expanded);
    const count = node => node.children.reduce((n, child) => n + count(child), 1);
    const dense = scope && !root.flowchart && count(root) > 24;
    function buildNode(node, depth, branchKey) {
      const children = list(node.children);
      const keys = new Set(byFocusTitle.get(mapKey(node.label)));
      for (const id of list(node.focus_ids)) if (byFocusId.has(id)) keys.add(byFocusId.get(id));
      if (node.importance === 'suggested') keys.add('suggested');
      const labels = el('span', { class: 'map-labels' }, ...[...keys].map(key => badge(t(focusTypes[key].short), key)));
      supplements.markNode(node, labels);
      const takeaway = node.takeaway && mapKey(node.takeaway) !== mapKey(node.label)
        ? inline(el('span', { class: 'map-takeaway', 'data-study-text': '' }), node.takeaway, false) : null;
      // Literal labels include identifiers and thresholds. Only parse markup
      // when supplied explicitly; takeaway prose still uses the equation reader.
      const title = el('span', { class: 'map-title' });
      if (mathSyntax.test(node.label) || markupSyntax.test(node.label)) inline(title, node.label, false);
      else title.textContent = node.label || t('知识点');
      const content = [title, labels.childElementCount > 0 && labels, takeaway];
      const nodeClass = takeaway ? 'map-node map-insight' : 'map-node';
      const row = el('li');
      let group;
      if (children.length) {
        const siblings = new Map();
        group = el('ul', { id: `map-branch-${++mapBranchId}` }, ...children.map(child => {
          const name = child.chapter_id || mapKey(child.label);
          const occurrence = siblings.get(name) || 0;
          siblings.set(name, occurrence + 1);
          return buildNode(child, depth + 1, branchKey + '/' + JSON.stringify([name, occurrence]));
        }));
        const fold = el('span', { class: 'fold-indicator', 'aria-hidden': 'true' });
        const toggle = el('button', { class: nodeClass, type: 'button', 'aria-controls': group.id, onclick: () => show(group.hidden) }, content, fold);
        function show(open, remember = true) {
          group.hidden = !open;
          toggle.setAttribute('aria-expanded', String(open));
          fold.textContent = open ? '−' : `+${children.length}`;
          if (remember) expanded.set(branchKey, open);
        }
        branches.push({ depth, show });
        show(expanded.get(branchKey) ?? (!dense || !depth || (!takeaway && depth === 1 && children.length <= 4)), false);
        row.append(toggle);
      } else row.append(el('span', { class: nodeClass }, content));
      if (node.chapter_id) row.append(button(t('章节讲解'), () => navigate('chapters', node.chapter_id), 'text small map-navigation'));
      if (list(node.related).length) row.append(inline(el('span', { class: 'map-related' }), t('关联：') + node.related.join('、'), false));
      if (group) row.append(group);
      if (node.details?.length) row.append(el('details', { class: 'map-details' },
        el('summary', { text: ui('补充细节', 'Supporting details') + ' (' + node.details.length + ')' }),
        ...node.details.map(text => inline(el('p', { 'data-study-text': '' }), text, false))));
      return row;
    }
    const tree = el('ul', { class: 'map-tree' }, buildNode(root, 0, 'root'));
    const controls = branches.length ? el('div', { class: 'map-toolbar' }, el('div', { class: 'inline-row' },
      button(t('展开全部'), () => branches.forEach(branch => branch.show(true)), 'secondary small'),
      button(t('收起分支'), () => branches.forEach(branch => branch.show(branch.depth === 0)), 'secondary small'))) : null;
    return el('div', {}, controls, el('div', { class: scope ? 'mindmap map-summary' : 'mindmap' }, tree));
  }
  function knowledgeMapPanel(bundle) {
    const all = chapters(); const selectionKey = `map_chapter_${state.courseId}`;
    const selected = all.find(c => c.id === stored(selectionKey));
    const select = el('select', { id: 'map-scope', class: 'scope-select', 'aria-label': t('选择导图范围'), onchange: event => {
      remember(selectionKey, event.target.value);
      render();
      $('#map-scope')?.focus({ preventScroll: true });
    } }, el('option', { value: '', text: t('全课程 · 知识脉络') }), ...all.map(c => el('option', { value: c.id, text: c.title })));
    select.value = selected?.id || '';
    const page = el('div');
    if (!bundle) page.append(el('div', { class: 'card' }, empty(t('暂无导图'), t('整理资料后显示导图。'), button(t('导入资料'), () => navigate('materials'), 'primary'), 'map')));
    else {
      const source = selected ? selected.mindmap_nodes || selected.mindmap : bundle.mindmap_nodes || bundle.mindmap;
      const scope = JSON.stringify(['map', state.courseId, bundle.manifest?.id, selected?.id]);
      const diagram = selected && !source ? notice(t('这一章的导图尚未生成。')) : mindmap(source, selected?.title || currentCourse().name, selected ? [] : all, scope);
      page.append(el('div', { class: 'card course-map-card' }, section(selected?.title || currentCourse().name || t('课程知识脉络'), null, select), diagram));
      if (selected) page.append(button(t('去学习这一章'), () => navigate('chapters', selected.id), 'primary spacious', 'arrow'));
    }
    return page;
  }

  function comparisonConversation(packageId, itemId) {
    const matches = entry => entry?.package_id === packageId && !!entry.comparison_action
      && (entry.comparison_id || '') === itemId;
    const responses = list(state.detail.responses).filter(matches);
    const responded = new Set(responses.map(response => response.job_id));
    const updates = jobs().filter(job => matches(job.settings) && !responded.has(job.id) && job.status !== 'cancelled');
    if (!updates.length && !responses.length) return null;
    return el('div', { class: 'comparison-conversation' },
      ...updates.map(job => el('div', { class: 'comparison-job' },
        el('span', { translate: 'no', text: job.request }), badge(jobLabel(job), 'outlined'),
        job.authorization_required && button(consentAction(job), () => openConsentDialog(job), 'secondary small'),
        jobErrors(job))),
      ...responses.slice().reverse().map(response => jobDisclosure({ id: response.job_id }, 'comparison-reply', true,
        response.request || ui('追加答复', 'Follow-up response'), markdown(response.text || response.answer, { studyVisuals: true }))));
  }
  function comparisonRequest(bundle, item) {
    const id = item?.id || '';
    const packageId = bundle.manifest.id;
    const key = JSON.stringify([packageId, id]);
    const drafts = courseActionContext.comparisonDrafts;
    const draft = drafts.get(key) || { action: id ? 'ask' : 'generate', text: '' };
    const isEmpty = !id && !list(bundle.comparisons).length;
    const label = id ? ui('追加疑问或请求', 'Ask a question or request a change') : isEmpty
      ? ui('生成重点对比总结', 'Generate key comparisons') : ui('新增对比', 'Add a comparison');
    const intent = id && el('select', { name: 'comparison_action', onchange: e => {
      draft.action = e.target.value; drafts.set(key, draft);
    } }, el('option', { value: 'ask', text: ui('提问', 'Ask a question') }),
    el('option', { value: 'revise', text: ui('修改这组对比', 'Revise this comparison') }));
    if (intent) intent.value = draft.action;
    const input = el('textarea', { name: 'request', rows: 2, required: !isEmpty,
      'aria-label': label, value: draft.text, placeholder: id
        ? ui('例如：用同一个例子说明这两种方法有何不同', 'For example: explain both methods using the same example')
        : isEmpty ? ui('可选：指定想对比的概念', 'Optional: name the concepts to compare')
          : ui('写下想比较的概念或场景', 'Which concepts or situations would you like to compare?'),
      oninput: e => { draft.text = e.target.value; drafts.set(key, draft); } });
    const submit = el('button', { type: 'submit', class: 'button secondary small', text: isEmpty ? label : ui('提交', 'Submit') });
    const form = el('form', { class: 'comparison-prompt', 'aria-label': label, onsubmit: event => {
      event.preventDefault();
      runCourseAction(submit, async context => {
        const message = input.value;
        if (!isEmpty && !message.trim()) { input.focus(); throw new Error(ui('请先填写问题或请求。', 'Enter a question or request.')); }
        const job = await api('/api/jobs', { course_id: context.id, kind: 'question',
          request: message.trim() || ui('根据本复习包的课程资料生成重点对比总结。', 'Generate key comparisons from the materials in this study package.'),
          settings: { package_id: packageId, comparison_action: draft.action, ...(id ? { comparison_id: id } : {}) } });
        if (context !== courseActionContext) return;
        if (draft.text === message) { draft.text = ''; input.value = ''; }
        state.detail.jobs = [job, ...jobs().filter(old => old.id !== job.id)];
        if (log.isConnected) updateActivityDisplay();
        toast(job.authorization_required ? t('问题已保存，等待资料处理授权。') : ui('已提交，处理结果会显示在这里。', 'Submitted. The result will appear here.'));
        await refreshCourse({ quiet: true });
        if (context === courseActionContext) maybeOpenConsent(job);
      });
    } }, intent && field(ui('请求类型', 'Request type'), intent), input, submit);
    const composer = isEmpty ? form : jobDisclosure({ id: key }, 'comparison-compose', false, label, form);
    const log = el('div', { 'data-comparison-log': id, 'data-package-id': packageId }, comparisonConversation(packageId, id));
    return el('div', { class: 'comparison-followup' }, composer, log);
  }
  function comparisonsPanel(bundle) {
    const panel = el('section', { id: 'comparison-section', class: 'stack', 'aria-label': ui('重点对比总结', 'Key comparisons') });
    if (!bundle?.manifest?.id) {
      panel.append(el('div', { class: 'card' }, empty(ui('还没有复习包', 'No study package yet'),
        ui('首次整理课程资料时会一并生成重点对比总结。', 'Key comparisons are generated when you organize course materials.'),
        button(t('导入资料'), () => navigate('materials'), 'primary'), 'map')));
      return panel;
    }
    const items = list(bundle.comparisons);
    if (offline) {
      if (items.length) panel.append(...items.map(item => comparisonCard(item)));
      else panel.append(el('p', { class: 'card muted', text: ui('此复习包暂无重点对比。', 'No comparisons in this edition.') }));
      return panel;
    }
    if (!items.length) {
      const firstBuild = bundle.manifest.status === 'building' && bundle.manifest.comparisons_ready === false;
      const preparing = firstBuild && jobs().some(job => job.kind === 'build' && job.id === bundle.manifest.job_id && cancellableJob(job));
      panel.append(el('div', { class: 'card' },
        section(preparing ? ui('正在整理重点对比', 'Preparing key comparisons') : firstBuild
          ? ui('首次整理尚未完成', 'Initial organization is incomplete') : ui('暂无重点对比', 'No key comparisons yet')),
        bundle.manifest.comparison_note && markdown(bundle.manifest.comparison_note),
        firstBuild ? button(t('查看任务'), () => navigate('materials'), 'text small') : comparisonRequest(bundle)));
      return panel;
    }
    panel.append(...items.map(item => comparisonCard(item, comparisonRequest(bundle, item))),
      el('div', { class: 'card' }, comparisonRequest(bundle)));
    return panel;
  }
  function mapPage() {
    const bundle = currentBundle();
    const storageKey = 'knowledge_view_' + state.courseId;
    const view = stored(storageKey) === 'compare' ? 'compare' : 'map';
    const options = [['map', ui('思维导图', 'Mind map')], ['compare', ui('重点对比总结', 'Key comparisons')]];
    const tabs = el('div', { class: 'practice-tabs knowledge-tabs', role: 'tablist', 'aria-label': t('知识总结') });
    function select(next) {
      if (next !== view) { remember(storageKey, next); render(); }
      document.getElementById('knowledge-tab-' + next)?.focus({ preventScroll: true });
    }
    for (const [id, label] of options) {
      const active = view === id;
      tabs.append(el('button', { type: 'button', id: 'knowledge-tab-' + id, role: 'tab', 'aria-selected': String(active),
        'aria-controls': 'knowledge-panel', tabindex: active ? 0 : -1, class: 'practice-tab' + (active ? ' active' : ''), text: label,
        onclick: () => select(id), onkeydown: event => {
          if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
          event.preventDefault();
          select(event.key === 'Home' ? 'map' : event.key === 'End' ? 'compare' : id === 'map' ? 'compare' : 'map');
        } }));
    }
    return el('div', {}, heading(t('知识总结')), previewRibbon(), tabs,
      el('div', { role: 'tabpanel', id: 'knowledge-panel', 'aria-labelledby': 'knowledge-tab-' + view },
        view === 'compare' ? comparisonsPanel(bundle) : knowledgeMapPanel(bundle)));
  }

  function chapterMenuGroups() {
    const entries = chapters();
    const topics = entries.filter(chapter => chapter.chapter_kind === 'topic');
    if (!topics.length || !entries.some(chapter => chapter.chapter_kind === 'material')) return [{ entries }];
    return [
      { label: ui('资料章节', 'Material chapters'), entries: entries.filter(chapter => chapter.chapter_kind !== 'topic') },
      { label: ui('旧专题与练习', 'Earlier topics and exercises'), entries: topics },
    ];
  }
  function chapterMenu() {
    const active = activeChapter();
    const menu = el('nav', { id: 'chapter-index', class: 'chapter-menu', hidden: folds.chapters, 'aria-label': t('章节列表') });
    const tab = (chapter, n) => {
      const status = sourceStatus(chapter) || t('未开始');
      const progress = directoryProgress(chapter);
      return el('button', { class: 'chapter-tab' + (active?.id === chapter.id ? ' active' : ''), type: 'button',
        'aria-current': active?.id === chapter.id ? 'page' : null, onclick: () => navigate('chapters', chapter.id) },
        el('span', {}, chapter.chapter_kind === 'topic' ? '' : String(n + 1).padStart(2, '0') + '  ', inline(el('span'), chapter.title, false)), el('br'),
        badge(missingChapter(chapter) ? chapterWorkLabel(chapter) : progress.label || status, progress.read ? 'teal' : ''));
    };
    for (const { label, entries } of chapterMenuGroups()) {
      const tabs = entries.map(tab);
      if (label) menu.append(el('div', { class: 'chapter-menu-group', role: 'group', 'aria-label': label },
        el('strong', { class: 'chapter-group-title', text: label }), ...tabs));
      else menu.append(...tabs);
    }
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
    const context = courseActionContext;
    if (!context) return;
    const change = { mode };
    state.chapterModeChange = change;
    $('#missing-slides-dialog').close();
    render();
    try {
      await api('/api/mode', { course_id: context.id, mode });
      if (state.chapterModeChange !== change) return;
      state.detail.course.mode = mode;
      if (state.goalDraft?.courseId === context.id) state.goalDraft.mode = mode;
      state.chapterModeChange = null;
      render();
    } catch (error) {
      if (state.chapterModeChange !== change) return;
      state.chapterModeChange = null;
      render(); report(error);
    } finally {
      if (context === courseActionContext && state.page === 'chapters' && !$('#missing-slides-dialog').open) {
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
        if (refreshInsightCards()) showMissingSlidesNotice(data.slides);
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
    if (offline) return;
    if (missingChapter(activeChapter())) return;
    if (chapterMode() !== 'high' || slides?.status !== 'missing' || state.missingSlidesNotices.has(state.courseId)) return;
    if (list(currentBundle()?.classroom?.items).some(item => item.kind === 'code')) return;
    const hasPpt = chapters().some(chapter => list(chapter.material_bindings).some(binding => ['pdf', 'ppt', 'pptx'].includes(binding.format)))
      || sources().some(source => /\.pptx?$/i.test(source.filename || source.name || ''));
    const dialog = $('#missing-slides-dialog');
    if (hasPpt || dialog.open || $('#consent-dialog').open) return;
    $('#missing-slides-message').textContent = t(slides.message) || t('导入 PPT 后可使用逐页分析。');
    state.missingSlidesNotices.add(state.courseId);
    dialog.showModal();
  }
  function nextChapterButton() {
    // A material may display a linked topic. Navigate from the selected directory entry.
    const entries = chapterMenuGroups().flatMap(group => group.entries);
    const index = entries.findIndex(entry => entry.id === state.chapterId);
    const next = index >= 0 && entries[index + 1];
    if (!next) return null;
    return el('button', { type: 'button', class: 'button primary small next-chapter', title: next.title,
      onclick: () => {
        navigate('chapters', next.id);
        $('#chapter-index .chapter-tab.active')?.scrollIntoView({ block: 'nearest', inline: 'nearest', container: 'nearest', behavior: 'instant' });
      } }, ui('下一章', 'Next chapter'), icon('arrow'));
  }
  function chapterReadingActions(chapter, hasContent) {
    if (!chapter) return null;
    const mark = (label, value, style, iconName) => el('button', { class: `button ${style}`, type: 'button', disabled: !hasContent,
      onclick: event => runCourseAction(event.currentTarget, context => saveProgress(context, chapter.id, value)) }, iconName && icon(iconName), label);
    return el('div', { class: 'reading-toolbar' }, mark(t('标记已读'), 'read', 'secondary small', 'check'), mark(t('我已理解'), 'self_assessed', 'ghost small'), mark(t('仍需复习'), 'needs_review', 'secondary small'),
      el('button', { type: 'button', class: 'button text', 'data-practice-link': 'chapter:' + chapter.id,
        text: t('练习这一章 →'), onclick: e => openPractice(e.currentTarget, null, chapter.id) }), nextChapterButton());
  }
  function focusSummaryCard(chapter, data, error) {
    const summary = data?.text ?? chapter?.summary;
    const references = data?.text ? data.refs : chapter?.source_refs;
    let body;
    if (Array.isArray(data?.sections)) {
      body = data.sections.length ? data.sections.map(part => part.items
        ? el('ul', {}, ...part.items.map(item => inline(el('li', {}, t(item.label), ' · '), item.topic, false)))
        : el('div', { class: 'summary-section' }, part.heading && el('h3', { text: t(part.heading) }), markdown(part.text)))
        : el('p', { class: 'small-text muted', text: t('暂无可用于总结的资料文字。') });
    } else body = summary ? markdown(summary) : el('p', { class: 'small-text muted', role: 'status',
      text: data || error ? t('暂无可展示的重点总结。') : t('正在读取重点总结…') });
    if (Array.isArray(body) || body.tagName === 'P') body = el('div', { class: 'summary-content' }, body);
    return el('article', { class: 'card chapter-focus-summary' }, section(t('重点总结'), chapter?.title || t('全课程')),
      body, chapterMode() === 'pass' && supplements.quick([activeChapter()?.id, chapter?.id], body),
      chapterMode() === 'pass' && codeLibrary.panel([activeChapter()?.id, chapter?.id]),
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
    if (offline) {
      const { image, text } = offline.page(path);
      const fallback = () => node.replaceChildren(el('p', { class: 'offline-page-text', text: text ||
        ui('此页没有可用的离线预览。', 'No offline preview for this page.') }));
      return { node, load() {
        if (!image) return fallback();
        const img = el('img', { alt: caption, decoding: 'async', loading: 'lazy' });
        img.onerror = fallback;
        img.src = image;
        node.replaceChildren(img);
      } };
    }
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
  function originalDeckDownload(deck) {
    if (offline) {
      const file = offline.deck(deck.source_id)?.original;
      return file && el('a', { class: 'button text', href: file, download: deck.filename,
        text: t(isPdfDeck(deck) ? '下载 PDF 原件' : '下载 PPT 原件') });
    }
    const file = url('/api/slide-original', { source_id: deck.source_id });
    return button(t(isPdfDeck(deck) ? '下载 PDF 原件' : '下载 PPT 原件'), event => busy(event.currentTarget, () => downloadDeck(file, deck.filename)), 'text');
  }
  function slideOriginal(page, deck, readerKey) {
    const number = page.number;
    const label = msg`第 ${number} 页`;
    const preview = url(isPdfDeck(deck) ? '/api/source-page-image' : '/api/slide-image', { source_id: deck.source_id, page: number });
    const caption = `${deck.filename} · ${label}`;
    const image = pageImage(preview, caption);
    const figure = el('figure', { class: 'slide-original' }, el('figcaption', {},
      el('span', { text: caption, translate: 'no' }),
      originalDeckDownload(deck)), image.node);
    const excerptKey = JSON.stringify(['transcript', readerKey, number]);
    const excerpt = page.source_text && el('details', {
      class: 'source-transcript', open: state.slideDetails.has(excerptKey), ontoggle: ({ currentTarget }) => {
        if (!currentTarget.isConnected) return;
        if (currentTarget.open) state.slideDetails.add(excerptKey);
        else state.slideDetails.delete(excerptKey);
      },
    },
      el('summary', { text: t('查看原页提取文字') }), el('p', { translate: 'no', text: page.source_text }));
    return { node: el('div', { class: 'slide-original-page' }, figure, excerpt, reviewNotes(page.review_notes, page.review_details, number)), load: image.load };
  }
  function originalPageReader(pages, key, label, makePreview, { firstPage = pages[0], review = false } = {}) {
    if (!pages.length) return null;
    const body = el('div', { class: review ? 'review-preview-body' : 'slide-details-body' });
    const frame = el('div', { class: 'slide-reader-page' });
    const view = state.slideReaderPositions.get(key) || { page: firstPage, offset: 0, stacked: stored('original_page_mode') === 'stack' };
    let index = Math.max(0, pages.indexOf(view.page));
    if (pages[index] !== view.page) view.offset = 0;
    let stacked = view.stacked && pages.length > 1;
    let jumpTop = null;
    let scrollFrame = 0;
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

    function rememberPosition(selected, offset = 0, preserveInput = false) {
      index = selected;
      const page = pages[index];
      view.page = page; view.offset = offset; view.stacked = stacked;
      state.slideReaderPositions.set(key, view);
      if (!preserveInput) {
        if (review) picker.setCustomValidity('');
        picker.value = String(page);
      }
      previous.disabled = index === 0;
      next.disabled = index === pages.length - 1;
    }
    function show(selected, offset = 0) {
      if (selected < 0 || selected >= pages.length) return;
      const focused = document.activeElement;
      rememberPosition(selected, offset);
      if (focused === previous && previous.disabled) next.focus({ preventScroll: true });
      else if (focused === next && next.disabled) previous.focus({ preventScroll: true });
      if (stacked) {
        function alignStack() {
          if (!frame.isConnected) return;
          const closed = frame.closest('details:not([open])');
          if (closed) {
            closed.addEventListener('toggle', alignStack, { once: true });
            return;
          }
          frame.scrollTop = frame.children[index].offsetTop + offset;
          jumpTop = frame.scrollTop;
        }
        alignStack();
      } else {
        const preview = makePreview(pages[index]);
        frame.replaceChildren(preview.node);
        preview.load();
      }
    }
    frame.addEventListener('scroll', () => {
      if (!stacked || !disclosure.open || scrollFrame) return;
      scrollFrame = requestAnimationFrame(() => {
        scrollFrame = 0;
        const top = frame.scrollTop;
        if (!stacked || !disclosure.isConnected || !disclosure.open || top === jumpTop) return;
        jumpTop = null;
        const bottom = frame.scrollHeight - frame.clientHeight;
        let low = 0;
        let high = pages.length - 1;
        if (bottom > 1 && top >= bottom - 1) low = high;
        while (low < high) {
          const mid = Math.ceil((low + high) / 2);
          if (frame.children[mid].offsetTop <= top + 1) low = mid;
          else high = mid - 1;
        }
        rememberPosition(low, top - frame.children[low].offsetTop, review && document.activeElement === picker);
      });
    }, { passive: true });
    function draw() {
      const continuous = stacked;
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
      show(index, continuous ? view.offset : 0);
    }
    function setMode(continuous) {
      if (stacked === continuous) return;
      stacked = continuous;
      view.offset = 0;
      remember('original_page_mode', stacked ? 'stack' : 'single');
      draw();
    }
    const disclosure = el('details', {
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
    }, el('summary', {}, label), body);
    return disclosure;
  }
  function slidePageViewer(deck, pages, key, label) {
    const originals = new Map(pages.map(page => [page.number, page]));
    return originalPageReader([...originals.keys()], key, label, number => {
      const reason = list(deck.skipped).find(item => item.start <= number && number <= item.end)?.reason;
      const preview = slideOriginal(originals.get(number), deck, key);
      if (reason) preview.node.prepend(el('p', { class: 'source-page-note', 'data-study-text': '', text: reason }));
      return preview;
    });
  }
  function slideGuidedCard(lesson, deck, allPages) {
    const range = lesson.start === lesson.end ? msg`第 ${lesson.start} 页` : msg`第 ${lesson.start}–${lesson.end} 页`;
    const key = `${deck.source_id}:lesson:${lesson.start}:${lesson.end}`;
    const pages = allPages.filter(page => page.number >= lesson.start && page.number <= lesson.end);
    const body = markdown(lesson.text, { studyVisuals: true, lessonTitle: lesson.title || range });
    const linked = supplements.forSlides(deck.source_id, lesson.start, lesson.end, body);
    return el('section', { class: 'slide-lesson' },
      el('h3', {}, el('span', { class: 'lesson-range', text: range }), lesson.title && inline(el('span', { 'data-study-text': '' }), lesson.title, false)),
      body, slidePageViewer(deck, pages, key, msg`对照原页（${range}）`),
      list(lesson.refs).length > 0 && refs(lesson.refs, key), linked,
      codeLibrary.forSlides(deck.source_id, lesson.start, lesson.end));
  }

  // Each mounted deck tracks its own reading position, including after a chapter refresh.
  function trackSlideTopics(guide) {
    const nav = guide.querySelector('.slide-topic-nav');
    const rail = nav.querySelector('.slide-topic-rail');
    const picker = nav.querySelector('select');
    const links = [...rail.children];
    const cards = [...guide.querySelectorAll('.slide-topic-body > .slide-lesson')];
    const layout = guide.querySelector('.slide-topic-layout');
    const dock = layout.querySelector('.slide-outline-dock');
    const drawer = guide.querySelector('.slide-outline-dialog');
    const outline = guide.querySelector('.slide-topic-outline');
    const outlineList = outline.querySelector('.slide-outline-list');
    const entries = [...outlineList.children];
    const toggle = nav.querySelector('.slide-outline-toggle');
    const closeOutline = outline.querySelector('.slide-outline-close');
    const controls = nav.querySelector('.slide-nav-controls');
    const fold = nav.querySelector('.slide-nav-fold');
    const deckKey = JSON.stringify([state.courseId, guide.dataset.deck]);
    const foldPreference = 'slide_nav_folded_' + deckKey;
    const preference = 'slide_outline_collapsed_' + deckKey;
    let collapsed = stored(preference) === 'true';
    let wide;
    const chapterMenu = guide.closest('.chapter-content')?.querySelector('.chapter-section-nav');
    const events = new AbortController();
    let active = -1;
    let frame = 0;

    function displayBar(folded) {
      controls.hidden = folded;
      nav.classList.toggle('is-folded', folded);
      fold.setAttribute('aria-expanded', String(!folded));
      fold.textContent = folded ? ui('展开导航', 'Show navigation') : ui('收起导航', 'Hide navigation');
    }
    function centerChip() {
      if (controls.hidden || active < 0) return;
      const box = rail.getBoundingClientRect();
      const chip = links[active].getBoundingClientRect();
      rail.scrollLeft += (chip.left + chip.right - box.left - box.right) / 2;
    }
    function revealEntry() {
      if (active < 0 || (dock.hidden && !drawer.open)) return;
      const row = entries[active].getBoundingClientRect();
      const box = outlineList.getBoundingClientRect();
      if (row.top < box.top) outlineList.scrollTop += row.top - box.top;
      else if (row.bottom > box.bottom) outlineList.scrollTop += row.bottom - box.bottom;
    }
    function displayOutline() {
      dock.hidden = !wide || collapsed;
      layout.classList.toggle('has-outline', !dock.hidden);
      const expanded = wide ? !collapsed : drawer.open;
      toggle.setAttribute('aria-expanded', String(expanded));
      toggle.setAttribute('aria-controls', wide ? outline.id : drawer.id);
      if (wide) toggle.removeAttribute('aria-haspopup');
      else toggle.setAttribute('aria-haspopup', 'dialog');
      toggle.title = expanded ? ui('收起课件目录', 'Hide slide outline') : ui('展开课件目录', 'Open slide outline');
      toggle.setAttribute('aria-label', toggle.title);
      toggle.querySelector('span').textContent = wide && collapsed ? ui('展开目录', 'Show outline') : ui('目录', 'Outline');
      closeOutline.autofocus = !wide;
      closeOutline.textContent = wide ? ui('收起', 'Hide') : '×';
      closeOutline.title = wide ? ui('隐藏课件目录', 'Collapse slide outline') : ui('关闭课件目录', 'Close slide outline');
      closeOutline.setAttribute('aria-label', closeOutline.title);
    }
    function adaptOutline() {
      const width = guide.clientWidth;
      if (!width) return;
      const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
      guide.classList.toggle('is-compact', width <= 28 * rem);
      const canDock = width >= 44 * rem;
      if (canDock === wide) return;
      const hadFocus = outline.contains(document.activeElement);
      wide = canDock;
      if (drawer.open) drawer.close();
      (wide ? dock : drawer).append(outline);
      displayOutline();
      if (hadFocus) toggle.focus({ preventScroll: true });
      revealEntry();
    }
    function mark(index) {
      if (index === active) return;
      links[active]?.removeAttribute('aria-current');
      entries[active]?.removeAttribute('aria-current');
      active = index;
      const link = links[index];
      link.setAttribute('aria-current', 'location');
      entries[index].setAttribute('aria-current', 'location');
      picker.selectedIndex = index;
      centerChip();
      revealEntry();
    }
    function offsets() {
      const above = chapterMenu?.getBoundingClientRect().height || 0;
      const line = above + nav.getBoundingClientRect().height + 8;
      guide.style.setProperty('--chapter-nav-height', above + 'px');
      guide.style.setProperty('--lesson-scroll-margin', line + 'px');
      return line;
    }
    function sync() {
      frame = 0;
      if (!guide.getClientRects().length) return;
      const line = offsets();
      // Last topic whose heading has crossed the bottom edge of the sticky controls.
      let low = 0, high = cards.length;
      while (low < high) {
        const mid = Math.floor((low + high) / 2);
        if (cards[mid].getBoundingClientRect().top <= line + 1) low = mid + 1;
        else high = mid;
      }
      mark(Math.max(0, low - 1));
    }
    function schedule() { if (!frame) frame = requestAnimationFrame(sync); }
    function jump(index) {
      offsets();
      mark(index);
      cards[index].focus({ preventScroll: true });
      cards[index].scrollIntoView({ block: 'start', behavior: 'instant' });
      schedule();
    }
    for (const [list, items] of [[rail, links], [outlineList, entries]]) {
      list.addEventListener('click', event => {
        const link = event.target.closest('a');
        if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        if (drawer.open) drawer.close();
        jump(items.indexOf(link));
      }, { signal: events.signal });
    }
    fold.addEventListener('click', () => {
      const card = cards[Math.max(0, active)];
      const line = offsets();
      const distance = card.getBoundingClientRect().top - line;
      // Browser scroll positions can round a fraction of a pixel at a snapped topic heading.
      const readingOffset = Math.abs(distance) <= 2 ? -1 : distance;
      const pinned = nav.getBoundingClientRect().bottom <= line + 1;
      const folded = !controls.hidden;
      displayBar(folded);
      remember(foldPreference, String(folded));
      const nextLine = offsets();
      if (pinned) window.scrollBy({ top: card.getBoundingClientRect().top - nextLine - readingOffset, behavior: 'instant' });
      sync();
      centerChip();
    }, { signal: events.signal });
    function toggleOutline() {
      adaptOutline();
      if (wide) {
        // Reflowing a long deck changes the height of all preceding topics.
        const card = cards[Math.max(active, 0)];
        const line = offsets();
        const before = card.getBoundingClientRect();
        const ratio = (line - before.top) / before.height;
        collapsed = !collapsed;
        remember(preference, String(collapsed));
        displayOutline();
        if (ratio >= 0 && ratio <= 1) {
          const after = card.getBoundingClientRect();
          window.scrollBy({ top: after.top + ratio * after.height - offsets(), behavior: 'instant' });
        }
        centerChip();
        schedule();
      } else {
        drawer.showModal();
        displayOutline();
      }
      revealEntry();
    }
    toggle.addEventListener('click', toggleOutline, { signal: events.signal });
    closeOutline.addEventListener('click', () => {
      if (drawer.open) return drawer.close();
      if (wide && !collapsed) {
        toggleOutline();
        toggle.focus({ preventScroll: true });
      }
    }, { signal: events.signal });
    drawer.addEventListener('click', event => {
      if (event.target !== drawer) return;
      const box = drawer.getBoundingClientRect();
      if (event.clientX < box.left || event.clientX >= box.right || event.clientY < box.top || event.clientY >= box.bottom) drawer.close();
    }, { signal: events.signal });
    drawer.addEventListener('close', displayOutline, { signal: events.signal });
    picker.addEventListener('change', () => jump(picker.selectedIndex), { signal: events.signal });
    window.addEventListener('scroll', schedule, { passive: true, signal: events.signal });
    function resize() { adaptOutline(); schedule(); }
    window.addEventListener('resize', resize, { signal: events.signal });
    const sizes = typeof ResizeObserver === 'function' ? new ResizeObserver(resize) : null;
    for (const node of [chapterMenu, nav, guide]) if (node) sizes?.observe(node);
    displayBar(stored(foldPreference) === 'true');
    resize();
    return () => { events.abort(); sizes?.disconnect(); cancelAnimationFrame(frame); };
  }
  customElements.define('slide-topic-guide', class extends HTMLElement {
    connectedCallback() { this.stopTracking = trackSlideTopics(this); }
    disconnectedCallback() { this.stopTracking?.(); }
  });
  function guidedTopics(deck, deckIndex, guided, pages) {
    const cards = guided.map(lesson => slideGuidedCard(lesson, deck, pages));
    if (guided.length < 2 || (pages.length < 12 && guided.length < 5)) return el('div', { class: 'slide-guided' }, ...cards);
    const rail = el('div', { class: 'slide-topic-rail' });
    const pickerLabel = ui('跳转讲解主题', 'Jump to a slide topic');
    const picker = el('select', { 'aria-label': pickerLabel, title: pickerLabel });
    const outlineTitle = ui('课件目录', 'Slide outline');
    const outlineId = 'ppt-outline-' + deckIndex + '-' + encodeURIComponent(deck.source_id || 'deck');
    const toggle = el('button', { type: 'button', class: 'slide-outline-toggle', 'aria-expanded': 'false', title: outlineTitle },
      icon('chapters'), el('span', { text: ui('目录', 'Outline') }));
    const outlineList = el('div', { class: 'slide-outline-list' });
    for (const [i, lesson] of guided.entries()) {
      const card = cards[i];
      card.id = 'ppt-topic-' + deckIndex + '-' + encodeURIComponent(deck.source_id || 'deck') + '-' + lesson.start + '-' + i;
      card.tabIndex = -1;
      const range = card.querySelector('.lesson-range').textContent;
      const title = card.querySelector('h3 > [data-study-text]');
      const label = [range, title ? readingLabel(title) : lesson.title].filter(Boolean).join(' · ');
      rail.append(el('a', { href: '#' + card.id, title: label, 'aria-label': label,
        text: lesson.start === lesson.end ? String(lesson.start) : lesson.start + '–' + lesson.end }));
      picker.append(el('option', { value: card.id, 'data-study-text': '', text: label }));
      outlineList.append(el('a', { href: '#' + card.id }, el('span', { class: 'outline-range', text: range }),
        lesson.title && inline(el('span', { 'data-study-text': '' }), lesson.title, false)));
    }
    const outline = el('nav', { class: 'slide-topic-outline', id: outlineId, 'aria-label': outlineTitle },
      el('div', { class: 'slide-outline-heading' }, el('strong', { text: outlineTitle }), el('button', { type: 'button',
        class: 'slide-outline-close', 'aria-label': ui('关闭课件目录', 'Close slide outline'), text: '×' })), outlineList);
    // Keep the outline accessible even with the page strip folded.
    const controls = el('div', { id: outlineId + '-controls', class: 'slide-nav-controls' }, rail, picker);
    const fold = el('button', { type: 'button', class: 'slide-nav-fold', 'aria-controls': controls.id,
      'aria-expanded': 'true', text: ui('收起导航', 'Hide navigation') });
    const nav = el('nav', { class: 'slide-topic-nav', 'aria-label': ui('PPT 讲解主题', 'Slide explanation topics') }, toggle, controls, fold);
    const layout = el('div', { class: 'slide-topic-layout' }, el('div', { class: 'slide-outline-dock', hidden: true }, outline),
      el('div', { class: 'slide-topic-body' }, ...cards));
    return el('slide-topic-guide', { class: 'slide-guided', 'data-deck': deck.source_id || deckIndex }, nav, layout,
      el('dialog', { class: 'slide-outline-dialog', id: outlineId + '-drawer', 'aria-label': outlineTitle }));
  }
  async function prepareDeck(context, deck) {
    const job = await api('/api/jobs', { course_id: context.id, kind: 'slide_explain', source_ids: [deck.source_id] });
    if (context !== courseActionContext) return;
    await refreshCourse();
    if (context === courseActionContext) maybeOpenConsent(job);
  }
  function slideDeckCard(deck, deckIndex) {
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
    if (!offline && !ready && !active && !build && pages.length) actions.append(button(t('生成这份课件的讲解'), event => runCourseAction(event.currentTarget, context => prepareDeck(context, deck)), 'secondary small'));
    return el('article', { class: 'slide-deck' }, section(deck.filename || t('课件'), msg`${pages.length} 页`, actions.childElementCount > 0 && actions),
      job && (active || !ready && !['complete', 'completed'].includes(jobStatus(job))) &&
        el('div', { class: 'slide-job-info' }, badge(jobLabel(job), active ? 'blue' : 'outlined'), jobProgress(job), jobErrors(job)),
      !ready && !active && el('p', { class: 'small-text muted', text: build ? t('本轮整理将生成课件讲解。') :
        t(guided.length ? '部分主题尚未生成讲解。' : '这份课件尚未生成主题讲解。') }),
      ready && !guided.length && el('p', { class: 'small-text muted', text: t('这段课件没有单独的讲解主题，可查看原页。') }),
      guided.length > 0 && guidedTopics(deck, deckIndex, guided, pages),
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
    const insights = $('#chapter-insights');
    const summary = $('#chapter-section-summary[data-source-summary]');
    const active = document.activeElement;
    if ((insights?.contains(active) || summary?.contains(active)) && blocksBackgroundRender()) {
      state.needsRender = true;
      return false;
    }
    insights?.replaceWith(chapterInsightsContent(insightsChapter()));
    summary?.replaceChildren(sourceSummary(activeChapter()));
    clearDetachedPagePreviews();
    return true;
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
  function chapterWorkStatus(chapter) {
    if (!missingChapter(chapter)) return null;
    if (offline) return notice(ui('分享时此章尚未整理完成。', 'This chapter was incomplete when shared.'));
    const job = chapterBuild();
    const active = job && cancellableJob(job);
    const retry = job && !job.review_only && ['partial', 'interrupted', 'failed', 'error'].includes(jobStatus(job));
    const label = active ? t('查看任务') : retry ? t('继续整理') : ui('选择资料', 'Select materials');
    const action = button(label, event => {
      if (retry) return runCourseAction(event.currentTarget, context => submitBuild(context, job));
      navigate('materials');
      const target = active ? $('#background-jobs [data-job-id="' + CSS.escape(job.id) + '"]') || $('#background-jobs')
        : $('#build-scope-summary');
      target?.scrollIntoView({ block: 'center' });
    }, 'secondary small');
    return el('div', { id: 'chapter-work-status', class: 'inline-row', tabindex: -1 },
      inline(el('strong', { 'data-study-text': '' }), chapter.title, false),
      el('span', { text: chapterWorkLabel(chapter) }), job && !active && badge(jobLabel(job)), action);
  }
  function chaptersPage() {
    const material = activeChapter();
    const readings = chapterReadings(material);
    const chapter = readingChapter(material, readings);
    const choice = readingSelector(material, readings, chapter);
    const mode = chapterMode();
    const page = el('div', {}, heading(t('章节讲解'), '', [chapterModeControls()]), previewRibbon());
    if (mode === 'pass' || !chapter) {
      const insight = chapterInsightsContent(chapter);
      const child = mode === 'high' && !chapter ? el('div', { class: 'chapter-content stack' }, el('div', { class: 'card' }, empty(t('暂无已整理的章节'), t('可先阅读课件分析。'), !offline && button(t('整理资料'), () => navigate('materials'), 'secondary'), 'chapters')), insight) : insight;
      page.append(chapter ? el('div', { class: 'chapter-layout' }, chapterMenu(), el('div', { class: 'stack' }, choice, chapterWorkStatus(chapter), child)) : child);
      return page;
    }
    const content = el('div', { class: 'chapter-content' }); const chapterNumber = Math.max(1, chapters().findIndex(item => item.id === material.id) + 1);
    const menu = el('nav', { class: 'chapter-section-nav', 'aria-label': ui('本章导航', 'Chapter navigation') });
    const links = el('div', { class: 'chapter-section-links' });
    menu.append(el('div', { class: 'chapter-section-row' }, links, nextChapterButton()));
    const mark = (name, label, target) => {
      target.id = 'chapter-section-' + name;
      links.append(chapterJump(label, target));
      return target;
    };
    const sectionLabel = material.chapter_kind === 'topic' ? ui('旧专题与练习', 'Earlier topics and exercises') :
      material.chapter_kind === 'material' ? ui('资料章节', 'Material chapter') : msg`第 ${chapterNumber} 章`;
    const card = el('article', { class: 'card' }, el('div', { class: 'inline-row space-between' }, el('p', { class: 'eyebrow', text: sectionLabel }), badge(t(progressLabels[progressFor(chapter.id).status]) || sourceStatus(chapter) || t('尚未记录阅读'), hasRead(chapter.id) ? 'teal' : '')), inline(el('h2'), material.title, false), choice);
    if (chapter.summary) card.append(mark('summary', t('重点总结'), el('div', { class: 'chapter-summary' }, el('h3', {text: t('重点总结')}), markdown(chapter.summary))));
    else if (chapter.status === 'source') card.append(mark('summary', t('重点总结'), el('div', { 'data-source-summary': '' }, sourceSummary(chapter))));
    if (chapter.explanation || chapter.content) {
      const body = markdown(chapter.explanation || chapter.content);
      card.append(mark('lecture', ui('知识讲解', 'Chapter notes'), el('section', {}, el('h3', {text: ui('知识讲解', 'Chapter notes')}), body)));
      const topics = [...body.querySelectorAll('h2, h3, h4')];
      const outlineKey = chapterViewKey(chapter) + ':outline';
      if (topics.length) menu.append(el('details', { class: 'chapter-topic-menu', open: state.slideDetails.has(outlineKey), ontoggle: ({ currentTarget }) => {
        if (!currentTarget.isConnected) return;
        if (currentTarget.open) state.slideDetails.add(outlineKey);
        else state.slideDetails.delete(outlineKey);
      } }, el('summary', { text: ui('讲解小节', 'Sections in these notes') }),
        el('div', { class: 'chapter-topic-links' }, ...topics.map((topic, index) => {
          topic.id = 'chapter-topic-' + index;
          const jump = chapterJump(readingLabel(topic), topic);
          jump.addEventListener('click', () => { menu.querySelector('details').open = false; topic.scrollIntoView({ block: 'start' }); });
          return jump;
        }))));
    }
    else if (missingChapter(chapter)) card.append(chapterWorkStatus(chapter));
    else {
      const pending = jobs().some(job => job.kind === 'build' && cancellableJob(job) && list(job.source_ids).some(id => list(material.source_ids).includes(id)));
      card.append(mark('lecture', ui('知识讲解', 'Chapter notes'), el('section', {},
        el('h3', { text: ui('知识讲解', 'Chapter notes') }), notice(pending ? ui('本轮章节讲解正在整理。', 'Chapter notes are being prepared.') : t('章节讲解待整理。')),
        !offline && button(pending ? t('查看任务') : ui('去资料页整理章节', 'Prepare chapter notes'), () => navigate('materials'), 'text'))));
    }
    const chapterNotes = reviewNotes(chapter.review_notes, chapter.review_details);
    if (chapterNotes) card.append(chapterNotes);
    if (chapter.source_refs) card.append(refs(chapter.source_refs, `chapter:${chapter.id}:explanation`));
    // Source summaries already include their own reading toolbar.
    if (!card.querySelector('[data-source-summary]')) {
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
    const additions = supplements.chapter([material.id, chapter.id], card.querySelector('#chapter-section-lecture > .markdown'));
    content.append(menu, card);
    if (additions.notes) content.append(mark('notes', t('课堂补充'), additions.notes));
    if (additions.code) content.append(mark('code', t('代码讲解'), additions.code));
    const matchedCode = codeLibrary.panel([material.id, chapter.id]);
    if (matchedCode) content.append(mark('matched-code', ui('相关代码', 'Related code'), matchedCode));
    content.append(mark('slides', t('PPT 讲解'), slides));
    if (list(chapter.examples).length) content.append(el('section', { class: 'card' }, section(t('例题')), ...list(chapter.examples).map((example, n) => el('div', { class: 'example-card' }, inline(el('h4'), example.title || msg`例题 ${n + 1}`, false), markdown(example.question || example.description || example.problem), el('details', { class: 'section-spacer' }, el('summary', { text: t('展开解题过程') }), el('div', { class: 'solution' }, markdown(example.solution || example.explanation || example.answer || t('暂无解析。'), { studyVisuals: true })))))));
    if (list(chapter.pitfalls).length) content.append(el('section', { class: 'card' }, section(t('易错点')), el('ul', { class: 'pitfall-list' }, ...list(chapter.pitfalls).map(p => inline(el('li'), typeof p === 'string' ? p : p.warning || p.description || p.title || plain(p), false)))));
    if (chapter.mindmap_nodes || chapter.mindmap) content.append(el('section', { class: 'card' }, section(t('章节导图')), mindmap(chapter.mindmap_nodes || chapter.mindmap, chapter.title, [], chapterViewKey(chapter) + ':map')));
    for (const item of content.querySelectorAll(':scope > section.card')) {
      const title = item.querySelector('h2');
      if (title) mark('part-' + links.childElementCount, title.textContent, item);
    }
    if (!offline) content.append(mark('questions', t('课程答疑'), questionRequestCard(chapter)));
    page.append(el('div', { class: 'chapter-layout' }, chapterMenu(), content)); return page;
  }
  async function saveProgress(context, chapterId, status) {
    await api('/api/progress', { course_id: context.id, package_id: currentBundle()?.manifest?.id, chapter_id: chapterId, status });
    if (context !== courseActionContext) return;
    toast(status === 'self_assessed' ? t('已保存你的理解自评。') : status === 'needs_review' ? t('已加入待复习记录。') : t('本章已标记为读过。'));
    await refreshCourse();
  }
  function questionRequestCard(chapter) {
    const area = el('textarea', { id: 'chapter-question-input', placeholder: t('输入课程问题'), value: state.customQuestion, 'aria-label': t('向 Agent 提交问题'), oninput: e => { state.customQuestion = e.target.value; } });
    const send = button(t('提交答疑问题'), event => runCourseAction(event.currentTarget, async context => {
      const draft = area.value;
      if (!draft.trim()) throw new Error(t('请输入问题。'));
      const job = await api('/api/jobs', { course_id: context.id, kind: 'question', request: `${chapter ? '当前章节：' + chapter.title + '\n' : ''}${draft.trim()}`, settings: { chapter_id: chapter?.id, package_id: currentBundle()?.manifest?.id } });
      if (context !== courseActionContext) return;
      if (state.customQuestion === draft) {
        state.customQuestion = '';
        const visibleDraft = $('#chapter-question-input');
        if (visibleDraft) visibleDraft.value = '';
      }
      toast(job.authorization_required ? t('问题已保存，等待资料处理授权。') : t('问题已保存，等待 Agent 回答。'));
      await refreshCourse({ quiet: true });
      if (context === courseActionContext) maybeOpenConsent(job);
    }), 'secondary small');
    const responses = list(state.detail.responses).filter(r => !r.comparison_action && !r.code_id && (!chapter || !r.chapter_id || r.chapter_id === chapter.id));
    return el('section', { class: 'card chapter-responses' }, section(t('课程答疑'), ''), area, el('div', { class: 'section-spacer' }, send),
      ...responses.slice(-4).reverse().map(response => el('details', { class: 'section-spacer' }, el('summary', { text: response.request || t('已完成的答疑') }), el('div', { class: 'solution' }, markdown(response.text || response.answer || response.response, { studyVisuals: response.kind === 'review' }), el('span', { class: 'subtle', text: dateLabel(response.at) })))));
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
  function reviewKey(question) { return `${question.paper_id || currentBundle()?.manifest?.id || ''}:${question.id}`; }
  function reviewVersions() {
    const paper = displayedPaper();
    const entries = allQuestions().map(q => [reviewKey(q), q.reference_version]);
    for (const q of list(paper?.questions)) entries.push([`${paper.id}:${q.id}`, q.reference_version]);
    return new Map(entries);
  }
  const attemptPaper = attempt => attempt.reference_paper_id || attempt.paper_id || '';
  function allQuestions() {
    const bundle = currentBundle();
    const manifest = bundle?.manifest;
    const seen = new Set(list(manifest?.excluded_question_ids));
    const allowed = manifest?.exam_exclusions && Array.isArray(manifest.original_question_ids) ? new Set(manifest.original_question_ids) : null;
    const originals = list(state.detail?.original_questions).filter(question => !allowed || allowed.has(question.id));
    const values = [...list(bundle?.practice), ...chapters().flatMap(c => list(c.questions).map(q => ({ chapter_id: c.id, ...q }))), ...originals];
    return values.filter(q => { if (!q.id || seen.has(q.id)) return false; seen.add(q.id); return true; });
  }
  const questionOriginKey = question => question.origin === 'ai_generated' ? 'agent' : 'provided';
  function questionSource(question, bank) {
    const declared = question.question_source;
    const standardLabels = ['试卷原题', '练习原题', '资料原题', 'Agent 变式', 'Agent 编写'];
    const declaredLabel = standardLabels.includes(declared?.label) ? t(declared.label) : declared?.label;
    if (declaredLabel && (list(declared.refs).length || questionOriginKey(question) !== 'provided')) {
      return { ...declared, label: declaredLabel, refs: list(declared.refs).length ? declared.refs : question.source_refs };
    }
    if (questionOriginKey(question) === 'provided') {
      const source = question.source || {};
      const sourceId = question.source_id || source.source_id;
      const record = sources().find(item => item.id === sourceId);
      const label = source.kind === 'exam' || record?.kind === 'exam' ? t('往年试卷') : source.kind === 'homework' || record?.kind === 'exercise' ? t('练习题') : t('资料原题');
      const location = { ...source, source_id: sourceId, question_label: question.label, position_pending: true };
      return { label: declaredLabel || label, refs: source.file || source.filename || record?.filename ? [location] : [] };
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
  function displayedPaper() {
    const latest = state.detail?.paper;
    const selected = courseActionContext?.selectedPaper;
    if (selected && selected.id !== latest?.id && list(state.detail?.exam_reports).some(item => item.paper_id === selected.id)) return selected;
    return latest?.id ? latest : null;
  }
  async function selectPaper(context, item) {
    const sequence = context.paperRequest = Symbol();
    const paper = displayedPaper()?.id === item.paper_id ? displayedPaper() : await api(url('/api/paper', { paper_id: item.paper_id }));
    if (context !== courseActionContext || sequence !== context.paperRequest || state.page !== 'practice' || state.practiceOrigin !== 'paper') return;
    if (paper.id !== item.paper_id || !list(state.detail?.exam_reports).some(row => row.id === item.id && row.paper_id === paper.id)) {
      throw new Error(ui('仿真卷已更新，请重新选择。', 'The paper changed. Select it again.'));
    }
    context.selectedPaper = paper;
    render();
    focusPracticeTarget($('#current-paper'));
  }
  async function submitPaper(context, sampleId, confirmCandidate = false) {
    const otherPapers = new Set([...list(state.detail?.exam_candidates).map(item => item.id), ...state.examSources]);
    const materials = sources().filter(source => source.kind !== 'exam' && !otherPapers.has(source.id) && state.sourceSelection.has(source.id));
    const sourceIds = [...new Set([...materials.map(item => item.id), sampleId])];
    const settings = { exam_source_id: sampleId };
    if (confirmCandidate) settings.confirm_exam_candidate = true;
    let result;
    try { result = await api('/api/jobs', { course_id: context.id, kind: 'paper', source_ids: sourceIds, settings }); }
    catch (error) {
      // A candidate can have been archived before a structural problem was found.
      if (context === courseActionContext) await refreshCourse();
      throw error;
    }
    if (context !== courseActionContext) return;
    context.paperRequest = context.selectedPaper = null;
    if (confirmCandidate && result.settings?.exam_source_id && result.settings.exam_source_id !== sampleId) {
      state.sourceSelection.delete(sampleId);
      state.examSources.delete(sampleId);
      state.sourceSelection.add(result.settings.exam_source_id);
      state.paperSourceId = result.settings.exam_source_id;
      saveSourceSelection();
    }
    await refreshCourse();
    if (context === courseActionContext) maybeOpenConsent(jobs().find(job => job.id === result.id) || result);
  }
  function paperDuration(seconds) {
    const elapsed = Number(seconds);
    if (seconds == null || !Number.isFinite(elapsed) || elapsed < 0) return '';
    if (elapsed < 60) return msg`${elapsed < 10 ? Number(elapsed.toFixed(2)) : Math.round(elapsed)} 秒`;
    if (elapsed < 3600) return msg`${Math.floor(elapsed / 60)} 分 ${Math.floor(elapsed % 60)} 秒`;
    return msg`${Math.floor(elapsed / 3600)} 小时 ${Math.floor(elapsed % 3600 / 60)} 分`;
  }
  function examIssues(issues) {
    const notes = list(issues).filter(Boolean);
    return notes.length && el('ul', { class: 'exam-issues' }, ...notes.map(issue => el('li', { text: systemText(issue) }))) || null;
  }
  function examOriginal(item, question) {
    if (!/\.(pdf|jpe?g|png|bmp|tiff?|webp)$/i.test(item.filename)) {
      return notice(ui('请打开原文件核对文字，工作台暂不支持此格式的原页预览。', 'Open the original to compare the text. Page previews are unavailable for this format.'));
    }
    const start = Number(question?.page) || 1;
    const end = Number(question?.end_page) || start;
    const max = Math.max(end, Number(item.page_count) || 0);
    const number = el('input', { type: 'number', min: 1, max, step: 1, value: start, 'aria-label': ui('原卷页码', 'Source page') });
    const column = el('select', { 'aria-label': ui('原卷视图', 'Page view') },
      ...[ui('整页', 'Full page'), ui('左栏', 'Left column'), ui('右栏', 'Right column')].map((name, i) => el('option', { value: i, text: name })));
    const frame = el('div', { class: 'exam-page-frame' });
    const prev = button(ui('上一页', 'Previous'), () => show(page - 1), 'secondary small');
    const next = button(ui('下一页', 'Next'), () => show(page + 1), 'secondary small');
    let page;
    function align() {
      frame.classList.toggle('zoom', column.value !== '0');
      frame.scrollLeft = column.value === '2' ? frame.scrollWidth : 0;
    }
    function show(n) {
      page = Number.isInteger(n) ? Math.max(1, Math.min(max, n)) : page;
      number.value = page;
      prev.disabled = page <= 1; next.disabled = page >= max;
      column.value = page === start && [0, 1].includes(question?.column) ? question.column + 1 : 0;
      const image = pageImage(url('/api/source-page-image', { source_id: item.id, page }), item.filename + ' · ' + reviewPageLabel([[page, page]]));
      frame.replaceChildren(image.node);
      frame.scrollTop = 0;
      image.node.addEventListener('load', align, { capture: true, once: true });
      queueMicrotask(() => { align(); image.load(); });
    }
    number.onchange = () => show(number.valueAsNumber);
    column.onchange = align;
    show(start);
    return el('div', { class: 'exam-original' },
      el('div', { class: 'inline-row exam-page-toolbar' }, prev, number, '/ ' + max, next,
        question?.answer_page && question.answer_page !== start &&
          button(ui('答案页', 'Key page'), () => show(question.answer_page), 'text small'), column), frame);
  }
  async function openExamReview(context, item, readOnly) {
    const report = await api(url('/api/exam-review', { source_id: item.id }));
    if (context !== courseActionContext || $('dialog[open]') || state.page !== 'practice' || state.practiceOrigin !== 'paper') return;
    const body = el('div', { class: 'exam-review-body' });
    const feedback = el('p', { role: 'status', class: 'exam-feedback' });
    let edited = false, pending = false;
    const discard = () => !pending && (!edited || window.confirm(ui('本题修改尚未保存，放弃修改吗？', 'Discard unsaved edits to this question?')));
    const dialog = el('dialog', { id: 'exam-review', 'aria-labelledby': 'exam-review-title',
      oncancel: e => { if (!discard()) e.preventDefault(); }, onclose: () => dialog.remove() },
      el('header', {}, el('h2', { id: 'exam-review-title', text: ui('校对原卷', 'Check source') }),
        el('strong', { translate: 'no', text: item.filename }),
        button(ui('关闭', 'Close'), () => { if (discard()) dialog.close(); }, 'secondary small')),
      feedback, body);
    function draw(data, targetId, priorIndex) {
      edited = false;
      const entries = list(data.sections).flatMap(section => list(section.questions).map(q => ({ ...q, section: section.title })));
      const flagged = q => !!(q.suggestion || list(q.issues).length);
      // Correcting the transcription changes the question ID, but not its position.
      const question = entries.find(q => q.id === targetId) || entries[priorIndex] || entries.find(q => q.suggestion) || entries.find(flagged) || entries[0];
      const side = el('div', { class: 'exam-editor' }, examIssues(data.issues));
      body.replaceChildren(examOriginal(data, question), side);
      if (!question) {
        side.append(notice(ui('没有定位到题目。请核对文件和原卷页码，再重新识别。', 'No questions found. Check the file and pages, then read it again.')));
        return;
      }
      const picker = el('select', { 'aria-label': ui('选择题目', 'Select a question') },
        ...entries.map(q => el('option', { value: q.id, text: (flagged(q) ? '● ' : '') + q.section + ' · ' + ui('第 ' + q.label + ' 题', 'Q' + q.label) + ' · ' + reviewPageLabel([[q.page, q.end_page || q.page]]) })));
      picker.value = question.id;
      function move(id) {
        if (!discard()) { picker.value = question.id; return; }
        feedback.textContent = '';
        draw(data, id);
        $('.exam-editor select', body)?.focus({ preventScroll: true });
      }
      picker.onchange = () => move(picker.value);
      const index = entries.indexOf(question);
      const nextIssue = [...entries.slice(index + 1), ...entries.slice(0, index)].find(flagged);
      side.append(picker, el('div', { class: 'inline-row' },
        index > 0 && button(ui('上一题', 'Previous question'), () => move(entries[index - 1].id), 'text small'),
        index + 1 < entries.length && button(ui('下一题', 'Next question'), () => move(entries[index + 1].id), 'text small'),
        nextIssue && button(ui('下一处待核对', 'Next issue'), () => move(nextIssue.id), 'ghost small')));
      const issues = examIssues(question.issues);
      if (issues) side.append(issues);
      if (question.note) side.append(notice(systemText(question.note)));
      if (readOnly) side.append(notice(ui('此卷有任务进行中，完成后可修改。', 'Edits are available when the task finishes.')));
      const stem = el('textarea', { rows: 5, required: true, value: question.question || '' });
      const options = el('textarea', { rows: 4, value: list(question.options).join('\n') });
      const answer = el('textarea', { rows: 3, value: question.answer || '', placeholder: ui('原卷未给答案时留空', 'Leave blank if the paper has no key') });
      const form = el('fieldset', { disabled: readOnly, translate: 'no', oninput: () => { edited = true; feedback.textContent = ''; } });
      const suggestion = question.suggestion;
      if (suggestion) form.append(el('div', { class: 'exam-suggestion' },
        el('strong', { text: ui('重读建议', 'Suggested reading') }), suggestion.note && el('p', { text: suggestion.note }),
        el('p', { text: [suggestion.question, ...list(suggestion.options), suggestion.answer].filter(Boolean).join('\n') }),
        button(ui('填入建议，核对后保存', 'Apply for review'), () => {
          if (!discard()) return;
          stem.value = suggestion.question ?? question.question;
          options.value = list(suggestion.options ?? question.options).join('\n');
          answer.value = suggestion.answer ?? question.answer ?? '';
          edited = true;
          stem.focus();
        }, 'secondary small')));
      const save = button(ui('确认并保存', 'Confirm and save'), () => submit('correct'), 'primary small');
      const retry = button(ui('仅重识别此题', 'Retry question'), () => submit('retry'), 'secondary small');
      const agent = button(ui('请 Agent 重读此题', 'Ask Agent to reread'), () => submit('agent'), 'text small');
      form.append(field(ui('题干', 'Question'), stem), field(ui('选项，每行一项', 'Options, one per line'), options),
        field(ui('原卷答案', 'Answer on paper'), answer),
        el('p', { class: 'small-text muted', text: ui('请照原卷校对。保存后需重新出卷，原文件不变。', 'Transcribe only the original. Generate a new paper to use the changes. The file stays intact.') }));
      if (!readOnly) form.append(el('div', { class: 'inline-row exam-save' }, save, retry, data.revision && agent));
      side.append(form);
      async function submit(action) {
        if (readOnly || pending || (action === 'correct' ? !stem.reportValidity() : !discard())) return;
        const keepOptions = list(question.options);
        const correction = action === 'correct' ? { question: stem.value,
          options: options.value === keepOptions.join('\n') ? keepOptions
            : options.value.trim().split(/\n(?=[A-H][.、．:：)）]\s*)/).filter(line => line.trim()),
          answer: answer.value } : {};
        pending = true;
        body.inert = true;
        feedback.textContent = ui('正在处理…', 'Working…');
        try {
          const result = await api('/api/exam-review', { course_id: context.id, source_id: item.id, action, question_id: question.id, revision: data.revision, ...correction });
          if (context !== courseActionContext || !dialog.open) return;
          if (action === 'agent') {
            dialog.close();
            await refreshCourse();
            if (context === courseActionContext) {
              toast(ui('重读任务已提交。完成后可在此卷查看建议。', 'Request saved. Check this paper for suggestions when it finishes.'));
              maybeOpenConsent(result.job);
            }
          } else {
            draw(result, question.id, index);
            feedback.textContent = action === 'correct' ? ui('校对已保存。', 'Correction saved.') : ui('本题已重新识别，请对照原页核对。', 'Question reread. Check the source page.');
            await refreshCourse();
          }
        } catch (error) { feedback.textContent = error.message; }
        finally { pending = false; body.inert = false; }
      }
    }
    draw(report);
    document.body.append(dialog);
    dialog.showModal();
  }
  function paperTaskStatus(job) {
    const status = jobStatus(job);
    const gaps = list(job.paper_missing).filter(gap => Number(gap.count) > 0);
    const summary = gaps.map(gap => msg`${gap.title}缺 ${gap.count} 题`).join(ui('、', ', '));
    const done = ['complete', 'completed'].includes(status);
    return el('div', { class: 'paper-run-status', 'aria-live': 'polite' },
      badge(jobLabel(job), done ? 'teal' : ['failed', 'error'].includes(status) ? 'orange' : 'blue'),
      cancellableJob(job) && jobProgress(job), jobSteps(job),
      summary && !done && el('p', { class: 'small-text muted section-spacer', text: summary }), jobErrors(job));
  }
  function examManagementRow(item, current, work) {
    const count = Number(item.review_count) || 0;
    const checked = item.can_generate ?? item.status === 'ready';
    const status = {
      ready: [ui('可出卷', 'Ready'), 'teal'],
      review: [count ? ui(count + ' 处待核对', count + ' to review') : checked ? ui('可出卷 · 有提示', 'Ready with notes') : ui('待核对', 'Check needed'), 'orange'],
      failed: [ui('未识别成功', 'Could not read'), 'red'],
      unread: [ui('待识别', 'Not read yet'), 'outlined'],
    }[item.status] || [ui('待核对', 'Check needed'), 'orange'];
    const matching = work.filter(job => job.settings?.exam_source_id === item.id);
    const task = matching.find(job => job.settings.exam_reread && cancellableJob(job));
    const active = matching.find(job => job.kind === 'paper' && cancellableJob(job));
    const latest = matching.find(job => job.kind === 'paper' && job.settings.exam_revision === item.revision);
    const failed = latest && ['error', 'failed'].includes(jobStatus(latest));
    const inUse = active || task;
    const selected = !!item.paper_id && item.paper_id === current?.id;
    const actions = el('div', { class: 'inline-row exam-actions' });
    if (item.status !== 'unread') {
      const reviewLabel = item.suggestion_count ? ui('查看建议', 'Review suggestions')
        : count || !checked ? ui('查看问题', 'Check issues') : ui('校对原卷', 'Check source');
      actions.append(button(reviewLabel, event => runCourseAction(event.currentTarget, context => openExamReview(context, item, !!inUse)), 'secondary small'));
    }
    const recognize = button(item.status === 'unread' ? ui('识别试卷', 'Read paper') : ui('重新识别', 'Read again'),
      event => runCourseAction(event.currentTarget, async context => {
        const control = event.currentTarget;
        control.textContent = ui('正在识别…', 'Reading…');
        try {
          const result = await api('/api/exam-review', { course_id: context.id, source_id: item.id, action: 'recognize', revision: item.revision });
          if (context !== courseActionContext) return;
          await refreshCourse();
          if (context === courseActionContext) toast(ui('识别结果已更新，共 ' + result.question_count + ' 题。', 'Updated. Questions found: ' + result.question_count));
        } finally { control.textContent = ui('重新识别', 'Read again'); }
      }), checked ? 'text small' : 'secondary small');
    recognize.disabled = !!inUse;
    actions.append(recognize);
    if (active) {
      if (active.authorization_required) actions.append(button(t('授权补充解析'), () => openConsentDialog(active), 'secondary small'));
      actions.append(cancelJobButton(active));
    } else if (checked) {
      const submit = button(item.paper_id ? t('重新出卷') : t('生成仿真卷'),
        event => runCourseAction(event.currentTarget, context => submitPaper(context, item.id)), item.paper_id ? 'secondary small' : 'primary small');
      actions.append(submit);
    }
    if (item.paper_id) actions.append(button(selected ? ui('定位本卷', 'Go to paper') : ui('打开试卷', 'Open paper'),
      event => runCourseAction(event.currentTarget, context => selectPaper(context, item)), selected ? 'ghost small' : 'primary small'));
    const summary = ui(item.section_count + ' 大题 · ' + item.question_count + ' 题', item.section_count + ' sections · ' + item.question_count + ' questions');
    return el('div', { class: 'exam-record', 'data-exam': item.id, 'aria-current': selected ? 'true' : null },
      el('div', { class: 'exam-record-info' },
        el('strong', { translate: 'no', text: item.filename }),
        el('div', { class: 'inline-row' }, badge(...status),
          item.status !== 'unread' && el('span', { class: 'small-text muted', text: summary }),
          selected && badge(ui('当前试卷', 'Current paper'), 'blue'),
          task && badge(ui('Agent 重读中', 'Agent review') + ' · ' + jobLabel(task), 'blue'),
          task?.authorization_required && button(consentAction(task), () => openConsentDialog(task), 'text small')),
        examIssues(item.issues)), actions, (active || failed) && paperTaskStatus(active || latest));
  }
  function paperRunCard(current, legacyPaper) {
    const exams = recognizedExams();
    const reports = list(state.detail?.exam_reports);
    const candidates = list(state.detail?.exam_candidates);
    const work = jobs();
    const latestJob = !reports.length && work.find(job => job.kind === 'paper');
    const latestBuild = work.find(job => job.kind === 'build');
    const displayedJob = current && work.find(job => job.id === current.id);
    const olderPaper = reports.length
      ? (current || legacyPaper) && !reports.some(report => report.paper_id && report.paper_id === current?.id)
      : (current || legacyPaper) && latestBuild && displayedJob?.settings?.parent_build_id !== latestBuild.id
        && (!displayedJob || displayedJob.created_at < latestBuild.created_at);
    if (!reports.length && !exams.length && !candidates.length && !latestJob && !current) return null;
    const active = !!latestJob && cancellableJob(latestJob);
    const sampleId = [state.paperSourceId, latestJob?.settings?.exam_source_id, current?.paper?.source_refs?.[0]?.source_id, legacyPaper?.source_refs?.[0]?.source_id]
      .find(id => exams.some(exam => exam.id === id)) || exams[0]?.id;
    const actions = el('div', { class: 'inline-row paper-run-actions' });
    if (exams.length && !reports.length) {
      const selector = el('select', { class: 'scope-select', 'aria-label': t('样卷'), disabled: active, onchange: event => { state.paperSourceId = event.target.value; } },
        ...exams.map(exam => el('option', { value: exam.id, text: exam.filename })));
      selector.value = sampleId;
      const submit = button(current || legacyPaper ? t('重新出卷') : t('生成仿真卷'), event => runCourseAction(event.currentTarget, context => submitPaper(context, selector.value)), 'primary small');
      submit.disabled = active;
      actions.append(field(t('样卷'), selector), submit);
    }
    if (latestJob?.authorization_required && active) actions.append(button(t('授权补充解析'), () => openConsentDialog(latestJob), 'secondary small'));
    if (active) actions.append(cancelJobButton(latestJob));
    const metrics = current?.metrics || displayedJob?.paper_metrics;
    const elapsed = paperDuration(metrics?.elapsed_seconds);
    const added = metrics?.added ?? metrics?.generated;
    const stats = [metrics?.reused != null && msg`复用 ${metrics.reused} 题`, added != null && msg`补齐 ${added} 题`, elapsed && msg`用时 ${elapsed}`].filter(Boolean);
    return el('section', { class: 'card practice-paper paper-run', 'aria-label': t('独立出卷') },
      section(t('独立出卷'), t('按所选往年卷原题编排，缺答案或解析时补齐。')),
      ...reports.map(item => examManagementRow(item, current, work)),
      ...candidates.map(candidate => {
        const evidence = list(candidate.evidence).map(row => ui(`第 ${row.page} 页`, `Page ${row.page}`) + ' · ' + row.heading);
        const confirm = button(ui('确认为往年卷并出卷', 'Confirm past paper and generate'),
          event => runCourseAction(event.currentTarget, context => submitPaper(context, candidate.id, true)), 'secondary small');
        confirm.disabled = active;
        return el('div', { class: 'section-spacer' }, el('strong', { text: ui('疑似试卷', 'Possible past paper') + ' · ' + candidate.filename }),
          el('p', { class: 'small-text', text: evidence.join(' / ') }), confirm);
      }),
      olderPaper && notice(reports.length ? ui('下方是历史版本。请重新出卷以应用最新校对结果。', 'An older paper is shown below. Generate it again to apply recent corrections.')
        : t('下方显示的是上次保存的仿真卷。'), 'warning'),
      actions.children.length > 0 && actions,
      latestJob && paperTaskStatus(latestJob),
      stats.length > 0 && el('p', { class: 'small-text muted section-spacer', text: stats.join(' · ') }));
  }
  function paperEmpty(bundle, currentPaper) {
    if (currentPaper?.scope_empty) return [ui('这份试卷的原题均在不考范围内', 'All questions in this paper are outside the exam scope'),
      ui('可以换一份往年卷，或在「资料与设置」调整不考范围后重新出卷。', 'Choose another past paper, or edit the exclusions in Materials and generate it again.')];
    const status = bundle?.mock_exam_status;
    const reports = list(state.detail?.exam_reports);
    if (reports.length) return reports.some(item => item.can_generate ?? item.status === 'ready')
      ? [t('全仿真卷尚未生成'), ui('选择上方一份往年卷，按原题顺序出卷。', 'Choose one of the papers above to practice in the original order.')]
      : [t('试卷结构待确认'), ui('点击上方「查看问题」核对题目，或重新识别原卷。', 'Review any flagged questions, or read a paper again.')];
    const latest = jobs().find(job => job.kind === 'paper');
    if (latest && ['failed', 'error'].includes(jobStatus(latest))) {
      return [ui('上次出卷未完成', 'The last paper could not be assembled'), latest.error || t('请选择题型和题号清晰的往年卷。')];
    }
    if (recognizedExams().length) return [t('全仿真卷尚未生成'), t('已识别往年卷，可按原卷题目重新编排。')];
    if (list(state.detail?.exam_candidates).length) return [ui('等待确认往年卷', 'Awaiting past-paper confirmation'),
      ui('请核对上方文件与分区，再确认出卷。', 'Check the file and sections above to confirm the paper.')];
    const declared = sources().filter(source => source.kind === 'exam');
    if (declared.length) return [t('试卷结构待确认'), ui('已归档，尚未识别出可用的分区和题号', 'Archived, but sections and question numbers are still unreadable') + ' · ' + declared.map(s => s.filename).join('、')];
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
        && (question.paper_id ? settings.paper_id === question.paper_id : !settings.paper_id && settings.package_id === questionPackageId(question));
    });
  }
  function pendingChallenge(question) {
    const live = challengeJobs(question).find(job => job.settings?.reference_version === question.reference_version && ['awaiting_authorization', 'waiting_agent', 'queued', 'pending', 'running', 'processing'].includes(jobStatus(job)));
    if (live) return live;
    const local = state.challenges.get(questionKey(question));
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
    if (offline) return null;
    if (!question.paper_id && !questionPackageId(question)) return null;
    const key = questionKey(question);
    const pending = pendingChallenge(question); const reason = el('textarea', { placeholder: t('可选：指出哪一步有问题，或给出你认为正确的答案与依据。'), 'aria-label': t('质疑答案的原因（可选）'), value: state.challengeReasons.get(key) || '', oninput: event => state.challengeReasons.set(key, event.target.value) });
    const body = el('div', { class: 'challenge-form', hidden: true }, el('p', { class: 'small-text muted', text: t('重审会核对现有资料与解题过程。原资料答案和旧作答记录保留，不会被覆盖。') }), reason);
    const submit = button(t('提交答案重审'), event => runCourseAction(event.currentTarget, async context => {
      const draft = reason.value;
      const result = await api('/api/challenge', { course_id: context.id, ...questionReference(question), reason: draft.trim() });
      if (context !== courseActionContext) return;
      const job = result.job || result;
      state.challenges.set(key, job);
      if (state.challengeReasons.get(key) === draft) state.challengeReasons.delete(key);
      toast(job.authorization_required ? t('答案质疑已保存，授权后开始核对。') : t('答案质疑已提交，等待重审。原资料与历史版本会保留。'));
      await refreshCourse();
      if (context === courseActionContext) maybeOpenConsent(job);
    }), 'secondary small'); submit.disabled = !!pending; body.append(submit);
    const toggle = button(pending ? t('答案待重审') : t('质疑答案'), () => { body.hidden = !body.hidden; if (!body.hidden) reason.focus(); }, 'secondary small');
    return el('div', { class: 'answer-challenge' }, el('div', { class: 'inline-row space-between' }, el('span', { class: 'subtle', text: t('对参考答案或推导过程有疑问，可以提出核对。') }), toggle), body);
  }
  function answerVersionCard(question) {
    const oldAttempts = list(state.detail?.attempts).filter(attempt => attempt.question_id === question.id && attemptPaper(attempt) === (question.paper_id || '') && question.reference_version && attempt.reference_version !== question.reference_version);
    const history = list(question.answer_reviews || question.answer_history || question.reference_history || question.revisions);
    const revision = state.answerRevisions.get(reviewKey(question)); const reviewed = challengeJobs(question).filter(job => ['complete', 'completed'].includes(jobStatus(job)));
    const details = el('details', { class: 'answer-versions' }, el('summary', { text: t('本次答案版本与历史说明') }),
      el('p', { class: 'small-text muted', text: question.reference_version ? msg`当前答案版本：${String(question.reference_version).slice(0, 12)}。判分与已看解析记录按这个版本保存。` : t('当前为资料中的参考版本，后续核对将保留原资料与已有作答记录。') }),
      el('p', { class: 'action-note', text: t('题目来自用户资料与“答案由谁提供”分别标记。Agent 补充或重审的答案只更新复习包中的核对版本，不覆写原资料。') }));
    if (revision) details.append(el('p', { class: 'small-text muted', text: msg`本次会话检测到版本更新：${String(revision.previous).slice(0, 8)} → ${String(revision.current).slice(0, 8)}，${dateLabel(revision.at)}。` }));
    if (oldAttempts.length) details.append(el('p', { class: 'small-text muted', text: msg`保留 ${oldAttempts.length} 次旧版本作答，未直接计作本版本的独立通过。` }));
    if (reviewed.length) details.append(el('p', { class: 'small-text muted', text: msg`已完成 ${reviewed.length} 次答案重审，最近一次：${dateLabel(reviewed[0].updated_at || reviewed[0].completed_at)}。` }));
    if (question.answer_review) details.append(el('p', { class: 'small-text muted', text: msg`本次重审：${question.answer_review.decision === 'revise' ? t('已修订参考答案与解析') : t('已核对并保留参考答案')} · ${dateLabel(question.answer_review.reviewed_at)}` }), markdown(question.answer_review.reason, { studyVisuals: true }), refs(question.answer_review.source_refs, `review:${questionKey(question)}`, { previewPages: true }));
    if (history.length) details.append(el('ul', { class: 'version-history' }, ...history.map((item, index) => {
      if (typeof item === 'string') return el('li', { text: item });
      const row = el('li', {}, el('span', { text: [item.title || (item.decision === 'revise' ? t('修订参考答案') : item.decision === 'keep' ? t('保留答案并记录核对说明') : item.note || t('历史核对版本')), item.reference_version && String(item.reference_version).slice(0, 12), (item.reviewed_at || item.at) && dateLabel(item.reviewed_at || item.at)].filter(Boolean).join(' · ') }), item.reason && markdown(item.reason, { studyVisuals: true }));
      if (item.previous_answer != null || item.answer != null) row.append(el('details', { class: 'section-spacer' }, el('summary', { text: t('查看这次重审前后的参考答案') }), el('div', { class: 'solution' }, el('h4', { text: t('重审前版本') }), markdown(item.previous_answer ?? t('未记录')), el('h4', { class: 'section-spacer', text: t('本次核对版本') }), markdown(item.answer ?? t('未记录')), refs(item.source_refs, `history:${questionKey(question)}:${item.reference_version || index}`, { previewPages: true }))));
      return row;
    })));
    return details;
  }

  const reviewOutcomes = new Set(['wrong', 'incorrect', 'unsure', 'review_required', 'pending_review']);
  function outstandingPractice(questions, attempts) {
    const byId = new Map(questions.map(q => [q.id, q]));
    const mistakes = new Map();
    const passed = new Map();
    const points = q => [...list(q.topic_ids).map(id => 'topic:' + id), ...list(q.focus_ids).map(id => 'focus:' + id)];
    for (const [index, attempt] of attempts.entries()) {
      const q = byId.get(attempt.question_id);
      if (!q || attemptPaper(attempt) !== (q.paper_id || '')) continue;
      const result = attempt.result || attempt.status;
      if (reviewOutcomes.has(result)) mistakes.set(q.id, index);
      if (!['right', 'correct', 'passed'].includes(result) || attempt.independent !== true ||
          attempt.answer_viewed || attempt.used_hint || q.independent_eligible === false ||
          (q.reference_version && q.reference_version !== attempt.reference_version)) continue;
      for (const key of ['question:' + q.id, ...points(q)]) passed.set(key, index);
    }
    return new Set([...mistakes].filter(([id, index]) => {
      if ((passed.get('question:' + id) ?? -1) > index) return false;
      const linked = points(byId.get(id));
      return !linked.length || linked.some(key => (passed.get(key) ?? -1) <= index);
    }).map(([id]) => id));
  }
  function focusPracticeTarget(target) {
    if (!target) return;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: 'start' });
  }
  function practiceQuestionIndex(questions, scope) {
    const marks = {
      ready: { label: ui('已作答', 'Answered'), symbol: '✓' },
      review: { label: ui('待回看', 'Needs review'), symbol: '!' },
      viewed: { label: ui('已看解析', 'Answer viewed'), symbol: '◐' },
      fresh: { label: ui('未作答', 'Unanswered'), symbol: '' },
    };
    const answeredCount = el('span', { class: 'practice-index-count' });
    const grid = el('div', { class: 'practice-index-grid' });
    const legend = el('div', { class: 'practice-index-legend' });
    const details = el('details', { id: 'practice-index', class: 'practice-index', open: scope.indexOpen,
      ontoggle: event => { if (event.currentTarget.isConnected) scope.indexOpen = event.currentTarget.open; } },
    el('summary', {}, el('strong', { text: ui('题号速查', 'Question index') }), answeredCount), grid, legend);
    const controls = new Map(questions.map(({ question, number }) => {
      const sign = el('span', { 'aria-hidden': 'true' });
      const control = el('button', { type: 'button', onclick: () => focusPracticeTarget($(`#practice-question-${number}`)) }, number, sign);
      grid.append(control);
      return [number, { question, number, control, sign, status: 'fresh' }];
    }));
    function refresh(changed) {
      for (const entry of changed ? [controls.get(changed)] : controls.values()) {
        const { question, number, control, sign } = entry;
        const latest = latestAttempt(question);
        entry.status = latest ? reviewOutcomes.has(latest.result || latest.status) ? 'review' : 'ready' : alreadyViewed(question) ? 'viewed' : 'fresh';
        const { label, symbol } = marks[entry.status];
        control.dataset.status = entry.status;
        control.setAttribute('aria-label', ui(`第 ${number} 题，${label}`, `Question ${number}, ${label}`));
        sign.textContent = symbol;
      }
      const statuses = [...controls.values()].map(entry => entry.status);
      const attempted = statuses.filter(status => status === 'ready' || status === 'review').length;
      answeredCount.textContent = ui(`已作答 ${attempted} / ${questions.length} 题`, `Answered ${attempted} of ${questions.length}`);
      legend.replaceChildren(...[...new Set(statuses)].filter(state => marks[state].symbol).map(state =>
        el('span', { 'data-status': state }, el('strong', { text: marks[state].symbol, 'aria-hidden': 'true' }), marks[state].label)));
      legend.hidden = !legend.childElementCount;
    }
    refresh();
    return { details, refresh };
  }

  function practicePage() {
    const questions = allQuestions(); const courseChapters = chapters(); const bundle = currentBundle();
    const bank = new Map(questions.map(question => [question.id, question]));
    const active = allFocus().filter(item => ['exam', 'user', 'agent'].includes(focusType(item)));
    const focusByQuestion = new Map(questions.map(question => [question.id, questionFocus(question, active, bank)]));
    const currentPaper = displayedPaper();
    const legacyPaper = (bundle?.manifest?.exam_exclusions || '') === (currentCourse().exam_exclusions || '') ? bundle?.mock_exam : null;
    const paperSheet = currentPaper?.paper || legacyPaper;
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
    const originQuestions = groups[tab].map((question, position) => ({ question, number: position + 1 }));
    let filtered = tab === 'paper' || scope.chapter === 'all' ? originQuestions : originQuestions.filter(({ question }) => question.chapter_id === scope.chapter || question.chapter === scope.chapter);
    if (scope.status === 'review') filtered = filtered.filter(({ question }) => questionAttempts(question).some(attempt => reviewOutcomes.has(attempt.result || attempt.status)));
    else if (scope.status === 'outstanding') {
      const outstanding = outstandingPractice(questions, list(state.detail?.attempts));
      filtered = filtered.filter(({ question }) => outstanding.has(question.id));
    }
    else if (scope.status === 'unanswered') filtered = filtered.filter(({ question }) => !latestAttempt(question) || scope.retained.has(questionKey(question)));
    const filteredScope = scope.chapter !== 'all' || scope.status !== 'all';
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
    function applyFilter(changes, focusId) {
      Object.assign(scope, changes);
      scope.retained.clear();
      render();
      document.getElementById(focusId)?.focus({ preventScroll: true });
    }
    const resetFilters = () => applyFilter({ chapter: 'all', status: 'all' }, 'practice-chapter-filter');
    const filter = el('select', { id: 'practice-chapter-filter', class: 'scope-select', onchange: event => applyFilter({ chapter: event.target.value }, event.target.id) },
      el('option', { value: 'all', text: ui('全部章节', 'All chapters') }), ...courseChapters.map(chapter => el('option', { value: chapter.id, text: chapter.title })));
    filter.value = scope.chapter;
    const statusFilter = el('select', { id: 'practice-status-filter', class: 'scope-select', onchange: event => applyFilter({ status: event.target.value }, event.target.id) },
    el('option', { value: 'all', text: ui('全部状态', 'Any status') }),
    el('option', { value: 'unanswered', text: ui('未作答', 'Unanswered') }),
    el('option', { value: 'outstanding', text: ui('仍待巩固', 'Still needs practice') }),
    el('option', { value: 'review', text: offline ? ui('错题与待自评', 'Incorrect or self-check') : t('错题与待评阅') }));
    statusFilter.value = scope.status;
    const toolbar = el('div', { class: 'practice-controls' },
      field(ui('章节', 'Chapter'), filter), field(ui('作答状态', 'Answer status'), statusFilter),
      el('div', { class: 'practice-filter-summary' }, el('span', { text: ui(`显示 ${filtered.length} / ${originQuestions.length} 题`, `Showing ${filtered.length} of ${originQuestions.length}`) }),
        scope.status === 'unanswered' && scope.retained.size > 0 && el('span', { text: ui('保留本次作答供查看解析', 'Recent answers stay visible for review') }),
        filteredScope && button(ui('清除筛选', 'Clear filters'), resetFilters, 'text small')));
    const paperRun = !offline && tab === 'paper' ? paperRunCard(currentPaper, legacyPaper) : null;
    const panel = el('div', { id: 'practice-content', role: 'tabpanel', 'aria-labelledby': `practice-tab-${tab}` }, tab === 'paper' ? paperRun : toolbar);
    const page = el('div', {}, heading(t('练习与解析')), practiceReturnBar(), (tab !== 'paper' || !paperRun) && previewRibbon(), tabs, panel);
    if (!filtered.length) {
      const [title, description] = tab === 'paper' ? paperEmpty(bundle, currentPaper) : filteredScope ? [ui('没有符合筛选条件的题目', 'No questions match these filters'), ''] : {
        provided: [t('暂无原题'), t('导入往年试卷或练习题。')],
        agent: [t('模拟题库为空'), t('整理资料后生成模拟题。')],
        key: [t('暂无重点模拟题'), t('题目须关联已确认的教师或用户重点。')],
      }[tab];
      const action = tab === 'paper' ? !recognizedExams().length && !list(state.detail?.exam_candidates).length && !list(state.detail?.exam_reports).length && button(t('去资料页添加往年卷'), () => navigate('materials'), 'primary') :
        filteredScope ? button(ui('查看全部题目', 'Show all questions'), resetFilters, 'secondary') :
        button(tab === 'key' ? t('查看重点') : t('查看资料'), () => navigate(tab === 'key' ? 'focus' : 'materials'), 'secondary');
      panel.append(el('div', { class: 'card' }, offline && !filteredScope
        ? empty(ui('此复习包未包含这类题目', 'No questions of this type in this edition'), '', null, 'practice')
        : empty(title, description, action, 'practice')));
      return page;
    }
    const questionList = el('div', { class: 'practice-question-list' });
    const index = practiceQuestionIndex(filtered, scope);
    const drawQuestion = ({ question, number }, paperSection = null) => questionCard(question, {
      number, paperSection, source: questionSource(question, bank), onStatusChange: index.refresh,
      onSubmit: key => { if (scope.status === 'unanswered') scope.retained.add(key); },
      focus: question.paper_id ? questionFocus(question, active, bank) : focusByQuestion.get(question.id) || [],
    });
    if (tab === 'paper') {
      const sectionSelect = el('select', { class: 'scope-select', 'aria-label': t('跳转到试卷分区'), onchange: event => {
        const number = event.target.value;
        if (number) focusPracticeTarget($(`#practice-section-${number}`));
        event.target.value = '';
      } }, el('option', { value: '', text: t('跳转到试卷分区') }), ...paper.sections.map((item, index) => el('option', { value: index + 1, text: msg`${item.title} · ${item.count} 题${item.points != null ? msg` · ${item.points} 分` : ''}` })));
      const amount = msg`${paper.questions.length} 题${paperSheet.total_points != null ? msg` · ${paperSheet.total_points} 分` : ''}`;
      const exportPaper = !offline && currentPaper && button(ui('导出本卷（原文）', 'Export paper in original language'), e => busy(e.currentTarget, () => {
        const query = new URLSearchParams({course_id: state.courseId, paper_id: currentPaper.id, study_locale: window.workbenchI18n.locale});
        return downloadExport('/api/paper-export?' + query, `${paperSheet.title}_${currentPaper.id}.html`);
      }), 'secondary small', 'download');
      const file = list(state.detail.exam_reports).find(row => row.paper_id && row.paper_id === currentPaper?.id || row.id === currentPaper?.exam_source_id);
      panel.append(el('section', { id: 'current-paper', tabindex: -1, class: 'card practice-paper' },
        file && el('p', { class: 'exam-active-file', translate: 'no', text: file.filename }),
        section(paperSheet.title, amount, el('div', {class: 'inline-row'}, sectionSelect, exportPaper)), refs(paperSheet.source_refs, `paper:${currentPaper?.id || bundle?.manifest?.id}`, { previewPages: true })));
      for (const [position, part] of paper.sections.entries()) {
        const partQuestions = originQuestions.slice(part.start, part.start + part.count);
        questionList.append(el('section', { id: `practice-section-${position + 1}`, class: 'practice-section', tabindex: -1, 'aria-labelledby': `practice-section-title-${position + 1}` },
          el('div', { class: 'practice-section-heading' }, el('h2', { id: `practice-section-title-${position + 1}`, text: part.title }), el('span', { text: msg`${part.count} 题${part.points != null ? msg` · ${part.points} 分` : ''}` })),
          ...partQuestions.map(question => drawQuestion(question, part))));
      }
    } else {
      questionList.append(...filtered.map(question => drawQuestion(question)));
    }
    panel.append(index.details, questionList);
    return page;
  }

  function latestAttempt(question) {
    const attempts = questionAttempts(question);
    return state.answers.get(questionKey(question)) || attempts[attempts.length - 1];
  }
  function answerStatus(latest, leaked) {
    const result = latest?.result || latest?.status;
    if (!latest) return t('已查看解析');
    if (['unsure', 'review_required', 'pending_review'].includes(result)) return offline || latest.reference_paper_id && !latest.review_job ? t('作答已保存 · 参照解析自评') : t('作答待评阅');
    if (['wrong', 'incorrect'].includes(result)) return t('作答有误');
    if (['right', 'correct', 'passed'].includes(result)) return latest.independent === false || leaked ? t('辅助作答通过') : t('独立作答通过');
    return t('作答已保存');
  }
  function loadAnswerReference(question, key) {
    const loads = state.answerLoads;
    if (!loads.has(key)) {
      const context = courseActionContext;
      const request = api('/api/reveal', { course_id: context.id, ...questionReference(question) }).then(result => {
        if (context !== courseActionContext || state.answerLoads !== loads) return;
        // The reveal endpoint has already recorded the view. Update the card in place.
        state.revealed.set(key, result);
      }).finally(() => loads.delete(key));
      loads.set(key, request);
    }
    return loads.get(key);
  }
  function questionCard(question, { number, paperSection, source, focus, onStatusChange, onSubmit }) {
    const key = questionKey(question); const latest = latestAttempt(question); const viewed = alreadyViewed(question);
    const leaked = question.answer_visible_in_stem === true || typeof question.answer_visible_in_stem !== 'boolean' && (/(?:\([A-Fa-f]\)|\[[A-Fa-f]\]|（[A-Fa-f]）|【[A-Fa-f]】)/.test(plain(question.question)) || /(?:参考答案|正确答案|答案)\s*[:：]\s*\S/.test(plain(question.question)));
    const status = el('span', { class: 'badge outlined', hidden: !latest && !viewed, text: latest || viewed ? answerStatus(latest, leaked) : '' });
    const multiple = question.multiple_choice || question.type === 'multiple_choice';
    const top = el('div', { class: 'question-topline' }, el('div', { class: 'inline-row' }, badge(multiple ? ui('多选题', 'Choose all that apply') : question.type === 'choice' || list(question.options).length ? t('选择题') : question.type === 'true_false' ? t('判断题') : question.type === 'fill_blank' ? t('填空题') : t('开放题'), 'outlined'), ...focus.map(item => badge(t(focusTypes[focusType(item)].short), focusType(item))), status),
      el('span', { class: 'question-number', text: msg`第 ${number} 题${paperSection && question.points != null ? msg` · ${question.points} 分` : ''}` }));
    const pendingReview = pendingChallenge(question);
    const sourceRefs = list(source.refs).map(ref => ({ ...ref, position_pending: true }));
    const { page, end_page: end } = question.source || {};
    if (paperSection && Number.isSafeInteger(page) && Number.isSafeInteger(end) && end > page && end - page <= 100) {
      const first = sourceRefs.find(ref => ref.source_id === question.source_id && (ref.locator || ref).page === page);
      if (first) for (let p = page + 1; p <= end; p++) {
        if (!sourceRefs.some(ref => ref.source_id === question.source_id && (ref.locator || ref).page === p)) {
          sourceRefs.push({ source_id: question.source_id, filename: first.filename, locator: { page: p } });
        }
      }
    }
    const stem = el('div', { class: 'question-stem' }, markdown(safeQuestionText(question)));
    const practiceNote = question.practice_note?.split(/(?<=。)\s+/u).map(systemText).join(' ') || (question.requires_original_page ? t('本题需要参照来源页的图表或共用材料。') : t('题干已含答案，按讲解题记录。'));
    const chapterOnly = source.label === t('Agent 编写') && question.answer_reference_precision === 'chapter';
    const citationList = sourceRefs.length ? refs(sourceRefs, `question:${key}`, { previewPages: !chapterOnly })
      : questionOriginKey(question) === 'provided' && el('span', { class: 'subtle', text: t(' · 位置待核对') });
    if (paperSection && citationList?.tagName === 'DETAILS' && $('.citation-decks', citationList)) {
      const summary = $('summary', citationList);
      if (question.requires_original_page) summary.textContent = ui('查看原卷图表与资料引用', 'Show figures and sources');
      summary.append(el('span', { class: 'small-text muted', text: ui(' · 原页可能含答案', ' · Pages may include answers') }));
    }
    const card = el('article', { id: `practice-question-${number}`, class: 'card question-card', 'data-practice-question': question.id, 'aria-label': msg`第 ${number} 题`, tabindex: -1 }, top, el('div', { class: 'question-source' }, el('strong', { text: msg`题目出处：${source.label}` }), citationList), (leaked || question.requires_original_page) && notice(practiceNote, 'warning'), question.answer_status === 'needs_review' && notice(t('资料答案有疑点，待复核。'), 'warning'), state.answerRevisions.has(reviewKey(question)) && notice(t('答案已更新，请重新查看解析。'), 'warning'), pendingReview && notice(pendingReview.authorization_required ? t('答案重审等待授权。') : t('答案待重审。'), 'warning'), stem);
    const checks = list(question.review_details);
    const answerMessages = new Set(checks.filter(item => item.scope === 'answer').map(item => item.message));
    const sourceNotes = reviewNotes(list(question.review_notes).filter(note => !answerMessages.has(note)),
      checks.filter(item => item.scope !== 'answer'));
    if (sourceNotes) card.append(sourceNotes);
    const form = el('form'); let getResponse;
    const draftKey = JSON.stringify([state.courseId, key]);
    let draft = state.answerDrafts.get(draftKey) || {};
    function saveDraft(changes) { draft = { ...draft, ...changes }; state.answerDrafts.set(draftKey, draft); }
    if (list(question.options).length) {
      const opts = list(question.options); const optionBox = el('div', { class: 'question-options' });
      opts.forEach((option, index) => {
        const text = typeof option === 'string' ? option : option.text || option.label || option.value || plain(option); const letter = /^[A-H][.、．:：)）\s]/.test(text) ? text.charAt(0) : String.fromCharCode(65 + index);
        const radio = el('input', { type: multiple ? 'checkbox' : 'radio', name: 'response', value: letter,
          checked: multiple ? draft.response?.includes(letter) : draft.response === letter,
          required: !multiple, onchange: () => saveDraft({ response: getResponse() }) });
        const prefix = text.match(/^[A-H][.、．:：)）\s]+/);
        optionBox.append(el('label', { class: 'question-option' }, radio, el('span', {}, el('span', { translate: 'no', text: prefix?.[0] || `${letter}. ` }), inline(el('span'), prefix ? text.slice(prefix[0].length) : text))));
      }); form.append(optionBox);
      getResponse = () => [...optionBox.querySelectorAll('input:checked')].map(option => option.value).join('');
    } else if (question.type === 'true_false') {
      const select = el('select', { 'aria-label': t('选择判断结果'), required: true, onchange: event => saveDraft({ response: event.target.value }) }, el('option', { value: '', text: t('请选择判断结果') }), el('option', { value: '正确', text: t('正确') }), el('option', { value: '错误', text: t('错误') })); select.value = draft.response || '';
      form.append(el('div', { class: 'section-spacer' }, select)); getResponse = () => select.value;
    } else {
      const codeQuestion = sourceRefs.some(ref => ref.locator?.line_end || supplements.codeFile(ref.filename))
        || question.code_id || question.question?.includes('```');
      const answer = el('textarea', { class: 'answer-area' + (codeQuestion ? ' code-answer' : ''), placeholder: t('输入答案'), 'aria-label': t('我的作答'), value: draft.response || '', required: true, oninput: event => saveDraft({ response: event.target.value }) });
      form.append(answer);
      getResponse = () => codeQuestion && answer.value.trim() ? answer.value : answer.value.trim();
    }
    const hint = el('input', { type: 'checkbox', checked: viewed || leaked || draft.usedHint, onchange: event => saveDraft({ usedHint: event.target.checked }) });
    const submit = el('button', { type: 'submit', class: 'button primary small', text: leaked ? t('保存作答记录') : t('提交作答') });
    const summary = el('summary', {}, el('span', { class: 'answer-show-label', text: t('查看答案与解析') }), el('span', { class: 'answer-hide-label', text: t('隐藏答案与解析') }));
    const body = el('div', { class: 'answer-dropdown-content' });
    const openAnswers = state.openAnswers;
    const disclosure = el('details', { class: 'answer-dropdown', 'data-answer-key': key, open: openAnswers.has(key) }, summary, body);
    let displayedReference;
    function fillExplanation() {
      const reference = latestAttempt(question) || state.revealed.get(key);
      if (!reference || reference === displayedReference) return;
      body.replaceChildren(answerExplanationPanel(question, leaked));
      displayedReference = reference;
    }
    // Restore previously open panels at their real height before inserting the question list.
    if (disclosure.open) fillExplanation();
    function markCard(attempt) {
      status.textContent = answerStatus(attempt, leaked); status.hidden = false;
      hint.checked = true;
      hint.nextSibling.textContent = t('此前已查看过解析');
      onStatusChange(number);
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
      if (disclosure.open) fillExplanation();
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
    form.addEventListener('submit', e => { e.preventDefault(); runCourseAction(submit, async context => {
      const response = getResponse(); if (!response) throw new Error(t('请先写下答案或选择一个选项。'));
      const submittedDraft = draft;
      const result = await api('/api/answer', { course_id: context.id, ...questionReference(question), response, used_hint: hint.checked || alreadyViewed(question) || leaked });
      if (state.answerDrafts.get(draftKey) === submittedDraft) state.answerDrafts.delete(draftKey);
      if (context !== courseActionContext || openAnswers !== state.openAnswers) return;
      onSubmit(key);
      state.answers.set(key, result); markCard(result);
      if (state.page === 'practice') {
        const visible = disclosure.isConnected ? disclosure : $(`.answer-dropdown[data-answer-key="${CSS.escape(key)}"]`);
        if (visible) {
          openAnswers.add(key);
          if (visible === disclosure && visible.open) showExplanation();
          visible.open = true;
          if (!editingText()) visible.querySelector('summary').scrollIntoView({ block: 'nearest' });
        }
      }
      refreshCourse({ quiet: true });
    }); });
    card.append(form, disclosure);
    return card;
  }
  function originalAnswerPanel(answer) {
    return el('details', { class: 'source-answer-original' }, el('summary', { text: ui('核对资料原文', 'Check the original answer') }),
      el('div', { class: 'markdown', translate: 'no', text: plain(answer) }));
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
        if (full.answer_source) panel.append(refs([{ source_id: full.answer_source_id, ...full.answer_source }], `answer:${questionKey(question)}:source`, { previewPages: true }));
      }
      if (list(full.answer_source_refs).length) {
        const chapterOnly = full.answer_reference_precision === 'chapter';
        const basis = chapterOnly ? ui('章节资料 · 本题引用页待核对', 'Chapter sources · question citation unconfirmed')
          : full.answer_basis === 'insufficient_material' || ['needs_support', 'pending_generation'].includes(full.answer_status)
          ? ui('已核对的资料 · 依据不足', 'Sources checked · insufficient evidence')
          : full.answer_basis === 'source_answer' ? t('资料答案出处') : full.answer_basis === 'course_material'
            ? t('答案依据 · 本课程资料') : ui('答案依据待核对', 'Evidence unverified');
        panel.append(el('h4', { class: 'section-spacer', text: basis }), refs(full.answer_source_refs, `answer:${questionKey(question)}:basis`, { previewPages: !chapterOnly }));
      }
      if (full.answer_reference_precision === 'chapter') panel.append(notice(t('当前为章节级资料出处，具体知识位置仍需核对。'), 'info'));
      if (['needs_support', 'pending_generation'].includes(full.answer_status) || full.answer_basis === 'insufficient_material') panel.append(notice(t('参考答案依据不足，尚未确认。'), 'warning'));
      const explanation = markdown(full.explanation || feedback.explanation, { studyVisuals: true });
      // Original answers and supplied explanations must remain verbatim.
      const teaching = full.explanation_origin === 'source' ? markdown('') : explanation;
      const extra = supplements.forLink('question_ids', question.id, teaching);
      if (explanation.childElementCount) panel.append(el('div', { class: 'inline-row section-spacer' }, el('h4', { text: t('解题思路') }), badge(full.explanation_origin === 'source' ? t('资料提供') : t('Agent 整理'), full.explanation_origin === 'source' ? 'teal' : 'outlined')), explanation);
      if (list(full.explanation_source_refs).length) panel.append(el('h4', { class: 'section-spacer', text: ui('解析依据', 'Sources for the explanation') }),
        refs(full.explanation_source_refs, `answer:${questionKey(question)}:explanation`, { previewPages: true }));
      if (teaching !== explanation && teaching.childElementCount) panel.append(el('h4', { class: 'section-spacer', text: ui('课堂解法', 'Class reasoning') }), teaching);
      if (extra) panel.append(extra);
      const answerChecks = reviewNotes([], list(full.review_details).filter(item => item.scope === 'answer'));
      if (answerChecks) panel.append(answerChecks);
      if (full.answer_status === 'needs_review' && full.candidate_answer != null) panel.append(el('details', { class: 'candidate-answer section-spacer' }, el('summary', { text: t('查看 Agent 候选疑点（待核对，尚未采纳）') }), el('div', { class: 'solution' }, notice(t('资料答案仍优先保留。以下仅为 Agent 提出的候选答案，不是已确认的正确答案。'), 'warning'), markdown(full.candidate_answer), full.candidate_explanation && markdown(full.candidate_explanation, { studyVisuals: true }))));
      if (!reference && !full.explanation && !['needs_support', 'pending_generation'].includes(full.answer_status) && full.answer_basis !== 'insufficient_material') panel.append(el('p', { class: 'small-text muted', text: t('暂无可核对的参考解析。') }));
      const challenge = answerChallengeCard(full); if (challenge) panel.append(challenge);
      panel.append(answerVersionCard(full));
      return panel;
  }

  function downloadDirectoryCard() {
    const path = state.defaults.download_directory;
    const isDefault = path && path === state.defaults.default_download_directory;
    const edit = button(ui('更改', 'Change'), editDownloadDirectory, 'secondary small');
    edit.setAttribute('aria-haspopup', 'dialog');
    return el('section', { class: 'card download-directory', id: 'download-directory' },
      icon('materials'), el('div', {},
        el('div', { class: 'inline-row' }, el('strong', { text: ui('下载目录', 'Download folder') }),
          isDefault && badge(ui('默认', 'Default'), 'teal')),
        el('div', { class: 'download-path', translate: 'no', dir: 'auto',
          text: path || ui('请设置下载目录', 'Select a download folder') })), edit);
  }
  function editDownloadDirectory() {
    const label = ui('下载目录', 'Download folder');
    const path = el('input', { id: 'download-path', type: 'text', required: true, autocomplete: 'off',
      'aria-label': label, value: state.defaults.download_directory, translate: 'no', spellcheck: 'false' });
    const problem = el('p', { class: 'error-text', role: 'alert' });
    async function change(action) {
      problem.textContent = '';
      setDialogPending(dialog, true);
      try { await action(); }
      catch (error) { problem.textContent = error.message; }
      finally {
        setDialogPending(dialog, false);
        if (dialog.open) path.focus();
      }
    }
    const browse = button(t('选择文件夹'), () => change(async () => {
      const { paths } = await api('/api/pick', { kind: 'download' });
      if (paths?.length) path.value = paths[0];
    }), 'secondary small', 'materials');
    const save = directory => change(async () => {
      const settings = await api('/api/download-directory', { directory });
      state.defaults.download_directory = settings.directory;
      state.defaults.default_download_directory = settings.default_directory;
      dialog.close();
      $('#download-directory')?.replaceWith(downloadDirectoryCard());
      $('#download-directory button')?.focus({ preventScroll: true });
      toast(ui('已保存下载目录。', 'Download folder saved.'));
    });
    const dialog = el('dialog', { id: 'download-directory-dialog', 'aria-labelledby': 'download-directory-title',
      onclose: () => dialog.remove(), oncancel: e => { if (dialog.hasAttribute('aria-busy')) e.preventDefault(); } },
      el('form', { class: 'dialog-body', onsubmit: event => {
        event.preventDefault();
        if (path.value.trim()) save(path.value.trim());
        else { problem.textContent = ui('请填写完整路径或选择文件夹。', 'Enter a full path or select a folder.'); path.focus(); }
      } }, el('h2', { id: 'download-directory-title', text: label }),
      el('p', { class: 'small-text muted', text: ui('所有课程的复习包和离线网页版都保存到这里。同名文件自动编号。',
        'Study packages and offline websites for all courses use this folder. Duplicate names are numbered.') }),
      el('div', { class: 'download-picker' }, path, browse),
      el('p', { class: 'download-path small-text muted' }, ui('默认目录 ', 'Default folder '),
        el('span', { text: state.defaults.default_download_directory, translate: 'no' })),
      problem,
      el('div', { class: 'dialog-actions' },
        button(ui('恢复默认', 'Restore default'), () => save(''), 'text small'),
        button(t('取消'), () => dialog.close(), 'secondary small'),
        el('button', { class: 'button primary small', type: 'submit', text: ui('保存', 'Save') }))));
    document.body.append(dialog);
    dialog.showModal();
    path.focus(); path.select();
  }

  // Both exports already produce a validated local archive. A new destination
  // should only copy it, without doing another round of translation or rendering.
  function archiveLocation(output, courseId) {
    const row = el('div', { class: 'archive-location', role: 'status' });
    const draw = () => {
      const failed = !!output.save_error;
      row.replaceChildren(el('div', { class: 'download-path' },
        failed ? el('span', { class: 'error-text', text: t(output.save_error) })
          : [el('strong', { text: ui('已保存到 ', 'Saved to ') }),
            el('span', { translate: 'no', text: output.saved_path })]),
      button(failed ? ui('重试保存', 'Retry save') : ui('另存到当前目录', 'Save a copy to current folder'),
        event => busy(event.currentTarget, async () => {
          const saved = await api('/api/save-export', { course_id: courseId, archive_id: output.archive_id });
          Object.assign(output, saved);
          draw();
          row.querySelector('button').focus({ preventScroll: true });
        }), 'secondary small', 'download'));
    };
    draw();
    return row;
  }

  // A long export can outlive the records view. Keep it tied to its course and
  // package so switching tabs never starts a second export or downloads another class.
  const shares = new Map();
  function shareControls() {
    const manifest = currentBundle()?.manifest;
    const courseId = state.courseId;
    const key = courseId + ':' + manifest?.id;
    const share = shares.get(key) || { options: {}, open: false };
    shares.set(key, share);
    const label = ui('导出离线网页版', 'Export offline website');
    const open = button(label, () => {
      share.open = !share.open;
      panel.hidden = !share.open;
      open.setAttribute('aria-expanded', String(share.open));
      if (share.open) panel.focus();
    }, 'primary', 'download');
    open.setAttribute('aria-controls', 'offline-export');
    open.setAttribute('aria-expanded', String(share.open));
    const panel = el('section', { id: 'offline-export', class: 'card records-export offline-export',
      tabindex: -1, hidden: !share.open, 'aria-label': label });
    const ready = ['complete', 'partial'].includes(manifest?.status);
    if (!ready) {
      panel.append(el('p', { text: ui('请先整理并保存复习包。', 'Save a study package before sharing.') }));
      return { open, panel };
    }
    const extras = el('fieldset', { class: 'share-options' }, el('legend', { text: ui('可选附件与内容', 'Optional materials') }));
    const choices = [
      ['include_originals', ui('课件原文件（PPT、课件 PDF）', 'Original slide files (PPT and slide PDFs)')],
      ['include_classroom', ui('课堂补充、摘录与关联练习', 'Classroom notes, excerpts and linked exercises')],
      ['include_code', ui('已整理的源代码全文和 Notebook 单元格', 'Full source files and notebook cells')],
    ];
    for (const [name, text] of choices) {
      const input = el('input', { type: 'checkbox', name, checked: share.options[name], onchange: () => {
        share.options[name] = input.checked;
        share.result = null; share.error = ''; sync();
      } });
      extras.append(el('label', { class: 'inline-row' }, input, text));
    }
    const status = el('p', { class: 'small-text', role: 'status' });
    const destination = el('div', { hidden: true });
    const meter = el('progress', { 'aria-label': ui('已处理课件', 'Processed decks'), hidden: true });
    async function track() {
      try {
        const current = await api(url('/api/export-offline/status', { course_id: courseId }));
        if (share.busy && !share.result && current.stage) {
          share.progress = current;
          share.sync();
        }
      } catch { /* Keep the actual export running if a progress read fails. */ }
      if (share.busy && !share.result) share.timer = setTimeout(track, 1500);
    }
    const start = button('', async () => {
      if (share.busy) return;
      share.busy = true; share.error = ''; share.result = null; share.progress = null; sync();
      share.timer = setTimeout(track, 1200);
      try {
        share.result = await api('/api/export-offline',
          { course_id: courseId, package_id: manifest.id, save_local: true, ...share.options });
        if (courseId === state.courseId && currentBundle()?.manifest?.id === manifest.id && state.page !== 'records') {
          toast(share.result.save_error ? t(share.result.save_error) : ui('离线复习包已保存。', 'Offline package saved.'), !!share.result.save_error);
        }
      } catch (error) {
        share.error = error.message;
      } finally {
        clearTimeout(share.timer);
        share.busy = false;
        share.sync();
      }
    }, 'primary', 'download');
    function sync() {
      extras.disabled = start.disabled = !!share.busy;
      const result = share.result;
      destination.hidden = !result;
      if (result) destination.replaceChildren(archiveLocation(result, courseId));
      const p = share.progress;
      meter.hidden = !share.busy || !!result || p?.stage !== 'slides';
      if (!meter.hidden) { meter.max = p.total; meter.value = p.completed; }
      start.textContent = share.busy ? ui('正在打包…', 'Preparing…') : result
        ? ui('重新打包并下载', 'Rebuild and download') : ui('打包并下载 ZIP', 'Create and download ZIP');
      status.classList.toggle('error-text', !!share.error);
      const working = p?.stage === 'slides' ? ui('已处理课件 ', 'Slide decks processed ') + p.completed + '/' + p.total + ' · ' + p.file
        : p?.stage === 'saving' ? ui('正在保存网页和压缩包…', 'Saving the website and ZIP…')
        : ui('正在整理网页和课件原页…', 'Preparing the website and slide previews…');
      status.textContent = share.error || (share.busy ? working
        : result ? [humanSize(result.size), ui(result.chapters + ' 章', result.chapters + ' chapters'),
          ui('原页预览 ' + result.images + '/' + result.pages, 'Slide previews ' + result.images + '/' + result.pages),
          result.images < result.pages && ui('缺图页保留可提取的文字', 'Extracted text retained for missing previews'),
          share.options.include_originals && ui('课件原件 ' + result.originals + ' 份', result.originals + ' original decks')].filter(Boolean).join(' · ') : '');
    }
    panel.append(section(ui('分享「' + currentCourse().name + '」', 'Share “' + currentCourse().name + '”'),
      ui('将 ZIP 发给对方，完整解压后双击「双击打开.html」。无需联网或安装 Codex。',
        'Send the ZIP. Extract all files and open 双击打开.html in a browser. No internet or Codex required.')),
      el('p', { text: ui('包含已整理的章节、导图、重点、练习解析和课件原页预览。不会附带你的学习记录、私人答疑或登录信息。',
        'Includes saved lessons, maps, key topics, exercises, answers and slide previews. Your progress, private Q&A and login details stay private.') }),
      manifest.status === 'partial' && !manifest.review_only && notice(ui('本次仅分享已整理的内容。', 'Only completed content will be included.')),
      extras, el('p', { class: 'small-text muted', text: ui('正文、题目和课件页可能包含原文或个人信息，请核对后再发送。', 'Check for private text or personal information in lessons, questions and slides before sharing.') }),
      meter, el('div', { class: 'inline-row' }, start, status), destination);
    share.sync = sync;
    sync();
    return { open, panel };
  }
  function recordsPage() {
    const attempts = list(state.detail.attempts).slice().reverse(); const read = chapters().filter(c => hasRead(c.id)); const responses = list(state.detail.responses).slice().reverse(); const notes = list(state.detail.notes).slice().reverse();
    const bank = new Map(allQuestions().map(question => [question.id, question]));
    const paper = displayedPaper();
    const paperBank = new Map(list(paper?.questions).map(question => [question.id, { ...question, paper_id: paper.id }]));
    const history = el('section', { class: 'card' }, section(t('练习与学习记录'), ''));
    if (attempts.length || read.length) {
      for (const chapter of read) {
        const progress = progressFor(chapter.id);
        history.append(el('div', { class: 'record-row' }, el('span', { class: 'record-dot' }), el('div', { class: 'record-body' },
          inline(el('h4'), chapter.title, false), el('p', { text: t(progressLabels[progress.status]) || t('已读') }),
          button(ui('回看章节', 'Open chapter'), () => navigate('chapters', chapter.id), 'text small')), el('time', { text: dateLabel(progress.at) })));
      }
      for (const attempt of attempts.slice(0, 30)) {
        const paperId = attemptPaper(attempt);
        const question = paperId ? paperId === paper?.id && paperBank.get(attempt.question_id) : bank.get(attempt.question_id);
        const result = attempt.result || attempt.status;
        const title = ({ right: t('答案核对通过'), correct: t('答案核对通过'), passed: t('答案核对通过'), wrong: t('需要回看与练习'), incorrect: t('需要回看与练习'), unsure: t('开放题 · 等待评阅'), review_required: t('开放题 · 等待评阅'), pending_review: t('开放题 · 等待评阅') }[result] || t('作答已保存'));
        history.append(el('div', { class: 'record-row' }, el('span', { class: 'record-dot' }), el('div', { class: 'record-body' },
          el('h4', { text: offline && result === 'unsure' ? t('作答已保存 · 参照解析自评') : title }), question && inline(el('p'), plain(safeQuestionText(question)).slice(0, 110), false),
          el('p', { text: msg`你的作答：${plain(attempt.response).slice(0, 160)}` }),
          badge(attempt.independent ? t('独立作答') : t('借助提示 / 看过解析'), attempt.independent ? 'teal' : ''),
          question && practiceLink(question, ui('回看题目', 'Open question'), 'text small', attempt.id || attempt.at)),
          el('time', { text: dateLabel(attempt.at || attempt.created_at) })));
      }
    } else history.append(empty(t('暂无学习记录'), '', button(t('去学习章节'), () => navigate('chapters'), 'ghost small'), 'records'));
    if (offline) return el('div', {}, heading(t('学习记录'), offline.progress.persistent
      ? ui('进度仅保存在此浏览器。移动网页或清理浏览器数据后可能无法恢复。', 'Progress stays in this browser. Moving the files or clearing browser data may reset it.')
      : ui('存储已被禁用，关闭页面后本次进度将丢失。', 'Storage is disabled. Progress will be lost when the page closes.')), history);
    const share = shareControls();
    const exportAction = button(t('导出课程复习包'), event => {
      const control = event.currentTarget;
      return runCourseAction(control, async context => {
        const result = await api('/api/export', { course_id: context.id, package_id: currentBundle()?.manifest?.id, save_local: true });
        if (context !== courseActionContext) return;
        state.exportResult = result;
        toast(result.save_error ? t(result.save_error) : t('复习资料已经导出。'), !!result.save_error);
        if (state.page === 'records' && state.searchResults === null) {
          const moveFocus = document.activeElement === control || document.activeElement === document.body;
          render();
          if (moveFocus) $('#export-result')?.focus();
        }
      });
    }, 'secondary', 'download');
    let exportResult;
    if (state.exportResult) {
      const output = state.exportResult;
      const files = output.files || output.file_paths || [];
      exportResult = el('section', { id: 'export-result', class: 'card records-export', tabindex: -1,
        'aria-label': ui('课程复习包', 'Study package') },
        archiveLocation(output, state.courseId),
        el('details', { class: 'section-spacer' }, el('summary', { text: ui('复习包文件清单', 'Study package files') }),
          el('ul', {}, ...(Array.isArray(files) ? files : Object.keys(files)).map(file => el('li', { text: typeof file === 'string' ? file : file.name || file.path || plain(file) })))));
    }
    const answerCard = el('section', { class: 'card notes-list' }, section(t('已完成的答疑'), msg`${responses.length} 条`));
    if (responses.length) answerCard.append(...responses.slice(0, 12).map(response => el('details', { class: 'section-spacer' }, el('summary', { text: response.request || (response.kind === 'review' ? t('开放题作答评阅') : t('课程答疑')) }), el('div', { class: 'solution' }, markdown(response.text || response.answer || response.response, { studyVisuals: response.kind === 'review' }), el('p', { class: 'subtle', text: dateLabel(response.at) })))));
    else answerCard.append(el('p', { class: 'small-text muted', text: t('暂无答疑。') }));
    const noteCard = el('section', { class: 'card notes-list' }, section(t('学习笔记'), ''));
    if (notes.length) noteCard.append(...notes.slice(0, 10).map(note => el('div', { class: 'record-row' }, el('span', { class: 'record-dot' }), el('div', { class: 'record-body' }, markdown(typeof note === 'string' ? note : note.text || note.content || note.summary || note.note || note.title || t('学习记录'))), typeof note === 'object' && el('time', { text: dateLabel(note.at || note.created_at) }))));
    else noteCard.append(el('p', { class: 'small-text muted', text: t('暂无笔记。') }));
    return el('div', {}, heading(t('学习记录与导出'), '', [exportAction, share.open]), downloadDirectoryCard(), exportResult, share.panel,
      el('div', { class: 'grid-two' }, el('div', { class: 'stack' }, history, answerCard), noteCard));
  }
  async function downloadExport(path, filename) {
    const name = currentCourse().name || t('课程');
    const parsed = new URL(path, location.origin); if (parsed.origin !== location.origin) throw new Error(t('下载地址不属于当前本地工作台。'));
    const response = await fetch(parsed.href, { headers: { 'X-Session-Token': state.token }, credentials: 'same-origin' }); if (!response.ok) throw new Error(ui('下载失败，请重新导出。', 'Download failed. Please export again.'));
    const link = document.createElement('a'); const blob = URL.createObjectURL(await response.blob()); link.href = blob; link.download = filename || msg`${name}_复习资料.zip`; document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(blob), 10000);
  }
  let activeSearch = null;
  function cancelSearch() {
    activeSearch?.abort();
    activeSearch = null;
    $('#search-form').removeAttribute('aria-busy');
    $('#search-status').textContent = '';
  }
  function resetSearch() {
    cancelSearch();
    state.search = '';
    state.searchResults = null;
    $('#global-search').value = '';
  }
  function localSearch(query) {
    const terms = queryTerms(query);
    const matches = text => terms.every(term => text.includes(term));
    const focus = listedFocus().filter(item => matches(searchableFocus(item))).map(item => ({
      type: 'focus', focus_key: focusItemKey(item), title: focusTitle(item), text: focusNote(item),
      source: t(focusTypes[focusType(item)].short),
    }));
    const questions = allQuestions().flatMap(question => {
      const title = plain(safeQuestionText(question)).trim();
      if (!matches(searchableText(title, question.topic_title, question.label))) return [];
      return [{ type: 'question', question_id: question.id, title,
        source: questionOriginKey(question) === 'provided' ? t('原题') : t('模拟题库') }];
    });
    return [...focus, ...questions];
  }
  async function searchCourse(input) {
    const query = input.trim();
    if (!query || !state.courseId || !state.detail) return;
    cancelSearch();
    const request = new AbortController();
    activeSearch = request;
    const form = $('#search-form');
    const courseId = state.courseId, packageId = currentBundle()?.manifest?.id;
    form.setAttribute('aria-busy', 'true');
    $('#search-status').textContent = ui('正在搜索课程…', 'Searching the course…');
    const current = () => activeSearch === request && state.courseId === courseId && $('#global-search').value.trim() === query;
    const lookup = async q => {
      const local = localSearch(q);
      if (!packageId) return local;
      const result = await api(url('/api/search', { q, package_id: packageId }), undefined, request.signal);
      return [...list(result?.results || result).map(entry => ({ type: 'chapter', ...entry })), ...local];
    };
    try {
      let results = await lookup(query);
      if (!current()) return;
      if (!results.length) {
        const other = /[\u3400-\u9fff\uf900-\ufaff]/u.test(query) ? 'en' : 'zh-CN';
        try {
          let equivalent = studyReader.sourceFor(query);
          if (!equivalent && window.workbenchStudyLanguage.needsTranslation(query, other)) {
            const translated = await api('/api/study-translation', { course_id: courseId, locale: other, texts: [query] }, request.signal);
            equivalent = translated.translations?.[0]?.trim();
          }
          if (current() && equivalent && equivalent.toLowerCase() !== query.toLowerCase()) results = await lookup(equivalent);
        } catch { /* Search still works in the source language without translation. */ }
      }
      if (!current()) return;
      const moveFocus = form.contains(document.activeElement);
      state.search = query; state.searchResults = results; render();
      if (moveFocus) $('#search-heading').focus();
    } catch (error) {
      if (current()) report(error);
    } finally {
      if (activeSearch === request) cancelSearch();
    }
  }
  function searchPage() {
    const results = state.searchResults || [];
    const title = heading(msg`搜索「${state.search}」`, msg`在这门课程中找到 ${results.length} 条相关内容`, [button(t('返回课程'), () => navigate(state.page), 'secondary small')]);
    const h1 = title.querySelector('h1'); h1.id = 'search-heading'; h1.tabIndex = -1;
    const areas = [['chapter', t('章节'), 'chapters'], ['focus', t('重点清单'), 'focus'], ['question', t('练习与解析'), 'practice']];
    const buckets = { chapter: [], focus: [], question: [] };
    for (const result of results) {
      const type = result.question_id || result.type === 'question' ? 'question' : result.type === 'focus' || result.kind === 'focus' ? 'focus' : 'chapter';
      buckets[type].push(result);
    }
    const groups = areas.filter(([type]) => buckets[type].length).map(([type, label, glyph]) => el('section', { class: 'search-group', 'aria-labelledby': `search-${type}` },
      el('h2', { id: `search-${type}`, class: 'search-group-title' }, icon(glyph), label, el('span', { class: 'search-group-count', text: buckets[type].length })),
      ...buckets[type].map(result => {
        const open = event => {
          if (type === 'focus' && (result.focus_key || result.id)) jumpToFocus(result.focus_key || result.id);
          else if (type === 'question') {
            const question = allQuestions().find(item => item.id === (result.question_id || result.id));
            openPractice(event.currentTarget, question);
          } else navigate(type === 'focus' ? 'focus' : 'chapters', result.chapter_id);
        };
        const description = result.snippet || result.excerpt || result.text || result.content;
        const source = [result.source || result.filename, result.page && msg`第 ${result.page} 页`].filter(Boolean).join(' · ');
        const label = result.title || result.chapter_title || result.filename || t('相关课程内容');
        return el('button', { class: 'search-result', type: 'button', onclick: open,
          'data-practice-link': type === 'question' && 'search:' + (result.question_id || result.id) },
          inline(el('span', { class: 'search-result-title' }), label, false),
          description && inline(el('span', { class: 'search-result-excerpt' }), description, false), source && el('small', { text: source }));
      })));
    return el('div', {}, title, groups.length ? el('div', { class: 'search-results' }, ...groups) : el('div', { class: 'card' },
      empty(t('暂时没有找到匹配内容'), t('试试更短的知识点名称，或确认相关资料已经导入并完成整理。'), null, 'search')));
  }

  // Bind delayed actions to the course selection that started them, even after A → B → A.
  let courseActionContext = null;
  function resetCourseActions(id) {
    $('#exam-review')?.close();
    state.practiceReturn = null;
    courseActionContext = { id, disclosures: new Map(), skippedFiles: new Map(), failedUploads: new Map(), uploading: new Set(), comparisonDrafts: new Map() };
    state.materialPath = state.defaults.material_directory || '';
    state.fileKinds = {};
    state.consentJob = state.revokeCourse = null;
    deleting = null;
    for (const selector of ['#consent-dialog', '#revoke-consent-dialog', '#delete-course-dialog', '#purge-course-dialog', '#deleted-courses-dialog']) {
      const dialog = $(selector);
      setDialogPending(dialog, false);
      dialog.close();
    }
  }
  function runCourseAction(node, action) {
    const context = courseActionContext;
    if (!context) return;
    return busy(node, async () => {
      try { return await action(context); }
      catch (error) { if (context === courseActionContext) throw error; }
    });
  }
  function setDialogPending(dialog, pending) {
    if (pending) dialog.setAttribute('aria-busy', 'true');
    else dialog.removeAttribute('aria-busy');
    for (const control of dialog.querySelectorAll('button, input, select')) control.disabled = pending;
  }
  function openConsentDialog(job) {
    const context = courseActionContext;
    if (!job?.id || !context || job.course_id && job.course_id !== context.id || $('dialog[open]')) return;
    state.consentJob = { job, context };
    const scope = job.authorization || {};
    const name = frameworkName(scope.framework);
    $('#consent-title').textContent = ui('允许 ' + name + ' 处理本课程资料？', 'Allow ' + name + ' to process this course?');
    const destination = { codex: 'Codex (OpenAI)', claude: ui('Claude Code 配置的服务', 'the provider configured in Claude Code'),
      dsh: 'DeepSeek Harness (deepseek-official)' }[scope.framework || 'codex'];
    $('#consent-description').textContent = ui('选中资料及必要学习记录将交给 ' + destination + ' 处理。',
      'Selected materials and required study records will be sent to ' + destination + '.') +
      (scope.framework === 'dsh' ? ui('此框架会在本机保留会话。', ' This framework saves local sessions.') : '');
    $('#consent-error').textContent = '';
    $('#consent-scope').replaceChildren(el('strong', { text: scope.course_name || currentCourse().name }), el('p', { text: msg`本次选中 ${scope.source_count ?? list(job.input_sources).length} 份资料及整理所需的学习记录。` }), el('ul', {}, ...list(scope.source_names || list(job.input_sources).map(source => source.filename)).map(name => el('li', { text: typeof name === 'string' ? name : plain(name) }))));
    $('#consent-dialog').showModal();
  }
  function maybeOpenConsent(job) { if (job?.authorization_required) openConsentDialog(job); }
  function openRevokeConsentDialog() {
    if (!courseActionContext || $('dialog[open]')) return;
    state.revokeCourse = courseActionContext;
    $('#revoke-consent-error').textContent = '';
    $('#revoke-consent-description').textContent = msg`撤销「${currentCourse().name}」的资料处理授权。已有本地成果保留，正在运行的后续模型处理会停止。`;
    $('#revoke-consent-dialog').showModal();
  }
  for (const selector of ['#course-dialog', '#consent-dialog', '#revoke-consent-dialog']) {
    $(selector).addEventListener('cancel', event => {
      if (event.currentTarget.getAttribute('aria-busy') === 'true') event.preventDefault();
    });
  }
  $('#consent-later').addEventListener('click', () => { $('#consent-dialog').close(); state.consentJob = null; });
  $('#consent-dialog').addEventListener('cancel', event => { if (!event.defaultPrevented) state.consentJob = null; });
  $('#consent-allow').addEventListener('click', async ({ currentTarget: confirm }) => {
    const request = state.consentJob;
    if (!request || confirm.disabled) return;
    const { context, job } = request;
    const dialog = $('#consent-dialog');
    setDialogPending(dialog, true);
    try {
      await api('/api/consent', { course_id: context.id, job_id: job.id, framework: job.authorization?.framework, allow: true });
      if (state.consentJob !== request) return;
      setDialogPending(dialog, false); dialog.close(); state.consentJob = null;
      toast(t('已允许处理本课程这些资料，自动 Agent 可以接单。')); await refreshCourse();
    } catch (error) {
      if (state.consentJob === request) {
        setDialogPending(dialog, false);
        $('#consent-error').textContent = error.message || plain(error);
        confirm.focus({ preventScroll: true });
      }
    }
  });
  $('#revoke-consent-cancel').addEventListener('click', () => { $('#revoke-consent-dialog').close(); state.revokeCourse = null; });
  $('#revoke-consent-dialog').addEventListener('cancel', event => { if (!event.defaultPrevented) state.revokeCourse = null; });
  $('#revoke-consent-confirm').addEventListener('click', async ({ currentTarget: confirm }) => {
    const context = state.revokeCourse;
    if (!context || confirm.disabled) return;
    const dialog = $('#revoke-consent-dialog');
    setDialogPending(dialog, true);
    try {
      await api('/api/consent', { course_id: context.id, allow: false });
      if (state.revokeCourse !== context) return;
      setDialogPending(dialog, false); dialog.close(); state.revokeCourse = null;
      toast(t('本课程授权已撤销，已生成资料继续保留。')); await refreshCourse();
    } catch (error) {
      if (state.revokeCourse === context) {
        setDialogPending(dialog, false);
        $('#revoke-consent-error').textContent = error.message || plain(error);
        confirm.focus({ preventScroll: true });
      }
    }
  });

  function openCourseDialog() {
    if ($('dialog[open]')) return;
    $('#course-form-error').textContent = '';
    $('#course-dialog').showModal();
  }

  const deleteDialog = $('#delete-course-dialog');
  const binDialog = $('#deleted-courses-dialog');
  const purgeDialog = $('#purge-course-dialog');
  const storageDialog = $('#storage-dialog');
  const cleanDialog = $('#storage-confirm-dialog');
  let deleting = null, binRead = null, purging = null, storageRead = null, cleaning = null;
  for (const dialog of [deleteDialog, binDialog, purgeDialog, storageDialog, cleanDialog]) {
    dialog.addEventListener('cancel', event => {
      if (dialog.getAttribute('aria-busy') === 'true') event.preventDefault();
    });
  }
  async function afterCourseChange(removedId, restored = null) {
    // Clear the old course immediately, including its reader, drafts and polling.
    const previous = state.courses;
    const position = previous.findIndex(c => c.id === removedId);
    const available = previous.filter(c => !c.error && c.id !== removedId);
    if (restored && !available.some(c => c.id === restored.id)) available.push(restored);
    if (removedId && state.defaults.course_id === removedId) {
      delete state.defaults.course_id;
      delete state.defaults.material_directory;
      delete state.defaults.recording_paths;
    }
    for (const key of ['course', 'chapter', 'practice', 'page']) launchParams.delete(key);
    history.replaceState(null, '', location.pathname + (launchParams.size ? '?' + launchParams : ''));
    state.courses = available;
    state.page = 'overview';
    remember('page', state.page);
    const next = restored?.id || available[Math.min(Math.max(0, position), available.length - 1)]?.id || '';
    const switching = chooseCourse(next);
    const context = courseActionContext;
    const results = await Promise.allSettled([switching, api('/api/courses')]);
    if (courseActionContext !== context) return;
    if (results[1].status === 'fulfilled') {
      state.courses = list(results[1].value);
      const valid = state.courses.filter(c => !c.error);
      if (!valid.some(c => c.id === next) && (next || valid.length)) await chooseCourse(valid[0]?.id || '');
      else syncWorkspaceHeader();
    }
    if (results[0].status === 'rejected') report(results[0].reason);
    window.scrollTo({ top: 0, behavior: 'instant' });
  }
  function deletionBlocker() {
    if (jobs().some(cancellableJob)) return t('本课程有未结束的任务，请先完成或取消任务。');
    if (courseActionContext?.uploading.size) return t('请等文件添加完毕再删除课程。');
    return '';
  }
  $('#delete-course').addEventListener('click', () => {
    if ($('dialog[open]') || !state.detail || !state.courseId) return;
    deleting = { context: courseActionContext, name: currentCourse().name };
    $('#delete-course-name').textContent = deleting.name;
    const blocked = deletionBlocker();
    $('#delete-course-error').textContent = blocked;
    $('#confirm-delete-course').disabled = !!blocked;
    deleteDialog.showModal();
  });
  $('#cancel-delete-course').addEventListener('click', () => deleteDialog.close());
  $('#confirm-delete-course').addEventListener('click', async event => {
    const request = deleting;
    if (!request || request.context !== courseActionContext || event.currentTarget.disabled) return;
    const blocked = deletionBlocker();
    if (blocked) { $('#delete-course-error').textContent = blocked; event.currentTarget.disabled = true; return; }
    setDialogPending(deleteDialog, true);
    try {
      await api('/api/courses/delete', { course_id: request.context.id, name: request.name });
      if (request.context !== courseActionContext) return;
      deleteDialog.close();
      await afterCourseChange(request.context.id);
      toast(t('课程已删除，可从「已删除课程」恢复。'));
    } catch (error) {
      $('#delete-course-error').textContent = error.message;
    } finally {
      setDialogPending(deleteDialog, false);
    }
  });
  async function restoreCourse(course) {
    if (binDialog.getAttribute('aria-busy') === 'true') return;
    setDialogPending(binDialog, true);
    try {
      const restored = await api('/api/courses/restore', { course_id: course.id });
      binDialog.close();
      await afterCourseChange(null, restored);
      toast(t('课程已恢复。'));
    } catch (error) {
      $('#restore-course-error').textContent = error.message;
    } finally {
      setDialogPending(binDialog, false);
    }
  }
  function forgetCourse(id) {
    const prefix = '[' + JSON.stringify(id) + ',';
    for (const map of [state.answerDrafts, state.chapterReadings]) {
      for (const key of map.keys()) if (key.startsWith(prefix)) map.delete(key);
    }
    state.missingSlidesNotices.delete(id);
    for (const path of slideImageCache.keys()) {
      if (new URL(path, location.href).searchParams.get('course_id') === id) slideImageCache.delete(path);
    }
    try {
      if (stored('course') === id) localStorage.removeItem('goodstudent_course');
      for (const key of ['chapter_', 'source_scope_', 'map_chapter_', 'knowledge_view_']) {
        localStorage.removeItem('goodstudent_' + key + id);
      }
      const keys = ['chapter_reading_', 'chapter_deck_', 'slide_nav_folded_', 'slide_outline_collapsed_'];
      for (const key of Object.keys(localStorage)) {
        if (keys.some(k => key.startsWith('goodstudent_' + k + prefix))) localStorage.removeItem(key);
      }
    } catch { /* Storage can be disabled in private windows. */ }
  }
  function confirmPurge(course) {
    purging = course;
    $('#purge-course-name').textContent = course.name;
    $('#purge-course-error').textContent = '';
    purgeDialog.showModal();
  }
  $('#cancel-purge-course').addEventListener('click', () => purgeDialog.close());
  $('#confirm-purge-course').addEventListener('click', async event => {
    if (!purging || event.currentTarget.disabled) return;
    const course = purging;
    setDialogPending(purgeDialog, true);
    $('#purge-course-error').textContent = t('正在删除…');
    try {
      await api('/api/courses/purge', { course_id: course.id, name: course.name, deleted_at: course.deleted_at });
      forgetCourse(course.id);
      purgeDialog.close();
      if (binDialog.open) {
        await loadDeletedCourses();
        $('#close-deleted-courses').focus();
      }
      toast(t('课程已彻底删除。'));
    } catch (error) {
      $('#purge-course-error').textContent = error.message;
      if (binDialog.open) await loadDeletedCourses();
    } finally {
      setDialogPending(purgeDialog, false);
    }
  });
  $('#close-deleted-courses').addEventListener('click', () => binDialog.close());
  binDialog.addEventListener('close', () => { binRead?.abort(); binRead = null; });
  $('#deleted-courses').addEventListener('click', () => {
    if ($('dialog[open]')) return;
    binDialog.showModal();
    loadDeletedCourses();
  });
  async function loadDeletedCourses() {
    binRead?.abort();
    const reader = new AbortController();
    binRead = reader;
    const container = $('#deleted-course-list');
    container.replaceChildren(el('div', { class: 'spinner' }));
    $('#restore-course-error').textContent = '';
    try {
      const courses = list(await api('/api/courses/deleted', undefined, reader.signal));
      if (reader !== binRead) return;
      if (!courses.length) { container.textContent = t('暂无已删除课程'); return; }
      container.replaceChildren(...courses.map(course =>
        el('div', { class: 'deleted-course-row' },
          el('div', { class: 'deleted-course-name' }, el('strong', { class: 'course-item-name', translate: 'no', text: course.name }),
            el('small', { text: dateLabel(course.deleted_at) })),
          el('div', { class: 'deleted-course-actions' },
            !course.purging && button(t('恢复课程'), () => restoreCourse(course), 'secondary small restore-course'),
            button(course.purging ? t('继续彻底删除') : t('彻底删除'), () => confirmPurge(course), 'danger small purge-course')))));
    } catch (error) {
      if (reader !== binRead) return;
      container.replaceChildren();
      $('#restore-course-error').textContent = error.message;
    }
  }
  function space(bytes) {
    const value = Number(bytes) || 0;
    return value >= 1073741824 ? (value / 1073741824).toFixed(2) + ' GB'
      : value >= 1048576 ? (value / 1048576).toFixed(1) + ' MB' : humanSize(value);
  }
  function storageRow(row, activeId, largest) {
    const legacy = row.id === 'legacy';
    const name = legacy ? t('旧版导入暂存') : row.name;
    const summary = el('summary', {},
      el('strong', { class: 'course-item-name', translate: 'no', text: row.deleted ? name + ui('（已删除）', ' (deleted)') : name }),
      el('span', { class: 'storage-number', text: row.error ? '—' : space(row.total) }));
    const panel = el('details', { class: 'storage-row', 'data-course-id': row.id, open: row.id === activeId }, summary);
    if (row.error) { panel.append(el('p', { text: t(row.error) })); return panel; }
    const line = el('span', { class: 'storage-meter', 'aria-hidden': 'true' }, el('span'));
    line.firstChild.style.width = (100 * row.total / largest) + '%';
    summary.append(line);
    if (row.deleted) {
      panel.append(el('p', { text: t('已删除 · 恢复后可清理') }));
      return panel;
    }
    const labels = { cache: t('可再生缓存'), staging: t('导入暂存'), backups: t('历史备份'), duplicates: t('重复资料') };
    const keys = legacy ? ['staging'] : Object.keys(labels);
    const detail = legacy ? ui('旧版未按课程区分，仅清理与现有归档完全一致的文件。', 'Only exact matches to archived materials can be removed from older uploads.')
      : [ui('资料 ', 'Materials ') + space(row.sources), ui('复习包 ', 'Study packs ') + space(row.packages),
        t('导入暂存') + ' ' + space(row.staging_total), t('历史备份') + ' ' + space(row.backups_total)].join(' · ');
    const options = el('div', { class: 'storage-choices' });
    const selected = () => [...options.querySelectorAll('input:checked')].map(input => input.value);
    const sizeOf = items => items.reduce((total, kind) => total + row[kind], 0);
    const action = button(t('清理所选'), () => {
      const kinds = selected();
      if (!kinds.length || row.busy) return;
      cleaning = { course_id: row.id, kinds };
      $('#storage-target').textContent = name;
      $('#storage-items').textContent = kinds.map(key => labels[key]).join(ui('、', ', ')) + ' · ' + space(sizeOf(kinds));
      $('#storage-clean-error').textContent = '';
      cleanDialog.showModal();
    }, 'primary small storage-clean');
    action.disabled = true;
    for (const kind of keys) {
      const disabled = row.busy || !(row[kind] > 0);
      options.append(el('label', { class: disabled ? 'unavailable' : '' },
        el('input', { type: 'checkbox', value: kind, disabled }),
        el('span', { text: labels[kind] }), el('span', { class: 'storage-number', text: space(row[kind]) })));
    }
    options.addEventListener('change', () => {
      const kinds = selected();
      action.disabled = !kinds.length;
      action.textContent = t('清理所选') + (kinds.length ? ' · ' + space(sizeOf(kinds)) : '');
    });
    const hint = row.busy ? t('有任务未结束，暂时不能清理。') : legacy ? ''
      : row.duplicates ? ui('重复资料仅合并存储，各课程仍可独立打开。下方为可回收空间。', 'Duplicate files share storage. Each course keeps its own copy reference. Reclaimable space is shown below.')
      : ui('下方仅列可回收空间。含独有内容的备份会保留。', 'Only reclaimable space is shown below. Backups with unique data are kept.');
    panel.append(el('p', { text: detail }), el('p', { text: hint }), options, el('div', { class: 'storage-actions' }, action));
    return panel;
  }
  async function loadStorage(activeId = state.courseId, result = '') {
    storageRead?.abort();
    const reader = new AbortController();
    storageRead = reader;
    const container = $('#storage-list'), status = $('#storage-status');
    status.textContent = t('正在统计空间占用…');
    container.replaceChildren(el('div', { class: 'spinner' }));
    try {
      const report = await api('/api/storage', undefined, reader.signal);
      if (reader !== storageRead) return;
      const rows = list(report.courses).sort((a, b) => (b.total || 0) - (a.total || 0));
      if (report.legacy?.staging_total) rows.push({ id: 'legacy', total: report.legacy.staging_total, ...report.legacy });
      const largest = Math.max(1, ...rows.map(row => row.total || 0));
      const total = rows.reduce((sum, row) => sum + (row.total || 0) - (row.shared || 0), 0);
      const shared = rows.some(row => row.shared);
      status.textContent = result + (rows.length ? ui('总占用 ', 'Total used ') + space(total) : t('暂无课程'))
        + (shared ? ui(' · 共享资料只计一次', ' · Shared files counted once') : '');
      const opened = rows.some(r => r.id === activeId) ? activeId : rows[0]?.id;
      container.replaceChildren(...rows.map(row => storageRow(row, opened, largest)));
      if (result) container.querySelector('details[open] summary')?.focus();
    } catch (error) {
      if (reader !== storageRead) return;
      container.replaceChildren();
      status.textContent = result + error.message;
    }
  }
  $('#storage-manager').addEventListener('click', () => {
    if ($('dialog[open]')) return;
    storageDialog.showModal();
    loadStorage();
  });
  $('#close-storage').addEventListener('click', () => storageDialog.close());
  storageDialog.addEventListener('close', () => { storageRead?.abort(); storageRead = null; });
  $('#cancel-storage-clean').addEventListener('click', () => cleanDialog.close());
  $('#confirm-storage-clean').addEventListener('click', async event => {
    if (!cleaning || event.currentTarget.disabled) return;
    const selection = cleaning;
    setDialogPending(cleanDialog, true);
    $('#storage-clean-error').textContent = t('正在清理…');
    try {
      const result = await api('/api/storage/clean', selection);
      cleanDialog.close();
      loadStorage(selection.course_id, ui('已释放 ', 'Freed ') + space(result.freed) + ' · ');
    } catch (error) {
      $('#storage-clean-error').textContent = error.message;
    } finally {
      setDialogPending(cleanDialog, false);
    }
  });
  $('#sidebar-toggle').addEventListener('click', () => { toggleFold('sidebar'); syncSidebar(); });
  syncSidebar();
  $('#new-course').addEventListener('click', openCourseDialog);
  $('#close-dialog').addEventListener('click', () => $('#course-dialog').close());
  $('#cancel-course').addEventListener('click', () => $('#course-dialog').close());
  $('#course-dialog').addEventListener('click', e => { if (e.target === $('#course-dialog') && e.target.getAttribute('aria-busy') !== 'true') { const rect = e.target.getBoundingClientRect(); if (e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom) e.target.close(); } });
  $('#course-form').addEventListener('submit', async e => {
    e.preventDefault(); const form = e.currentTarget; const data = new FormData(form); const submit = form.querySelector('[type=submit]');
    if (submit.disabled) return;
    const dialog = $('#course-dialog');
    if (+data.get('passing_score') > +data.get('score_max')) { $('#course-form-error').textContent = t('及格线不能超过卷面满分。'); return; }
    $('#course-form-error').textContent = '';
    setDialogPending(dialog, true);
    try {
      const created = await api('/api/courses', { name: data.get('name').trim(), mode: data.get('mode'), score_max: +data.get('score_max'), passing_score: +data.get('passing_score') });
      const course = created.course || created;
      state.courses = [...state.courses.filter(item => item.id !== course.id), course].sort((a, b) => a.id.localeCompare(b.id));
      dialog.close(); form.reset(); state.page = 'materials'; await chooseCourse(course.id); toast(t('课程已创建，可以添加学习资料了。'));
    } catch (error) { $('#course-form-error').textContent = error.message || plain(error); }
    finally {
      setDialogPending(dialog, false);
      if (dialog.open) submit.focus({ preventScroll: true });
    }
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
  $('#search-form').addEventListener('submit', e => { e.preventDefault(); searchCourse($('#global-search').value); });
  $('#global-search').addEventListener('input', cancelSearch);
  $('.brand').addEventListener('click', e => { e.preventDefault(); navigate('overview'); });
  function refreshVisibleCourse() { if (!offline && state.detail && !document.hidden) refreshCourse({ quiet: true, activityOnly: true }); }
  window.addEventListener('focus', refreshVisibleCourse);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { stopPlayingFlow?.(); clearTimeout(state.poll); }
    else refreshVisibleCourse();
  });
  document.addEventListener('focusout', () => {
    if (state.needsRender || state.needsActivityRefresh) setTimeout(() => {
      if (state.needsRender && !blocksBackgroundRender()) renderBackgroundUpdate();
      else if (state.needsActivityRefresh) updateActivityDisplay();
    }, 150);
  });

  async function initialize() {
    if (!offline && !state.token) { render(); setConnection('需要从本地启动器重新打开'); return; }
    try {
      const results = await Promise.allSettled([api('/api/courses'), api('/api/defaults')]);
      if (results[0].status === 'rejected') throw results[0].reason;
      state.courses = list(results[0].value);
      if (results[1].status === 'fulfilled') state.defaults = results[1].value || {};
      $('#build-id').textContent = state.defaults.build_id || '';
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
  const supplements = window.workbenchSupplements({
    el, list, button, badge, field, markdown, inline, readingTable, studyFlow, refs, url, api, state, toast, busy,
    context: () => courseActionContext, currentBundle, chapters, chapterMode, focusKey, allQuestions, practiceLink,
    runCourseAction, refreshCourse, maybeOpenConsent, dateLabel, navigate,
  });
  const codeLibrary = window.workbenchCodeLibrary({
    handleSkipped,
    el, button, ui, state, api, url, context: () => courseActionContext, refreshCourse, runCourseAction,
    maybeOpenConsent, toast, supplements, currentBundle, chapterMode, markdown, cancelJobButton, updateScopeSummary,
  });
  if (state.token) window.workbenchDictation?.setup(() => state.token, toast);
  const studyReader = window.workbenchStudyLanguage.start(api, () => state.detail?.course?.id === state.courseId ? state.courseId : '');
  initialize();
})();
