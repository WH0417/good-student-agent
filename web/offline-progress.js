// Recipient-only state for an exported course. This file has no network dependencies.
(() => {
  'use strict';
  const ui = (zh, en) => window.workbenchI18n?.locale === 'en' ? en : zh;
  const normalize = value => String(value ?? '').normalize('NFKC').trim();
  const modes = ['high', 'pass'];
  const statuses = ['read', 'self_assessed', 'needs_review'];

  // Exact ratios, including decimal inputs and percentages. Avoid floating-point
  // rounding and never interpret text from a course or a response as an expression.
  function ratio(value) {
    if (value.length > 80) return null;
    const match = /^([-+]?(?:\d+(?:\.\d+)?|\.\d+))(?:\s*\/\s*([-+]?(?:\d+(?:\.\d+)?|\.\d+)))?\s*(%)?$/.exec(value);
    if (!match) return null;
    const decimal = token => {
      const [whole, fraction = ''] = token.split('.');
      return [BigInt(whole + fraction), 10n ** BigInt(fraction.length)];
    };
    const [a, b] = decimal(match[1]), [c, d] = decimal(match[2] || '1');
    return c === 0n ? null : [a * d, b * c * (match[3] ? 100n : 1n)];
  }

  function grade(q, response) {
    const unsure = 'unsure';
    if (['needs_review', 'needs_support', 'pending_generation'].includes(q.answer_status) ||
        q.answer_basis === 'insufficient_material') return unsure;
    const head = normalize(q.answer ?? q.reference_answer).split('\n')[0].trim()
      .replace(/^(?:正确答案|参考答案|答案|答|answer\b|ans\b|key\b)\s*(?:是|为|is\b)?\s*[:.]?\s*/i, '');
    if (!head) return unsure;
    const given = normalize(response);
    const check = same => same ? 'right' : 'wrong';
    if (q.options?.length) {
      // The current reader offers one radio button per option. Never mark a
      // single selection wrong against a multiple-answer key.
      const choice = head.replace(/^(?:选项?|option\s+)?\s*[（(【\[]?\s*/i, '');
      if (/^[A-H][)\]】]?(?:\s*(?:[,、/和与或&]|and|or)\s*|\s+)[A-H](?![a-z])/i.test(choice)) return unsure;
      const key = /^([A-H])(?![A-Za-z])/i.exec(choice)?.[1].toUpperCase();
      const labels = q.options.map((opt, index) => {
        const text = opt.text || opt.label || opt.value || opt;
        return /^[A-H][.、．:：)）\s]/.test(text) ? text[0] : String.fromCharCode(65 + index);
      });
      if (!labels.includes(key) || !labels.includes(given.toUpperCase())) return unsure;
      return check(given.toUpperCase() === key);
    }
    if (q.code_type || q.code_id) return unsure;
    if (q.type === 'true_false') {
      const truth = value => {
        const first = value.toLowerCase().split(/[\s.,，。;；:！!]/)[0];
        if (['正确', '对', '是', '√', '✓', '✔', 't', 'true', 'yes', 'y', 'correct', 'right'].includes(first)) return true;
        if (['错误', '错', '否', '不对', '×', '✗', '✘', 'x', 'f', 'false', 'no', 'n', 'incorrect', 'wrong'].includes(first)) return false;
      };
      const a = truth(head), b = truth(given);
      return a == null || b == null ? unsure : check(a === b);
    }
    if (q.type !== 'fill_blank') return unsure;
    const expected = ratio(head), actual = ratio(given);
    if (expected && actual) return check(expected[0] * actual[1] === actual[0] * expected[1]);
    return head.length <= 30 && head.toLowerCase() === given.toLowerCase() ? 'right' : unsure;
  }

  function create(detail, storageKey) {
    const bundle = detail.package || detail.preview || {};
    const course = detail.course;
    const packageId = bundle.manifest?.id;
    const chapterIds = new Set([...(bundle.manifest?.chapters || []), ...(bundle.chapters || [])].map(c => c.id));
    const questions = new Map();
    // Keep the same precedence as allQuestions() in app.js.
    for (const q of [...(bundle.practice || []), ...(bundle.chapters || []).flatMap(c => c.questions || []),
                     ...(detail.original_questions || [])]) {
      if (!questions.has(q.id)) questions.set(q.id, q);
    }
    const paper = new Map((detail.paper?.questions || []).map(q => [q.id, q]));
    const key = storageKey || 'good-student-offline:' + JSON.stringify([course.id, packageId]);
    let persistent = true;
    let saved;
    try {
      saved = JSON.parse(window.localStorage.getItem(key));
    } catch (error) {
      if (!(error instanceof SyntaxError)) persistent = false;
    }
    if (saved?.courseId !== course.id || saved?.packageId !== packageId) saved = null;
    const data = {
      courseId: course.id, packageId,
      mode: modes.includes(saved?.mode) ? saved.mode : course.mode,
      reading: Object.assign(Object.create(null), saved?.reading),
      last: saved?.last,
      views: Object.assign(Object.create(null), saved?.views),
      progress: Object.assign(Object.create(null), saved?.progress),
      attempts: Array.isArray(saved?.attempts) ? saved.attempts : [],
    };
    let revision = 0;
    function commit() {
      revision++;
      if (!persistent) return;
      try { window.localStorage.setItem(key, JSON.stringify(data)); }
      catch { persistent = false; } // file: storage blocked, full or unavailable
    }
    function apply() {
      Object.assign(detail, {
        course: { ...course, mode: data.mode },
        workbench: { reading: { ...data.reading }, last_chapter: data.last },
        attempts: data.attempts.slice(), question_views: { ...data.views }, progress: { ...data.progress },
        content_version: 'offline-' + revision,
      });
      // The reader indexes attempts by the identity of its course snapshot.
      return { ...detail };
    }

    function handle(path, payload = {}) {
      if (!['/api/answer', '/api/reveal', '/api/progress', '/api/mode'].includes(path)) return undefined;
      if ((payload.course_id && payload.course_id !== course.id) || (payload.package_id && payload.package_id !== packageId)) {
        throw new Error(ui('复习包不匹配。', 'Wrong study package.'));
      }
      const at = new Date().toISOString();
      if (path === '/api/mode') {
        if (!modes.includes(payload.mode)) throw new Error(ui('模式无效。', 'Invalid study mode.'));
        data.mode = payload.mode;
        detail.course = { ...course, mode: data.mode };
        commit();
        return detail.course;
      }
      if (path === '/api/progress') {
        if (!chapterIds.has(payload.chapter_id) || !statuses.includes(payload.status)) {
          throw new Error(ui('章节或学习标记无效。', 'Invalid chapter or progress mark.'));
        }
        data.last = payload.chapter_id;
        data.reading[data.last] = { status: payload.status, at, basis: 'user_report' };
        commit();
        return { reading: { ...data.reading }, last_chapter: data.last };
      }

      const q = payload.paper_id ? payload.paper_id === detail.paper?.id && paper.get(payload.question_id)
        : questions.get(payload.question_id);
      if (!q || (payload.reference_version && q.reference_version !== payload.reference_version)) {
        throw new Error(ui('这道题不在当前复习包中。', 'This question is unavailable in this study package.'));
      }
      const version = q.reference_version || payload.paper_id || packageId || 'original';
      const versions = data.views[q.id]?.versions;
      const viewed = !!(versions?.[version]?.answer_viewed || q.answer_visible_in_stem);
      const view = { answer_viewed: true, at };
      const reference = { ...q, reference_version: version };
      let result = reference;
      if (path === '/api/answer') {
        if (!payload.response?.trim()) throw new Error(ui('请先作答。', 'Enter an answer first.'));
        const independent = !viewed && !payload.used_hint && q.independent_eligible !== false;
        const outcome = grade(q, payload.response);
        const attempt = {
          id: 'offline-' + (data.attempts.length + 1), course_id: course.id, question_id: q.id, at,
          response: payload.response, answer_viewed: viewed, used_hint: !!payload.used_hint, independent,
          result: outcome, reference_version: version, reference_package_id: payload.package_id,
          reference_paper_id: payload.paper_id,
        };
        data.attempts.push(attempt);
        for (const id of q.topic_ids || []) {
          const passed = outcome === 'right' && independent;
          if (!passed && outcome !== 'wrong' && data.progress[id]?.status === 'practice_passed') continue;
          data.progress[id] = { status: passed ? 'practice_passed' : 'needs_review',
            attempt_id: attempt.id, question_id: q.id, reference_version: version, at };
        }
        // Do not persist duplicate copies of reference answers, code or explanations.
        result = { ...attempt, reference };
      }
      data.views[q.id] = { ...view, reference_version: version, versions: { ...versions, [version]: view } };
      commit();
      return result;
    }
    return { apply, handle, get persistent() { return persistent; } };
  }
  window.OfflineProgress = { create };
})();
