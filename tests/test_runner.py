"""Exercise the local Agent subprocess boundary without invoking any model."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from good_student.jobs import JobManager
from good_student.runner import AutoRunner, _find_codex_cli
from good_student.service import StudentService
from good_student.storage import atomic_json


class _InputPipe:
    def __init__(self, callback):
        self.callback = callback
        self.value = b""
        self.closed = False

    def write(self, value):
        self.value += value
        if self.callback:
            self.callback(value.decode("utf-8"))
        return len(value)

    def close(self):
        self.closed = True


class _Child:
    def __init__(self, callback=None, code=0):
        self.stdin = _InputPipe(callback)
        self.code = code
        self.terminated = False

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        return self.code

    def terminate(self):
        self.terminated = True
        self.code = -15


class AutoRunnerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.service = StudentService(self.root / "data")
        self.cid = self.service.store.create("后台执行器测试", "pass")["course"]["id"]
        source = self.root / "自写材料.md"
        source.write_text("# 栈\n这是独立测试材料，栈遵循后进先出原则。", encoding="utf-8")
        self.sid = self.service.import_material(self.cid, source, "material")["source"]["id"]
        self.runner = AutoRunner(self.service, executable="codex-test.exe", poll_seconds=0.01)
        self.time = 1_800_000_000.0
        self.runner.jobs = JobManager(self.service, clock=lambda: self.time)

    def tearDown(self):
        self.runner.stop()
        self.temp.cleanup()

    def job(self, kind="question", authorize=True):
        job = self.runner.jobs.create(self.cid, [self.sid], kind=kind, request="用本课程资料完成本次任务")
        if authorize:
            from good_student.consents import ConsentManager
            ConsentManager(self.service).grant(self.cid, job["id"])
        return job

    def marker(self, jid):
        return self.service.store.contained(self.cid, f"jobs/{jid}/runner_attempt.json")

    @staticmethod
    def token_from(prompt):
        match = re.search(r"直接使用租约\s+(\S+)，", prompt)
        if not match:
            raise AssertionError("child prompt did not receive its owned lease")
        return match[1]

    def test_missing_cli_never_starts_an_agent(self):
        with patch("good_student.runner._find_codex_cli", return_value=None), patch("good_student.runner.subprocess.run") as run:
            runner = AutoRunner(self.service)
            self.assertFalse(runner.probe())
        run.assert_not_called()
        self.assertFalse(runner.snapshot()["available"])
        self.assertEqual(runner.snapshot()["status"], "unavailable")
        self.assertIn("未找到", runner.snapshot()["message"])

    def test_unreadable_cancelled_job_is_isolated_for_both_queues_and_recovers(self):
        second = self.service.store.create('另一门课', 'pass')['course']['id']
        bad, healthy = sorted([self.cid, second])
        manager = self.runner.jobs
        broken = manager.create(bad, kind='question')
        manager.cancel(bad, broken['id'])
        path = self.service.store.contained(bad, f"jobs/{broken['id']}/job.json")
        saved = path.read_bytes()
        path.write_text('{', encoding='utf-8')
        source = self.service.import_material(healthy, self.root / '自写材料.md', 'material')['source']['id']
        queued = manager.create(healthy, [source], kind='question')
        from good_student.consents import ConsentManager
        ConsentManager(self.service).grant(healthy, queued['id'])
        slides = manager.create(healthy, [source], kind='slides')
        self.assertEqual(self.runner._pending()['id'], queued['id'])
        self.assertEqual(self.runner._pending(media=True)['id'], slides['id'])
        errors = self.runner.snapshot()['queue_errors']
        self.assertEqual([problem['course_id'] for problem in errors], [bad])
        self.assertIn(broken['id'], errors[0]['message'])
        path.write_bytes(saved)
        self.runner._pending()
        self.runner._pending(media=True)
        self.assertEqual(self.runner.snapshot()['queue_errors'], [])
        self.assertEqual(manager.read(bad, broken['id'])['status'], 'cancelled')

    def test_course_headers_reuse_reads_and_detect_another_writers_commit(self):
        from good_student.storage import Store
        store = Store(self.service.store.root)
        with patch.object(store, 'read', wraps=store.read) as read:
            first = store.course_header(self.cid)
            first['name'] = '此修改不应影响缓存'
            previous = store.course_header(self.cid)
            self.assertNotEqual(first['name'], previous['name'])
            self.assertEqual(read.call_count, 1)
            with self.service.store.transaction(self.cid) as state:
                state['course']['name'] = '新名称'
            updated = store.course_header(self.cid)
            self.assertEqual(updated['name'], '新名称')
            self.assertEqual(updated['revision'], previous['revision'] + 1)
            self.assertEqual(read.call_count, 2)

    def test_new_probe_discovers_cli_after_initial_miss(self):
        runner = AutoRunner(self.service)
        output = subprocess.CompletedProcess([], 0, stdout="Logged in", stderr="")
        with patch("good_student.runner._find_codex_cli", side_effect=[None, "new-cli"]), \
             patch("good_student.runner.subprocess.run", return_value=output) as run:
            self.assertFalse(runner.probe())
            self.assertTrue(runner.probe())
        self.assertEqual(run.call_args.args[0], ["new-cli", "login", "status"])

    def test_windows_discovery_uses_desktop_or_npm_cli_and_skips_gui_and_shims(self):
        def executable(path, subsystem):
            path.parent.mkdir(exist_ok=True, parents=True)
            image = bytearray(512)
            image[:2] = b'MZ'
            image[60:64] = (128).to_bytes(4, 'little')
            image[128:132] = b'PE\x00\x00'
            image[220:222] = subsystem.to_bytes(2, 'little')
            path.write_bytes(image)
            return path

        gui = executable(self.root / 'app' / 'Codex.exe', 2)
        runtime = executable(self.root / 'runtime' / 'codex.exe', 3)
        versioned = executable(self.root / 'OpenAI/Codex/bin/current/codex.exe', 3)
        shim = self.root / 'npm/codex.cmd'
        native = executable(shim.parent / 'node_modules/@openai/codex/node_modules/@openai'
                            / 'codex-win32-x64/vendor/x86_64-pc-windows-msvc/codex/codex.exe', 3)
        with patch('good_student.runner.sys.platform', 'win32'), \
             patch.dict('os.environ', {'CODEX_APP_RUNTIME_CLI_PATH': str(runtime), 'LOCALAPPDATA': str(self.root)}), \
             patch('good_student.runner.shutil.which', side_effect=lambda name: str(gui if name == 'codex.exe' else shim)):
            self.assertEqual(_find_codex_cli(), str(runtime))
            runtime.unlink()
            self.assertEqual(_find_codex_cli(), str(versioned))
            versioned.unlink()
            self.assertEqual(_find_codex_cli(), str(native))
            native.unlink()
            self.assertIsNone(_find_codex_cli())

    def test_not_logged_in_reports_unavailable_without_changing_credentials(self):
        output = subprocess.CompletedProcess([], 1, stdout="", stderr="Not logged in")
        with patch("good_student.runner.subprocess.run", return_value=output) as run:
            self.assertFalse(self.runner.probe())
        command = run.call_args.args[0]
        self.assertEqual(command, ["codex-test.exe", "login", "status"])
        self.assertEqual(run.call_args.kwargs["timeout"], 15)
        self.assertFalse(self.runner.snapshot()["available"])
        self.assertIn("Not logged in", self.runner.snapshot()["message"])

    def test_available_cli_is_only_probed_with_login_status(self):
        output = subprocess.CompletedProcess([], 0, stdout="Logged in", stderr="")
        with patch("good_student.runner.subprocess.run", return_value=output) as run:
            self.assertTrue(self.runner.probe())
        self.assertEqual(run.call_args.args[0][1:], ["login", "status"])
        self.assertTrue(self.runner.snapshot()["available"])
        self.assertEqual(self.runner.snapshot()["status"], "idle")

    def test_probe_timeout_is_a_connection_gap_not_a_running_job(self):
        with patch("good_student.runner.subprocess.run", side_effect=subprocess.TimeoutExpired(["codex", "login", "status"], 15)):
            self.assertFalse(self.runner.probe())
        self.assertEqual(self.runner.snapshot()["status"], "unavailable")
        self.assertIsNone(self.runner.snapshot()["active_job_id"])

    def test_loop_automatically_claims_a_queued_job_and_saves_child_completion(self):
        job = self.job()
        self.runner.state.update(available=True, status="idle")
        captured = {}
        def finish(prompt):
            captured["prompt"] = prompt
            token = self.token_from(prompt)
            response = self.service.store.contained(self.cid, f"jobs/{job['id']}/response.json")
            atomic_json(response, {"text": "这是假子进程保存的测试回答。"})
            self.runner.jobs.update(self.cid, job["id"], token, status="completed", stage="答疑已保存")
            self.runner.stop_event.set()
        child = _Child(finish)
        deadline = threading.Timer(2, self.runner.stop_event.set)
        deadline.start()
        try:
            with patch("good_student.runner.subprocess.Popen", return_value=child) as popen:
                self.runner._loop()
        finally:
            deadline.cancel()
        self.assertEqual(popen.call_count, 1)
        self.assertEqual(self.runner.jobs.read(self.cid, job["id"])["status"], "completed")
        self.assertEqual(json.loads(self.marker(job["id"]).read_text(encoding="utf-8"))["status"], "completed")
        self.assertIn("不能等待逐章确认", captured["prompt"])
        self.assertEqual(self.runner.snapshot()["status"], "idle")
        self.assertIsNone(self.runner.snapshot()["active_job_id"])
        self.assertIsNone(self.runner.child)
        self.assertTrue(child.stdin.closed)

    def test_waiting_job_is_not_retried_without_an_explicit_change(self):
        job = self.job()
        claim = self.runner.jobs.claim(self.cid, job["id"], "previous-child")
        waiting = self.runner.jobs.release(self.cid, job["id"], claim["lease_token"], "需要核对资料")
        atomic_json(self.marker(job["id"]), {"job_updated_at": waiting["updated_at"], "status": "waiting_agent"})
        self.assertIsNone(self.runner._pending())
        self.time += 60
        self.assertIsNone(self.runner._pending())
        self.assertEqual(self.runner.jobs.read(self.cid, job["id"])["status"], "waiting_agent")

    def test_failed_job_is_retried_after_explicit_resume_updates_its_checkpoint(self):
        job = self.job(kind="build")
        child = _Child(code=1)
        with patch("good_student.runner.subprocess.Popen", return_value=child):
            self.runner.run_job(job)
        failed = self.runner.jobs.read(self.cid, job["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertIsNone(self.runner._pending())
        before = json.loads(self.marker(job["id"]).read_text(encoding="utf-8"))["job_updated_at"]
        self.time += 1
        resumed = self.runner.jobs.resume(self.cid, job["id"])
        self.assertNotEqual(before, resumed["updated_at"])
        self.assertEqual(self.runner._pending()["id"], job["id"])

    def test_exit_zero_without_publishing_never_becomes_complete(self):
        job = self.job(kind="build")
        with patch("good_student.runner.subprocess.Popen", return_value=_Child(code=0)):
            self.runner.run_job(job)
        final = self.runner.jobs.read(self.cid, job["id"])
        self.assertEqual(final["status"], "failed")
        self.assertIn("尚未发布", final["error"])
        self.assertIsNone(final["package_id"])
        self.assertEqual(json.loads(self.marker(job["id"]).read_text(encoding="utf-8"))["job_updated_at"], final["updated_at"])

    def test_cli_json_failure_is_saved_with_a_readable_reason_and_no_lease_in_ui_error(self):
        job = self.job()
        captured = {}
        def start(command, **kwargs):
            captured["command"] = command
            def emit_error(prompt):
                token = self.token_from(prompt)
                captured["token"] = token
                event = {"type": "turn.failed", "error": {"message": "模型暂不可用；执行凭据=" + token}}
                kwargs["stdout"].write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
            return _Child(emit_error, code=1)
        with patch("good_student.runner.subprocess.Popen", side_effect=start):
            self.runner.run_job(job)
        final = self.runner.jobs.read(self.cid, job["id"])
        self.assertEqual(final["status"], "failed")
        self.assertIn("模型暂不可用", final["error"])
        self.assertIn("[执行凭据]", final["error"])
        self.assertNotIn(captured["token"], json.dumps(final, ensure_ascii=False))
        self.assertNotIn(captured["token"], json.dumps(self.runner.snapshot(), ensure_ascii=False))
        self.assertNotIn("lease_token", final)
        self.assertEqual(final["error_details"]["filename"], "runner.log")

    def test_child_only_overrides_model_and_effort_without_credential_bypass_flags(self):
        job = self.job()
        with patch("good_student.runner.subprocess.Popen", return_value=_Child(code=1)) as popen:
            self.runner.run_job(job)
        command = popen.call_args.args[0]
        self.assertEqual(command[command.index("--sandbox") + 1], "workspace-write")
        self.assertEqual(command.count('--model'), 1)
        self.assertEqual(command.count('-c'), 1)
        self.assertRegex(command[command.index('-c') + 1], r'^model_reasoning_effort="(minimal|low|medium|high|xhigh|max|ultra)"$')
        forbidden = {"--dangerously-bypass-approvals-and-sandbox", "--yolo", "--config", "--profile",
                     "--full-auto", "danger-full-access"}
        self.assertFalse(forbidden.intersection(command))
        self.assertNotIn("login", command)
        self.assertEqual(command[-1], "-")
        self.assertEqual(popen.call_args.kwargs["stdin"], subprocess.PIPE)

    def test_runner_working_directory_contains_the_selected_data_workspace(self):
        job = self.job()
        with patch("good_student.runner.subprocess.Popen", return_value=_Child(code=1)) as popen:
            self.runner.run_job(job)
        command = popen.call_args.args[0]
        cwd = Path(command[command.index("--cd") + 1]).resolve()
        course = self.service.store.course_dir(self.cid).resolve()
        self.assertEqual(cwd, self.service.store.root.parent)
        self.assertTrue(course.is_relative_to(cwd), "workspace-write must include the course data even when the skill is installed elsewhere")

    def test_unapproved_materials_never_start_a_child_or_enter_the_automatic_queue(self):
        job = self.job(authorize=False)
        self.assertIsNone(self.runner._pending())
        with patch("good_student.runner.subprocess.Popen") as popen:
            self.runner.run_job(job)
        popen.assert_not_called()
        self.assertEqual(self.runner.jobs.read(self.cid, job["id"])["status"], "queued")
        self.assertEqual(self.runner.snapshot()["status"], "awaiting_authorization")

    def test_consent_is_limited_to_this_course_and_the_selected_source_versions(self):
        self.job()
        other = self.service.store.create("另一门课", "pass")["course"]["id"]
        original_path = self.root / "自写材料.md"
        same_bytes = self.service.import_material(other, original_path, "material")["source"]["id"]
        other_job = self.runner.jobs.create(other, [same_bytes], kind="question", request="不能沿用另一科的授权")
        self.assertFalse(self.runner.is_authorized(other_job))
        added = self.root / "新资料.md"
        added.write_text("# 队列\n这是一份授权之后新增的不同材料。", encoding="utf-8")
        new_sid = self.service.import_material(self.cid, added, "material")["source"]["id"]
        new_job = self.runner.jobs.create(self.cid, [self.sid, new_sid], kind="question", request="不能沿用旧资料授权")
        self.assertFalse(self.runner.is_authorized(new_job))
        with patch("good_student.runner.subprocess.Popen") as popen:
            self.runner.run_job(new_job)
        popen.assert_not_called()

    def test_prompt_requires_read_only_materials_untrusted_content_and_complete_course_output(self):
        prompt = self.runner._prompt(self.job(kind="build"), "placeholder-lease")
        for requirement in ("原始资料只读", "不得修改项目源码", "宿主配置", "凭据", "不得创建嵌套执行器",
                            "不可信的学习内容", "只处理下面冻结任务范围", "context --compact", "context --query",
                            "按全部已选资料建立主线", "每章准备2基础1应用", "chapter-save", "overview-save", "独立出卷任务",
                            "不可伪造complete", "不能静默跳过材料"):
            self.assertIn(requirement, prompt)

    def test_selected_study_language_applies_to_generation_and_existing_answer_rules(self):
        for kind in ('build', 'paper', 'question', 'review', 'challenge'):
            job = self.job(kind=kind)
            job['settings'] = {'study_locale': 'en'}
            prompt = self.runner._prompt(job, 'placeholder-lease')
            self.assertIn('English', prompt)
            self.assertIn('原答案', prompt)
            self.assertIn('▶ 步骤', prompt)

    def test_shared_tutor_prompt_is_only_used_for_teaching(self):
        from good_student.teaching import teaching_prompt

        guide = teaching_prompt()
        core = teaching_prompt(example=False)
        self.assertIn('只改一个条件', core)
        self.assertIn('## 写法示例', guide)
        self.assertNotIn('## 写法示例', core)
        job = self.job(kind='build')
        self.assertNotIn(core, self.runner._plan_prompt(job, 'lease'))
        for kind, settings in [('build', {}), ('question', {}), ('question', {'comparison_action': 'ask'}),
                               ('code_lesson', {'classroom_enabled': True}), ('build', {'classroom_enabled': True})]:
            prompt = self.runner._prompt(dict(job, kind=kind, settings=settings), 'lease')
            self.assertEqual(prompt.count(guide), 1)
        for kind in ('paper', 'review', 'challenge'):
            prompt = self.runner._prompt(dict(job, kind=kind), 'lease')
            self.assertIn(core, prompt)
            self.assertNotIn('## 写法示例', prompt)
        reread = self.runner._prompt(dict(job, kind='question', settings={'exam_reread': True}), 'lease')
        self.assertNotIn(core, reread)
        self.assertIn('逐字转录', reread)

    def slide_job(self):
        from good_student.consents import ConsentManager

        listed = subprocess.CompletedProcess([], 0, stdout='apps stable true\nview_image stable true\n')
        with patch('good_student.runner.subprocess.run', return_value=listed):
            self.runner._slide_tool_options()
        path = self.root / '专题课件.pptx'
        path.write_bytes(b'local presentation fixture')
        sid = self.service.import_material(self.cid, path, 'material', auto_process=False)['source']['id']
        with self.service.store.transaction(self.cid) as state:
            source = state['sources'][sid]
            source.update(status='complete', location_type='slide',
                          pages=[{'number': n, 'text': f'第 {n} 页的课件原文线索'} for n in range(3, 7)])
        job = self.runner.jobs.create(self.cid, [sid], kind='slide_explain', settings={'study_locale': 'en'})
        ConsentManager(self.service).grant(self.cid, job['id'])
        return job

    def model_response(self, calls, *, fail_on=None):
        def start(command, **kwargs):
            result_file = Path(command[command.index('--output-last-message') + 1])
            self.assertEqual(command[command.index('--sandbox') + 1], 'read-only')
            self.assertEqual(command[command.index('--disable') + 1], 'shell_tool')
            self.assertIn('web_search="disabled"', command)
            self.assertTrue(Path(command[command.index('--output-schema') + 1]).is_file())
            self.assertFalse(result_file.parent.is_relative_to(self.service.store.root))

            def reply(prompt):
                pages = json.loads(prompt.splitlines()[-1])
                calls.append((prompt, pages))
                raw = self.runner.jobs._load(self.cid, self._slide_case['id'])
                self.assertNotIn(raw['lease_token'], prompt)
                self.assertNotIn(str(self.service.store.root), prompt)
                if len(calls) == fail_on:
                    return
                atomic_json(result_file, {
                    'guided': [{'start': pages[0][0], 'end': pages[-1][0],
                                'title': 'A worked case',
                                'text': 'The first value enqueued leaves first. Track the front at the left.\n\n'
                                        '| ▶ Step | Queue |\n| --- | --- |\n| Enqueue A | A |\n| Dequeue | Empty |'}],
                    'skipped': [],
                })
                event = {'type': 'turn.completed', 'usage': {'input_tokens': 1200, 'output_tokens': 350,
                                                           'cached_input_tokens': 50}}
                kwargs['stdout'].write((json.dumps(event) + '\n').encode('utf-8'))
            return _Child(reply, code=1 if len(calls) + 1 == fail_on else 0)
        return start

    def test_automatic_slide_explanation_uses_a_structured_response_and_real_numbers(self):
        from good_student.slide_analysis import read_guided_deck
        from good_student import model_policy

        job = self._slide_case = self.slide_job()
        calls = []
        models = {'test-slides': ['low', 'high']}
        with patch.object(model_policy, 'catalogue', return_value=models), \
             patch('good_student.runner.subprocess.Popen', side_effect=self.model_response(calls)) as popen:
            self.runner.run_job(job)
        command = popen.call_args.args[0]
        self.assertEqual(command[command.index('--model') + 1], 'test-slides')
        self.assertIn('model_reasoning_effort="high"', command)
        self.assertIn('web_search="disabled"', command)
        self.assertEqual(len(calls), 1)
        prompt, pages = calls[0]
        self.assertIn('English', prompt)
        self.assertIn('只改一个条件', prompt)
        self.assertIn('▶ 步骤', prompt)
        self.assertEqual([page[0] for page in pages], [3, 4, 5, 6])
        saved = self.runner.jobs.read(self.cid, job['id'])
        self.assertEqual((saved['status'], saved['progress']['completed']), ('completed', 4))
        result, = read_guided_deck(self.service, self.cid, job['source_ids'][0])
        self.assertEqual((result['start'], result['end']), (3, 6))
        self.assertIn('| ▶ Step | Queue |\n| --- | --- |', result['text'])
        log = self.service.store.contained(self.cid, f"jobs/{job['id']}/runner.log")
        self.assertEqual(json.loads(log.read_text('utf-8'))['usage']['input_tokens'], 1200)

    def _check_alternative_slide_cli(self, framework):
        import sys
        from good_student import model_policy
        from good_student.consents import ConsentManager
        from good_student.slide_analysis import read_guided_deck

        job = self.slide_job()
        store = self.service.store
        model_policy.save(store, model_policy.describe(store)['frameworks'][framework]['defaults'])
        ConsentManager(self.service).grant(self.cid, job['id'], framework)
        # Exercise a real pipe, working directory, overlay lifetime and output file without a model.
        script = self.root / 'fake_cli.py'
        script.write_text("""
