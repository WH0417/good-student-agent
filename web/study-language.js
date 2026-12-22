/* Translate the displayed study material. Course records and answer values stay canonical. */
(() => {
  'use strict';
  const targets = [
    '[data-study-text]', '.markdown', '#breadcrumb-course', '#course-select option:checked',
    '.hero-copy h2', '.hero-copy p', '.chapter-row-title', '.chapter-meta',
    '.chapter-tab > span:first-child', '.chapter-content article > h2', '.chapter-topic-links button',
    '.chapter-focus-summary .section-heading p', '.chapter-focus-summary li', '.example-card h4', '.pitfall-list li',
    '.slide-details > summary', '.slide-details > .slide-details-body > div > .markdown',
    '.focus-card h3', '.focus-card blockquote', '.focus-subpoints section > h4', '.focus-candidate-text',
    '.focus-question-links button', '.map-node > span:first-child', '.map-related',
    '.scope-select option[value]:not([value=""])', '.question-option > span', '.source-review-notes p',
    '.practice-paper h2', '.practice-section h3', '.practice-section h2',
    '.job-item > p', '.job-stage', '.job-step-list .break-anywhere', '.job-step-list p',
    '.job-errors p', '.job-banner-body > p', '.file-reading-note p',
    '.record-body h4', '.record-body p', '.notes-list details > summary', '.chapter-responses details > summary',
    '.course-map-card > .section-heading h2',
    '.search-result-title', '.search-result-excerpt',
  ].join(',');
  const excluded = 'code,pre,kbd,math,svg,input,textarea,[contenteditable=true],[translate=no],.source-refs,.file-name,.type-icon,.badge,.slide-original';
  const extensions = /(?:^|[\\/])[^\\/<>]+\.(?:pptx?|pdf|docx?|xls[xm]?|md|txt|jpg|jpeg|png|zip|wav|mp3|m4a)$/i;
  const term = /^(?:Linux|UNIX|SQL(?: Server(?: \d+)?)?|Windows(?: Server)?(?: \d+)?|Red Hat(?: Linux)?|GNOME|KDE|MySQL|Python|Java(?:Script)?|TCP\/IP|Shell|Bash|Ubuntu|CentOS|Fedora|Debian|PowerPoint|GitHub|Codex|OpenAI)$/i;
  const chinese = /[\u3400-\u9fff\uf900-\ufaff]/u;
  const abbreviations = new Set('API BIOS CLI CPU CSS DBMS DHCP DNS FTP GPU GUI HDD HTML HTTP HTTPS ICMP ID IP IPv4 IPv6 JSON LAN LIFO FIFO MAC NAT NFS NIC OS PID POSIX RAM ROM SDK SQL SSD SSH TCP TLS UDP UID URL USB VM VPN WAN XML'.toUpperCase().split(' '));
  function identifiersOnly(text) {
    // Short standalone symbols and slash-delimited abbreviations occur in
    // every discipline. Do not mistake a multiword heading for initials.
    if (/^(?:[A-Z]{2,4}|[a-z][A-Z]|[A-Z][a-z]?[A-Z][a-z]?)(?:\s*[/+]\s*[A-Z]{1,5})*$/.test(text)) return true;
    if (!/^[\d\sA-Z._/+%:-]+$/.test(text)) return false;
    const tokens = text.match(/[A-Z][A-Z\d_]*/g) || [];
    return tokens.every(token => token.length === 1 || abbreviations.has(token) || /[_\d]/.test(token));
  }
  function needsTranslation(text, locale) {
    if (!text || term.test(text) || extensions.test(text) || /^(?:https?:\/\/|[A-Za-z]:[\\/]|\/(?:[\w.-]+\/)*[\w.-]+$)/.test(text)) return false;
    if (locale === 'en') return chinese.test(text);
    // Mixed-language slide titles may have a localized page prefix before the source title.
    const body = text.replace(/^(?:第\s*\d+(?:[–-]\d+)?\s*[页章]|要点|示例|步骤|概念|易错)\s*·\s*/, '');
    const englishPhrase = [...body.matchAll(/\b(?:[A-Za-z]+[ \t]+){2,}[A-Za-z]+\b/g)].some(match => !identifiersOnly(match[0]));
    return (!chinese.test(body) || englishPhrase) && /[A-Za-z]{2}/.test(body) && !term.test(body) && !identifiersOnly(body);
  }
  function splitText(text) {
    const pieces = [];
    while (text.length > 6000) {
      const prefix = text.slice(0, 6000);
      const boundary = Math.max(...['。', '！', '？', '\n', '. ', '; ', ' '].map(mark => prefix.lastIndexOf(mark)));
      let end = boundary >= 3000 ? boundary + 1 : prefix.length;
      if (/[\uD800-\uDBFF]/.test(text[end - 1])) end--;
      pieces.push(text.slice(0, end)); text = text.slice(end);
    }
    if (text) pieces.push(text);
    return pieces;
  }
  function shown(node) {
    const element = node.parentElement;
    if (element.closest('[hidden]')) return false;
    let closed = element.closest('details:not([open])');
    while (closed) {
      if (!closed.querySelector(':scope > summary')?.contains(node)) return false;
      closed = closed.parentElement?.closest('details:not([open])');
    }
    return true;
  }
  function start(api, getCourse) {
    const { ui } = window.workbenchI18n;
    const bar = document.querySelector('#study-language-bar');
    const status = document.querySelector('#study-language-state');
    const action = document.querySelector('#study-language-action');
    const original = document.querySelector('#study-language-original');
    const bindings = new WeakMap();
    const cache = new Map();
    let context, scheduled = false, pending, setupTimer;

    function schedule() {
      if (!scheduled) { scheduled = true; queueMicrotask(() => { scheduled = false; refresh(); }); }
    }
    function source(node) {
      let record = bindings.get(node);
      if (!record || record.display !== node.data) {
        record = { raw: node.data, display: node.data };
        bindings.set(node, record);
      }
      return record;
    }
    function display(node, record, text) {
      record.display = text;
      if (node.data !== text) node.data = text;
    }
    function toolbar(show, work) {
      bar.hidden = !show;
      if (!show) return;
      const { viewOriginal, setup } = context;
      const failure = work && context.failure;
      original.textContent = viewOriginal ? ui('显示译文', 'Show translation') : ui('查看原文', 'Show originals');
      original.setAttribute('aria-pressed', String(viewOriginal));
      action.hidden = !failure || viewOriginal || setup;
      action.textContent = failure?.code === 'translation_setup_required' ? ui('准备本地翻译', 'Set up local translation') : ui('重试翻译', 'Retry translation');
      status.textContent = viewOriginal ? ui('正在显示原文', 'Showing original text')
        : setup ? ui('正在准备本地翻译…', 'Setting up local translation…')
        : failure?.code === 'translation_setup_required' ? ui('此设备需要准备翻译模型，部分内容显示原文。', 'Set up the local model to translate the remaining text.')
        : failure ? ui('部分内容翻译失败，暂时显示原文。', 'Some text could not be translated. Showing originals for those passages.')
        : work ? ui('正在翻译学习内容…', 'Translating study material…') : ui('中文学习内容', 'English study material');
      status.title = failure?.message || '';
      if (window.goodStudentOffline && !viewOriginal) status.textContent = ui(
        '离线译文 · 未收录的部分保留原文', 'Saved translations · Untranslated passages retain the original text');
    }
    function refresh() {
      const course = getCourse(); const locale = window.workbenchI18n.locale;
      if (!context || context.course !== course || context.locale !== locale) {
        pending?.abort(); pending = null; clearTimeout(setupTimer);
        if (context?.course !== course) cache.clear();
        // Translate only after a request in this course and interface language.
        context = { course, locale, viewOriginal: true, unavailable: new Set() };
      }
      if (!course) { bar.hidden = true; return; }
      const active = context; const queue = new Set(); const seen = new Set(); let hasStudyText = false, missing = false;
      const key = text => JSON.stringify([course, locale, text]);
      for (const target of document.querySelectorAll(targets)) {
        const walk = document.createTreeWalker(target, NodeFilter.SHOW_TEXT);
        while (walk.nextNode()) {
          const node = walk.currentNode;
          if (seen.has(node) || node.parentElement.closest(excluded) || !shown(node)) continue;
          seen.add(node);
          const record = source(node); const raw = record.raw.trim();
          if (!needsTranslation(raw, locale)) { display(node, record, record.raw); continue; }
          hasStudyText = true;
          if (active.viewOriginal) { display(node, record, record.raw); continue; }
          const segments = splitText(raw);
          const complete = segments.every(segment => cache.has(key(segment)));
          if (complete) {
            const translated = segments.map(segment => cache.get(key(segment))).join('');
            display(node, record, record.raw.replace(raw, () => translated));
          } else {
            missing = true;
            display(node, record, record.raw);
            for (const segment of segments) if (!cache.has(key(segment)) && !active.unavailable.has(segment)) queue.add(segment);
          }
        }
      }
      toolbar(hasStudyText, missing);
      const cacheOnly = active.failure?.code === 'translation_setup_required' && active.canProbe;
      if (!queue.size || pending || active.failure && !cacheOnly || active.setup) return;
      const texts = []; let size = 0;
      for (const text of queue) {
        if (texts.length && (size + text.length > (cacheOnly ? 44000 : 3200) || texts.length >= (cacheOnly ? 64 : 18))) break;
        texts.push(text); size += text.length;
      }
      const controller = new AbortController();
      pending = controller;
      api('/api/study-translation', { course_id: course, locale, texts }, controller.signal)
        .then(result => {
          if (context !== active || controller.signal.aborted) return;
          const values = result?.translations;
          if (!Array.isArray(values) || values.length !== texts.length || values.some(value => typeof value !== 'string' || !value.trim())) {
            throw new Error(ui('翻译结果不完整。', 'The translation response is incomplete.'));
          }
          texts.forEach((text, index) => cache.set(key(text), values[index]));
        }).catch(error => {
          if (context !== active || controller.signal.aborted) return;
          active.failure = error;
          const partial = error.data?.translations;
          active.canProbe = error.code === 'translation_setup_required' && Array.isArray(partial) && partial.length === texts.length;
          if (active.canProbe) {
            partial.forEach((value, i) => {
              if (typeof value === 'string' && value.trim()) cache.set(key(texts[i]), value);
              else active.unavailable.add(texts[i]);
            });
          }
        })
        .finally(() => { if (pending === controller) pending = null; schedule(); });
    }
    async function setup() {
      const active = context;
      active.setup = true; active.failure = null; active.unavailable.clear(); schedule();
      try {
        await api('/api/study-translation/prepare', { course_id: active.course, locale: active.locale });
        async function poll() {
          if (active !== context) return;
          try {
            const result = await api('/api/study-translation/status');
            if (active !== context) return;
            if (result.status === 'preparing') { setupTimer = setTimeout(poll, 1500); return; }
            active.setup = false;
            if (result.status !== 'ready') active.failure = Object.assign(new Error(result.message || ''), { code: 'translation_setup_required' });
          } catch (error) { active.setup = false; active.failure = error; }
          schedule();
        }
        await poll();
      } catch (error) { active.setup = false; active.failure = error; schedule(); }
    }
    action.onclick = () => {
      if (context.failure?.code === 'translation_setup_required') setup();
      else { context.failure = null; context.unavailable.clear(); schedule(); }
    };
    original.onclick = () => {
      context.viewOriginal = !context.viewOriginal;
      if (context.viewOriginal) { pending?.abort(); pending = null; }
      schedule();
    };
    const observer = new MutationObserver(changes => {
      if (changes.some(change => change.type !== 'characterData' || bindings.get(change.target)?.display !== change.target.data)) schedule();
    });
    for (const id of ['main', 'course-select', 'breadcrumb-course']) observer.observe(document.getElementById(id),
      { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['open', 'hidden'] });
    schedule();
    return {
      sourceFor(query) {
        const needle = query.trim().toLowerCase();
        for (const [key, translation] of cache) {
          if (translation.trim().toLowerCase() !== needle) continue;
          const [course, locale, source] = JSON.parse(key);
          if (course === getCourse() && locale === window.workbenchI18n.locale) return source;
        }
        return '';
      },
    };
  }
  window.workbenchStudyLanguage = { start, needsTranslation };
})();
