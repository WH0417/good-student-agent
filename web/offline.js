// Only loaded from an exported ZIP. No server, fetch(), or session token needed.
(() => {
  'use strict';
  const { ui } = window.workbenchI18n;
  const node = document.getElementById('offline-course');
  const { course: detail, decks, summaries, translations } = JSON.parse(node.textContent);
  node.remove();
  const bundle = detail.package;
  const index = new Map(bundle.manifest.chapters.map(ch => [ch.id, ch]));
  const notes = new Map(bundle.chapters.map(ch => [ch.id, ch]));
  const key = 'goodstudent_reader_' + detail.course.id + '_' + bundle.manifest.id;
  const progress = window.OfflineProgress.create(detail, key);
  const own = (obj, id) => obj && Object.hasOwn(obj, id) ? obj[id] : null;
  const deck = id => own(decks, id);
  const code = id => own(detail.code_sources, id);

  function boundDecks(plan) {
    const bindings = plan.material_bindings ?? (plan.source_ids || []).map(source_id => ({ source_id }));
    return bindings.flatMap(binding => {
      const source = deck(binding.source_id);
      if (!source || binding.format === 'book') return [];
      if (!binding.start_page) return [source];
      const inside = (a, b) => binding.start_page <= a && b <= binding.end_page;
      const group = item => inside(item.start, item.end);
      return [{ ...source, pages: source.pages.filter(p => inside(p.number, p.number)),
        guided: source.guided.filter(group), skipped: source.skipped.filter(group) }];
    });
  }
  function insights(id) {
    const plan = index.get(id) || {};
    const mode = detail.course.mode;
    const selected = mode === 'high' ? boundDecks(plan) : [];
    return { mode, focus: own(summaries, id), related_chapter_ids: plan.related_chapter_ids || [],
      slides: { status: mode !== 'high' ? 'hidden' : selected.length ? 'ready' : 'missing', decks: selected } };
  }
  function page(path) {
    const params = new URLSearchParams(path.split('?')[1]);
    const source = deck(params.get('source_id'));
    const number = Number(params.get('page'));
    return { image: source?.images[number], text: source?.pages.find(row => row.number === number)?.source_text };
  }
  function search(query) {
    const terms = query.toLowerCase().trim().split(/\s+/);
    const matches = [];
    for (const plan of index.values()) {
      const chapter = notes.get(plan.id) || {};
      const body = [plan.title, chapter.summary, chapter.explanation, chapter.lecture, chapter.content,
        ...(chapter.pitfalls || []), ...(chapter.examples || []).flatMap(e => [e.question, e.solution]),
        ...boundDecks(plan).flatMap(d => d.guided.flatMap(item => [item.title, item.text])),
        ...(bundle.classroom?.items || []).filter(item => item.chapter_ids?.includes(plan.id))
          .flatMap(item => [item.topic, item.text])].filter(Boolean).join(' ');
      const lower = body.toLowerCase();
      if (!terms.every(term => lower.includes(term))) continue;
      const start = Math.max(0, lower.indexOf(terms[0]) - 32);
      matches.push({ chapter_id: plan.id, title: plan.title, snippet: body.slice(start, start + 145) });
    }
    return matches;
  }
  function api(path, payload) {
    const [route, query] = path.split('?');
    const params = new URLSearchParams(query);
    switch (route) {
      case '/api/courses': return [detail.course];
      case '/api/defaults': return {};
      case '/api/course': return progress.apply();
      case '/api/search': return search(params.get('q'));
      case '/api/chapter-insights': return insights(params.get('chapter_id'));
      case '/api/code': {
        const source = code(params.get('source_id'));
        const cell = params.get('cell');
        const text = cell ? own(source?.cells, cell) : source?.text;
        if (typeof text === 'string') return { text, language: source.language };
        break;
      }
      case '/api/study-translation': {
        const cache = own(translations, payload.locale);
        return { translations: payload.texts.map(s => {
          const value = own(cache, s.trim());
          return value ? s.replace(s.trim(), () => value) : s;
        }) };
      }
      default: {
        const result = progress.handle(route, payload);
        if (result !== undefined) return result;
      }
    }
    throw new Error(ui('离线包没有此内容。', 'Unavailable in this offline copy.'));
  }
  document.title = detail.course.name + ' · 好学生';
  window.goodStudentOffline = { api, deck, page, code, key, progress };
})();