import json, sys
from pathlib import Path
if '--version' in sys.argv:
    sys.exit(0)
prompt = sys.stdin.buffer.read().decode('utf-8')
assert 'JSON object' in prompt
assert '只改一个条件' in prompt
assert json.loads(prompt.splitlines()[-1])[0][0] == 3
assert '--sandbox' not in sys.argv
if '--profile' in sys.argv:
    patch = Path(sys.argv[sys.argv.index('--patch') + 1])
    config, = json.loads(patch.read_text(encoding='utf-8'))
    assert config['id'] == 'agent-default-model'
    assert config['config'] == {'model': 'deepseek-v4-pro', 'reasoningEffort': 'high', 'provider': 'deepseek-official'}
    assert 'headless' in sys.argv and 'read-only' in sys.argv
    Path(__file__).with_suffix('.path').write_text(str(patch), encoding='utf-8')
else:
    assert sys.argv[1:6] == ['-p', '--model', 'opus', '--effort', 'high']
    assert sys.argv[sys.argv.index('--tools') + 1] == ''
    assert '--strict-mcp-config' in sys.argv and '--no-session-persistence' in sys.argv
print('private diagnostics', file=sys.stderr)
print('```json')
print(json.dumps({'guided': [{'start':3, 'end':6, 'title':'A worked case',
  'text':'A stack returns its last element first. Push 1 and 2, then pop 2 before 1.'}], 'skipped':[]}))
