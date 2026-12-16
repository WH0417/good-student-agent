"""Local repeatable supplement measurement, only copy a published fixture into a temp course."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from good_student.service import StudentService
from good_student.packages import PackageManager
from good_student.workbench_cli import compact_context, dispatch, parser
from good_student.classroom_flow import _plan
from good_student.jobs import JobManager


LECTURES = {
    '第三讲课堂逐字稿.txt': [
        '老师：今天签到码是1234。', '学生：我觉得 Hive 肯定考。', '老师：大家中午吃什么？',
        '老师：HDFS 读写流程一定会考。', '老师：NameNode 不存储文件正文，DataNode 才保存文件块。',
        '老师：读 HDFS 文件先向 NameNode 查询块位置，再向 DataNode 读数据。',
    ],
    '第五讲豆包纪要.txt': [
        '下周开班会。', '大家中午吃什么？', '海夫的分区表可以通过分区裁剪减少扫描的数据量。',
        'Hive 分桶建表语法不考。', 'Hive 的分区通常对应目录，分桶通常对应文件。',
    ],
}
CODE = {
    'HdfsReader.java': 'class HdfsReader {\n    String node() { return "NameNode"; }\n}\n',
    'hive_count.sql': 'SELECT dept, COUNT(score) FROM hive_scores GROUP BY dept;\n',
    'hdfs_blocks.py': 'def blocks(size, block):\n    return (size + block - 1) // block\n',
    'hive.ipynb': json.dumps({'cells': [{'cell_type':'code', 'source':['rows = [10, None, 9]\n', 'print(sum(x is not None for x in rows))\n'],
                                          'outputs':[{'text':'IGNORE_OUTPUT'}]}],
                              'metadata':{'kernelspec':{'language':'python'}}}),
}
SAMPLES = {
    'HdfsReader.java': ('这个方法只返回字符串 NameNode。部署 HDFS 时，客户端还需要查询块位置，示例中没有向集群发送任何请求。', '字符串不等于连接。', '只看返回值，假设已创建对象。', '返回 NameNode'),
    'hive_count.sql': ('按部门分组后，每组只统计非空的 score。同一部门有 10、NULL、9 三条记录时，COUNT(score) 得 2。', 'COUNT(*) 会把空分数所在行也算上。', '同一部门有三个分数，其中一个为空。', '非空计数 2'),
    'hdfs_blocks.py': ('把文件按块切分。大小为 9、块大小为 4 时，前两块装满 8，余下 1 仍需要第三块。先加 3 再整除 4，就能把余数算进去。', '直接整除会漏掉未装满的末块。', 'size=9，block=4，要求大小非负且块大小为正。', '12 // 4 得到 3'),
    'hive.ipynb': ('把非空判断当作计数权重。10 和 9 各贡献 1，None 贡献 0，合计是 2。', '数字 0 也属于非空值。', '沿用单元格给出的三行数据。', '1 + 0 + 1 = 2'),
}


def review(report):
    rows, qs = [], []
    for item in report['items']:
        if item['kind'] == 'exclude':
            continue
        row = {'id':item['id'], 'action':'keep'}
        if item['kind'] == 'code':
            ref = item['source_refs'][0]
            filename = ref['filename']
            text, pitfall, conditions, state = SAMPLES[filename]
            loc = ref['locator']
            row.update(text=text, brief=text.split('。')[0], pitfall=pitfall, conditions=conditions,
                       steps=[dict(line=loc['line'], label='输入', state=conditions),
                              dict(line=loc['line_end'], label='推演', state=state)])
            if filename == 'hdfs_blocks.py':
                qs.append(dict(item_id=row['id'], code_type='output', question='文件大小 9，块大小 4，调用 blocks 的返回值是多少？',
                               answer='3', explanation='先将 9 加 4 减 1，再整除 4，最后得到 3 个块。'))
        rows.append(row)
    return {'reviews':rows, 'questions':qs}


def measure(original):
    cid = original.name
    with TemporaryDirectory(prefix='good-student-supplement-') as tmp:
        data = Path(tmp) / 'data'
        local = data / 'courses' / cid
        local.mkdir(parents=True)
        shutil.copyfile(original/'state.json', local/'state.json')
        folder = original/'packages'
        pid = json.loads((folder/'latest.json').read_text(encoding='utf-8'))['package_id']
        if not (pid.startswith('pkg_') and pid[4:].isalnum()):
            raise ValueError('复习包编号无效')
        shutil.copytree(folder/pid, local/'packages'/pid)
        shutil.copyfile(folder/'latest.json', local/'packages'/'latest.json')
        service = StudentService(data)
        packages = PackageManager(service)
        before = packages.read(cid, pid, preview=True)
        base_state = service.store.read(cid)
        def call(op, *args):
            return dispatch(parser().parse_args(['--data-dir', str(data), op, '--course', cid, *map(str, args)]))
        def submit(paths):
            return call('job-create', '--code-mode', 'full', *(entry for path in paths for entry in ('--file', path)))
        files = []
        for name, contents in {**LECTURES, **CODE}.items():
            path = Path(tmp)/name
            path.write_text(contents if isinstance(contents, str) else '\n'.join(contents), encoding='utf-8')
            files.append(path)
        start = perf_counter()
        job = submit(files)
        assert job['settings'].get('classroom_base_id') == pid, job['settings']
        args = ('--job', job['id'])
        owned = call('claim', *args, '--worker','local-measurement')
        ctx = call('context', *args, '--compact')
        report = _plan(service, job)['report']
        parsed = perf_counter()
        print(json.dumps({i['topic'][:45]:[i['kind'],i['chapter_ids']] for i in report['items']+report['candidates']}, ensure_ascii=False))
        state = service.store.read(cid)
        full = compact_context(service, packages, cid, state, job)
        full['classroom'] = ctx['classroom']
        fixture = Path(tmp)/'review.json'
        fixture.write_text(json.dumps(review(report),ensure_ascii=False), encoding='utf8')
        staged = perf_counter()
        result = call('classroom-save', *args, '--lease',owned['lease_token'],'--file',fixture)
        done = perf_counter()
        after = packages.read(cid, result['package_id'], preview=True)
        assert len(before['chapters']) == len(after['chapters']) == 12
        previous = {c['id']:c['explanation'] for c in before['chapters']}
        assert previous == {c['id']:c['explanation'] for c in after['chapters']}
        assert before['comparisons'] == after['comparisons']
        assert all(base_state.get(k) == service.store.read(cid).get(k) for k in ('progress','attempts','workbench'))
        supplements = after['classroom']
        assert len(supplements['questions']) == 1
        assert 'IGNORE_OUTPUT' not in json.dumps(ctx)
        labels = {list(LECTURES)[0]: {4,5,6},list(LECTURES)[1]:{3,4,5}}
        refs = [(ref['filename'],ref['locator'].get('line'),item['chapter_ids']) for item in
                supplements['items'] + supplements['candidates'] for ref in item['source_refs'] if ref['filename'] in labels]
        selected = {(name, line) for name,line,ids in refs}
        expected = {(name,line) for name,lines in labels.items() for line in lines}
        matches = sum(any(n == name and k == line and set(ids) == {('ch02' if name.startswith('第三') else 'ch08')}
                          for n,k,ids in refs) for name,line in expected)
        snippets = [i for i in supplements['items'] if i['kind']=='code']
        correct = 0
        for i in snippets:
            r = i['source_refs'][0]
            raw = (Path(tmp) / r['filename']).read_bytes().decode('utf-8')
            loc = r['locator']
            if 'cell' in loc:
                raw = ''.join(json.loads(raw)['cells'][loc['cell']-1]['source'])
            correct += i['snippet'] == ''.join(raw.splitlines(keepends=True)[loc['line']-1:loc['line_end']])
        repeated = submit(files)
        retry = call('claim', '--job',repeated['id'],'--worker','reuse')
        assert call('context','--job',retry['id'],'--compact')['classroom']['remaining'] == 0
        fixture.write_text('{"reviews":[]}', encoding='utf8')
        again = call('classroom-save','--job',retry['id'],'--lease',retry['lease_token'],'--file',fixture)
        reused = packages.read(cid, again['package_id'], preview=True)
        assert len(reused['practice']) == len(after['practice'])
        assert all(j['kind']=='build' for j in JobManager(service).list(cid))
        metrics = dict(filter_correct=sum(map(len, LECTURES.values()))-len(selected ^ expected),
                       filter_total=sum(map(len, LECTURES.values())),exact_chapter_matches=matches,chapter_total=len(expected),
                       exact_snippets=correct,snippets_total=len(snippets),source_files=len(CODE),
                       pending=len(supplements['candidates']),new_exercises=len(supplements['questions']),
                       chapters=len(after['chapters']),practice_before=len(before['practice']),practice_after=len(after['practice']),
                       original_status=before['manifest']['status'],status=result['status'],stats=result['stats'],
                       prepare_seconds=round(parsed-start,3),save_seconds=round(done-staged,3),
                       local_seconds=round(parsed-start+done-staged,3),duplicate_stats=again['stats'])
        try:
            import tiktoken
            enc = tiktoken.get_encoding('o200k_base')
            def count(obj):
                return len(enc.encode_ordinary(json.dumps(obj,ensure_ascii=False,separators=(',',':'))))
            metrics.update(full_context=count(full),incremental_context=count(ctx),
                           estimated_context_saving=round(100*(1-count(ctx)/count(full)),1))
        except ImportError:
            pass
        print(json.dumps(metrics,ensure_ascii=False,indent=2))
        return metrics


if __name__ == '__main__':
    args = argparse.ArgumentParser()
    args.add_argument('course_folder', type=Path)
    measure(args.parse_args().course_folder.resolve())
