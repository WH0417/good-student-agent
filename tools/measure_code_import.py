"""Isolated workbench benchmark. No model, no course imports from disk outside the fixture."""
import argparse
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from good_student import ingest
from good_student.classroom_flow import prepare, review_context
from good_student.code_library import view
from good_student.jobs import JobManager
from good_student.packages import PackageManager
from good_student.service import StudentService
from good_student.workbench import create_app
from good_student.workbench_cli import compact_context


def sample(i, blocks):
    if blocks > 1:
        # Multiple distinct exercises per file, including multi-cell notebooks.
        samples = [sample(i + n * 10000, 1) for n in range(blocks)]
        ext = samples[0][0]
        if ext == 'ipynb':
            doc = json.loads(samples[0][1])
            doc['cells'] = [cell for _, raw in samples for cell in json.loads(raw)['cells']]
            return ext, json.dumps(doc)
        text = '\n'.join(raw for _, raw in samples)
        return ext, text.replace('public class Lab', 'class Lab') if ext == 'java' else text
    py = (f'# WordCount exercise {i}\n'
          f'def count_{i}(lines):\n    counts = {{}}\n    for line in lines:\n'
          '        for word in line.lower().split():\n            counts[word] = counts.get(word, 0) + 1\n'
          '    return counts\n')
    if i % 4 == 0:
        return 'py', py
    if i % 4 == 1:
        return 'java', (f'public class Lab{i} {{\n  public int sum(int[] values) {{\n'
                        '    int total = 0;\n    for (int n : values) { total += n; }\n    return total;\n  }\n}\n')
    if i % 4 == 2:
        return 'sql', (f'-- aggregation {i}\nSELECT city, COUNT(*) AS orders, SUM(price) AS revenue\n'
                       f'FROM sales_{i} WHERE price > 0 GROUP BY city ORDER BY revenue DESC;\n')
    return 'ipynb', json.dumps({'metadata': {'language_info': {'name': 'python'}}, 'cells': [
        {'cell_type': 'markdown', 'source': [f'### WordCount {i}']},
        {'cell_type': 'code', 'source': [py], 'outputs': [{'text': 'ignored'}]}]})


def trial(tmp, code, material, mode, mixed, tokens):
    data = tmp / 'data'
    service = StudentService(data)
    cid = service.store.create('Bench', 'high')['course']['id']
    client = TestClient(create_app(data, 'test-token', test_mode=True), headers={'X-Session-Token': 'test-token'})
    with client, patch.object(ingest, 'identify', wraps=ingest.identify) as identify:
        t0 = perf_counter()
        rows = client.post('/api/scan', json={'path': str(code)}).raise_for_status().json()['data'] if mode else []
        t1 = perf_counter()
        files = [row['path'] for row in rows] + ([str(material)] if mixed else [])
        payload = {'course_id': cid, 'files': files, 'source_ids': [], 'kind': 'build',
                   'settings': {'file_kinds': {row['path']: 'code' for row in rows}, 'code_mode': mode or 'reference'}}
        job = client.post('/api/jobs', json=payload).raise_for_status().json()['data']
        t2 = perf_counter()
        detail = client.get('/api/course', params={'course_id': cid}).raise_for_status().json()['data']
        t3 = perf_counter()
        assert len(detail['code_library']['files']) == len(rows)
        reads = sum(call.args[1] == 'code' for call in identify.call_args_list)
        if mode != 'full':
            assert reads == 0
    jobs = JobManager(service)
    packages = PackageManager(service)
    state = service.store.read(cid)
    chapters = [{'id': str(n), 'title': 'WordCount' if n == 0 else 'Topic ' + str(n)} for n in range(12)]
    start = perf_counter()
    matches = view(service.store, cid, jobs.list(cid), {'chapters': chapters})['files']
    took = perf_counter() - start
    scope = len([s for s in job['source_ids'] if state['sources'][s]['kind'] == 'code'])
    context = {}
    if job['kind'] == 'build':
        local_job = jobs.claim(cid, job['id'], 'benchmark')
        if job['settings'].get('classroom_enabled'):
            local_job = prepare(service, jobs, local_job)
        context = compact_context(service, packages, cid, state, local_job)
        if local_job['settings'].get('classroom_enabled'):
            context['classroom'] = review_context(service, local_job, state)
        for k in ('id', 'course_id'):
            context['job'][k] = k
    else:
        assert not jobs.list(cid)
    return {'scan_ms': (t1-t0)*1000, 'submit_ms': (t2-t1)*1000, 'detail_ms': (t3-t2)*1000,
            'import_ms': (t2-t0)*1000, 'total_ms': (t3-t0)*1000, 'view_12_chapters_ms': took*1000,
            'matched_files': sum(bool(row['chapter_ids']) for row in matches),
            'code_reads': reads, 'model_code_files': scope,
            'first_context_tokens': tokens(json.dumps(context, ensure_ascii=False)) if context else 0}, context


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=240)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--blocks', type=int, default=1, help='Examples in each synthetic file')
    parser.add_argument('--light-only', action='store_true', help='Index and match only')
    parser.add_argument('--tokens', action='store_true', help='Use local o200k_base cache')
    args = parser.parse_args()
    if not 1 <= args.count <= 1000 or not 1 <= args.repeats <= 10 or not 1 <= args.blocks <= 100:
        parser.error('Choose 1..1000 files, 1..10 repeats and 1..100 examples per file.')
    if args.tokens:
        from tiktoken import get_encoding
        tokenizer = get_encoding('o200k_base')
    def tokens(text):
        return len(tokenizer.encode_ordinary(text)) if args.tokens else None
    with TemporaryDirectory() as name:
        tmp = Path(name)
        code = tmp / 'code'
        material = tmp / 'course.md'
        material.write_text('# WordCount\n词频统计先拆词，再按相同的键累加。', encoding='utf8')
        for n in range(args.count):
            ext, content = sample(n, args.blocks)
            folder = code / ('WordCount' if ext in ('py', 'ipynb') else 'Other')
            folder.mkdir(exist_ok=True, parents=True)
            (folder / f'Lab{n:03d}.{ext}').write_text(content, encoding='utf8')
        print(json.dumps({'files':args.count, 'bytes':sum(p.stat().st_size for p in code.rglob('*.*')),
                          'repeats':args.repeats, 'model_calls':0, 'tokenizer':'o200k_base' if args.tokens else None}))
        for mode, mixed in [(None, True), ('reference', True), ('on_demand', True),
                            ('reference', False), ('on_demand', False), ('full', False)]:
            if mode == 'full' and args.light_only:
                continue
            values = []
            for rep in range(args.repeats):
                path = tmp / f'{mode}-{mixed}-{rep}'
                result, ctx = trial(path, code, material, mode, mixed, tokens)
                if mode is None:
                    baseline = ctx
                if mixed and mode:
                    assert baseline == ctx, 'Indexed code affected the initial model context'
                values.append(result)
            print(json.dumps({'mode':mode or 'material_baseline', 'with_material':mixed,
                              **{key:round(median(v[key] for v in values), 2) if values[0][key] is not None
                                 else None for key in values[0]}}), flush=True)


if __name__ == '__main__':
    main()
