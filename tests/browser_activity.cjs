// Optional browser regression probe. Set NODE_PATH for Playwright and BROWSER_PATH for Edge/Chrome.
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.BROWSER_PATH, headless: true });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(8000);
    const web = path.resolve(__dirname, '../web');
    const courses = ['A', 'B'].map(id => ({ id, name: 'Course ' + id, mode: 'pass' }));
    let finished = false, published = false, failUpload = true, submitted, answers = 0, courseReads = 0, polls = 0;
    const uploads = [], errors = [];
    const versions = { A: '1', B: '1' };
    const attempts = { A: [], B: [] };
    let reviewProbe = false;
    page.on('pageerror', err => errors.push(err.message));
    await page.route('**/*', async route => {
      const url = new URL(route.request().url()), endpoint = url.pathname;
      const cid = url.searchParams.get('course_id') || 'A';
      const result = data => route.fulfill({ json: { ok: true, data } });
      if (url.hostname !== 'workbench.test') return route.abort();
      if (!endpoint.startsWith('/api/')) return route.fulfill({ path: path.join(web, endpoint === '/' ? 'index.html' : endpoint.slice(1)) });
      if (endpoint === '/api/courses') return result(courses);
      if (endpoint === '/api/course' || endpoint === '/api/activity') {
        const status = finished ? 'completed' : 'running';
        const activity = { content_version: versions[cid] + (published ? '-published' : ''), slide_version: '1', runner: { available: true },
          jobs: [{ id: 'job1', course_id: cid, kind: 'build', status, progress: { percent: finished ? 100 : 5 },
            steps: [{ id: 'x', title: 'Chapter X', status }] }] };
        if (endpoint.endsWith('activity')) { polls++; return result(activity); }
        courseReads++;
        const questions = (reviewProbe ? ['same', 'sibling'] : ['same']).map(id => ({
          id, type: 'short', origin: 'provided', question: 'Question?', reference_version: versions[cid], topic_ids: ['shared-topic']
        }));
        return result({ ...activity, course: courses.find(course => course.id === cid),
          original_questions: questions, attempts: attempts[cid],
          question_views: reviewProbe ? { same: { answer_viewed: true, reference_version: versions[cid] } } : {} });
      }
      if (endpoint === '/api/upload') {
        const name = url.searchParams.get('filename');
        uploads.push(name);
        if (name === 'B.pdf' && failUpload) return route.fulfill({ status: 400, json: { ok: false, error: '不能添加空文件' } });
        return result({ name, path: '/local/' + name, kind: 'material', size: 10 });
      }
      if (endpoint === '/api/jobs') { submitted = route.request().postDataJSON(); return result({ id: 'new' }); }
      if (endpoint === '/api/answer') { answers++; return result({ status: 'correct', answer: 'Example.' }); }
      return result({});
    });
    await page.goto('http://workbench.test/?page=materials#token=probe');
    const summary = page.locator('[data-job-id="job1"] .job-steps > summary');
    try { await summary.focus(); }
    catch (error) { console.error(errors, await page.locator('#toast').textContent(), (await page.locator('body').innerText()).slice(-1200)); throw error; }
    await summary.evaluate(node => { window.originalSummary = node; });
    const expanded = await summary.evaluate(node => node.parentElement.open);
    finished = true;
    await page.waitForFunction(() => document.querySelector('#background-jobs')?.textContent.includes('100%'));
    assert.equal(courseReads, 1);
    assert.ok(polls >= 1);
    assert.equal(await summary.evaluate(node => node === window.originalSummary && node === document.activeElement), true);
    assert.equal(await summary.evaluate(node => node.parentElement.open), expanded);
    assert.equal(await page.locator('#background-jobs .job-actions button').count(), 0);
    assert.match(await page.locator('#job-updates').innerText(), /已完成/);
    published = true;
    const publication = page.waitForResponse(response => new URL(response.url()).pathname === '/api/course');
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await publication;
    assert.equal(courseReads, 2);
    assert.equal(await summary.evaluate(node => node === window.originalSummary && node === document.activeElement), true);

    const chooser = page.waitForEvent('filechooser');
    await page.getByRole('button', { name: '选择文件', exact: true }).click();
    await (await chooser).setFiles(['A.pdf', 'B.pdf', 'C.pdf'].map(name => ({ name, mimeType: 'application/pdf', buffer: Buffer.from(name) })));
    await page.waitForFunction(() => document.querySelectorAll('[data-pending-path]').length === 2);
    assert.deepEqual(uploads, ['A.pdf', 'B.pdf', 'C.pdf']);
    assert.match(await page.locator('#upload-issues').innerText(), /B\.pdf.*不能添加空文件/);
    await page.getByRole('button', { name: '提交整理任务' }).click();
    assert.deepEqual(submitted.files, ['/local/A.pdf', '/local/C.pdf']);
    failUpload = false;
    await page.locator('#upload-issues button').click();
    await page.waitForFunction(() => document.querySelectorAll('[data-pending-path]').length === 3);
    assert.deepEqual(uploads, ['A.pdf', 'B.pdf', 'C.pdf', 'B.pdf']);
    assert.equal(await page.locator('#upload-issues').isVisible(), false);
    const all = page.locator('#pending-select-all');
    await page.locator('[data-pending-path]').first().uncheck();
    assert.deepEqual(await all.evaluate(node => [node.checked, node.indeterminate]), [false, true]);
    await all.press('Space');
    assert.deepEqual(await all.evaluate(node => [node.checked, node.indeterminate]), [true, false]);
    await all.press('Space');
    assert.deepEqual(await all.evaluate(node => [node.checked, node.indeterminate]), [false, false]);
    assert.match(await page.locator('#build-scope-summary').innerText(), /待导入文件 0 份/);

    await page.getByRole('button', { name: '练习与解析' }).click();
    const answer = page.getByRole('textbox', { name: '我的作答' });
    const select = page.locator('#course-select');
    async function switchTo(cid) {
      await select.selectOption(cid);
      await answer.waitFor();
    }
    await answer.fill('draft A');
    await switchTo('B'); assert.equal(await answer.inputValue(), '');
    await answer.fill('draft B');
    await switchTo('A'); assert.equal(await answer.inputValue(), 'draft A');
    await switchTo('B'); assert.equal(await answer.inputValue(), 'draft B');
    await page.getByRole('button', { name: '提交作答' }).click();
    await page.waitForFunction(() => document.querySelector('.answer-dropdown')?.open);
    assert.equal(answers, 1);
    versions.A = '2';
    await switchTo('A'); assert.equal(await answer.inputValue(), '');
    await switchTo('B'); assert.equal(await answer.inputValue(), '');
    reviewProbe = true;
    attempts.A.push({ question_id: 'same', reference_version: '2', result: 'wrong' },
      { question_id: 'sibling', reference_version: '2', result: 'correct', independent: false, used_hint: true },
      { question_id: 'sibling', reference_version: '1', result: 'correct', independent: true });
    async function checkOutstanding(cid, expected) {
      await select.selectOption(cid);
      const filter = page.locator('#practice-status-filter');
      await filter.selectOption('outstanding');
      assert.deepEqual(await page.locator('[data-practice-question]').evaluateAll(
        cards => cards.map(card => card.dataset.practiceQuestion)), expected);
    }
    await checkOutstanding('A', ['same']);
    await checkOutstanding('B', []);
    attempts.A.push({ question_id: 'sibling', reference_version: '2', result: 'correct', independent: true });
    await checkOutstanding('A', []);
    assert.deepEqual(errors, []);
    console.log('Passed: incremental focused progress, upload/retry, tri-state selection, versioned drafts, and independent practice across linked questions.');
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