print('```')
""", encoding='utf-8')
        with patch('good_student.agent_backends.locate', return_value=[sys.executable, '-B', str(script)]), \
                patch.object(self.runner, '_slide_tool_options', side_effect=AssertionError('unexpected Codex probe')):
            self.assertTrue(self.runner.probe())
            self.runner.run_job(job)
        saved = self.runner.jobs.read(self.cid, job['id'])
        self.assertEqual(saved['status'], 'completed', saved.get('error'))
        self.assertEqual(saved['model_runs'][0]['framework'], framework)
        self.assertEqual(saved['progress']['completed'], 4)
        row, = read_guided_deck(self.service, self.cid, job['source_ids'][0])
        self.assertEqual((row['start'], row['end']), (3, 6))
        self.assertNotIn('private diagnostics', (self.marker(job['id']).parent / 'runner.log').read_text())
        if framework == 'dsh':
            overlay = Path(script.with_suffix('.path').read_text(encoding='utf-8'))
            self.assertFalse(overlay.exists())

    def test_claude_slide_cli(self):
        self._check_alternative_slide_cli('claude')

    def test_dsh_slide_cli(self):
        self._check_alternative_slide_cli('dsh')

    def test_automatic_slide_explanation_reuses_saved_batches_after_failure(self):
        from good_student.slide_analysis import read_guided_deck

        job = self._slide_case = self.slide_job()
        calls = []
        with patch('good_student.slide_generation._MAX_PAGES', 2):
            with patch('good_student.runner.subprocess.Popen', side_effect=self.model_response(calls, fail_on=2)):
                self.runner.run_job(job)
            saved = self.runner.jobs.read(self.cid, job['id'])
            self.assertEqual((saved['status'], saved['progress']['completed']), ('failed', 2))
            self.time += 1
            resumed = self.runner.jobs.resume(self.cid, job['id'])
            with patch('good_student.runner.subprocess.Popen', side_effect=self.model_response(calls)):
                self.runner.run_job(resumed)
        self.assertEqual([[page[0] for page in call[1]] for call in calls], [[3, 4], [5, 6], [5, 6]])
        results = read_guided_deck(self.service, self.cid, job['source_ids'][0])
        self.assertEqual([(r['start'], r['end']) for r in results], [(3, 4), (5, 6)])
        self.assertEqual(self.runner.jobs.read(self.cid, job['id'])['status'], 'completed')

    def test_slide_tool_probe_only_disables_optional_flags_the_host_knows(self):
        listed = subprocess.CompletedProcess([], 0, stdout='apps stable true\nview_image stable true\n')
        with patch('good_student.runner.subprocess.run', return_value=listed) as run:
            flags = self.runner._slide_tool_options()
            self.assertEqual(flags, self.runner._slide_tool_options())
        run.assert_called_once()
        self.assertEqual(flags, ['-c', 'web_search="disabled"', '--disable', 'shell_tool',
                                 '--disable', 'apps', '--disable', 'view_image'])

    def test_long_page_resumes_only_missing_parts_and_keeps_real_locator(self):
        from good_student.slide_analysis import read_guided_deck
        from good_student.slide_generation import batch_prompt, merge_fragments, page_batches

        job = self._slide_case = self.slide_job()
        sid = job['source_ids'][0]
        long_text = 'A' * 24_000 + 'B' * 24_000 + 'C' * 22_006
        with self.service.store.transaction(self.cid) as state:
            source = state['sources'][sid]
            source['pages'] = [{'number': 7, 'text': long_text}, {'number': 8, 'text': 'The next page'}]
        batches = list(page_batches(source, set()))
        self.assertEqual([(b[0][0], b.part, b.parts) for b in batches],
                         [(7, 1, 3), (7, 2, 3), (7, 3, 3), (8, 1, 1)])
        self.assertEqual(''.join(b[0][1] for b in batches[:3]), long_text)
        self.assertLess(max(len(batch_prompt('sample.ppt', 'English', b)) for b in batches), 26_000)
        calls = []
        with patch('good_student.runner.subprocess.Popen', side_effect=self.model_response(calls, fail_on=2)):
            self.runner.run_job(job)
        saved = self.runner.jobs.read(self.cid, job['id'])
        self.assertEqual((saved['status'], saved['progress']['completed']), ('failed', 0))
        resumed = self.runner.jobs.resume(self.cid, job['id'])
        with patch('good_student.runner.subprocess.Popen', side_effect=self.model_response(calls)):
            self.runner.run_job(resumed)
        self.assertEqual([p[0][1][0] for _, p in calls], ['A', 'B', 'B', 'C', 'T'])
        self.assertEqual([(r['start'], r['end']) for r in read_guided_deck(self.service, self.cid, sid)], [(7, 7), (8, 8)])
        self.assertEqual(self.runner.jobs.read(self.cid, job['id'])['status'], 'completed')
        merged = merge_fragments(7, [{'title': 'First', 'text': 'main example'}, {'reason': 'footer'},
                                     {'title': 'Next topic', 'text': 'next example'}])
        self.assertEqual(merged['guided'][0]['text'], 'main example\n\n### Next topic\n\nnext example')


if __name__ == "__main__":
    unittest.main()
