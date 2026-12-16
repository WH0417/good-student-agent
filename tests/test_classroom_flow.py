"""Exercise the real Agent lease, frozen scope, package and browser API with no network."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from good_student.classroom_flow import apply_decisions, record_usage
from good_student.consents import ConsentManager
from good_student.jobs import JobManager
from good_student.packages import PackageManager
from good_student.runner import AutoRunner
from good_student.service import StudentService
from good_student.storage import DataError
from good_student.workbench import create_app, scan_directory
from good_student.workbench_cli import dispatch, parser

try:
    from fastapi.testclient import TestClient
except ImportError:
    TestClient = None


def explain(row):
    return {'id': row['id'], 'action': 'keep', 'text': '取一个输入，先计算表达式，再返回结果。',
            'brief': '先看输入，再看返回值', 'pitfall': '不要把实参当作结果。',
            'conditions': '假设参数为整数', 'steps': [{'line': row['locator'].get('line_end', 1),
                                                      'label': '返回', 'state': '得到计算结果'}]}


class ClassroomFlowTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / 'data'
        self.service = StudentService(self.data)
        self.cid = self.service.store.create('编程课', 'pass')['course']['id']
        self.packages = PackageManager(self.service)
        self.source = self.root / 'math_lab.py'
        self.source.write_text('def twice(x):\n    return 2 * x\n\ndef triple(x):\n    return 3 * x\n', encoding='utf8')
        self.note = self.root / '豆包纪要.txt'
        self.note.write_text('今天签到码是1234。\n老师强调函数参数必考。\n参数的类型会影响运算结果，注意传入的参数类型。', encoding='utf8')
        self.jobs = JobManager(self.service)

    def command(self, cmd, *args, payload=None):
        argv = ['--data-dir', self.data, cmd, '--course', self.cid, *args]
        if payload is not None:
            path = self.root / 'current.json'
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf8')
            argv.extend(('--file', path))
        return dispatch(parser().parse_args(list(map(str, argv))))

    def submit(self, *paths):
        self.job = self.command('job-create', '--code-mode', 'full', *(a for p in paths for a in ('--file',p)))
        self.claim()
        return self.read()

    def claim(self):
        self.args = ('--job',self.job['id'])
        self.lease = self.command('claim', *self.args, '--worker','test')['lease_token']

    def send(self, cmd, payload=None, *args):
        return self.command(cmd, *self.args, '--lease',self.lease, *args, payload=payload)

    def read(self):
        return self.command('context', *self.args,'--compact')['classroom']

    def build(self, *files):
        ctx = self.submit(*files)
        self.assertFalse(ctx['incremental'])
        self.assertNotIn('1234',json.dumps(ctx))
        self.assertEqual(len(ctx['suggested_labs']),1)
        lesson = ctx['suggested_labs'][0]
        rows = ctx['reviews_needed']
        code = next(i for i in rows if i['kind']=='code')
        loc = code['locator']
        sid = code['source_id']
        self.assertNotIn('lease_token',ctx)
        self.send('classroom-save', {'reviews':[explain(i) if i['kind']=='code' else {'id':i['id']} for i in rows],
            'questions':[{'item_id':code['id'],'question':'输入整数 4，twice 返回什么？','answer':'8',
                          'explanation':'将实参代入 2 * x，返回 8。','code_type':'output'}]})
        chapter = lesson['id']
        self.send('package-create', {'chapters':[dict(lesson, title='函数的参数',source_ids=[sid],question_count=1)]})
        self.send('chapter-save', {
            'summary':'函数具有形式参数，调用时传入实参，返回表达式运算结果。',
            'explanation':'理解一个函数需要先确认输入值，然后代入表达式，最后按返回语句得到结果。用两个不同的整数代入就能看出倍数。',
            'mindmap':'flowchart TD\n A[函数] --> B[实参]',
            'pitfalls':['不要混淆形参和实参。'], 'warnings':[],
            'examples':[{'title':'代入参数','question':'输入三时取两倍得到多少？','solution':'代入表达式 2 * 3，得到整数 6。'}],
            'source_refs':[{'source_id':sid,'locator':loc}],
            'questions':[{'question':'函数 twice 取几倍？','answer':'A','options':['A. 两倍','B. 一倍'],
                          'explanation':'twice 将输入值乘以二，返回两倍。'}]}, '--chapter',chapter)
        self.send('overview-save',{'overview':'本课程从函数调用入手，比较实参和形参的区别，掌握如何推演返回结果。',
             'mindmap':'flowchart TD\n A[函数] --> B[实参]', 'comparisons':[], 'comparison_note':'只有简单的函数示例，材料不足以展开更多对比。'})
        self.send('publish')
        return self.packages.read(self.cid)

    def test_incremental_lease_resume_invalid_lines_and_no_duplicate(self):
        first = self.build(self.source)
        self.assertEqual(len(first['practice']),2)
        old = first['classroom']['items']
        consent = ConsentManager(self.service)
        consent.grant(self.cid,self.job['id'])
        self.source.write_text('def twice(x):\n    y = x + x\n    return y\n\ndef triple(x):\n    return 3 * x\n',encoding='utf8')
        ctx = self.submit(self.source,self.note)
        self.assertFalse(consent.check(self.job))
        self.assertTrue(ctx['incremental'])
        self.assertNotIn('1234',json.dumps(self.command('context',*self.args,'--source',self.job['source_ids'][-1])))
        self.assertEqual(len([r for r in ctx['reviews_needed'] if r['kind']=='code']),1)
        code = next(i for i in ctx['reviews_needed'] if i['kind']=='code')
        bad = explain(code)
        bad['steps'][0]['line'] = 999
        with self.assertRaises(DataError):
            self.send('classroom-save',{'reviews':[bad]})
        with self.assertRaises(DataError):
            self.send('publish')
        self.send('classroom-save',{'reviews':[explain(code)]})
        self.assertEqual(self.packages.read(self.cid)['manifest']['id'], first['manifest']['id'])
        self.send('release')
        self.claim()
        pending = self.read()['reviews_needed']
        self.assertTrue(pending)
        self.assertNotIn(code['id'],[i['id'] for i in pending])
        self.send('classroom-save', {'reviews':[{'id':i['id']} for i in pending]})
        updated = self.packages.read(self.cid)
        stable = next(i for i in old if i['symbol']=='triple')
        new = next(i for i in updated['classroom']['items'] if i['id']==stable['id'])
        self.assertEqual(new['steps'][0]['line'],stable['steps'][0]['line']+1)
        repeat = self.command('job-create','--file',self.source,'--file',self.note)
        consent.grant(self.cid,repeat['id'])
        runner = AutoRunner(self.service, executable='codex')
        with patch.object(runner, '_execute',side_effect=AssertionError('should not run model')):
            runner.run_job(repeat)
        self.assertEqual(self.jobs.read(self.cid,repeat['id'])['status'],'completed')
        # The browser selects all archived revisions by default on a fresh device.
        source_ids = list(self.service.store.read(self.cid)['sources'])
        scope = self.command('job-create',*(v for sid in source_ids for v in ('--source',sid)))
        self.assertEqual(scope['source_ids'], repeat['source_ids'])

    def test_resumed_recognition_rechecks_only_newly_recovered_text(self):
        ctx = self.submit(self.source, self.note)
        code = next(i for i in ctx['reviews_needed'] if i['kind']=='code')
        self.send('classroom-save', {'reviews':[explain(code)]})
        self.send('release')
        with self.service.store.transaction(self.cid) as state:
            note = next(row for row in state['sources'].values() if row['kind']=='classroom')
            note['segments'].append({'text':'函数作用域限制变量的可见范围。', 'speaker':'unknown',
                                     'locator':{'line':4,'paragraph':4}})
        self.claim()
        rows = self.read()['reviews_needed']
        self.assertTrue(any('作用域' in r['excerpt'] for r in rows))
        self.assertNotIn(code['id'], [r['id'] for r in rows])

    def test_user_scope_overrides_teacher_without_rewriting_report(self):
        report = {'items':[{'kind':'priority', 'topic':'函数参数','teacher_explicit':True}],
                  'candidates':[{'id':'a','kind':'exclude','topic':'函数参数'}]}
        view = apply_decisions(report, {'course': {'exam_exclusions': '不考函数参数'}})
        self.assertEqual(view['items'], [])
        self.assertEqual(view['candidates'], [])
        self.assertEqual(view['excluded_topics'], ['函数参数'])
        self.assertEqual(len(report['items']),1)
        self.assertEqual(len(apply_decisions(report,{})['items']),1)

    @unittest.skipUnless(TestClient, 'web dependencies unavailable')
    def test_decisions_and_question_survive_refresh(self):
        before = self.build(self.source,self.note)
        app = create_app(self.data,'test-secret',test_mode=True)
        with TestClient(app,headers={'X-Session-Token':'test-secret'}) as client:
            def detail():
                return client.get('/api/course',params={'course_id':self.cid}).json()['data']
            def post(route, data):
                return client.post('/api/'+route, json={'course_id':self.cid, **data})
            candidate = before['classroom']['candidates'][0]
            pid = before['manifest']['id']
            body = {'candidate_id':candidate['id'],'package_id':pid,'action':'focus','topic':'函数参数'}
            self.assertEqual(post('classroom/decision',dict(body,action='promote')).status_code,400)
            res = post('classroom/decision',body)
            self.assertEqual(res.status_code,200,res.text)
            self.assertEqual(post('classroom/decision',body).status_code,400)
            info = detail()
            self.assertFalse(info['package']['classroom']['candidates'])
            self.assertTrue(any(f['source_type']=='user_designated' for f in info['focus'].values()))
            code = next(i for i in before['classroom']['items'] if i['kind']=='code')
            sid = code['source_refs'][0]['source_id']
            raw = client.get('/api/code',params={'course_id':self.cid,'source_id':sid}).json()['data']
            self.assertEqual(raw['text'].encode('utf-8'),self.source.read_bytes())
            request = {'kind':'question', 'source_ids':[sid], 'request':'换一个例子',
                       'settings':{'package_id':pid,'code_id':code['id']}}
            self.job = post('jobs',request).json()['data']
            self.claim()
            self.assertEqual(self.command('context',*self.args)['code']['id'],code['id'])
            reply = self.root/'reply.md'
            reply.write_text('取整数 9，代入得到 18。',encoding='utf8')
            self.send('respond',None,'--file',reply)
            self.assertEqual(detail()['responses'][0]['code_id'],code['id'])

    def test_measure_real_usage_and_skip_config(self):
        log = self.root/'runner.log'
        self.assertIsNone(record_usage(self.root))
        log.write_text('{"type":"turn.completed","usage":{"input_tokens":7,"output_tokens":2}}\n'
                       '{"type":"turn.completed","usage":{"input_tokens":9,"cached_input_tokens":4}}\n'
                       '{"type":"message","usage":{"input_tokens":2000}}\n',encoding='utf8')
        self.assertEqual(record_usage(self.root),{'input_tokens':16,'output_tokens':2,'cached_input_tokens':4})
        directory = self.root/'dist'
        directory.mkdir()
        (directory/'script.py').write_text('ignored')
        (self.root/'credentials.ts').write_text('ignored')
        self.assertEqual({row['name'] for row in scan_directory(self.root)}, {self.source.name,self.note.name})

    def test_authorized_runner_reaches_review_bridge_and_accounts_measured_turn(self):
        self.build(self.source)
        appended = self.command('job-create','--file',self.note,'--request','帮我补充课堂笔记')
        self.assertIn('classroom_base_id',appended['settings'])
        consent = ConsentManager(self.service)
        runner = AutoRunner(self.service, executable='codex')
        with patch.object(runner, '_execute', side_effect=AssertionError('requires authorization')):
            runner.run_job(appended)
        self.assertEqual(self.jobs.read(self.cid,appended['id'])['status'],'queued')
        consent.grant(self.cid,appended['id'])
        def simulated_agent(job, path, command, prompt, deadline):
            self.assertIn('classroom-save',prompt)
            self.args = ('--job',job['id'])
            self.lease = job['lease_token']
            ctx = self.read()
            self.assertEqual(ctx['request'], '帮我补充课堂笔记')
            self.assertTrue(ctx['incremental'])
            self.assertNotIn('1234', json.dumps(ctx))
            self.send('classroom-save', {'reviews':[{'id':i['id']} for i in ctx['reviews_needed']]})
            path.write_text('{"type":"turn.completed","usage":{"input_tokens":123,"output_tokens":42}}',encoding='utf8')
            return 0
        with patch.object(runner, '_execute', side_effect=simulated_agent) as task:
            runner.run_job(appended)
            task.assert_called_once()
        self.assertEqual(self.jobs.read(self.cid,appended['id'])['status'],'completed')
        usage = self.service.store.contained(self.cid, 'jobs/' + appended['id'] + '/classroom-usage.json')
        self.assertEqual(json.loads(usage.read_text(encoding='utf8'))['input_tokens'],123)
