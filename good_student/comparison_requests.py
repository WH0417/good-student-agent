"""Follow-up questions and edits to one review package's comparison summaries."""

import json
from hashlib import sha256

from .jobs import ACTIVE_STATUSES
from .storage import DataError, atomic_json, file_lock, now


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as exc:
        raise DataError(f'无法读取重点对比记录 {path.name}') from exc


def _entries(directory):
    entries = _read(directory / 'comparison-updates.json', {})
    if not isinstance(entries, dict):
        raise DataError('重点对比追加记录格式错误')
    return entries


def comparison_items(packages, cid, manifest, *, entries=None):
    directory = packages._directory(cid, manifest['id'])
    base = _read(directory / 'comparisons.json', [])
    if not isinstance(base, list):
        raise DataError('重点对比总结构造异常')
    items = {item['id']: item for item in base}
    for event in (entries if entries is not None else _entries(directory)).values():
        for item in event['comparisons']:
            items[item['id']] = item
    return list(items.values())


def _version(item):
    payload = json.dumps(item, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return sha256(payload.encode('utf-8')).hexdigest()


def _target(items, item_id):
    item = next((row for row in items if row['id'] == item_id), None)
    if item is None:
        raise DataError('本复习包中没有这组对比，请刷新后重新选择')
    return item


def queue_comparison(service, jobs, cid, payload, settings):
    from .packages import PackageManager

    packages = PackageManager(service)
    action = settings['comparison_action']
    item_id = settings.get('comparison_id')
    request = payload.get('request')
    if action not in ('generate', 'ask', 'revise') or not isinstance(request, str) or not request.strip():
        raise DataError('请填写对比总结的问题或补充要求')
    if payload.get('files') or payload.get('source_ids') is not None:
        raise DataError('对比总结沿用本复习包资料，请从该复习包提交')
    manifest = packages._manifest(cid, settings.get('package_id'))
    if manifest['status'] == 'building' and manifest.get('comparisons_ready') is False:
        raise DataError('首轮重点对比正在整理，完成后即可追加')
    selected = [sid for sid in manifest['source_ids'] if sid not in manifest.get('excluded_source_ids', [])]
    if not selected:
        raise DataError('本复习包没有可用于对比的范围内资料')
    sources = service.store.read(cid)['sources']
    for frozen in manifest.get('input_sources', []):
        sid = frozen['id']
        if sid in selected and frozen.get('sha256') != sources.get(sid, {}).get('sha256'):
            raise DataError('本复习包所用资料的版本已变化，请选择与资料对应的复习包')
    if action == 'generate':
        if item_id is not None:
            raise DataError('新增对比不能指定已有条目')
    else:
        _target(comparison_items(packages, cid, manifest), item_id)
    normalized = {'comparison_action': action, 'package_id': manifest['id'],
                  'exam_exclusions': manifest.get('exam_exclusions', '')}
    if item_id:
        normalized['comparison_id'] = item_id
    if settings.get('study_locale') or manifest.get('study_locale'):
        normalized['study_locale'] = settings.get('study_locale') or manifest['study_locale']
    request = request.strip()
    for previous in jobs.list(cid):
        if (previous['kind'] == 'question' and previous['settings'] == normalized
                and previous['status'] in ACTIVE_STATUSES and previous['request'] == request):
            return {**previous, 'reused': True}
    return jobs.create(cid, selected, request=request, kind='question', settings=normalized)


def comparison_context(packages, cid, job, state):
    from .material_context import source_summary

    settings = job['settings']
    manifest = packages._manifest(cid, settings['package_id'])
    entries = _entries(packages._directory(cid, manifest['id']))
    items = comparison_items(packages, cid, manifest, entries=entries)
    item_id = settings.get('comparison_id')
    target = _target(items, item_id) if item_id else None
    previous = [event['response'] for event in entries.values() if event['response'].get('comparison_id') == item_id]
    return {'request': job['request'], 'action': settings['comparison_action'], 'target': target,
            'base_version': _version(target) if target else None, 'exam_exclusions': settings['exam_exclusions'],
            'existing': [{'id': row['id'], 'title': row['title']} for row in items],
            'chapters': [{'title': row['title'], 'id': row['id']} for row in manifest['chapters']],
            'previous': [{'request': note['request'], 'text': note['text']} for note in previous[-8:]],
            'sources': [source_summary(state['sources'][sid]) for sid in job['source_ids']]}


def save_comparison_response(packages, cid, job, raw):
    settings = job['settings']
    package_id, action = settings['package_id'], settings['comparison_action']
    target_id = settings.get('comparison_id')
    with file_lock(packages._root(cid) / '.packages.lock'):
        manifest = packages._manifest(cid, package_id)
        directory = packages._directory(cid, package_id)
        entries = _entries(directory)
        if job['id'] in entries:
            return entries[job['id']]['response']
        items = comparison_items(packages, cid, manifest, entries=entries)
        changed = []
        if action == 'ask':
            _target(items, target_id)
            text = raw.strip()
        else:
            try:
                result = json.loads(raw)
            except ValueError as exc:
                raise DataError('更新对比总结需提交 JSON，包含 text 和 comparisons') from exc
            if not isinstance(result, dict) or not isinstance(result.get('comparisons'), list):
                raise DataError('更新对比总结需提交 comparisons 列表')
            text = result.get('text')
            changed = packages.validate_comparisons(cid, manifest, result['comparisons'])
            if not changed and result.get('insufficient_evidence') is not True:
                raise DataError('请提交实际改动的对比，或说明资料不足的原因')
            if changed and action == 'revise':
                if len(changed) != 1 or changed[0]['id'] != target_id:
                    raise DataError('只能更新本次指定的对比条目')
                current = _target(items, target_id)
                if _version(current) != result.get('base_version'):
                    raise DataError('该对比版本已变化，请重新读取 context 并合并后提交')
                if current == changed[0]:
                    raise DataError('该对比内容没有变化，请提交按要求修订后的条目')
            elif {item['id'] for item in changed}.intersection(item['id'] for item in items):
                raise DataError('新增条目与已有对比编号重复，请选用新编号')
        if not isinstance(text, str) or not text.strip():
            raise DataError('请填写答复或本次补充说明')
        response = {'job_id': job['id'], 'kind': 'question', 'request': job['request'], 'text': text.strip(),
                    'at': now(), 'package_id': package_id, 'comparison_action': action, 'comparison_id': target_id,
                    'updated_comparison_ids': [item['id'] for item in changed]}
        # One atomic record commits both the reply and the edit. A retry after interruption reuses it.
        entries[job['id']] = {'comparisons': changed, 'response': response}
        atomic_json(directory / 'comparison-updates.json', entries)
        return response
