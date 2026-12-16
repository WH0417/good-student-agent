"""Exercise workspace-only model routing using a fake CLI and temporary Codex home."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from good_student import model_policy as policy
from good_student.consents import ConsentManager
from good_student.packages import PackageManager
from good_student.runner import AutoRunner
from good_student.storage import Store, atomic_json
from good_student.workbench import create_app
from tests.test_runner import _Child


class ModelPolicyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / 'host'
        self.home.mkdir()
        self.global_file = self.home / 'config.toml'
        self.global_file.write_bytes(b'model = "other"\n')
        atomic_json(self.home / 'models_cache.json', {'models': [
            {'slug': name, 'visibility': 'list', 'supported_reasoning_levels': [
                {'effort': level} for level in choices]} for name, choices in [
                    ('gpt-6.2-sol', ('low', 'high', 'ultra')), ('model-lite', ('low', 'medium'))]]})
        env = patch.dict(os.environ, CODEX_HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        app = create_app(self.root / 'data', 'secret', test_mode=True)
        self.client = TestClient(app, headers={'X-Session-Token': 'secret'})
        self.addCleanup(self.client.close)
        self.service = app.state.service
        self.store = self.service.store
        self.runner = AutoRunner(self.service, executable='fake-codex')
        self.cid = self.store.create('课堂', 'high')['course']['id']
        path = self.root / 'lesson.md'
        path.write_text('# 线性表\n线性表与顺序表。', encoding='utf-8')
        self.sid = self.service.import_material(self.cid, path, 'material')['source']['id']
        self.url = '/api/model-settings'

    def tearDown(self):
        self.assertEqual(self.global_file.read_bytes(), b'model = "other"\n')

    def create_job(self, kind, request=''):
        job = self.runner.jobs.create(self.cid, [self.sid], kind=kind, request=request)
        ConsentManager(self.service).grant(self.cid, job['id'])
        return job

    def test_scope_and_validation(self):
        info = self.client.get(self.url).json()['data']
        settings = info['settings']
        self.assertEqual(info['models']['model-lite'], ['low', 'medium'])
        self.assertEqual(settings['profiles']['organize']['effort'], 'low')
        self.assertEqual(settings['profiles']['slides']['effort'], 'ultra')
        self.assertEqual(settings['profiles']['analysis']['effort'], 'ultra')
        settings['mode'] = 'fixed'
        settings['profiles']['fixed'] = {'model': 'model-lite', 'effort': 'medium'}
        self.assertEqual(self.client.post(self.url, json=settings, headers={'X-Session-Token': 'bad'}).status_code, 401)
        self.assertEqual(self.client.post(self.url, json=settings).status_code, 200)
        self.assertEqual(policy.load(Store(self.store.root)), settings)
        self.assertEqual(policy.load(Store(self.root / 'other')), info['defaults'])
        for profile in [{'model': 'model-lite', 'effort': 'ultra'},
                        {'model': '--config', 'effort': 'low'},
                        {'model': 'model-lite', 'effort': 'low', 'arguments': ['--profile']},
                        {'model': 'model-lite', 'effort': 'high" --config'}]:
            settings['profiles']['fixed'] = profile
            self.assertEqual(self.client.post(self.url, json=settings).status_code, 400)
        selected = policy.choose(policy.load(self.store), 'slides')
        self.assertEqual(policy.cli_options(selected), ['--model', 'model-lite', '-c', 'model_reasoning_effort="medium"'])

    def test_selects_by_complexity_not_source_count_or_course_mode(self):
        self.assertEqual(policy.role({'kind': 'question', 'request': '提取标题并整理目录'}), 'organize')
        self.assertEqual(policy.role({'kind': 'slide_explain'}), 'slides')
        for kind in ['code_lesson', 'paper', 'challenge', 'review', 'question', 'build']:
            self.assertEqual(policy.role({'kind': kind, 'request': '请简单总结解题方法'}), 'analysis')
        job = self.create_job('build')
        cfg = policy.load(self.store)
        self.assertTrue(policy.plan_separately(self.store, job, cfg))
        for settings in ({'classroom_enabled': True}, {'exam_source_ids': [self.sid]}, {'exam_exclusions': '第2章'}):
            self.assertFalse(policy.plan_separately(self.store, dict(job, settings=settings), cfg))
        self.assertFalse(policy.plan_separately(self.store, dict(job, package_id='saved'), cfg))
        self.assertFalse(policy.plan_separately(self.store, job, dict(cfg, mode='fixed')))

    def test_framework_presets_and_consent_are_isolated(self):
        job = self.create_job('question', '请简要总结')
        permissions = ConsentManager(self.service)
        # Previously issued grants did not carry a framework.
        old = permissions._read()
        old[self.cid].pop('framework')
        atomic_json(permissions.path, old)
        self.assertTrue(permissions.check(job))
        info = self.client.get(self.url).json()['data']
        self.assertEqual(set(info['frameworks']), {'codex', 'claude', 'dsh'})
        cfg = info['frameworks']['claude']['settings']
        self.assertEqual(cfg['profiles']['organize'], {'model': 'sonnet', 'effort': 'low'})
        cfg['profiles']['slides']['model'] = 'sonnet'
        self.assertEqual(self.client.post(self.url, json=cfg).status_code, 200)
        self.assertFalse(permissions.check(job))
        self.assertEqual(permissions.annotate(job)['authorization']['framework'], 'claude')
        grant = {'course_id': self.cid, 'job_id': job['id'], 'allow': True}
        for stale in [grant, dict(grant, framework='codex')]:
            self.assertEqual(self.client.post('/api/consent', json=stale).status_code, 400)
        grant.update(framework='claude')
        self.assertEqual(self.client.post('/api/consent', json=grant).status_code, 200)
        self.assertTrue(permissions.check(job))
        self.assertFalse(permissions.check(job, 'codex'))
        self.assertEqual(self.client.post(self.url, json=info['frameworks']['dsh']['settings']).status_code, 200)
        self.assertFalse(permissions.check(job))
        self.assertEqual(self.client.post('/api/consent', json=grant).status_code, 400)
        current = self.client.get(self.url).json()['data']
        self.assertEqual(current['settings']['framework'], 'dsh')
        self.assertEqual(current['frameworks']['claude']['settings'], cfg)
        for name in ['fake', '--config', '../../codex', [], None]:
            self.assertEqual(self.client.post(self.url, json=dict(cfg, framework=name)).status_code, 400)
        self.assertEqual(self.client.post(self.url, json=dict(cfg, framework='dsh')).status_code, 400)

    def test_no_codex_fallback_and_non_codex_summary(self):
        job = self.create_job('question', '整理目录')
        policy.save(self.store, policy.describe(self.store)['frameworks']['claude']['defaults'])
        with patch('good_student.agent_backends.locate', return_value=[]), \
                patch('good_student.runner.subprocess.Popen') as child:
            self.runner.run_job(job)
            self.assertFalse(self.runner.probe())
            child.assert_not_called()
            self.assertIn('Claude Code', self.runner.snapshot()['message'])
        self.assertEqual(self.runner.jobs.read(self.cid, job['id'])['status'], 'queued')
        with patch('good_student.agent_backends.locate', return_value=['fake-claude']), \
                patch('good_student.runner.subprocess.run') as probe:
            probe.return_value.returncode = 0
            self.assertTrue(self.runner.probe())
            self.assertEqual(probe.call_args.args[0], ['fake-claude', '--version'])
        self.assertIsNone(self.runner._pending())
        ConsentManager(self.service).grant(self.cid, job['id'], 'claude')
        self.assertEqual(self.runner._pending()['id'], job['id'])
        with patch('good_student.runner.subprocess.Popen', return_value=_Child(code=1)) as child:
            self.runner.run_job(job)
        argv = child.call_args.args[0]
        self.assertEqual(argv[:6], ['fake-claude', '-p', '--model', 'sonnet', '--effort', 'low'])
        self.assertNotIn('整理目录', ' '.join(argv))
        self.assertEqual(Path(child.call_args.kwargs['cwd']), self.store.root.parent)
        saved = self.runner.jobs.read(self.cid, job['id'])
        self.assertEqual(saved['model_runs'][0]['framework'], 'claude')
        self.assertEqual(saved['status'], 'failed')
        self.assertIn('Claude Code', saved['error'])

    def test_legacy_preferences_are_migrated_and_corrupt_settings_block_dispatch(self):
        job = self.create_job('question', '整理目录')
        old = policy.load(self.store)
        old.pop('framework')
        old['mode'] = 'fixed'
        path = self.store.root / '.workbench/model-settings.json'
        atomic_json(path, old)
        self.assertEqual(policy.load(self.store), dict(old, framework='codex'))
        policy.save(self.store, policy.describe(self.store)['frameworks']['dsh']['defaults'])
        self.assertEqual(policy.describe(self.store)['frameworks']['codex']['settings']['mode'], 'fixed')
        atomic_json(path, {'active': 'unknown', 'presets': {}})
        with patch('good_student.runner.subprocess.Popen') as child:
            with self.assertRaises(ValueError):
                self.runner.run_job(job)
            child.assert_not_called()
        self.assertFalse(ConsentManager(self.service).describe(self.cid)['allowed'])
        self.assertTrue(self.client.get(self.url).json()['data']['warning'])
        self.assertEqual(self.client.get('/api/course', params={'course_id': self.cid}).status_code, 200)

    def test_two_stages_freeze_settings_and_new_job_uses_changed_settings(self):
        job = self.create_job('build')
        cfg = policy.load(self.store)
        cfg['profiles']['organize']['model'] = 'model-lite'
        policy.save(self.store, cfg)
        calls = []

        def start(command, **kwargs):
            calls.append((command[command.index('--model') + 1], command[command.index('-c') + 1]))
            if len(calls) != 1:
                return _Child(code=1)

            def save_plan(prompt):
                self.assertIn('package-create', prompt)
                current = self.runner.jobs._load(self.cid, job['id'])
                with self.runner.jobs.owned_commit(self.cid, job['id'], current['lease_token']) as owned:
                    manifest = PackageManager(self.service).create(self.cid, owned, [
                        {'id': 'chapter1', 'title': '线性表', 'source_ids': [self.sid]}])
                    owned['package_id'] = manifest['id']
                cfg['mode'] = 'fixed'
                cfg['profiles']['fixed'] = {'model': 'model-lite', 'effort': 'medium'}
                policy.save(self.store, cfg)
            return _Child(save_plan)

        with patch('good_student.runner.subprocess.Popen', side_effect=start):
            self.runner.run_job(job)
            saved = self.runner.jobs.read(self.cid, job['id'])
            self.assertTrue(saved['package_id'])
            self.assertEqual([row['role'] for row in saved['model_runs']], ['organize', 'analysis'])
            self.runner.run_job(self.create_job('question', '请解释第一题'))
        self.assertEqual(calls, [
            ('model-lite', 'model_reasoning_effort="low"'),
            ('gpt-6.2-sol', 'model_reasoning_effort="ultra"'),
            ('model-lite', 'model_reasoning_effort="medium"')])
