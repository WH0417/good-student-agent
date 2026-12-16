"""Exercise the browser-only progress adapter with no course files or HTTP server."""
from pathlib import Path
import shutil
import subprocess
import unittest


SETUP = r"""
const assert = require('node:assert/strict');
const storage = new Map();
global.window = {localStorage: {
  getItem(key) { return storage.get(key) ?? null; },
  setItem(key, value) { storage.set(key, value); },
}};
require('./web/offline-progress.js');
const create = window.OfflineProgress.create;
const choice = {id: 'q', type: 'choice', options: ['A. Foo', 'B. Bar'], answer: '参考答案：（B）',
                reference_version: 'v1', explanation: 'look here', topic_ids: ['topic1']};
function sample() {
  return {
    course: {id: 'course', mode: 'high'},
    package: {manifest: {id: 'package', chapters: [{id: 'c1'}]},
              chapters: [{id: 'c1', questions: [{id: 'c', type: 'true_false', answer: '正确。'}]}],
              practice: [choice]},
    original_questions: [{id: 'q', answer: 'A'}, {id: 'q2', type: 'fill_blank', answer: '1/2'}],
    paper: {id: 'test', questions: [{...choice, answer: 'A', reference_version: 'v2'}]},
  };
}
const answer = (adapter, response, other = {}) => adapter.handle('/api/answer', {question_id: 'q', response, ...other});
"""


@unittest.skipUnless(shutil.which('node'), 'Node is required to test the offline progress adapter')
class OfflineProgressTest(unittest.TestCase):
    def run_script(self, script):
        result = subprocess.run([shutil.which('node'), '-'], cwd=Path(__file__).resolve().parents[1],
                                input=SETUP + script, encoding='utf-8', capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_private_local_state_and_reloads(self):
        self.run_script(r"""
const data = sample();
data.attempts = [{response: 'private sender response'}];
data.question_views = {q: {answer_viewed: true}};
data.workbench = {last_chapter: 'private chapter'};
let adapter = create(data, 'key');
const before = adapter.apply();
assert.deepEqual(before.attempts, []);
assert.equal(before.workbench.last_chapter, undefined);
assert.equal(adapter.handle('/api/jobs'), undefined);
adapter.handle('/api/mode', {mode: 'pass'});
adapter.handle('/api/progress', {chapter_id: 'c1', status: 'self_assessed'});
const first = answer(adapter, 'B', {package_id: 'package', reference_version: 'v1'});
assert.equal(first.result, 'right');
assert.equal(first.independent, true);
assert.equal(first.reference.explanation, 'look here');
assert.equal(first.reference.answer, choice.answer);
const after = adapter.apply();
assert.notEqual(before, after);
assert.notEqual(before.content_version, after.content_version);
assert.equal(before.attempts.length, 0);
assert.equal(after.attempts.length, 1);
assert.equal(after.progress.topic1.status, 'practice_passed');
assert.equal(data.workbench.reading.c1.status, 'self_assessed');
assert(!storage.get('key').includes('private'));
assert(!storage.get('key').includes('look here'));
adapter = create(sample(), 'key');
const restored = adapter.apply();
assert.equal(restored.course.mode, 'pass');
assert.equal(restored.workbench.last_chapter, 'c1');
assert.equal(restored.workbench.reading.c1.status, 'self_assessed');
assert.equal(restored.attempts[0].response, 'B');
assert.equal(restored.question_views.q.versions.v1.answer_viewed, true);
assert.equal(answer(adapter, 'B').independent, false);
assert.equal(answer(adapter, 'A').result, 'wrong');
assert.equal(adapter.apply().progress.topic1.status, 'needs_review');
assert.equal(create(sample(), 'other').apply().attempts.length, 0);
const different = sample();
different.package.manifest.id = 'another package';
assert.equal(create(different, 'key').apply().attempts.length, 0);
""")

    def test_reveal_and_paper_version(self):
        self.run_script(r"""
const adapter = create(sample());
assert.equal(adapter.handle('/api/reveal', {question_id: 'q'}).answer, choice.answer);
assert.equal(adapter.apply().attempts.length, 0);
assert.equal(answer(adapter, 'B').independent, false);
const attempt = answer(adapter, 'A', {paper_id: 'test', reference_version: 'v2'});
assert.equal(attempt.reference_paper_id, 'test');
assert.equal(attempt.independent, true);
assert.equal(attempt.result, 'right');
assert.equal(answer(adapter, 'A', {paper_id: 'test'}).independent, false);
assert.equal(answer(adapter, '正确', {question_id: 'c', used_hint: true}).independent, false);
assert.equal(answer(adapter, '错误', {question_id: 'c'}).result, 'wrong');
assert.equal(answer(adapter, '50%', {question_id: 'q2'}).result, 'right');
assert.equal(answer(adapter, '.5000000000000000001', {question_id: 'q2'}).result, 'wrong');
assert.equal(answer(adapter, '无', {question_id: 'q2'}).result, 'unsure');
for (const invalid of [{reference_version: 'old'}, {question_id: 'other'}, {paper_id: 'other'},
                       {package_id: 'other'}, {course_id: 'other'}]) {
  assert.throws(() => answer(adapter, 'A', invalid));
}
assert.throws(() => answer(adapter, '  '));
assert.throws(() => adapter.handle('/api/progress', {chapter_id: 'c1', status: 'practice_passed'}));
""")

    def test_manual_review_and_unavailable_storage(self):
        self.run_script(r"""
for (const q of [{type: 'subjective', answer: '42', options: []},
                 {type: 'fill_blank', code_type: 'program', answer: '42', options: []},
                 {answer_status: 'needs_review'}, {answer_basis: 'insufficient_material'},
                 {answer: 'A、B'}, {answer: 'A and B'}, {answer: 'AB'}, {answer: 'D'},
                 {answer: null}]) {
  const course = sample();
  course.package.practice = [{...choice, ...q}];
  const result = answer(create(course), q.options ? '42' : 'B');
  assert.equal(result.result, 'unsure', JSON.stringify(q));
  assert.equal(result.reference.explanation, 'look here');
}
storage.set('bad', 'unparseable');
const full = create(sample(), 'bad');
window.localStorage.setItem = () => { throw Error('quota exceeded'); };
assert.equal(answer(full, 'B').result, 'right');
assert.equal(full.persistent, false);
assert.equal(full.apply().attempts.length, 1);
Object.defineProperty(window, 'localStorage', {get() {throw Error('storage disabled');}});
const blocked = create(sample());
assert.equal(blocked.persistent, false);
assert.equal(answer(blocked, 'A').result, 'wrong');
assert.equal(blocked.apply().attempts[0].response, 'A');
""")
